from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import render
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import TripSerializer
from .services.errors import TripError
from .services.planner import plan_trip

INPUT_HELP = "Send both 'start' and 'finish', each up to 200 characters."
FUEL_HELP = (
    f"starting_fuel_gallons must be a number from 0 to {settings.VEHICLE_TANK_GALLONS}."
)


class RouteView(APIView):
    """GET /api/route/?start=Chicago, IL&finish=Dallas, TX"""

    def get(self, request):
        serializer = TripSerializer(data=request.query_params)
        if not serializer.is_valid():
            return _error(400, "invalid_input", _invalid_input_message(serializer))
        try:
            plan = plan_trip(**serializer.validated_data)
        except TripError as error:
            return _error(error.status, error.code, str(error))

        plan["map_url"] = request.build_absolute_uri(
            f"{reverse('map')}?{urlencode(serializer.validated_data)}"
        )
        return Response(plan)

    def http_method_not_allowed(self, request, *args, **kwargs):
        return _error(405, "method_not_allowed", "Only GET is supported.")


def map_view(request):
    """GET /map/?start=...&finish=...  The same plan, drawn on a map."""
    query = request.GET.copy()
    # The form sends an empty field when no starting fuel is wanted.
    if not query.get("starting_fuel_gallons", "").strip():
        query.pop("starting_fuel_gallons", None)
    context = {
        "start": query.get("start", ""),
        "finish": query.get("finish", ""),
        "starting_fuel_gallons": query.get("starting_fuel_gallons", ""),
    }
    status = 200
    if context["start"] or context["finish"]:
        serializer = TripSerializer(data=query)
        if serializer.is_valid():
            try:
                context["plan"] = plan_trip(**serializer.validated_data)
            except TripError as error:
                context["error"], status = str(error), error.status
        else:
            context["error"], status = _invalid_input_message(serializer), 400
    return render(request, "fuel/map.html", context, status=status)


def _invalid_input_message(serializer):
    only_fuel = set(serializer.errors) == {"starting_fuel_gallons"}
    return FUEL_HELP if only_fuel else INPUT_HELP


def _error(status, code, message):
    return Response({"error": {"code": code, "message": message}}, status=status)
