"""
A client for Apple Push Notification service (APNs).

Whoever holds a device token and a signed request can push to that device, so neither may end up in
logs, spans or error events. Error events include the local variables of every frame in a traceback,
so nothing here raises: every outcome is a return value that's safe to log. A task deadline can
still interrupt a send, so `before_send` in sentry.utils.sdk removes the variables from such errors.

https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns
"""

import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from threading import Lock
from typing import Any

import httpcore
import jwt
import meteorjson as orjson
from django.conf import settings
from django.utils import timezone

from sentry.notifications.models.pushdevice import PushEnvironment
from sentry.notifications.services.model import RpcPushDeviceWithToken

APNS_HOSTS = {
    PushEnvironment.SANDBOX: "api.sandbox.push.apple.com",
    PushEnvironment.PRODUCTION: "api.push.apple.com",
}

APNS_MAX_PAYLOAD_BYTES = 4096

# Apple rejects JWTs older than 60 minutes, and throttles creating one more than every 20 minutes.
_JWT_LIFETIME_SECONDS = 40 * 60

# In seconds. A send may be tried twice, and must end before the 30 second deadline of the task it
# runs in: exceeding that raises an error event from inside the request.
_TIMEOUTS = {"connect": 3, "read": 5, "write": 1, "pool": 1}

# httpcore only notices that Apple closed an idle connection when the next request on it fails.
_KEEPALIVE_SECONDS = 5 * 60

# Failures of a connection that may have gone stale while idle. Excludes timeouts, which would
# likely repeat and use up the task's deadline.
_STALE_CONNECTION_ERRORS = (
    httpcore.ReadError,
    httpcore.WriteError,
    httpcore.RemoteProtocolError,
)


@dataclass(frozen=True)
class ApnsSuccess:
    apns_id: str | None


@dataclass(frozen=True)
class ApnsDeadToken:
    """The app was removed, or its token was replaced: the device can be deleted."""

    dead_since: datetime
    """A device that registered again after this has a working token."""


@dataclass(frozen=True)
class ApnsFailure:
    """Any other error. It may be our own misconfiguration, so the device must be kept."""

    reason: str
    status_code: int | None = None


type ApnsResult = ApnsSuccess | ApnsDeadToken | ApnsFailure


class ApnsClient:
    def __init__(self, *, key_id: str, team_id: str, private_key: str) -> None:
        self._key_id = key_id
        self._team_id = team_id
        self._private_key = private_key
        self._jwt: str | None = None
        self._jwt_issued_at = 0
        self._jwt_lock = Lock()
        self._connections = httpcore.ConnectionPool(
            http1=False, http2=True, keepalive_expiry=_KEEPALIVE_SECONDS
        )

    def send(
        self,
        *,
        device: RpcPushDeviceWithToken,
        payload: Mapping[str, Any],
        collapse_id: str | None = None,
        background: bool = False,
    ) -> ApnsResult:
        """
        Send an alert to a device. A notification replaces an earlier one with the same collapse ID
        (up to 64 bytes) on the device.

        A background push has no alert: it wakes the app to update itself. Apple delivers it at low
        priority and throttles it, so the app can't rely on receiving every one.
        """
        if not is_allowed_bundle_id(device.bundle_id):
            return ApnsFailure(reason="BundleIdNotAllowed")

        body = orjson.dumps(payload)
        if len(body) > APNS_MAX_PAYLOAD_BYTES:
            return ApnsFailure(reason="PayloadTooLarge")

        started_at = timezone.now()
        try:
            host = APNS_HOSTS[PushEnvironment(device.environment)]
            headers: dict[bytes | str, str] = {
                "host": host,
                "authorization": f"bearer {self._get_jwt()}",
                "apns-topic": device.bundle_id,
                "apns-push-type": "background" if background else "alert",
                # Apple rejects background pushes sent at high priority.
                "apns-priority": "5" if background else "10",
                "content-type": "application/json",
                "content-length": str(len(body)),
            }
            if collapse_id is not None:
                headers["apns-collapse-id"] = collapse_id
            response = self._post(f"https://{host}/3/device/{device.token}", headers, body)
            return _parse_response(response, started_at=started_at)
        except Exception as e:
            # The exception's traceback holds the token and the JWT, so only keep its type.
            return ApnsFailure(reason=type(e).__name__)

    def _post(self, url: str, headers: dict[bytes | str, str], body: bytes) -> httpcore.Response:
        def request() -> httpcore.Response:
            return self._connections.request(
                "POST", url, headers=headers, content=body, extensions={"timeout": _TIMEOUTS}
            )

        try:
            return request()
        except _STALE_CONNECTION_ERRORS:
            # The failed connection was dropped, so this opens a new one.
            return request()

    def _get_jwt(self) -> str:
        with self._jwt_lock:
            now = int(time.time())
            if self._jwt is None or now - self._jwt_issued_at >= _JWT_LIFETIME_SECONDS:
                self._jwt = jwt.encode(
                    {"iss": self._team_id, "iat": now},
                    self._private_key,
                    algorithm="ES256",
                    headers={"kid": self._key_id},
                )
                self._jwt_issued_at = now
            return self._jwt


def _parse_response(response: httpcore.Response, *, started_at: datetime) -> ApnsResult:
    if response.status == 200:
        headers = {key.lower(): value for key, value in response.headers}
        apns_id = headers.get(b"apns-id")
        return ApnsSuccess(apns_id=apns_id.decode("ascii", errors="replace") if apns_id else None)

    try:
        body = orjson.loads(response.content)
    except orjson.JSONDecodeError:
        body = None
    if not isinstance(body, dict):
        body = {}

    if response.status == 410:
        timestamp = body.get("timestamp")
        return ApnsDeadToken(
            dead_since=(
                datetime.fromtimestamp(timestamp / 1000, tz=UTC)
                if isinstance(timestamp, int)
                else started_at
            )
        )

    reason = body.get("reason")
    if not isinstance(reason, str) or not re.fullmatch(r"[A-Za-z]{1,64}", reason):
        reason = "Unknown"
    return ApnsFailure(reason=reason, status_code=response.status)


def is_allowed_bundle_id(bundle_id: str) -> bool:
    return bundle_id in settings.SENTRY_APNS_BUNDLE_IDS


def get_apns_client() -> ApnsClient | None:
    """The process's shared client, or None if this Sentry has no APNs credentials."""
    key_id = settings.SENTRY_APNS_KEY_ID
    team_id = settings.SENTRY_APNS_TEAM_ID
    private_key = settings.SENTRY_APNS_PRIVATE_KEY
    if not (key_id and team_id and private_key):
        return None
    return _get_client(key_id=key_id, team_id=team_id, private_key=private_key)


@lru_cache(maxsize=1)
def _get_client(*, key_id: str, team_id: str, private_key: str) -> ApnsClient:
    return ApnsClient(key_id=key_id, team_id=team_id, private_key=private_key)
