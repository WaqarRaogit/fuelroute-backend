"""Runs the whole trip calculation, one step after another."""

from dataclasses import replace

from django.conf import settings

from .errors import NoFuelPlan
from .locations import resolve
from .optimizer import NoFeasiblePlan, Purchase, gap_error, optimize
from .routing import get_route
from .stations import find_candidates


def plan_trip(start_text, finish_text):
    """Return everything the API and the map page need, as a plain dictionary."""
    start = resolve(start_text)
    finish = resolve(finish_text)
    route = get_route(start, finish)
    # A trip of no length burns no fuel, so it needs no station.
    if route.distance_miles < 0.05:
        starting, purchases = None, []
    else:
        first, purchases = _choose_fuel_stops(route)
        starting = Purchase(first, first.route_mile / settings.VEHICLE_MPG)
    bought = ([starting] if starting else []) + purchases

    return {
        "start": _describe_location(start),
        "finish": _describe_location(finish),
        "distance_miles": round(route.distance_miles, 1),
        "duration_hours": round(route.duration_hours, 1),
        "vehicle": {
            "range_miles": settings.VEHICLE_RANGE_MILES,
            "mpg": settings.VEHICLE_MPG,
        },
        "starting_fuel": _describe_starting_fuel(starting),
        "fuel_stops": [
            _describe_stop(number, purchase)
            for number, purchase in enumerate(purchases, start=1)
        ],
        "total_gallons": round(sum(p.gallons for p in bought), 2),
        # Real fuel cost only. The stop inconvenience cost is not in here.
        "total_fuel_cost": round(sum(p.cost for p in bought), 2),
        "currency": "USD",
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


def _choose_fuel_stops(route):
    """Try the normal search width first, then a wider one if there is a gap."""
    for width in settings.SEARCH_WIDTHS_MILES:
        try:
            return _plan_within(route, width)
        except NoFeasiblePlan as error:
            reason = str(error)
    raise NoFuelPlan(reason)


def _plan_within(route, width):
    """
    Plan the trip using only stations within `width` miles of the route.

    Returns the first station and the purchases. The vehicle starts with just
    enough fuel to reach that station, so the optimizer plans from there.
    """
    candidates = find_candidates(route, width)
    if not candidates:
        raise NoFeasiblePlan(f"No fuel station is within {width} miles of the route.")

    # The cheapest station near the start, or else the first one along the route.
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
    try:
        purchases = optimize(
            [
                replace(c, route_mile=c.route_mile - offset)
                for c in candidates
                if c.route_mile >= offset
            ],
            trip_miles=route.distance_miles - offset,
            range_miles=settings.VEHICLE_RANGE_MILES,
            mpg=settings.VEHICLE_MPG,
            stop_cost=settings.STOP_INCONVENIENCE_COST,
        )
    except NoFeasiblePlan as error:
        if error.after_mile is None:
            raise
        raise gap_error(
            settings.VEHICLE_RANGE_MILES, error.after_mile + offset
        ) from error
    # Put the real route miles back.
    return first, [
        Purchase(
            replace(p.candidate, route_mile=p.candidate.route_mile + offset),
            p.gallons,
        )
        for p in purchases
    ]


def _describe_location(location):
    return {
        "query": location.query,
        "latitude": round(location.latitude, 5),
        "longitude": round(location.longitude, 5),
    }


def _describe_starting_fuel(purchase):
    """The fuel that must be in the tank at departure to reach the first station."""
    if purchase is None:
        return {
            "miles": 0.0,
            "gallons": 0.0,
            "price_per_gallon": None,
            "cost": 0.0,
            "priced_at_station_id": None,
        }
    station = purchase.candidate.station.station
    return {
        "miles": round(purchase.candidate.route_mile, 1),
        "gallons": round(purchase.gallons, 2),
        "price_per_gallon": round(station.price, 3),
        "cost": round(purchase.cost, 2),
        "priced_at_station_id": station.opis_id,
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
