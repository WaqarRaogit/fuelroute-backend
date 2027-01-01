"""
Turns the text a caller sends into a position.

Coordinates, ZIP codes and "City, ST" are resolved offline. Only other text that
contains a comma, such as a street address, uses one call to Nominatim.
"""

import hashlib
import re
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from . import places
from .errors import ExternalServiceError, LocationNotFound
from .geo import miles_between
from .http import get_json

COORDINATES = re.compile(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)")
ZIP_CODE = re.compile(r"(\d{5})(?:-\d{4})?")
COUNTRY_SUFFIX = re.compile(
    r",?\s*\b(usa|u\.s\.a\.|us|united states)\s*$", re.IGNORECASE
)

# A point counts as being in the USA when a US ZIP code is this close to it.
MAX_MILES_TO_ZIP = 25


@dataclass(frozen=True)
class Location:
    query: str
    latitude: float
    longitude: float
    external_calls: int = 0


def resolve_location(text):
    """Return a Location, or raise LocationNotFound."""
    query = " ".join(text.split())

    if match := COORDINATES.fullmatch(query):
        return _require_in_usa(query, float(match[1]), float(match[2]))

    address = COUNTRY_SUFFIX.sub("", query).strip(" ,")
    point = _find_offline(address)
    if point:
        return Location(query, *point)

    if "," not in address:
        raise LocationNotFound(
            f"Could not find '{query}'. Use 'City, ST', a ZIP code, "
            "'latitude,longitude' or a full street address."
        )
    return _geocode(query, address)


def _find_offline(address):
    """Look up a ZIP code, "City, ST" or "City, ST 12345" without the network."""
    if match := ZIP_CODE.fullmatch(address):
        return places.find_zip(match[1])

    parts = [part.strip() for part in address.split(",")]
    if len(parts) != 2:
        return None
    city, region = parts

    words = region.split()
    if len(words) > 1 and (match := ZIP_CODE.fullmatch(words[-1])):
        if point := places.find_zip(match[1]):
            return point
        region = " ".join(words[:-1])

    state = region.upper()
    if state not in places.STATE_CODES:
        state = places.STATES.get(region.lower())
    if state is None:
        # A house number means a street address with the city and state run
        # together, as in "1 Main St, Boston MA". The address service can place it.
        if any(character.isdigit() for character in city):
            return None
        raise LocationNotFound(f"'{region}' is not a US state.")
    return places.find_city(city, state)


def _geocode(query, address):
    """Find a street address with Nominatim. Answers are cached."""
    key = "geocode:" + hashlib.sha256(address.lower().encode()).hexdigest()
    point = cache.get(key)
    calls = 0
    if point is None:
        calls = 1
        results = get_json(
            "The address service (Nominatim)",
            f"{settings.NOMINATIM_URL}/search",
            {"q": address, "format": "jsonv2", "countrycodes": "us", "limit": 1},
        )
        if not results:
            raise LocationNotFound(f"Could not find '{query}' in the USA.")
        try:
            point = float(results[0]["lat"]), float(results[0]["lon"])
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise ExternalServiceError(
                "The address service (Nominatim) sent an unexpected reply."
            ) from error
        cache.set(key, point, settings.GEOCODE_CACHE_SECONDS)
    return _require_in_usa(query, *point, calls)


def _require_in_usa(query, latitude, longitude, calls=0):
    """Return a Location, or reject a point that is not near any US ZIP code."""
    if abs(latitude) <= 90 and abs(longitude) <= 180:
        zips = places.zip_points()
        if miles_between(latitude, longitude, zips[:, 0], zips[:, 1]).min() <= (
            MAX_MILES_TO_ZIP
        ):
            return Location(query, latitude, longitude, calls)
    raise LocationNotFound(f"'{query}' is not in the USA.")
