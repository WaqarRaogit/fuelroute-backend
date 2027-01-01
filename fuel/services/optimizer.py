"""
Chooses where to refuel and how much to buy.

This file is plain Python and NumPy. It knows nothing about Django, maps or HTTP.

It works in two steps:

1. choose_stops()   decides WHERE to stop. It compares every sensible plan,
                    including buying extra cheap fuel and carrying it past
                    expensive stations.
2. plan_purchases() decides HOW MUCH to buy at each chosen stop, in exact miles.

The stop inconvenience cost is only used in step 1, to avoid silly plans such as
stopping for a tenth of a gallon. It is never part of the reported fuel cost.
"""

from dataclasses import dataclass

import numpy as np


class NoFeasiblePlan(Exception):
    """These stations cannot get this vehicle to the finish."""


@dataclass(frozen=True)
class Candidate:
    """A station the vehicle could stop at."""

    route_mile: float  # distance from the start, measured along the route
    price: float  # dollars per gallon
    station: object = None  # the station record, passed through untouched
    distance_from_route_miles: float = 0.0  # also passed through


@dataclass(frozen=True)
class Purchase:
    candidate: Candidate
    gallons: float

    @property
    def cost(self):
        return self.gallons * self.candidate.price


def optimize(
    candidates, trip_miles, range_miles, mpg, stop_cost, start_fuel_miles=None
):
    """
    Return the list of Purchases for a trip.

    Without start_fuel_miles the tank is empty at the first candidate, and
    planning starts there. With it, the tank leaves mile 0 holding that many
    miles of fuel, which costs nothing and must reach the first candidate.
    The vehicle may arrive at the finish empty.
    """
    candidates = sorted(candidates, key=lambda c: c.route_mile)
    stops = choose_stops(
        candidates, trip_miles, range_miles, mpg, stop_cost, start_fuel_miles
    )
    return plan_purchases(stops, trip_miles, range_miles, mpg, start_fuel_miles)


def choose_stops(
    candidates, trip_miles, range_miles, mpg, stop_cost, start_fuel_miles=None
):
    """
    Decide where to stop, using dynamic programming.

    Picture a list with one box for every possible tank level, measured in miles
    of fuel: 0, 1, 2 ... up to a full tank. Each box holds the cheapest cost of
    being at the current station with that much fuel. At each station we:

      * try buying fuel, which moves us to a higher box and costs money
      * drive to the next station, which moves every box down by that distance

    Because every tank level is kept, carrying cheap fuel forward is covered.
    """
    # Positions are rounded to whole miles here. Holding back one mile of range
    # means that rounding can never produce a leg longer than the real range.
    tank = int(range_miles) - 1
    levels = np.arange(tank + 1)
    # Without starting fuel, miles are counted from the first station, where the
    # tank is empty. With it, they are counted from the start of the route.
    origin = candidates[0].route_mile if start_fuel_miles is None else 0.0
    positions = [round(c.route_mile - origin) for c in candidates]
    positions.append(round(trip_miles - origin))

    cost = np.full(tank + 1, np.inf)
    if start_fuel_miles is None:
        cost[0] = 0.0  # start with an empty tank
    else:
        if candidates[0].route_mile > start_fuel_miles:  # exact miles
            raise NoFeasiblePlan("Starting fuel does not reach the first station.")
        # The tank level on reaching the first station. Nothing is paid yet.
        level = round(start_fuel_miles) - positions[0]
        cost[min(max(level, 0), tank)] = 0.0
    bought_from = []  # for each station: the tank level before buying

    for i, candidate in enumerate(candidates):
        price_per_mile = candidate.price / mpg

        # Cheapest way to reach each level by buying here. Buying from level a to
        # level b costs (b - a) * price, so we need the smallest value of
        # cost[a] - a * price among all levels a at or below b.
        cost_less_fuel = cost - levels * price_per_mile
        best_so_far = np.minimum.accumulate(cost_less_fuel)
        is_new_best = np.isfinite(cost_less_fuel) & (cost_less_fuel == best_so_far)
        bought_up_from = np.maximum.accumulate(np.where(is_new_best, levels, 0))
        cost_if_buying = best_so_far + levels * price_per_mile + stop_cost

        buying_is_cheaper = cost_if_buying < cost
        bought_from.append(np.where(buying_is_cheaper, bought_up_from, levels))
        cost = np.where(buying_is_cheaper, cost_if_buying, cost)

        # Drive to the next station. Levels too low to get there are dropped.
        gap = positions[i + 1] - positions[i]
        arriving = np.full(tank + 1, np.inf)
        if gap <= tank:
            arriving[: tank + 1 - gap] = cost[gap:]
        cost = arriving

        # A cost of zero means nothing has been bought yet. That is only possible
        # while the starting fuel really reaches, using exact miles.
        if start_fuel_miles is not None:
            is_last = i + 1 == len(candidates)
            next_mile = trip_miles if is_last else candidates[i + 1].route_mile
            if next_mile > start_fuel_miles:
                cost[cost == 0] = np.inf

        if not np.isfinite(cost).any():
            raise NoFeasiblePlan(
                f"No fuel station is within {range_miles:g} miles after "
                f"mile {candidate.route_mile:.0f} of the route."
            )

    # Walk backwards from the finish to see which stations were used.
    level = int(np.argmin(cost))
    stops = []
    for i in range(len(candidates) - 1, -1, -1):
        level += positions[i + 1] - positions[i]
        before = int(bought_from[i][level])
        if before < level:
            stops.append(candidates[i])
        level = before
    return stops[::-1]


def plan_purchases(stops, trip_miles, range_miles, mpg, start_fuel_miles=None):
    """
    Decide how much to buy at each chosen stop.

    The rule is the one a careful driver would use:
      * if a cheaper (or equal) stop is within range, buy just enough to reach it
      * otherwise fill up, or buy just enough to finish if the finish is in range
    """
    purchases = []
    fuel = 0.0  # miles of fuel in the tank
    if start_fuel_miles is not None and stops:
        fuel = start_fuel_miles - stops[0].route_mile  # left on arrival
    for i, stop in enumerate(stops):
        target = trip_miles  # the finish counts as "free fuel"
        for later in stops[i + 1 :]:
            if later.price <= stop.price:
                target = later.route_mile
                break
        needed = min(target - stop.route_mile, range_miles)
        buy = max(0.0, needed - fuel)
        if buy > 0:
            purchases.append(Purchase(stop, buy / mpg))
        fuel += buy

        next_mile = stops[i + 1].route_mile if i + 1 < len(stops) else trip_miles
        fuel -= next_mile - stop.route_mile
        if fuel < -1e-6:
            raise NoFeasiblePlan("The chosen stops are too far apart.")
    return purchases
