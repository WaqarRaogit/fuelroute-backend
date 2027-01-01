"""Runs the whole trip calculation, one step after another."""

from django.conf import settings

from .errors import NoFuelPlan
from .locations import resolve
from .optimizer import NoFeasiblePlan, optimize
from .routing import get_route
from .stations import find_candidates


def plan_trip(start_text, finish_text):
    """Return everything the API and the map page need, as a plain dictionary."""
    start = resolve(start_text)
    finish = resolve(finish_text)
    route = get_route(start, finish)
    purchases = _choose_fuel_stops(route, start)

    return {
        "start": _describe_location(start),
        "finish": _describe_location(finish),
        "distance_miles": round(route.distance_miles, 1),
        "duration_hours": round(route.duration_hours, 1),
        "vehicle": {
            "range_miles": settings.VEHICLE_RANGE_MILES,
            "mpg": settings.VEHICLE_MPG,
        },
        "fuel_stops": [
            _describe_stop(number, purchase)
            for number, purchase in enumerate(purchases, start=1)
        ],
        "total_gallons": round(sum(p.gallons for p in purchases), 2),
        # Real fuel cost only. The stop inconvenience cost is not in here.
        "total_fuel_cost": round(sum(p.cost for p in purchases), 2),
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


def _choose_fuel_stops(route, start):
    """Try the normal search width first, then a wider one if there is a gap."""
    for width in settings.SEARCH_WIDTHS_MILES:
        try:
            return optimize(
                find_candidates(route, start, width),
                trip_miles=route.distance_miles,
                range_miles=settings.VEHICLE_RANGE_MILES,
                mpg=settings.VEHICLE_MPG,
                stop_cost=settings.STOP_INCONVENIENCE_COST,
            )
        except NoFeasiblePlan as error:
            reason = str(error)
    raise NoFuelPlan(reason)


def _describe_location(location):
    return {
        "query": location.query,
        "latitude": round(location.latitude, 5),
        "longitude": round(location.longitude, 5),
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
