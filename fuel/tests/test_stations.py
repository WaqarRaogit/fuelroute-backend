"""Tests for picking the stations near a route."""

import numpy as np
from django.test import TestCase

from fuel.services import stations
from fuel.services.routing import Route

from .helpers import add_station

MILES_PER_DEGREE_LATITUDE = 69.09


class CorridorTests(TestCase):
    def setUp(self):
        stations._all_stations.cache_clear()
        self.addCleanup(stations._all_stations.cache_clear)
        # A road going due north, with a point every mile.
        latitudes = 40 + np.arange(201) / MILES_PER_DEGREE_LATITUDE
        self.route = Route(
            200,
            3,
            np.column_stack([latitudes, np.full(201, -90.0)]),
            np.arange(201.0),
        )

    def add(self, opis_id, mile, miles_east):
        latitude = 40 + mile / MILES_PER_DEGREE_LATITUDE
        per_degree = MILES_PER_DEGREE_LATITUDE * np.cos(np.radians(latitude))
        add_station(opis_id, latitude, -90 + miles_east / per_degree)

    def test_keeps_only_stations_inside_the_corridor(self):
        self.add(1, 50, 9.5)
        self.add(2, 60, 10.5)
        self.add(3, 70, 40)

        found = stations.find_stations_in_corridor(self.route, 10)

        self.assertEqual([c.station.opis_id for c in found], [1])

    def test_route_mile_and_distance_from_route(self):
        self.add(1, 137, 6)

        (candidate,) = stations.find_stations_in_corridor(self.route, 10)

        self.assertAlmostEqual(candidate.route_mile, 137, delta=1)
        self.assertAlmostEqual(candidate.distance_from_route_miles, 6, delta=0.1)
