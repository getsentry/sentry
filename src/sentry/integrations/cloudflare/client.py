from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import meteorjson as orjson
from requests import RequestException

from sentry.exceptions import RestrictedIPAddress
from sentry.http import safe_urlopen, safe_urlread
from sentry.shared_integrations.exceptions import IntegrationConfigurationError

CLOUDFLARE_API_URL = "https://api.cloudflare.com/client/v4"

CLOUDFLARE_INVALID_ACCOUNT_ID_MESSAGE = (
    "Enter your Cloudflare account ID. It has 32 characters: digits and the letters a to f."
)
CLOUDFLARE_INVALID_TOKEN_MESSAGE = (
    "Cloudflare rejected the token for this account. Check the account ID, and that the token is "
    "an active account API token, not a user API token."
)
CLOUDFLARE_MISSING_TELEMETRY_PERMISSION_MESSAGE = (
    "The token can't read Workers logs and traces. "
    "Give it the Workers Metadata Read-Only permission for all Workers in the account."
)
CLOUDFLARE_MISSING_WORKERS_PERMISSION_MESSAGE = (
    "The token can't list Workers. "
    "Give it the Workers Metadata Read-Only permission for all Workers in the account."
)
CLOUDFLARE_UNREACHABLE_MESSAGE = "Could not reach Cloudflare. Please try again."
CLOUDFLARE_ERROR_MESSAGE = (
    "Something went wrong while checking the connection to Cloudflare. Please try again."
)

_ACCOUNT_ID = re.compile(r"[0-9a-f]{32}")
# Keeps a pasted token from breaking the Authorization header.
_TOKEN = re.compile(r"[\x21-\x7e]+")


def normalize_account_id(account_id: str) -> str:
    """Return the account ID in lowercase, or raise. It becomes part of the request path."""
    account_id = account_id.strip().lower()
    if not _ACCOUNT_ID.fullmatch(account_id):
        raise IntegrationConfigurationError(CLOUDFLARE_INVALID_ACCOUNT_ID_MESSAGE)
    return account_id


def _request(
    method: str,
    path: str,
    token: str,
    *,
    denied_statuses: tuple[int, ...],
    denied_message: str,
    params: Mapping[str, object] | None = None,
    json: Mapping[str, object] | None = None,
) -> Any:
    """Return the `result` of a Cloudflare response.

    Errors never include Cloudflare's response or the request, which carries the token.
    """
    try:
        resp = safe_urlopen(
            f"{CLOUDFLARE_API_URL}{path}",
            method=method,
            params=params,
            json=json,
            headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
            timeout=10,
        )
    except (RestrictedIPAddress, RequestException):
        raise IntegrationConfigurationError(CLOUDFLARE_UNREACHABLE_MESSAGE) from None

    if resp.status_code in denied_statuses:
        raise IntegrationConfigurationError(denied_message)
    if resp.status_code != 200:
        raise IntegrationConfigurationError(CLOUDFLARE_ERROR_MESSAGE)
    try:
        body = orjson.loads(safe_urlread(resp))
    except orjson.JSONDecodeError:
        raise IntegrationConfigurationError(CLOUDFLARE_ERROR_MESSAGE) from None
    if not isinstance(body, dict) or body.get("success") is not True:
        raise IntegrationConfigurationError(CLOUDFLARE_ERROR_MESSAGE)
    return body.get("result")


def validate_cloudflare_connection(account_id: str, token: str) -> None:
    """Check that the token is active and can read Workers and their telemetry, or raise."""
    if not _TOKEN.fullmatch(token):
        raise IntegrationConfigurationError(CLOUDFLARE_INVALID_TOKEN_MESSAGE)

    account_path = f"/accounts/{account_id}"
    verified = _request(
        "GET",
        f"{account_path}/tokens/verify",
        token,
        # Cloudflare answers 400, not 401, when the token isn't in its format.
        denied_statuses=(400, 401, 403, 404),
        denied_message=CLOUDFLARE_INVALID_TOKEN_MESSAGE,
    )
    # A disabled or expired token can still verify, with a status that says so.
    if not isinstance(verified, dict) or verified.get("status") != "active":
        raise IntegrationConfigurationError(CLOUDFLARE_INVALID_TOKEN_MESSAGE)

    # The results are not checked: an account without any Workers can connect.
    _request(
        "POST",
        f"{account_path}/workers/observability/telemetry/keys",
        token,
        json={"limit": 1},
        denied_statuses=(401, 403),
        denied_message=CLOUDFLARE_MISSING_TELEMETRY_PERMISSION_MESSAGE,
    )
    _request(
        "GET",
        f"{account_path}/workers/workers",
        token,
        params={"per_page": 1},
        denied_statuses=(401, 403),
        denied_message=CLOUDFLARE_MISSING_WORKERS_PERMISSION_MESSAGE,
    )
