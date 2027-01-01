"""Shared test helpers. The outside services are always replaced in tests."""

from itertools import pairwise

from django.core.cache import cache
from django.test import TestCase, override_settings

from fuel.models import FuelStation
from fuel.services import routing, stations

LOCAL_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


class FakeResponse:
    def __init__(self, data, status_code=200):
        self.data, self.status_code = data, status_code

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


def osrm_reply(points, miles):
    """An OSRM-style reply. points is a list of (latitude, longitude)."""
    return FakeResponse(
        {
            "code": "Ok",
            "routes": [
                {
                    "distance": miles * routing.METERS_PER_MILE,
                    "duration": miles * 60,
                    "geometry": {"coordinates": [[lng, lat] for lat, lng in points]},
                }
            ],
        }
    )


def road_through(waypoints, miles, points_per_leg):
    """An OSRM-style reply for straight legs between (latitude, longitude) pairs."""
    points = [
        (
            lat1 + (lat2 - lat1) * i / points_per_leg,
            lng1 + (lng2 - lng1) * i / points_per_leg,
        )
        for (lat1, lng1), (lat2, lng2) in pairwise(waypoints)
        for i in range(points_per_leg)
    ]
    return osrm_reply([*points, waypoints[-1]], miles)


def add_station(opis_id, latitude, longitude, price=3.0):
    return FuelStation.objects.create(
        opis_id=opis_id,
        name=f"Stop {opis_id}",
        address="I-80",
        city="Somewhere",
        state="IL",
        price=price,
        latitude=latitude,
        longitude=longitude,
    )


@override_settings(CACHES=LOCAL_CACHE)
class ApiTestCase(TestCase):
    """Starts each test with an empty cache and no stations held in memory."""

    def setUp(self):
        cache.clear()
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)

    def get_route(self, start="Chicago, IL", finish="41.85,-101.28", **extra):
        query = {"start": start, "finish": finish, **extra}
        return self.client.get("/api/route/", query)

    def assert_error(self, response, status, code):
        """Check the shared error shape and return the message."""
        self.assertEqual(response.status_code, status)
        body = response.json()
        self.assertEqual(list(body), ["error"])
        self.assertEqual(set(body["error"]), {"code", "message"})
        self.assertEqual(body["error"]["code"], code)
        return body["error"]["message"]
