"""Runs the whole trip calculation, one step after another."""

from dataclasses import replace

from django.conf import settings

from .baseline import naive_purchases
from .errors import NoFuelPlan
from .locations import resolve
from .optimizer import NoFeasiblePlan, Purchase, gap_error, optimize
from .routing import get_route
from .stations import find_candidates


def plan_trip(start_text, finish_text, starting_fuel_gallons=None):
    """Return everything the API and the map page need, as a plain dictionary."""
    start = resolve(start_text)
    finish = resolve(finish_text)
    route = get_route(start, finish)
    purchases, naive, starting = [], [], None
    if starting_fuel_gallons is None:
        # A trip of no length burns no fuel, so it needs no station.
        if route.distance_miles >= 0.05:
            first, purchases, naive = _choose_fuel_stops(route)
            starting = Purchase(first, first.route_mile / settings.VEHICLE_MPG)
        # Both drivers pay for the same starting fuel.
        assumed = [starting] if starting else []
        bought, naive_bought = assumed + purchases, assumed + naive
    else:
        # The caller's fuel is already paid for, so it is not in the totals.
        start_miles = starting_fuel_gallons * settings.VEHICLE_MPG
        if route.distance_miles - start_miles >= 0.05:
            _, purchases, naive = _choose_fuel_stops(route, start_miles)
        bought, naive_bought = purchases, naive

    return {
        "start": _describe_location(start),
        "finish": _describe_location(finish),
        "distance_miles": round(route.distance_miles, 1),
        "duration_hours": round(route.duration_hours, 1),
        "vehicle": {
            "range_miles": settings.VEHICLE_RANGE_MILES,
            "mpg": settings.VEHICLE_MPG,
        },
        **_describe_starting_fuel(starting, starting_fuel_gallons),
        "fuel_stops": [
            _describe_stop(number, purchase)
            for number, purchase in enumerate(purchases, start=1)
        ],
        "total_gallons": round(sum(p.gallons for p in bought), 2),
        # Real fuel cost only. The stop inconvenience cost is not in here.
        "total_fuel_cost": round(sum(p.cost for p in bought), 2),
        "currency": "USD",
        "comparison": _compare(bought, naive_bought, naive),
        "route": {
            "type": "LineString",
            "coordinates": [
                [round(lng, 5), round(lat, 5)] for lat, lng in route.points.tolist()
            ],
        },
        "meta": {
            "external_api_calls": (
                start.external_calls + finish.external_calls + route.external_calls
            ),
            "route_from_cache": route.external_calls == 0,
            "stop_inconvenience_cost": settings.STOP_INCONVENIENCE_COST,
            "notes": [
                "Station coordinates are city-level approximations, not exact "
                "station locations.",
                "stop_inconvenience_cost is used only to choose stops. It is not "
                "included in total_fuel_cost.",
            ],
        },
    }


def _choose_fuel_stops(route, start_miles=None):
    """
    Pick the corridor width, then plan the stops inside it.

    The width depends only on the route and the stations, never on the starting
    fuel, so both modes choose from the same stations. It is the first width for
    which the default plan works.

    Returns (first station or None, purchases, the price-blind driver's purchases).
    """
    for width in settings.SEARCH_WIDTHS_MILES:
        candidates = find_candidates(route, width)
        try:
            default_plan = _plan_default(route, candidates, width)
        except NoFeasiblePlan as error:
            reason = str(error)
            continue
        if start_miles is None:
            return default_plan
        return None, *_plan_with_fuel(route, candidates, start_miles)
    raise NoFuelPlan(reason)


def _plan_default(route, candidates, width):
    """
    No starting fuel was given: choose the first stop and plan from there.

    The first stop is the cheapest station in the first START_WINDOW_MILES of the
    route, or else the first station further along. The vehicle starts with just
    enough fuel to reach it.
    """
    if not candidates:
        raise NoFeasiblePlan(f"No fuel station is within {width} miles of the route.")

    near = [c for c in candidates if c.route_mile <= settings.START_WINDOW_MILES]
    if near:
        first = min(near, key=lambda c: (c.price, c.route_mile))
    else:
        first = min(candidates, key=lambda c: (c.route_mile, c.price))
    if first.route_mile > settings.VEHICLE_RANGE_MILES:
        raise NoFeasiblePlan(
            f"No fuel station is within {settings.VEHICLE_RANGE_MILES} miles "
            "of the start along the route."
        )

    # The optimizer expects its first station at mile 0, so measure from there.
    offset = first.route_mile
    ahead = [
        replace(c, route_mile=c.route_mile - offset)
        for c in candidates
        if c.route_mile >= offset
    ]
    try:
        purchases = _optimize(ahead, route.distance_miles - offset)
    except NoFeasiblePlan as error:
        if error.after_mile is None:
            raise
        raise gap_error(
            settings.VEHICLE_RANGE_MILES, error.after_mile + offset
        ) from error
    # The price-blind driver also makes their first stop at `first`.
    naive = _drive_naively(
        [replace(first, route_mile=0.0)] + [c for c in ahead if c.route_mile > 0],
        route.distance_miles - offset,
    )
    # Put the real route miles back.
    return (
        first,
        [
            Purchase(
                replace(p.candidate, route_mile=p.candidate.route_mile + offset),
                p.gallons,
            )
            for p in purchases
        ],
        naive,
    )


def _plan_with_fuel(route, candidates, start_miles):
    """The caller's fuel must reach a station. The optimizer chooses which."""
    first_mile = min(c.route_mile for c in candidates)
    if first_mile > start_miles:
        raise NoFuelPlan(
            f"Starting fuel is insufficient to reach the first fuel station. "
            f"It covers {start_miles:.0f} miles, and the first station is at "
            f"mile {first_mile:.1f} of the route."
        )
    try:
        return (
            _optimize(candidates, route.distance_miles, start_miles),
            _drive_naively(candidates, route.distance_miles, start_miles),
        )
    except NoFeasiblePlan as error:
        raise NoFuelPlan(str(error)) from error


def _optimize(candidates, trip_miles, start_miles=None):
    return optimize(
        candidates,
        trip_miles=trip_miles,
        range_miles=settings.VEHICLE_RANGE_MILES,
        mpg=settings.VEHICLE_MPG,
        stop_cost=settings.STOP_INCONVENIENCE_COST,
        start_fuel_miles=start_miles,
    )


def _drive_naively(candidates, trip_miles, start_miles=0.0):
    return naive_purchases(
        candidates,
        trip_miles=trip_miles,
        range_miles=settings.VEHICLE_RANGE_MILES,
        mpg=settings.VEHICLE_MPG,
        start_fuel_miles=start_miles,
    )


def _compare(bought, naive_bought, naive_stops):
    """What the optimized plan saves against the price-blind driver."""
    optimized = round(sum(p.cost for p in bought), 2)
    naive = round(sum(p.cost for p in naive_bought), 2)
    savings = round(naive - optimized, 2)
    return {
        "optimized_total_fuel_cost": optimized,
        "naive_total_fuel_cost": naive,
        "estimated_savings": savings,
        "estimated_savings_percent": round(100 * savings / naive, 1) if naive else 0.0,
        "naive_fuel_stops": len(naive_stops),
        "baseline": (
            "A driver who ignores prices: drives until the tank forces a stop, "
            "fills up, and buys only enough to finish on the last stop. Same "
            "route, stations and starting fuel."
        ),
    }


def _describe_location(location):
    return {
        "query": location.query,
        "latitude": round(location.latitude, 5),
        "longitude": round(location.longitude, 5),
    }


def _describe_starting_fuel(purchase, provided_gallons):
    """
    The fuel in the tank at departure.

    purchase is the assumed fuel bought to reach the first station, if any.
    provided_gallons is the caller's starting_fuel_gallons, if they sent it.
    """
    station = purchase.candidate.station.station if purchase else None
    if provided_gallons is not None:
        gallons, cost = provided_gallons, 0.0
        miles = gallons * settings.VEHICLE_MPG
        assumption = (
            "Provided by the caller as already in the tank. Its cost is not "
            "included in total_fuel_cost."
        )
    else:
        gallons = purchase.gallons if purchase else 0.0
        cost = purchase.cost if purchase else 0.0
        miles = purchase.candidate.route_mile if purchase else 0.0
        assumption = (
            "Not provided: just enough to reach the first fuel stop, priced at "
            "that stop and included in total_fuel_cost."
        )
    return {
        "starting_fuel_gallons": round(gallons, 2),
        "starting_fuel_assumption": assumption,
        "starting_fuel": {
            "provided": provided_gallons is not None,
            "miles": round(miles, 1),
            "gallons": round(gallons, 2),
            "price_per_gallon": round(station.price, 3) if station else None,
            "cost": round(cost, 2),
            "priced_at_station_id": station.opis_id if station else None,
        },
    }


def _describe_stop(number, purchase):
    nearby = purchase.candidate.station
    station = nearby.station
    return {
        "order": number,
        "station_id": station.opis_id,
        "name": station.name,
        "address": station.address,
        "city": station.city,
        "state": station.state,
        "latitude": round(station.latitude, 5),
        "longitude": round(station.longitude, 5),
        "route_mile": round(purchase.candidate.route_mile, 1),
        "distance_from_route_miles": round(nearby.distance_from_route_miles, 1),
        "price_per_gallon": round(station.price, 3),
        "gallons": round(purchase.gallons, 2),
        "cost": round(purchase.cost, 2),
    }
