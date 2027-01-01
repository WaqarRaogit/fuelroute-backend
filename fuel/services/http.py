"""One small helper for every outside call, so they all fail the same way."""

import requests
from django.conf import settings

from .errors import ExternalServiceError, ExternalServiceTimeout


def get_json(service_name, url, params, accept_statuses=(200,)):
    """Call a service and return its JSON, or raise one of our own errors."""
    try:
        response = requests.get(
            url,
            params=params,
            headers={"User-Agent": settings.HTTP_USER_AGENT},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
    except requests.Timeout as error:
        raise ExternalServiceTimeout(
            f"{service_name} did not answer in time. Please try again."
        ) from error
    except requests.RequestException as error:
        raise ExternalServiceError(f"Could not reach {service_name}.") from error

    if response.status_code not in accept_statuses:
        raise ExternalServiceError(
            f"{service_name} returned an error (HTTP {response.status_code})."
        )
    try:
        return response.json()
    except ValueError as error:
        raise ExternalServiceError(
            f"{service_name} returned a reply that is not valid JSON."
        ) from error
