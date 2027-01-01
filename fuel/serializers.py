from rest_framework import serializers


class TripSerializer(serializers.Serializer):
    """Checks that both locations were sent and are a sensible length."""

    start = serializers.CharField(max_length=200)
    finish = serializers.CharField(max_length=200)

    @property
    def locations(self):
        """The two texts, in the order plan_trip() expects them."""
        return self.validated_data["start"], self.validated_data["finish"]
