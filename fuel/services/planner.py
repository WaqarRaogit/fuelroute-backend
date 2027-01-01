"""Plans one trip: locate, route, find stations, choose stops, build the response."""

from django.conf import settings

from .baseline import naive_purchases
from .errors import NoFuelPlan
from .locations import resolve_location
from .optimizer import NoFeasiblePlan, Purchase, optimize
from .routing import get_route
from .stations import find_stations_in_corridor


def plan_trip(start, finish, starting_fuel_gallons=None):
    """Return everything the API and the map page need, as a plain dictionary."""
    origin = resolve_location(start)
    destination = resolve_location(finish)
    route = get_route(origin, destination)

    assumed_fuel = None  # bought before departure, if the caller sent no amount
    stops, naive_stops = [], []
    if starting_fuel_gallons is None:
        # A trip of no length burns no fuel, so it needs no station.
        if route.distance_miles >= 0.05:
            first, stops, naive_stops = _plan_stops(route)
            assumed_fuel = Purchase(first, first.route_mile / settings.VEHICLE_MPG)
    else:
        start_miles = starting_fuel_gallons * settings.VEHICLE_MPG
        if route.distance_miles - start_miles >= 0.05:
            _, stops, naive_stops = _plan_stops(route, start_miles)

    # Everything paid for. Both drivers pay the same for the assumed fuel.
    before_departure = [assumed_fuel] if assumed_fuel else []
    bought = before_departure + stops
    naive_bought = before_departure + naive_stops
    total_cost = _total_cost(bought)

    return {
        "start": _describe_location(origin),
        "finish": _describe_location(destination),
        "distance_miles": round(route.distance_miles, 1),
        "duration_hours": round(route.duration_hours, 1),
        "vehicle": {
            "range_miles": settings.VEHICLE_RANGE_MILES,
            "mpg": settings.VEHICLE_MPG,
        },
        **_describe_starting_fuel(assumed_fuel, starting_fuel_gallons),
        "fuel_stops": [
            _describe_stop(number, purchase)
            for number, purchase in enumerate(stops, start=1)
        ],
        "total_gallons": round(sum(p.gallons for p in bought), 2),
        "total_fuel_cost": total_cost,
        "currency": "USD",
        "comparison": _compare_with_naive(total_cost, naive_bought, len(naive_stops)),
        "route": {
            "type": "LineString",
            "coordinates": [
                [round(lng, 5), round(lat, 5)] for lat, lng in route.points.tolist()
            ],
        },
        "meta": {
            "external_api_calls": (
                origin.external_calls
                + destination.external_calls
                + route.external_calls
            ),
            "route_from_cache": route.external_calls == 0,
            "stop_inconvenience_cost": settings.STOP_INCONVENIENCE_COST,
            "notes": [
                (
                    "Station coordinates are city-level approximations, not exact "
                    "station locations."
                ),
                (
                    "stop_inconvenience_cost is used only to choose stops. It is not "
                    "included in total_fuel_cost."
                ),
            ],
        },
    }


def _plan_stops(route, start_miles=None):
    """
    Choose the corridor width, then plan both drivers inside it.

    The width depends only on the route and the stations, never on the starting
    fuel, so both fuel modes choose from the same stations. It is the first width
    for which the plan with assumed fuel works.

    Returns (first station or None, stops, the naive driver's stops).
    """
    for width in settings.CORRIDOR_WIDTHS_MILES:
        candidates = find_stations_in_corridor(route, width)
        try:
            assumed_fuel_plan = _plan_with_assumed_fuel(route, candidates, width)
        except NoFeasiblePlan as error:
            reason = str(error)
            continue
        if start_miles is None:
            return assumed_fuel_plan
        return None, *_plan_with_provided_fuel(route, candidates, start_miles)
    raise NoFuelPlan(reason)


def _plan_with_assumed_fuel(route, candidates, width):
    """
    No starting fuel was given.

    The first stop is the cheapest station in the first FIRST_STOP_WINDOW_MILES of
    the route, or else the first station further along. The vehicle starts with
    just enough fuel to reach it, so planning begins there with an empty tank.
    """
    if not candidates:
        raise NoFeasiblePlan(f"No fuel station is within {width} miles of the route.")

    window = settings.FIRST_STOP_WINDOW_MILES
    near_start = [c for c in candidates if c.route_mile <= window]
    if near_start:
        first = min(near_start, key=lambda c: (c.price, c.route_mile))
    else:
        first = min(candidates, key=lambda c: (c.route_mile, c.price))
    if first.route_mile > settings.VEHICLE_RANGE_MILES:
        raise NoFeasiblePlan(
            f"No fuel station is within {settings.VEHICLE_RANGE_MILES} miles "
            "of the start along the route."
        )

    onward = [c for c in candidates if c.route_mile >= first.route_mile]
    # Listed first, with no other station at the same mile, so that the naive
    # driver also makes their first stop there.
    naive_options = [first] + [c for c in onward if c.route_mile > first.route_mile]
    return (
        first,
        _run_optimizer(onward, route.distance_miles),
        _run_naive_driver(naive_options, route.distance_miles),
    )


def _plan_with_provided_fuel(route, candidates, start_miles):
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
            _run_optimizer(candidates, route.distance_miles, start_miles),
            _run_naive_driver(candidates, route.distance_miles, start_miles),
        )
    except NoFeasiblePlan as error:
        raise NoFuelPlan(str(error)) from error


def _run_optimizer(candidates, trip_miles, start_miles=None):
    return optimize(
        candidates,
        trip_miles=trip_miles,
        range_miles=settings.VEHICLE_RANGE_MILES,
        mpg=settings.VEHICLE_MPG,
        stop_cost=settings.STOP_INCONVENIENCE_COST,
        start_fuel_miles=start_miles,
    )


def _run_naive_driver(candidates, trip_miles, start_miles=None):
    return naive_purchases(
        candidates,
        trip_miles=trip_miles,
        range_miles=settings.VEHICLE_RANGE_MILES,
        mpg=settings.VEHICLE_MPG,
        start_fuel_miles=start_miles,
    )


def _total_cost(purchases):
    """Fuel money only. The stop inconvenience cost is never part of it."""
    return round(sum(p.cost for p in purchases), 2)


def _compare_with_naive(optimized_cost, naive_bought, naive_stop_count):
    naive_cost = _total_cost(naive_bought)
    savings = round(naive_cost - optimized_cost, 2)
    percent = round(100 * savings / naive_cost, 1) if naive_cost else 0.0
    return {
        "optimized_total_fuel_cost": optimized_cost,
        "naive_total_fuel_cost": naive_cost,
        "estimated_savings": savings,
        "estimated_savings_percent": percent,
        "naive_fuel_stops": naive_stop_count,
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
    station = purchase.candidate.station if purchase else None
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
    candidate = purchase.candidate
    station = candidate.station
    return {
        "order": number,
        "station_id": station.opis_id,
        "name": station.name,
        "address": station.address,
        "city": station.city,
        "state": station.state,
        "latitude": round(station.latitude, 5),
        "longitude": round(station.longitude, 5),
        "route_mile": round(candidate.route_mile, 1),
        "distance_from_route_miles": round(candidate.distance_from_route_miles, 1),
        "price_per_gallon": round(station.price, 3),
        "gallons": round(purchase.gallons, 2),
        "cost": round(purchase.cost, 2),
    }
