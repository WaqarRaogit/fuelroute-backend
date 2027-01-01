"""
Errors that the API reports to the caller.

Each error carries the HTTP status and a short code, so the view can turn any of
them into a response without knowing what went wrong.
"""


class TripError(Exception):
    status = 400
    code = "bad_request"


class LocationNotFound(TripError):
    status = 400
    code = "location_not_found"


class NoRouteFound(TripError):
    status = 422
    code = "no_route"


class NoFuelPlan(TripError):
    status = 422
    code = "no_fuel_plan"


class StationsNotLoaded(TripError):
    status = 503
    code = "stations_not_loaded"


class ExternalServiceError(TripError):
    status = 502
    code = "external_service_error"


class ExternalServiceTimeout(TripError):
    status = 504
    code = "external_service_timeout"
