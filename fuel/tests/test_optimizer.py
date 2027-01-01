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

    def cheapest_by_brute_force(self, stations, trip, stop_cost, free_miles=None):
        best = float("inf")
        for size in range(1, len(stations) + 1):
            for stops in itertools.combinations(stations, size):
                total = stop_cost * size
                # Each mile uses the cheapest fuel bought within range behind it.
                for mile in range(trip):
                    if free_miles is not None and mile < free_miles:
                        continue  # driven on the starting fuel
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


class VehicleLimitTests(SimpleTestCase):
    def test_long_trip_has_several_stops(self):
        plan = run([(mile, 3.0) for mile in range(0, 2800, 400)], 2800)
        self.assertGreaterEqual(len(plan), 6)
        self.assertAlmostEqual(sum(g for _, g in plan), 280)

    def test_tank_and_range_are_never_exceeded(self):
        random.seed(11)
        for _ in range(100):
            trip = random.uniform(600, 3000)
            candidates = [Candidate(0, 3.0)] + [
                Candidate(random.uniform(0, trip), random.uniform(2.5, 5))
                for _ in range(80)
            ]
            try:
                purchases = optimize(candidates, trip, 500, 10, 5)
            except NoFeasiblePlan:
                continue
            fuel, position = 0.0, 0.0
            for p in purchases:
                fuel -= (p.candidate.route_mile - position) / 10
                self.assertGreaterEqual(fuel, -1e-6)
                fuel += p.gallons
                self.assertLessEqual(fuel, 50 + 1e-6)
                position = p.candidate.route_mile
            self.assertGreaterEqual(fuel - (trip - position) / 10, -1e-6)
            self.assertAlmostEqual(sum(p.gallons for p in purchases), trip / 10)

    def test_one_mile_is_held_back_from_the_range(self):
        # Documented in the README: a single leg can be at most 499 miles.
        self.assertEqual(run([(0, 3.0)], 499), [(0, 49.9)])
        with self.assertRaises(NoFeasiblePlan):
            run([(0, 3.0)], 500)


class StartingFuelTests(SimpleTestCase):
    def plan(self, stations, trip, start_fuel_miles, stop_cost=0.0):
        candidates = [Candidate(mile, price) for mile, price in stations]
        purchases = optimize(candidates, trip, 500, 10, stop_cost, start_fuel_miles)
        return [(p.candidate.route_mile, round(p.gallons, 2)) for p in purchases]

    def test_only_the_missing_fuel_is_bought(self):
        self.assertEqual(self.plan([(50, 3.0)], 300, 100), [(50, 20.0)])

    def test_can_drive_past_a_station_on_the_starting_fuel(self):
        self.assertEqual(self.plan([(10, 5.0), (150, 3.0)], 400, 200), [(150, 20.0)])

    def test_cannot_reach_a_station_just_beyond_the_fuel(self):
        with self.assertRaises(NoFeasiblePlan):
            self.plan([(100.4, 3.0)], 300, 100)

    def test_matches_brute_force(self):
        random.seed(5)
        brute = BruteForceComparisonTests()
        compared = 0
        for _ in range(150):
            trip, fuel = random.randint(120, 350), random.randint(1, 100)
            stations = sorted(
                (random.randint(0, trip), random.uniform(2.5, 5)) for _ in range(6)
            )
            if stations[0][0] > fuel or trip <= fuel:
                continue
            stop_cost = random.choice([0, 1, 5])
            expected = brute.cheapest_by_brute_force(
                stations, trip, stop_cost, free_miles=fuel
            )
            candidates = [Candidate(mile, price) for mile, price in stations]
            try:
                stops = choose_stops(candidates, trip, 101, 10, stop_cost, fuel)
            except NoFeasiblePlan:
                self.assertEqual(expected, float("inf"))
                continue
            purchases = plan_purchases(stops, trip, 100, 10, fuel)
            actual = sum(p.cost for p in purchases) + stop_cost * len(purchases)
            self.assertAlmostEqual(actual, expected, places=6)
            compared += 1
        self.assertGreater(compared, 40)
