"""
Django settings for the fuel route API.

The project has no users, admin or sessions, so those Django apps are left out.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Development defaults. Set these environment variables for a real deployment.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-key-not-for-production")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = [
    "rest_framework",
    "fuel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# A file cache needs no extra service and survives a server restart.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": BASE_DIR / ".cache",
    }
}

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True

# Map tiles need to know which site is asking, so send the site's origin.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# --- Fuel route settings ---------------------------------------------------

FUEL_PRICES_CSV = BASE_DIR / "data" / "fuel-prices-for-be-assessment.csv"

VEHICLE_RANGE_MILES = 500
VEHICLE_MPG = 10
VEHICLE_TANK_GALLONS = VEHICLE_RANGE_MILES // VEHICLE_MPG

# Dollars. Stands for the time and trouble of one stop. It is used only to
# choose between plans, and is never included in total_fuel_cost.
STOP_INCONVENIENCE_COST = 5.0

# How far from the route a station may be. The wider corridor is tried only when
# the narrower one has no workable plan.
CORRIDOR_WIDTHS_MILES = (10, 25)

# Without starting_fuel_gallons, the first stop is the cheapest station in this
# many miles of the route. If there is none, it is the first one further along.
FIRST_STOP_WINDOW_MILES = 25

OSRM_URL = os.environ.get("OSRM_URL", "https://router.project-osrm.org")
NOMINATIM_URL = os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
HTTP_USER_AGENT = "fuel-route-api/1.0 (Django assessment project)"
HTTP_TIMEOUT_SECONDS = 15
ROUTE_CACHE_SECONDS = 24 * 60 * 60
GEOCODE_CACHE_SECONDS = 30 * 24 * 60 * 60
