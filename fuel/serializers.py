import math

from django.conf import settings
from rest_framework import serializers


class TripSerializer(serializers.Serializer):
    """Checks that both locations were sent and are a sensible length."""

    start = serializers.CharField(max_length=200)
    finish = serializers.CharField(max_length=200)
    # Text, so that an empty or non-numeric value is rejected, never ignored.
    starting_fuel_gallons = serializers.CharField(
        required=False, allow_blank=True, max_length=20
    )

    def validate_starting_fuel_gallons(self, value):
        tank = settings.VEHICLE_RANGE_MILES / settings.VEHICLE_MPG
        try:
            gallons = float(value)
        except ValueError:
            gallons = math.nan
        if not 0 <= gallons <= tank:  # also false for "nan"
            raise serializers.ValidationError("Out of range.")
        return gallons

    @property
    def trip(self):
        """The arguments for plan_trip()."""
        data = self.validated_data
        return data["start"], data["finish"], data.get("starting_fuel_gallons")
