"""
Offline positions for US cities and ZIP codes.

The data comes from the free "zipcodes" Python package, so nothing here uses the
network. It serves two purposes: placing the fuel stations, and resolving inputs
such as "Chicago, IL" or "60601".
"""

import re
from collections import defaultdict
from functools import lru_cache
from statistics import median

import numpy as np
import zipcodes

STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "district of columbia": "DC", "florida": "FL", "georgia": "GA", "hawaii": "HI",
    "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI",
    "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
}  # fmt: skip
STATE_CODES = set(STATES.values())

ABBREVIATIONS = {"st": "saint", "ste": "sainte", "ft": "fort", "mt": "mount"}


def city_key(city):
    """Make different spellings match: "St. Louis" and "Saint Louis  "."""
    words = re.sub(r"[^a-z ]", " ", city.lower().replace("'", "")).split()
    return "".join(ABBREVIATIONS.get(word, word) for word in words)


@lru_cache(maxsize=1)
def _index_zip_codes():
    """Read the ZIP data once and index it by ZIP code and by city."""
    by_zip = {}
    main_names = defaultdict(list)
    other_names = defaultdict(list)
    for row in zipcodes.list_all():
        if row["state"] not in STATE_CODES:
            continue
        point = (float(row["lat"]), float(row["long"]))
        if point == (0.0, 0.0):  # a few ZIP codes have no real position
            continue
        by_zip[row["zip_code"]] = point
        main_names[city_key(row["city"]), row["state"]].append(point)
        for name in row["acceptable_cities"]:
            other_names[city_key(name), row["state"]].append(point)
    # A city's main name wins over the same text used as an alternative name.
    return by_zip, {**other_names, **main_names}


@lru_cache(maxsize=1)
def zip_points():
    """Every ZIP code position, used to check that a point is in the USA."""
    return np.array(list(_index_zip_codes()[0].values()))


def find_zip(zip_code):
    """Return (latitude, longitude) for a five-digit ZIP code, or None."""
    return _index_zip_codes()[0].get(zip_code)


def find_city(city, state):
    """Return (latitude, longitude) for a city, or None if it is unknown."""
    points = _index_zip_codes()[1].get((city_key(city), state))
    if not points:
        return None
    return median(p[0] for p in points), median(p[1] for p in points)


def city_points(city, state):
    """Return every ZIP code position for a city."""
    return _index_zip_codes()[1].get((city_key(city), state), [])
