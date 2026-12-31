"""How the screen talks to the backend."""

import os

import httpx

DEFAULT_URL = "http://127.0.0.1:8000"


class ApiError(Exception):
    """The backend refused or could not be reached. The message is safe to show."""


def http_client() -> httpx.Client:
    # trust_env=False: a proxy setting must not send local requests to the internet.
    url = os.environ.get("PROOFLINE_API") or DEFAULT_URL
    return httpx.Client(base_url=url, timeout=120, trust_env=False)


def call(method: str, path: str, **options):
    """Send one request and return the answer. Raises ApiError when it did not work."""
    try:
        with http_client() as client:
            response = client.request(method, path, **options)
    except httpx.HTTPError as error:
        raise ApiError("The backend is not running. Start Proofline with: python -m app") from error
    if response.is_success:
        return response.json() if response.content else None
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        detail = f"The backend answered with an error ({response.status_code})."
    if isinstance(detail, list):  # FastAPI's own validation messages
        detail = "; ".join(item["msg"] for item in detail)
    raise ApiError(detail)
