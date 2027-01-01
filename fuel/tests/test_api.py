"""API tests. The outside services are replaced, so no network is needed."""

from unittest.mock import patch

import requests
from django.core.cache import cache
from django.test import TestCase, override_settings

from fuel.models import FuelStation
from fuel.services import routing, stations

from .helpers import LOCAL_CACHE, FakeResponse, add_station, osrm_reply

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
        for opis_id, longitude, price in [(1, -87.68, 3.0), (2, -94.0, 3.5)]:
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


# A simplified Port Angeles to Spokane road: south around Puget Sound, then east.
PUGET_SOUND_ROAD = [
    (48.118, -123.431),  # Port Angeles
    (48.079, -123.102),  # Sequim
    (47.215, -123.101),  # Shelton
    (47.038, -122.901),  # Olympia
    (47.253, -122.444),  # Tacoma
    (47.496, -121.787),  # North Bend
    (46.997, -120.548),  # Ellensburg
    (47.130, -119.278),  # Moses Lake
    (47.659, -117.426),  # Spokane
]


def puget_sound_route(*args, **kwargs):
    """An OSRM-style reply with a point about every half mile."""
    points = []
    for (lat1, lng1), (lat2, lng2) in zip(PUGET_SOUND_ROAD, PUGET_SOUND_ROAD[1:]):
        for i in range(200):
            points.append(
                [lng1 + (lng2 - lng1) * i / 200, lat1 + (lat2 - lat1) * i / 200]
            )
    points.append(PUGET_SOUND_ROAD[-1][::-1])
    return FakeResponse(
        {
            "code": "Ok",
            "routes": [
                {
                    "distance": 420 * routing.METERS_PER_MILE,
                    "duration": 28800,
                    "geometry": {"coordinates": points},
                }
            ],
        }
    )


@override_settings(CACHES=LOCAL_CACHE)
class StartOfRouteTests(TestCase):
    """No station is near the start, and a cheap one lies across the water."""

    MARYSVILLE = (1, 48.0811, -122.1771, 2.00)
    NORTH_BEND = (2, 47.4755, -121.7571, 3.90)
    MOSES_LAKE = (3, 47.130, -119.278, 3.20)

    def setUp(self):
        cache.clear()
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)

    def plan(self, *rows):
        for opis_id, latitude, longitude, price in rows:
            FuelStation.objects.create(
                opis_id=opis_id,
                name=f"Stop {opis_id}",
                address="I-90",
                city="Somewhere",
                state="WA",
                price=price,
                latitude=latitude,
                longitude=longitude,
            )
        with patch("fuel.services.http.requests.get", side_effect=puget_sound_route):
            return self.client.get(
                "/api/route/", {"start": "Port Angeles, WA", "finish": "Spokane, WA"}
            )

    def test_stops_stay_in_the_corridor_with_real_route_miles(self):
        data = self.plan(self.MARYSVILLE, self.NORTH_BEND, self.MOSES_LAKE).json()
        stops = data["fuel_stops"]
        miles = [s["route_mile"] for s in stops]

        self.assertEqual([s["station_id"] for s in stops], [2, 3])
        for stop in stops:
            self.assertLessEqual(stop["distance_from_route_miles"], 10)
        self.assertGreater(miles[0], 100)  # not moved back to mile 0
        self.assertEqual(miles, sorted(set(miles)))
        self.assertLess(miles[-1], data["distance_miles"])

    def test_fuel_to_reach_the_first_stop_is_reported_and_counted(self):
        data = self.plan(self.NORTH_BEND, self.MOSES_LAKE).json()
        starting, stops = data["starting_fuel"], data["fuel_stops"]

        self.assertEqual(starting["miles"], stops[0]["route_mile"])
        self.assertAlmostEqual(starting["gallons"], starting["miles"] / 10, places=1)
        self.assertEqual(starting["priced_at_station_id"], 2)
        self.assertAlmostEqual(data["total_gallons"], 42.0, places=2)
        self.assertAlmostEqual(
            data["total_fuel_cost"],
            starting["cost"] + sum(s["cost"] for s in stops),
            places=1,
        )

    def test_no_station_in_the_corridor_is_an_error(self):
        response = self.plan(self.MARYSVILLE)

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "no_fuel_plan")


STOP_KEYS = {
    "order", "station_id", "name", "address", "city", "state", "latitude",
    "longitude", "route_mile", "distance_from_route_miles", "price_per_gallon",
    "gallons", "cost",
}  # fmt: skip


@override_settings(CACHES=LOCAL_CACHE)
class ApiBehaviourTests(TestCase):
    def setUp(self):
        cache.clear()
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)

    def get(self, start, finish):
        return self.client.get("/api/route/", {"start": start, "finish": finish})

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status)
        body = response.json()
        self.assertEqual(list(body), ["error"])
        self.assertEqual(set(body["error"]), {"code", "message"})
        self.assertEqual(body["error"]["code"], code)
        return body["error"]["message"]

    @patch("fuel.services.http.requests.get", side_effect=straight_route)
    def test_response_shape_and_totals(self, call):
        add_station(1, 41.85, -87.68, 3.111)
        add_station(2, 41.85, -94.0, 3.333)

        data = self.get("60601", "41.85,-101.28").json()

        self.assertLessEqual(
            {"start", "finish", "distance_miles", "vehicle", "starting_fuel",
             "fuel_stops", "total_gallons", "total_fuel_cost", "route", "map_url"},
            set(data),
        )  # fmt: skip
        self.assertEqual(data["vehicle"], {"range_miles": 500, "mpg": 10})
        self.assertEqual(data["route"]["type"], "LineString")
        for stop in data["fuel_stops"]:
            self.assertEqual(set(stop), STOP_KEYS)
        self.assertAlmostEqual(
            data["total_gallons"], data["distance_miles"] / 10, delta=0.02
        )
        paid = data["starting_fuel"]["cost"] + sum(s["cost"] for s in data["fuel_stops"])
        # total_fuel_cost has no $5 stop penalty in it.
        self.assertAlmostEqual(data["total_fuel_cost"], paid, delta=0.02)

    def test_missing_and_oversized_input(self):
        for query in [{}, {"start": "Chicago, IL"}, {"finish": "Dallas, TX"},
                      {"start": "   ", "finish": "Dallas, TX"},
                      {"start": "a" * 201, "finish": "Dallas, TX"}]:  # fmt: skip
            with self.subTest(query=query):
                response = self.client.get("/api/route/", query)
                message = self.assert_error(response, 400, "invalid_input")
                self.assertIn("200 characters", message)

    def test_bad_places(self):
        for start, finish in [
            ("Chicago", "Dallas, TX"),
            ("Chicago, IL", "Dallas"),
            ("Chicago, IL", "Vancouver, BC"),
        ]:
            with self.subTest(start=start, finish=finish):
                self.assert_error(self.get(start, finish), 400, "location_not_found")

    def test_other_methods_use_the_same_error_shape(self):
        self.assert_error(self.client.post("/api/route/"), 405, "method_not_allowed")

    @patch("fuel.services.http.requests.get")
    def test_hawaii_to_mainland_has_no_route(self, call):
        call.return_value = FakeResponse({"code": "NoRoute"}, 400)
        self.assert_error(self.get("Honolulu, HI", "Dallas, TX"), 422, "no_route")

    @patch("fuel.services.http.requests.get")
    def test_same_start_and_finish_needs_no_fuel(self, call):
        call.return_value = osrm_reply([(41.88, -87.63)] * 2, 0)
        add_station(1, 30.0, -97.0)  # nowhere near the trip

        response = self.get("41.88,-87.63", "41.88,-87.63")

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["fuel_stops"], [])
        self.assertEqual((data["total_gallons"], data["total_fuel_cost"]), (0, 0))
        page = self.client.get("/map/", {"start": "41.88,-87.63", "finish": "41.88,-87.63"})
        self.assertContains(page, "No fuel stops needed")

    @patch("fuel.services.http.requests.get", side_effect=straight_route)
    def test_gap_over_the_range_reports_the_real_route_mile(self, call):
        add_station(1, 41.85, -89.62, 3.0)  # about mile 100, then nothing

        message = self.assert_error(
            self.get("Chicago, IL", "41.85,-101.28"), 422, "no_fuel_plan"
        )
        self.assertRegex(message, r"after mile (99|100|101) ")

    @patch("fuel.services.http.requests.get")
    def test_street_addresses_use_three_calls_then_none(self, call):
        replies = {"1 A St, Chicago, IL 60601": "-87.68", "2 B St, Omaha, NE": "-95.9"}

        def answer(url, params=None, **kwargs):
            if "search" in url:
                return FakeResponse([{"lat": "41.85", "lon": replies[params["q"]]}])
            return osrm_reply([(41.85, -87.68 - i / 50) for i in range(412)], 420)

        call.side_effect = answer
        add_station(1, 41.85, -87.68)
        first = self.get(*replies).json()
        second = self.get(*replies).json()

        self.assertEqual(first["meta"]["external_api_calls"], 3)
        self.assertEqual(second["meta"]["external_api_calls"], 0)
        self.assertEqual(call.call_count, 3)

    def test_stations_not_loaded(self):
        with patch("fuel.services.http.requests.get", side_effect=straight_route):
            self.assert_error(
                self.get("Chicago, IL", "41.85,-101.28"), 503, "stations_not_loaded"
            )


@override_settings(CACHES=LOCAL_CACHE)
@patch("fuel.services.http.requests.get", side_effect=straight_route)
class StartingFuelApiTests(TestCase):
    """A 700 mile road with stations at about mile 50 and mile 300."""

    def setUp(self):
        cache.clear()
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)
        add_station(1, 41.85, -88.65, 3.0)
        add_station(2, 41.85, -93.51, 3.5)

    def get(self, fuel=None):
        query = {"start": "Chicago, IL", "finish": "41.85,-101.28"}
        if fuel is not None:
            query["starting_fuel_gallons"] = fuel
        return self.client.get("/api/route/", query)

    def test_default_assumes_just_enough_to_reach_the_first_stop(self, call):
        data = self.get().json()
        first = data["fuel_stops"][0]

        self.assertFalse(data["starting_fuel"]["provided"])
        self.assertAlmostEqual(
            data["starting_fuel_gallons"], first["route_mile"] / 10, places=1
        )
        self.assertAlmostEqual(data["total_gallons"], 70, places=1)
        self.assertIn("included in total_fuel_cost", data["starting_fuel_assumption"])

    def test_provided_fuel_reduces_what_is_bought(self, call):
        default = self.get().json()
        data = self.get("20").json()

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
        for fuel in ["0", "3"]:
            with self.subTest(fuel=fuel):
                response = self.get(fuel)
                self.assertEqual(response.status_code, 422)
                error = response.json()["error"]
                self.assertEqual(error["code"], "no_fuel_plan")
                self.assertIn("insufficient to reach the first", error["message"])

    def test_invalid_values_are_a_400(self, call):
        for fuel in ["-1", "50.1", "abc", "", "nan", "inf"]:
            with self.subTest(fuel=fuel):
                response = self.get(fuel)
                self.assertEqual(response.status_code, 400)
                error = response.json()["error"]
                self.assertEqual(error["code"], "invalid_input")
                self.assertIn("from 0 to 50", error["message"])
        call.assert_not_called()

    def test_map_page_explains_provided_fuel(self, call):
        page = self.client.get(
            "/map/",
            {"start": "Chicago, IL", "finish": "41.85,-101.28",
             "starting_fuel_gallons": "20"},
        )  # fmt: skip
        self.assertContains(page, "already in the tank")


# The Puget Sound road, carried on from Spokane to Miami.
ROAD_TO_MIAMI = PUGET_SOUND_ROAD + [
    (45.78, -108.50),  # Billings
    (41.26, -95.93),  # Omaha
    (38.63, -90.20),  # Saint Louis
    (33.75, -84.39),  # Atlanta
    (25.775, -80.21),  # Miami
]


def road_to_miami(*args, **kwargs):
    points = []
    for (lat1, lng1), (lat2, lng2) in zip(ROAD_TO_MIAMI, ROAD_TO_MIAMI[1:]):
        for i in range(600):
            points.append(
                (lat1 + (lat2 - lat1) * i / 600, lng1 + (lng2 - lng1) * i / 600)
            )
    points.append(ROAD_TO_MIAMI[-1])
    return osrm_reply(points, 3456)


@override_settings(CACHES=LOCAL_CACHE)
class PortAngelesToMiamiTests(TestCase):
    def setUp(self):
        cache.clear()
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)

    @patch("fuel.services.http.requests.get", side_effect=road_to_miami)
    def test_first_stop_is_not_marysville_at_mile_zero(self, call):
        add_station(1, 48.0811, -122.1771, 2.00)  # Marysville, off the route
        # A station at every waypoint after Olympia, and one between long gaps.
        places = ROAD_TO_MIAMI[4:]
        for (lat1, lng1), (lat2, lng2) in zip(places, places[1:]):
            for part in (0, 1, 2):
                opis_id = FuelStation.objects.count() + 1
                add_station(
                    opis_id,
                    lat1 + (lat2 - lat1) * part / 3,
                    lng1 + (lng2 - lng1) * part / 3,
                )

        data = self.client.get(
            "/api/route/", {"start": "Port Angeles, WA", "finish": "Miami, FL"}
        ).json()
        first = data["fuel_stops"][0]

        self.assertNotIn(1, [s["station_id"] for s in data["fuel_stops"]])
        self.assertEqual(first["station_id"], 2)  # the first one along the route
        self.assertGreater(first["route_mile"], 50)
        for stop in data["fuel_stops"]:
            self.assertLessEqual(stop["distance_from_route_miles"], 10)


@override_settings(CACHES=LOCAL_CACHE)
@patch("fuel.services.http.requests.get", side_effect=straight_route)
class FirstStopTests(TestCase):
    """The same 700 mile road. One mile is about 0.0194 degrees of longitude."""

    def setUp(self):
        cache.clear()
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)

    def get(self, **extra):
        query = {"start": "Chicago, IL", "finish": "41.85,-101.28", **extra}
        return self.client.get("/api/route/", query)

    def test_cheapest_station_in_the_first_25_miles_is_chosen(self, call):
        add_station(1, 41.85, -87.68, 4.0)  # mile 0, expensive
        add_station(2, 41.85, -88.07, 3.0)  # about mile 20, cheap
        add_station(3, 41.85, -93.51, 3.5)

        data = self.get().json()
        first = data["fuel_stops"][0]

        self.assertEqual(first["station_id"], 2)  # no tiny purchase at station 1
        self.assertAlmostEqual(first["route_mile"], 20, delta=1)

    def test_low_starting_fuel_does_not_widen_the_corridor(self, call):
        add_station(1, 42.08, -88.07, 3.0)  # mile 20, 16 miles off the route
        add_station(2, 41.85, -90.01, 3.0)  # mile 120, on the route
        add_station(3, 41.85, -94.87, 3.0)

        default = self.get().json()
        short = self.get(starting_fuel_gallons="5")
        enough = self.get(starting_fuel_gallons="13").json()

        self.assertEqual(default["fuel_stops"][0]["station_id"], 2)
        self.assertEqual(enough["fuel_stops"][0]["station_id"], 2)
        self.assertEqual(short.status_code, 422)
        self.assertIn("mile 1", short.json()["error"]["message"])  # mile 12x

    def test_both_modes_widen_the_corridor_when_the_road_needs_it(self, call):
        add_station(1, 42.08, -92.54, 3.0)  # only 16 miles off the route

        for extra in [{}, {"starting_fuel_gallons": "30"}]:
            with self.subTest(extra=extra):
                stops = self.get(**extra).json()["fuel_stops"]
                self.assertEqual([s["station_id"] for s in stops], [1])

    def test_map_form_has_an_optional_starting_fuel_field(self, call):
        add_station(1, 41.85, -87.68)
        add_station(2, 41.85, -94.0)
        query = {"start": "Chicago, IL", "finish": "41.85,-101.28"}

        empty = self.client.get("/map/", {**query, "starting_fuel_gallons": ""})
        filled = self.client.get("/map/", {**query, "starting_fuel_gallons": "20"})

        self.assertContains(empty, "Starting fuel (gallons, optional)")
        self.assertNotContains(empty, "already in the tank")
        self.assertContains(filled, 'value="20"')
        self.assertContains(filled, "already in the tank")


@override_settings(CACHES=LOCAL_CACHE)
@patch("fuel.services.http.requests.get", side_effect=straight_route)
class ComparisonApiTests(TestCase):
    """A 700 mile road: cheap fuel at the start, dear fuel where the tank runs low."""

    def setUp(self):
        cache.clear()
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)
        add_station(1, 41.85, -87.68, 3.0)  # mile 0
        add_station(2, 41.85, -95.45, 4.0)  # about mile 400

    def get(self, **extra):
        query = {"start": "Chicago, IL", "finish": "41.85,-101.28", **extra}
        return self.client.get("/api/route/", query)

    def test_savings_and_percent(self, call):
        data = self.get().json()
        compare = data["comparison"]

        # Both fill 50 gallons at $3. The last 20 gallons cost $4 at mile 400,
        # where both have to buy them: 150 + 80.
        self.assertEqual(compare["optimized_total_fuel_cost"], 230.0)
        self.assertEqual(data["total_fuel_cost"], 230.0)
        self.assertEqual(compare["naive_total_fuel_cost"], 230.0)
        self.assertEqual(compare["estimated_savings"], 0.0)
        self.assertEqual(compare["estimated_savings_percent"], 0.0)

    def test_a_cheaper_station_passed_by_the_naive_driver_is_a_saving(self, call):
        add_station(3, 41.85, -91.57, 2.0)  # about mile 200
        compare = self.get().json()["comparison"]

        self.assertLess(
            compare["optimized_total_fuel_cost"], compare["naive_total_fuel_cost"]
        )
        self.assertAlmostEqual(
            compare["estimated_savings"],
            compare["naive_total_fuel_cost"] - compare["optimized_total_fuel_cost"],
            places=2,
        )
        self.assertAlmostEqual(
            compare["estimated_savings_percent"],
            100 * compare["estimated_savings"] / compare["naive_total_fuel_cost"],
            delta=0.05,
        )
        self.assertEqual(compare["naive_total_fuel_cost"], 230.0)

    def test_comparison_respects_starting_fuel(self, call):
        add_station(3, 41.85, -91.57, 2.0)
        default = self.get().json()["comparison"]
        compare = self.get(starting_fuel_gallons="45").json()["comparison"]

        # 45 gallons reach mile 450. The naive driver passes mile 200 and buys
        # the missing 25 gallons at mile 400. The optimizer buys them at mile 200.
        self.assertEqual(compare["naive_total_fuel_cost"], 100.0)
        self.assertEqual(compare["optimized_total_fuel_cost"], 50.0)
        self.assertEqual(compare["estimated_savings_percent"], 50.0)
        self.assertLess(
            compare["naive_total_fuel_cost"], default["naive_total_fuel_cost"]
        )

    def test_map_page_shows_the_savings(self, call):
        add_station(3, 41.85, -91.57, 2.0)
        page = self.client.get(
            "/map/", {"start": "Chicago, IL", "finish": "41.85,-101.28"}
        )
        self.assertContains(page, "Estimated savings")
        self.assertContains(page, "without comparing prices")
