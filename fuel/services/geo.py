"""Distance calculations."""

import numpy as np

EARTH_RADIUS_MILES = 3958.8


def miles_between(lat1, lng1, lat2, lng2):
    """Straight-line distance in miles. Works on numbers and on NumPy arrays."""
    lat1, lng1, lat2, lng2 = map(np.radians, (lat1, lng1, lat2, lng2))
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))
