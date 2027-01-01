"""Shared test helpers. The outside services are always replaced in tests."""

from fuel.models import FuelStation
from fuel.services import routing

LOCAL_CACHE = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
}


class FakeResponse:
    def __init__(self, data, status_code=200):
        self.data, self.status_code = data, status_code

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


def osrm_reply(points, miles):
    """An OSRM-style reply. points is a list of (latitude, longitude)."""
    return FakeResponse(
        {
            "code": "Ok",
            "routes": [
                {
                    "distance": miles * routing.METERS_PER_MILE,
                    "duration": miles * 60,
                    "geometry": {"coordinates": [[lng, lat] for lat, lng in points]},
                }
            ],
        }
    )


def add_station(opis_id, latitude, longitude, price=3.0):
    return FuelStation.objects.create(
        opis_id=opis_id,
        name=f"Stop {opis_id}",
        address="I-80",
        city="Somewhere",
        state="IL",
        price=price,
        latitude=latitude,
        longitude=longitude,
    )
