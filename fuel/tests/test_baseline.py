"""Tests for the price-blind driver the optimizer is compared against."""

import random

from django.test import SimpleTestCase

from fuel.services.baseline import naive_purchases
from fuel.services.optimizer import Candidate, NoFeasiblePlan, optimize


def run(stations, trip_miles, start_fuel_miles=0.0):
    """stations is a list of (mile, price). Returns [(mile, gallons), ...]."""
    candidates = [Candidate(mile, price) for mile, price in stations]
    purchases = naive_purchases(candidates, trip_miles, 500, 10, start_fuel_miles)
    return [(p.candidate.route_mile, round(p.gallons, 2)) for p in purchases]


def cost(purchases):
    return sum(p.cost for p in purchases)


class NaiveDriverTests(SimpleTestCase):
    def test_fills_up_and_ignores_prices(self):
        # Passes the cheap station at mile 100 and stops where the tank forces it.
        plan = run([(0, 3.0), (100, 2.0), (450, 5.0), (800, 3.0)], 1000)
        self.assertEqual(plan, [(0, 50.0), (450, 45.0), (800, 5.0)])

    def test_uses_the_starting_fuel_first(self):
        plan = run([(50, 3.0), (190, 4.0)], 600, start_fuel_miles=200)
        self.assertEqual(plan, [(190, 40.0)])

    def test_buys_nothing_when_the_starting_fuel_is_enough(self):
        self.assertEqual(run([(50, 3.0)], 300, start_fuel_miles=300), [])

    def test_gap_longer_than_the_range_is_an_error(self):
        with self.assertRaises(NoFeasiblePlan):
            run([(0, 3.0), (100, 3.0)], 700)


class OptimizedAgainstNaiveTests(SimpleTestCase):
    def test_optimized_never_pays_more_and_buys_the_same_fuel(self):
        random.seed(3)
        compared = 0
        for _ in range(300):
            trip = random.randint(100, 3000)
            start = random.choice([None, None, random.randint(50, 500)])
            stations = sorted(
                (random.randint(0, trip), random.uniform(2.5, 5)) for _ in range(25)
            )
            if start is None:
                stations = [(0, random.uniform(2.5, 5)), *stations]
            candidates = [Candidate(mile, price) for mile, price in stations]
            stop_cost = random.choice([0, 5])
            try:
                best = optimize(candidates, trip, 500, 10, stop_cost, start)
            except NoFeasiblePlan:
                continue
            naive = naive_purchases(candidates, trip, 500, 10, start or 0)

            self.assertLessEqual(cost(best), cost(naive) + 1e-6)
            self.assertAlmostEqual(
                sum(p.gallons for p in best), sum(p.gallons for p in naive)
            )
            compared += 1
        self.assertGreater(compared, 150)
