"""Tests for the routing service, with OSRM replaced."""

from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from fuel.services.errors import (
    ExternalServiceError,
    ExternalServiceTimeout,
    NoRouteFound,
)
from fuel.services.locations import Location
from fuel.services.routing import get_route

from .helpers import LOCAL_CACHE, FakeResponse, osrm_reply

START = Location("a", 41.0, -90.0)
FINISH = Location("b", 41.0, -91.0)


@override_settings(CACHES=LOCAL_CACHE)
@patch("fuel.services.http.requests.get")
class RoutingTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_successful_reply_is_converted_and_cached(self, call):
        points = [(41.0, -90 - i / 1000) for i in range(1001)]
        call.return_value = osrm_reply(points, 52)

        route = get_route(START, FINISH)

        self.assertAlmostEqual(route.distance_miles, 52)
        self.assertAlmostEqual(route.miles[-1], 52)
        self.assertLess(len(route.points), 60)  # thinned to about one per mile
        self.assertEqual(route.external_calls, 1)
        self.assertEqual(get_route(START, FINISH).external_calls, 0)
        self.assertEqual(call.call_count, 1)

    def test_no_route_is_cached(self, call):
        call.return_value = FakeResponse({"code": "NoRoute"}, 400)
        for _ in range(2):
            with self.assertRaises(NoRouteFound):
                get_route(START, FINISH)
        self.assertEqual(call.call_count, 1)

    def test_temporary_failures_are_not_cached(self, call):
        call.side_effect = requests.Timeout()
        for _ in range(2):
            with self.assertRaises(ExternalServiceTimeout):
                get_route(START, FINISH)
        self.assertEqual(call.call_count, 2)

    def test_bad_replies_raise_our_own_errors(self, call):
        cases = [
            (requests.Timeout(), ExternalServiceTimeout),
            (requests.ConnectionError(), ExternalServiceError),
            (FakeResponse({}, 500), ExternalServiceError),
            (FakeResponse(ValueError("not JSON")), ExternalServiceError),
            (FakeResponse({"code": "NoRoute"}, 400), NoRouteFound),
            (FakeResponse({"code": "NoSegment"}, 400), NoRouteFound),
            (FakeResponse({"code": "InvalidQuery"}, 400), ExternalServiceError),
            (FakeResponse({"code": "Ok"}), ExternalServiceError),
            (FakeResponse({"code": "Ok", "routes": []}), ExternalServiceError),
            (FakeResponse([]), ExternalServiceError),
        ]
        for reply, error in cases:
            with self.subTest(reply=getattr(reply, "data", reply)):
                cache.clear()
                call.side_effect = [reply]
                with self.assertRaises(error):
                    get_route(START, FINISH)
