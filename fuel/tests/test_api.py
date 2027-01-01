"""API tests. The outside services are replaced, so no network is needed."""

from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import TestCase, override_settings

from fuel.models import FuelStation
from fuel.services import routing, stations

LOCAL_CACHE = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
}


class FakeResponse:
    def __init__(self, data, status_code=200):
        self.data, self.status_code = data, status_code

    def json(self):
        return self.data


def straight_route(*args, **kwargs):
    """An OSRM-style reply: a 700 mile line going west from Chicago."""
    longitudes = [-87.68 - 13.6 * i / 700 for i in range(701)]
    return FakeResponse(
        {
            "code": "Ok",
            "routes": [
                {
                    "distance": 700 * routing.METERS_PER_MILE,
                    "duration": 36000,
                    "geometry": {"coordinates": [[x, 41.85] for x in longitudes]},
                }
            ],
        }
    )


@override_settings(CACHES=LOCAL_CACHE)
class RouteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for opis_id, longitude, price in [(1, -87.7, 3.0), (2, -94.0, 3.5)]:
            FuelStation.objects.create(
                opis_id=opis_id,
                name=f"Stop {opis_id}",
                address="I-80",
                city="Somewhere",
                state="IL",
                price=price,
                latitude=41.85,
                longitude=longitude,
            )

    def setUp(self):
        cache.clear()
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)

    def get(self, start="Chicago, IL", finish="41.85,-101.28"):
        return self.client.get("/api/route/", {"start": start, "finish": finish})

    @patch("fuel.services.http.requests.get", side_effect=straight_route)
    def test_returns_stops_and_total_with_one_call(self, call):
        data = self.get().json()

        self.assertEqual([s["station_id"] for s in data["fuel_stops"]], [1, 2])
        self.assertEqual(data["total_gallons"], 70.0)
        self.assertEqual(data["total_fuel_cost"], 50 * 3.0 + 20 * 3.5)
        self.assertIn("distance_from_route_miles", data["fuel_stops"][0])
        self.assertEqual(data["meta"]["external_api_calls"], 1)
        self.assertEqual(call.call_count, 1)

    @patch("fuel.services.http.requests.get", side_effect=straight_route)
    def test_repeat_request_makes_no_call(self, call):
        self.get()
        data = self.get().json()

        self.assertEqual(data["meta"]["external_api_calls"], 0)
        self.assertEqual(call.call_count, 1)

    @patch("fuel.services.http.requests.get", side_effect=straight_route)
    def test_map_page_shows_the_total(self, call):
        response = self.client.get(
            "/map/", {"start": "Chicago, IL", "finish": "41.85,-101.28"}
        )
        self.assertContains(response, "$220.00")

    def test_bad_input(self):
        for start, code in [
            ("", "invalid_input"),
            ("Chicago", "location_not_found"),
            ("Toronto, ON", "location_not_found"),
            ("43.65,-79.38", "location_not_found"),
        ]:
            with self.subTest(start=start):
                response = self.get(start=start)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["error"]["code"], code)

    @patch("fuel.services.http.requests.get", side_effect=requests.Timeout)
    def test_routing_timeout(self, call):
        response = self.get()
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["error"]["code"], "external_service_timeout")

    @patch("fuel.services.http.requests.get")
    def test_routing_failures(self, call):
        for reply, status, code in [
            (FakeResponse({}, 500), 502, "external_service_error"),
            (FakeResponse({"code": "NoRoute"}, 400), 422, "no_route"),
        ]:
            with self.subTest(code=code):
                call.return_value = reply
                response = self.get()
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["error"]["code"], code)
