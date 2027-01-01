"""
The routing service: the only file that knows which map provider is used.

The rest of the app calls get_route() and receives a Route. To use
OpenRouteService later, write a fetch function that returns the same three
values as fetch_from_osrm(), and point PROVIDER at it.
"""

from dataclasses import dataclass

import numpy as np
from django.conf import settings
from django.core.cache import cache

from .errors import ExternalServiceError, NoRouteFound
from .geo import miles_between
from .http import get_json

METERS_PER_MILE = 1609.344
NO_ROUTE = "no_route"  # cached in place of a route
NO_ROUTE_MESSAGE = "There is no driving route between these locations."


@dataclass(frozen=True)
class Route:
    distance_miles: float
    duration_hours: float
    points: np.ndarray  # one [latitude, longitude] row per point
    miles: np.ndarray  # distance from the start to each point
    external_calls: int = 1


def get_route(start, finish):
    """Return the driving Route between two Locations, from cache if possible."""
    key = (
        f"route:{PROVIDER.__name__}:{start.latitude:.4f},{start.longitude:.4f}:"
        f"{finish.latitude:.4f},{finish.longitude:.4f}"
    )
    saved = cache.get(key)
    if saved == NO_ROUTE:
        raise NoRouteFound(NO_ROUTE_MESSAGE)
    if saved:
        return Route(*saved, external_calls=0)

    try:
        meters, seconds, line = PROVIDER(start, finish)
    except NoRouteFound:
        # Timeouts and service errors are not cached, so they can be retried.
        cache.set(key, NO_ROUTE, settings.ROUTE_CACHE_SECONDS)
        raise
    distance_miles = meters / METERS_PER_MILE
    points, miles = _one_point_per_mile(np.array(line), distance_miles)
    values = (distance_miles, seconds / 3600, points, miles)
    cache.set(key, values, settings.ROUTE_CACHE_SECONDS)
    return Route(*values)


def fetch_from_osrm(start, finish):
    """
    Make one call to OSRM.

    Returns (distance in meters, duration in seconds, [[latitude, longitude], ...]).
    """
    path = (
        f"{start.longitude:.6f},{start.latitude:.6f};"
        f"{finish.longitude:.6f},{finish.latitude:.6f}"
    )
    data = get_json(
        "The routing service (OSRM)",
        f"{settings.OSRM_URL}/route/v1/driving/{path}",
        {"overview": "full", "geometries": "geojson", "steps": "false"},
        accept_statuses=(200, 400),  # OSRM uses 400 for "no route"
    )
    code = data.get("code") if isinstance(data, dict) else None
    if code in ("NoRoute", "NoSegment"):
        raise NoRouteFound(NO_ROUTE_MESSAGE)
    if code != "Ok":
        raise ExternalServiceError("The routing service (OSRM) rejected the request.")
    try:
        route = data["routes"][0]
        line = [(lat, lng) for lng, lat in route["geometry"]["coordinates"]]
        return float(route["distance"]), float(route["duration"]), line
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise ExternalServiceError(
            "The routing service (OSRM) sent an unexpected reply."
        ) from error


PROVIDER = fetch_from_osrm


def _one_point_per_mile(points, distance_miles):
    """
    Keep about one point per mile, with its distance from the start.

    OSRM can return more than 30,000 points. One per mile is enough to draw the
    route and to find nearby stations, and it keeps the response small.
    """
    steps = miles_between(points[:-1, 0], points[:-1, 1], points[1:, 0], points[1:, 1])
    miles = np.concatenate([[0.0], np.cumsum(steps)])
    if miles[-1] > 0:
        miles *= distance_miles / miles[-1]  # match OSRM's own total

    keep = np.concatenate([[True], np.diff(np.floor(miles)) > 0])
    keep[-1] = True
    return points[keep], miles[keep]
