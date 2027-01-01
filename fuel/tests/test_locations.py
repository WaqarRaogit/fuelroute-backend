"""Tests for turning the caller's text into a position."""

from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from fuel.services.errors import ExternalServiceError, LocationNotFound
from fuel.services.locations import resolve_location

from .helpers import LOCAL_CACHE, FakeResponse


@override_settings(CACHES=LOCAL_CACHE)
@patch("fuel.services.http.requests.get", return_value=FakeResponse([]))
class LocationTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_offline_forms_make_no_call(self, call):
        for text in [
            "Chicago, IL",
            "  chicago ,  il ",
            "Chicago, Illinois, USA",
            "60601",
            "60601-1234",
            "Chicago, IL 60601",
            "41.88,-87.63",
        ]:
            with self.subTest(text=text):
                location = resolve_location(text)
                self.assertAlmostEqual(location.latitude, 41.88, delta=0.1)
                self.assertAlmostEqual(location.longitude, -87.63, delta=0.1)
                self.assertEqual(location.external_calls, 0)
        call.assert_not_called()

    def test_rejected_without_a_call(self, call):
        for text in ["", "Chicago", "00000", "Toronto, ON", "43.65,-79.38", "95,-87"]:
            with self.subTest(text=text), self.assertRaises(LocationNotFound):
                resolve_location(text)
        call.assert_not_called()

    def test_misspelled_city_asks_the_address_service_once(self, call):
        with self.assertRaises(LocationNotFound):
            resolve_location("Chicgoo, IL")
        self.assertEqual(call.call_count, 1)

    def test_street_address_is_geocoded_once_then_cached(self, call):
        call.return_value = FakeResponse([{"lat": "40.748", "lon": "-73.986"}])
        text = "350 5th Ave, New York, NY 10118"

        self.assertEqual(resolve_location(text).external_calls, 1)
        self.assertEqual(resolve_location(text).external_calls, 0)
        self.assertEqual(call.call_count, 1)

    def test_street_address_with_one_comma_is_looked_up(self, call):
        call.return_value = FakeResponse([{"lat": "38.8977", "lon": "-77.0365"}])

        location = resolve_location("1600 Pennsylvania Ave, Washington DC")

        self.assertEqual(location.external_calls, 1)

    def test_unexpected_reply_is_a_service_error(self, call):
        for reply in [[{}], {"error": "busy"}, [{"lat": "x", "lon": "y"}]]:
            with self.subTest(reply=reply):
                call.return_value = FakeResponse(reply)
                with self.assertRaises(ExternalServiceError):
                    resolve_location("1 Main Street, Springfield, IL 00000")
