from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import TripSerializer
from .services.errors import TripError
from .services.planner import plan_trip


class RouteView(APIView):
    """GET /api/route/?start=Chicago, IL&finish=Dallas, TX"""

    def get(self, request):
        trip = TripSerializer(data=request.query_params)
        if not trip.is_valid():
            return _error(400, "invalid_input", "Send both 'start' and 'finish'.")
        try:
            plan = plan_trip(*trip.locations)
        except TripError as error:
            return _error(error.status, error.code, str(error))

        plan["map_url"] = request.build_absolute_uri(
            f"{reverse('map')}?{urlencode(trip.validated_data)}"
        )
        return Response(plan)


def map_view(request):
    """GET /map/?start=...&finish=...  The same plan, drawn on a map."""
    context = {
        "start": request.GET.get("start", ""),
        "finish": request.GET.get("finish", ""),
    }
    status = 200
    if context["start"] or context["finish"]:
        trip = TripSerializer(data=request.GET)
        if trip.is_valid():
            try:
                context["plan"] = plan_trip(*trip.locations)
            except TripError as error:
                context["error"], status = str(error), error.status
        else:
            context["error"], status = "Enter both a start and a finish.", 400
    return render(request, "fuel/map.html", context, status=status)


def _error(status, code, message):
    return Response({"error": {"code": code, "message": message}}, status=status)
