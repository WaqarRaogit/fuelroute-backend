"""Finds the fuel stations that are close to a route."""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from django.conf import settings

from fuel.models import FuelStation

from .errors import NoFuelPlan, StationsNotLoaded
from .geo import miles_between
from .optimizer import Candidate

COARSE_STEP_MILES = 25


@dataclass(frozen=True)
class NearbyStation:
    station: FuelStation
    distance_from_route_miles: float


@lru_cache(maxsize=1)
def _all_stations():
    """Read every station once and keep it in memory until the server restarts."""
    stations = list(FuelStation.objects.all())
    if not stations:
        raise StationsNotLoaded("Run 'python manage.py load_stations' first.")
    return stations, np.array([(s.latitude, s.longitude) for s in stations])


def find_candidates(route, start, width_miles):
    """
    Return the stations the optimizer may use, including the first fill.

    Distances are measured to each station's city, so they are approximate.
    """
    stations, positions = _all_stations()
    first = _first_station(start, positions)

    # Pass 1: compare every station with a few points, about 25 miles apart, and
    # drop the ones that are clearly too far away.
    marks = np.arange(0, route.distance_miles, COARSE_STEP_MILES)
    picks = np.searchsorted(route.miles, marks).clip(max=len(route.miles) - 1)
    coarse = route.points[picks]
    rough = _distances(positions, np.vstack([coarse, route.points[-1:]])).min(axis=1)
    close = np.flatnonzero(rough <= width_miles + COARSE_STEP_MILES)
    close = np.union1d(close, [first])

    # Pass 2: measure the remaining stations against every point of the route.
    distances = _distances(positions[close], route.points)
    nearest_point = distances.argmin(axis=1)
    nearest_miles = distances.min(axis=1)

    candidates = []
    for index, point, miles in zip(close, nearest_point, nearest_miles):
        nearby = NearbyStation(stations[index], float(miles))
        if index == first:
            # The first fill happens before driving, so it counts as mile 0.
            candidates.append(Candidate(0.0, nearby.station.price, nearby))
        elif miles <= width_miles:
            candidates.append(
                Candidate(float(route.miles[point]), nearby.station.price, nearby)
            )
    return candidates


def _first_station(start, positions):
    """Pick the cheapest station near the start, or the nearest one if none is."""
    stations, _ = _all_stations()
    miles = miles_between(
        start.latitude, start.longitude, positions[:, 0], positions[:, 1]
    )
    if miles.min() > settings.VEHICLE_RANGE_MILES:
        raise NoFuelPlan("There is no fuel station anywhere near the start.")
    near = np.flatnonzero(miles <= settings.START_STATION_RADIUS_MILES)
    if near.size == 0:
        return int(miles.argmin())
    return int(min(near, key=lambda i: (stations[i].price, miles[i])))


def _distances(stations, points):
    """Distance from every station (rows) to every route point (columns)."""
    return miles_between(
        stations[:, :1], stations[:, 1:], points[:, 0], points[:, 1]
    )
