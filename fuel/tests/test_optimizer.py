"""Tests for the optimizer. No database, map or network is needed."""

import itertools
import random

from django.test import SimpleTestCase

from fuel.services.optimizer import (
    Candidate,
    NoFeasiblePlan,
    choose_stops,
    optimize,
    plan_purchases,
)


def run(stations, trip_miles, stop_cost=0.0):
    """stations is a list of (mile, price). Returns [(mile, gallons), ...]."""
    candidates = [Candidate(mile, price) for mile, price in stations]
    purchases = optimize(candidates, trip_miles, 500, 10, stop_cost)
    return [(p.candidate.route_mile, round(p.gallons, 2)) for p in purchases]


class OptimizerTests(SimpleTestCase):
    def test_short_trip_needs_one_purchase(self):
        self.assertEqual(run([(0, 3.0)], 300), [(0, 30.0)])

    def test_buys_extra_cheap_fuel_and_less_later(self):
        # Fill the tank at $3.00, then buy only the missing 100 miles at $4.00.
        plan = run([(0, 3.0), (300, 4.0)], 600)
        self.assertEqual(plan, [(0, 50.0), (300, 10.0)])

    def test_carries_cheap_fuel_past_an_expensive_station(self):
        # Fill up at $3.00 and skip the $5.00 station completely.
        plan = run([(0, 3.5), (100, 3.0), (300, 5.0), (550, 4.0)], 800)
        self.assertEqual(plan, [(0, 10.0), (100, 50.0), (550, 20.0)])

    def test_buys_just_enough_when_cheaper_fuel_is_ahead(self):
        self.assertEqual(run([(0, 4.0), (100, 3.0)], 400), [(0, 10.0), (100, 30.0)])

    def test_stop_cost_removes_a_stop_that_saves_very_little(self):
        stations = [(0, 3.00), (10, 2.99)]
        self.assertEqual(len(run(stations, 400)), 2)
        self.assertEqual(run(stations, 400, stop_cost=5), [(0, 40.0)])

    def test_stop_cost_is_not_part_of_the_fuel_cost(self):
        purchases = optimize([Candidate(0, 3.0)], 300, 500, 10, stop_cost=5)
        self.assertAlmostEqual(sum(p.cost for p in purchases), 90.0)

    def test_gallons_match_the_distance(self):
        plan = run([(0, 3.2), (240.4, 3.9), (610.7, 3.1), (1002.2, 3.6)], 1234.5)
        self.assertAlmostEqual(sum(g for _, g in plan), 123.45, places=1)

    def test_gap_longer_than_the_range_is_an_error(self):
        with self.assertRaises(NoFeasiblePlan):
            run([(0, 3.0), (100, 3.0)], 700)

    def test_zero_length_trip_costs_nothing(self):
        self.assertEqual(run([(0, 3.0)], 0), [])


class BruteForceComparisonTests(SimpleTestCase):
    """Compare with a slow method that tries every possible set of stops."""

    RANGE = 100

    def cheapest_by_brute_force(self, stations, trip, stop_cost):
        best = float("inf")
        for size in range(1, len(stations) + 1):
            for stops in itertools.combinations(stations, size):
                total = stop_cost * size
                # Each mile uses the cheapest fuel bought within range behind it.
                for mile in range(trip):
                    prices = [p for at, p in stops if mile - self.RANGE < at <= mile]
                    total += min(prices, default=float("inf")) / 10
                best = min(best, total)
        return best

    def test_matches_brute_force_on_random_routes(self):
        random.seed(7)
        compared = 0
        for _ in range(150):
            trip = random.randint(50, 350)
            stations = [(0, random.uniform(2.5, 5))]
            stations += [
                (random.randint(1, trip), random.uniform(2.5, 5)) for _ in range(6)
            ]
            stations.sort()
            stop_cost = random.choice([0, 1, 5])
            expected = self.cheapest_by_brute_force(stations, trip, stop_cost)
            candidates = [Candidate(mile, price) for mile, price in stations]
            try:
                # choose_stops holds one mile back, so give it that mile.
                stops = choose_stops(candidates, trip, self.RANGE + 1, 10, stop_cost)
            except NoFeasiblePlan:
                self.assertEqual(expected, float("inf"))
                continue
            purchases = plan_purchases(stops, trip, self.RANGE, 10)
            actual = sum(p.cost for p in purchases) + stop_cost * len(purchases)
            self.assertAlmostEqual(actual, expected, places=6)
            compared += 1
        self.assertGreater(compared, 100)
