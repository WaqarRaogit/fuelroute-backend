import math

from django.conf import settings
from rest_framework import serializers


class TripSerializer(serializers.Serializer):
    """The query parameters. The field names match plan_trip()'s arguments."""

    start = serializers.CharField(max_length=200)
    finish = serializers.CharField(max_length=200)
    # Text, so that an empty or non-numeric value is rejected, never ignored.
    starting_fuel_gallons = serializers.CharField(
        required=False, allow_blank=True, max_length=20
    )

    def validate_starting_fuel_gallons(self, value):
        try:
            gallons = float(value)
        except ValueError:
            gallons = math.nan
        if not 0 <= gallons <= settings.VEHICLE_TANK_GALLONS:  # also false for "nan"
            raise serializers.ValidationError("Out of range.")
        return gallons
