"""
The plan the optimizer is compared against: a driver who ignores prices.

The driver keeps going until the tank forces a stop, pulls in at the last station
within reach and fills up. On the last stop they buy only enough to finish, so
both plans buy the same number of gallons and differ only in what they pay.

Like optimizer.py, this file knows nothing about Django, maps or HTTP.
"""

from .optimizer import NoFeasiblePlan, Purchase


def naive_purchases(candidates, trip_miles, range_miles, mpg, start_fuel_miles=None):
    """
    Return the Purchases the driver makes.

    The arguments mean the same as in optimize().
    """
    candidates = sorted(candidates, key=lambda c: c.route_mile)
    # The same one mile margin, and the same rounding, as the optimizer. This
    # keeps the driver's plan among the ones the optimizer could have chosen.
    longest_leg = int(range_miles) - 1
    if start_fuel_miles is None:
        origin, start_fuel_miles = candidates[0].route_mile, 0.0
    else:
        origin = 0.0

    purchases = []
    position, fuel = origin, start_fuel_miles  # fuel is measured in miles
    upcoming = 0  # index of the first station not yet passed

    def within_reach(mile):
        if not purchases:  # still driving on the starting fuel
            return mile <= origin + start_fuel_miles
        return round(mile - origin) - round(position - origin) <= longest_leg

    while not within_reach(trip_miles):
        reachable = [
            i
            for i in range(upcoming, len(candidates))
            if within_reach(candidates[i].route_mile)
        ]
        if not reachable:
            raise NoFeasiblePlan("The price-blind driver would run out of fuel.")
        stop = candidates[reachable[-1]]
        upcoming = reachable[-1] + 1

        fuel -= stop.route_mile - position
        position = stop.route_mile
        buy = min(range_miles, trip_miles - position) - fuel
        if buy > 0:
            purchases.append(Purchase(stop, buy / mpg))
            fuel += buy
    return purchases
