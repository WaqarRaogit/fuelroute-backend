"""
API and map page tests. The outside services are replaced, so no network is needed.

Most tests use a straight 700 mile road west from Chicago. Along it, one mile is
about 0.0194 degrees of longitude.
"""

from itertools import pairwise
from unittest.mock import patch

import requests
from django.core.cache import cache

from fuel.models import FuelStation

from .helpers import (
    ApiTestCase,
    FakeResponse,
    add_station,
    osrm_reply,
    road_through,
)

OSRM_AND_NOMINATIM = "fuel.services.http.requests.get"

STOP_FIELDS = {
    "order", "station_id", "name", "address", "city", "state", "latitude",
    "longitude", "route_mile", "distance_from_route_miles", "price_per_gallon",
    "gallons", "cost",
}  # fmt: skip

# Port Angeles to Miami, first south around Puget Sound.
PORT_ANGELES_TO_MIAMI = [
    (48.118, -123.431),  # Port Angeles
    (48.079, -123.102),  # Sequim
    (47.215, -123.101),  # Shelton
    (47.038, -122.901),  # Olympia
    (47.253, -122.444),  # Tacoma
    (47.496, -121.787),  # North Bend
    (46.997, -120.548),  # Ellensburg
    (47.130, -119.278),  # Moses Lake
    (47.659, -117.426),  # Spokane
    (45.780, -108.500),  # Billings
    (41.260, -95.930),  # Omaha
    (38.630, -90.200),  # Saint Louis
    (33.750, -84.390),  # Atlanta
    (25.775, -80.210),  # Miami
]
MARYSVILLE = (48.0811, -122.1771)  # across the water from Port Angeles
TRIP = {"start": "Chicago, IL", "finish": "41.85,-101.28"}


def straight_route(*args, **kwargs):
    points = [(41.85, -87.68 - 13.6 * i / 700) for i in range(701)]
    return osrm_reply(points, 700)


def port_angeles_to_miami(*args, **kwargs):
    return road_through(PORT_ANGELES_TO_MIAMI, 3456, points_per_leg=600)


class RouteResponseTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        add_station(1, 41.85, -87.68, 3.0)  # mile 0
        add_station(2, 41.85, -94.0, 3.5)  # about mile 325

    @patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
    def test_returns_stops_and_total_for_one_routing_call(self, call):
        data = self.get_route().json()

        self.assertEqual([s["station_id"] for s in data["fuel_stops"]], [1, 2])
        self.assertEqual(data["total_gallons"], 70.0)
        self.assertEqual(data["total_fuel_cost"], 50 * 3.0 + 20 * 3.5)
        self.assertEqual(data["meta"]["external_api_calls"], 1)
        self.assertEqual(call.call_count, 1)

    @patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
    def test_repeat_request_makes_no_routing_call(self, call):
        self.get_route()
        data = self.get_route().json()

        self.assertEqual(data["meta"]["external_api_calls"], 0)
        self.assertEqual(call.call_count, 1)

    @patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
    def test_has_every_field_and_the_totals_add_up(self, call):
        data = self.get_route(start="60601").json()

        self.assertLessEqual(
            {"start", "finish", "distance_miles", "vehicle", "starting_fuel",
             "fuel_stops", "total_gallons", "total_fuel_cost", "comparison",
             "route", "map_url"},
            set(data),
        )  # fmt: skip
        self.assertEqual(data["vehicle"], {"range_miles": 500, "mpg": 10})
        self.assertEqual(data["route"]["type"], "LineString")
        for stop in data["fuel_stops"]:
            self.assertEqual(set(stop), STOP_FIELDS)
        self.assertAlmostEqual(
            data["total_gallons"], data["distance_miles"] / 10, delta=0.02
        )
        paid = data["starting_fuel"]["cost"] + sum(
            s["cost"] for s in data["fuel_stops"]
        )
        # So there is no $5 stop penalty in the total.
        self.assertAlmostEqual(data["total_fuel_cost"], paid, delta=0.02)

    @patch(OSRM_AND_NOMINATIM)
    def test_two_street_addresses_use_three_calls_then_none(self, call):
        longitudes = {
            "1 A St, Chicago, IL 60601": "-87.68",
            "2 B St, Omaha, NE": "-95.9",
        }

        def answer(url, params=None, **kwargs):
            if "search" in url:
                return FakeResponse([{"lat": "41.85", "lon": longitudes[params["q"]]}])
            return osrm_reply([(41.85, -87.68 - i / 50) for i in range(412)], 420)

        call.side_effect = answer
        first = self.get_route(*longitudes).json()
        second = self.get_route(*longitudes).json()

        self.assertEqual(first["meta"]["external_api_calls"], 3)
        self.assertEqual(second["meta"]["external_api_calls"], 0)
        self.assertEqual(call.call_count, 3)

    @patch(OSRM_AND_NOMINATIM)
    def test_same_start_and_finish_needs_no_fuel(self, call):
        call.return_value = osrm_reply([(30.0, -97.0)] * 2, 0)  # no station near

        data = self.get_route("30.0,-97.0", "30.0,-97.0").json()
        page = self.client.get("/map/", {"start": "30.0,-97.0", "finish": "30.0,-97.0"})

        self.assertEqual(data["fuel_stops"], [])
        self.assertEqual((data["total_gallons"], data["total_fuel_cost"]), (0, 0))
        self.assertContains(page, "No fuel stops needed")


class InputErrorTests(ApiTestCase):
    def test_missing_or_oversized_input_is_a_400(self):
        for query in [
            {},
            {"start": "Chicago, IL"},
            {"finish": "Dallas, TX"},
            {"start": "   ", "finish": "Dallas, TX"},
            {"start": "a" * 201, "finish": "Dallas, TX"},
        ]:
            with self.subTest(query=query):
                response = self.client.get("/api/route/", query)
                message = self.assert_error(response, 400, "invalid_input")
                self.assertIn("200 characters", message)

    def test_unknown_or_non_us_place_is_a_400(self):
        for start, finish in [
            ("Chicago", "Dallas, TX"),
            ("Chicago, IL", "Dallas"),
            ("Toronto, ON", "Dallas, TX"),
            ("Chicago, IL", "Vancouver, BC"),
            ("43.65,-79.38", "Dallas, TX"),
        ]:
            with self.subTest(start=start, finish=finish):
                response = self.get_route(start, finish)
                self.assert_error(response, 400, "location_not_found")

    def test_only_get_is_allowed(self):
        self.assert_error(self.client.post("/api/route/"), 405, "method_not_allowed")


class PlanningErrorTests(ApiTestCase):
    @patch(OSRM_AND_NOMINATIM)
    def test_routing_problems_map_to_status_codes(self, call):
        for reply, status, code in [
            (requests.Timeout(), 504, "external_service_timeout"),
            (FakeResponse({}, 500), 502, "external_service_error"),
            (FakeResponse({"code": "NoRoute"}, 400), 422, "no_route"),
        ]:
            with self.subTest(code=code):
                cache.clear()
                call.side_effect = [reply]
                response = self.get_route("Honolulu, HI", "Dallas, TX")
                self.assert_error(response, status, code)

    @patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
    def test_gap_over_the_range_names_the_mile_where_it_starts(self, call):
        add_station(1, 41.85, -89.62)  # about mile 100, and nothing after it

        message = self.assert_error(self.get_route(), 422, "no_fuel_plan")

        self.assertRegex(message, r"after mile (99|100|101) ")

    @patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
    def test_unloaded_stations_are_a_503(self, call):
        self.assert_error(self.get_route(), 503, "stations_not_loaded")


class StationOffTheRouteTests(ApiTestCase):
    """A cheap station in Marysville is near Port Angeles but not near the road."""

    def setUp(self):
        super().setUp()
        add_station(1, *MARYSVILLE, price=2.0)

    def get_trip(self):
        return self.get_route("Port Angeles, WA", "Miami, FL")

    @patch(OSRM_AND_NOMINATIM, side_effect=port_angeles_to_miami)
    def test_it_is_not_chosen_and_route_miles_are_real(self, call):
        # Three stations along each leg from Tacoma onwards.
        legs = pairwise(PORT_ANGELES_TO_MIAMI[4:])
        for (lat1, lng1), (lat2, lng2) in legs:
            for third in (0, 1, 2):
                add_station(
                    FuelStation.objects.count() + 1,
                    lat1 + (lat2 - lat1) * third / 3,
                    lng1 + (lng2 - lng1) * third / 3,
                )

        data = self.get_trip().json()
        stops = data["fuel_stops"]
        miles = [s["route_mile"] for s in stops]

        self.assertNotIn(1, [s["station_id"] for s in stops])
        self.assertEqual(stops[0]["station_id"], 2)  # the first one on the road
        self.assertGreater(miles[0], 50)  # not moved back to mile 0
        self.assertEqual(miles, sorted(set(miles)))
        self.assertLess(miles[-1], data["distance_miles"])
        for stop in stops:
            self.assertLessEqual(stop["distance_from_route_miles"], 10)

    @patch(OSRM_AND_NOMINATIM, side_effect=port_angeles_to_miami)
    def test_it_alone_cannot_fuel_the_trip(self, call):
        self.assert_error(self.get_trip(), 422, "no_fuel_plan")


@patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
class FirstStopTests(ApiTestCase):
    def test_cheapest_station_in_the_first_25_miles_is_chosen(self, call):
        add_station(1, 41.85, -87.68, 4.0)  # mile 0, expensive
        add_station(2, 41.85, -88.07, 3.0)  # about mile 20, cheap
        add_station(3, 41.85, -93.51, 3.5)

        first = self.get_route().json()["fuel_stops"][0]

        self.assertEqual(first["station_id"], 2)  # no tiny purchase at station 1
        self.assertAlmostEqual(first["route_mile"], 20, delta=1)

    def test_low_starting_fuel_does_not_widen_the_corridor(self, call):
        add_station(1, 42.08, -88.07)  # mile 20, 16 miles off the road
        add_station(2, 41.85, -90.01)  # mile 120, on the road
        add_station(3, 41.85, -94.87)

        default = self.get_route().json()
        short = self.get_route(starting_fuel_gallons="5")
        enough = self.get_route(starting_fuel_gallons="13").json()

        self.assertEqual(default["fuel_stops"][0]["station_id"], 2)
        self.assertEqual(enough["fuel_stops"][0]["station_id"], 2)
        message = self.assert_error(short, 422, "no_fuel_plan")
        self.assertRegex(message, r"at mile (119|120|121)\.")

    def test_both_fuel_modes_widen_the_corridor_when_the_road_needs_it(self, call):
        add_station(1, 42.08, -92.54)  # only 16 miles off the road

        for extra in [{}, {"starting_fuel_gallons": "30"}]:
            with self.subTest(extra=extra):
                stops = self.get_route(**extra).json()["fuel_stops"]
                self.assertEqual([s["station_id"] for s in stops], [1])


@patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
class StartingFuelApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        add_station(1, 41.85, -88.65, 3.0)  # about mile 50
        add_station(2, 41.85, -93.51, 3.5)  # about mile 300

    def test_default_assumes_just_enough_to_reach_the_first_stop(self, call):
        data = self.get_route().json()
        starting, first = data["starting_fuel"], data["fuel_stops"][0]

        self.assertFalse(starting["provided"])
        self.assertEqual(starting["miles"], first["route_mile"])
        self.assertEqual(starting["priced_at_station_id"], first["station_id"])
        self.assertAlmostEqual(starting["gallons"], first["route_mile"] / 10, places=1)
        self.assertAlmostEqual(data["total_gallons"], 70, places=1)
        self.assertIn("included in total_fuel_cost", data["starting_fuel_assumption"])

    def test_provided_fuel_is_neither_bought_nor_costed(self, call):
        default = self.get_route().json()
        data = self.get_route(starting_fuel_gallons="20").json()

        self.assertEqual(data["starting_fuel_gallons"], 20)
        self.assertEqual(data["starting_fuel"]["cost"], 0)
        self.assertAlmostEqual(data["total_gallons"], 50, places=1)
        self.assertLess(data["total_fuel_cost"], default["total_fuel_cost"])
        self.assertAlmostEqual(
            data["total_fuel_cost"],
            sum(s["cost"] for s in data["fuel_stops"]),
            places=1,
        )
        self.assertIn("starting_fuel_gallons=20", data["map_url"])
        self.assertEqual(call.call_count, 1)  # fuel does not change the route

    def test_too_little_fuel_is_a_422(self, call):
        for gallons in ["0", "3"]:
            with self.subTest(gallons=gallons):
                response = self.get_route(starting_fuel_gallons=gallons)
                message = self.assert_error(response, 422, "no_fuel_plan")
                self.assertIn("insufficient to reach the first", message)

    def test_invalid_amount_is_a_400_before_any_call(self, call):
        for gallons in ["-1", "50.1", "abc", "", "nan", "inf"]:
            with self.subTest(gallons=gallons):
                response = self.get_route(starting_fuel_gallons=gallons)
                message = self.assert_error(response, 400, "invalid_input")
                self.assertIn("from 0 to 50", message)
        call.assert_not_called()


@patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
class ComparisonApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        add_station(1, 41.85, -87.68, 3.0)  # mile 0
        add_station(2, 41.85, -95.45, 4.0)  # about mile 400

    def add_cheap_station_at_mile_200(self):
        add_station(3, 41.85, -91.57, 2.0)

    def test_no_saving_when_there_is_nothing_cheaper_to_pick(self, call):
        data = self.get_route().json()
        compare = data["comparison"]

        # Both fill 50 gallons at $3, then have to buy 20 gallons at $4.
        self.assertEqual(data["total_fuel_cost"], 230.0)
        self.assertEqual(compare["optimized_total_fuel_cost"], 230.0)
        self.assertEqual(compare["naive_total_fuel_cost"], 230.0)
        self.assertEqual(compare["estimated_savings"], 0.0)
        self.assertEqual(compare["estimated_savings_percent"], 0.0)

    def test_a_cheaper_station_the_naive_driver_passes_is_a_saving(self, call):
        self.add_cheap_station_at_mile_200()

        compare = self.get_route().json()["comparison"]

        # Optimized: 20 gallons at $3, then 50 at $2. Naive: as above.
        self.assertEqual(compare["naive_total_fuel_cost"], 230.0)
        self.assertAlmostEqual(compare["optimized_total_fuel_cost"], 160, delta=0.5)
        self.assertAlmostEqual(compare["estimated_savings"], 70, delta=0.5)
        self.assertAlmostEqual(compare["estimated_savings_percent"], 30.4, delta=0.2)

    def test_comparison_respects_starting_fuel(self, call):
        self.add_cheap_station_at_mile_200()

        compare = self.get_route(starting_fuel_gallons="45").json()["comparison"]

        # 45 gallons reach mile 450. The naive driver passes mile 200 and buys
        # the missing 25 gallons at $4. The optimizer buys them at $2.
        self.assertEqual(compare["naive_total_fuel_cost"], 100.0)
        self.assertEqual(compare["optimized_total_fuel_cost"], 50.0)
        self.assertEqual(compare["estimated_savings_percent"], 50.0)


@patch(OSRM_AND_NOMINATIM, side_effect=straight_route)
class MapPageTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        add_station(1, 41.85, -87.68, 3.0)
        add_station(2, 41.85, -94.0, 3.5)

    def test_shows_the_total_and_the_savings(self, call):
        page = self.client.get("/map/", TRIP)

        self.assertContains(page, "$220.00")
        self.assertContains(page, "Estimated savings")

    def test_starting_fuel_field_may_be_left_empty(self, call):
        empty = self.client.get("/map/", {**TRIP, "starting_fuel_gallons": ""})
        filled = self.client.get("/map/", {**TRIP, "starting_fuel_gallons": "20"})

        self.assertContains(empty, "Starting fuel (gallons, optional)")
        self.assertNotContains(empty, "already in the tank")
        self.assertContains(filled, 'value="20"')
        self.assertContains(filled, "already in the tank")
