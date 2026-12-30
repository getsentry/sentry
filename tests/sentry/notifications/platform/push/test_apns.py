import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock

import httpcore
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.test import override_settings
from sentry_sdk.utils import event_from_exception

from sentry.notifications.platform.push.apns import (
    ApnsClient,
    ApnsDeadToken,
    ApnsFailure,
    ApnsResult,
    ApnsSuccess,
    get_apns_client,
)
from sentry.notifications.services.model import RpcPushDeviceWithToken
from sentry.testutils.helpers.datetime import freeze_time
from sentry.utils import json, sdk

TOKEN = "0123456789abcdef" * 4
SIGNING_KEY = ec.generate_private_key(ec.SECP256R1())
PRIVATE_KEY = SIGNING_KEY.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
).decode()
PAYLOAD = {"aps": {"alert": {"title": "Title", "body": "Body"}}}


@pytest.fixture
def mock_request() -> Iterator[mock.MagicMock]:
    with mock.patch.object(httpcore.ConnectionPool, "request") as mock_request:
        mock_request.return_value = _response(200, headers=[("apns-id", "apns-id-1")])
        yield mock_request


def _response(
    status: int, body: Any = None, headers: list[tuple[str | bytes, str | bytes]] | None = None
) -> httpcore.Response:
    content = b"" if body is None else json.dumps(body).encode()
    response = httpcore.Response(status, headers=headers, content=content)
    response.read()
    return response


def _client(private_key: str = PRIVATE_KEY) -> ApnsClient:
    return ApnsClient(key_id="KEY1234567", team_id="TEAM123456", private_key=private_key)


def _device(**overrides: Any) -> RpcPushDeviceWithToken:
    return RpcPushDeviceWithToken(
        **{
            "id": 1,
            "user_id": 2,
            "platform": "ios",
            "bundle_id": "io.sentry.mobile.app",
            "environment": "production",
            "token": TOKEN,
            **overrides,
        }
    )


def _send(client: ApnsClient | None = None, **kwargs: Any) -> ApnsResult:
    return (client or _client()).send(**{"device": _device(), "payload": PAYLOAD, **kwargs})


def _sent_jwt(call: Any) -> str:
    return call.kwargs["headers"]["authorization"].removeprefix("bearer ")


@pytest.mark.parametrize(
    ("environment", "host"),
    [("production", "api.push.apple.com"), ("sandbox", "api.sandbox.push.apple.com")],
)
def test_sends(mock_request: mock.MagicMock, environment: str, host: str) -> None:
    result = _send(device=_device(environment=environment), collapse_id="notification-1")

    assert result == ApnsSuccess(apns_id="apns-id-1")
    call = mock_request.call_args
    assert call.args == ("POST", f"https://{host}/3/device/{TOKEN}")
    assert json.loads(call.kwargs["content"]) == PAYLOAD
    assert call.kwargs["extensions"]["timeout"].keys() == {"connect", "read", "write", "pool"}
    headers = call.kwargs["headers"]
    assert headers["apns-topic"] == "io.sentry.mobile.app"
    assert headers["apns-push-type"] == "alert"
    assert headers["apns-collapse-id"] == "notification-1"

    sent_jwt = _sent_jwt(call)
    assert jwt.get_unverified_header(sent_jwt) == {
        "alg": "ES256",
        "kid": "KEY1234567",
        "typ": "JWT",
    }
    claims = jwt.decode(sent_jwt, SIGNING_KEY.public_key(), algorithms=["ES256"])
    assert claims["iss"] == "TEAM123456"


def test_sends_background_pushes(mock_request: mock.MagicMock) -> None:
    assert _send(background=True) == ApnsSuccess(apns_id="apns-id-1")

    headers = mock_request.call_args.kwargs["headers"]
    assert headers["apns-push-type"] == "background"
    assert headers["apns-priority"] == "5"
    assert "apns-collapse-id" not in headers


def test_reuses_jwt_for_40_minutes(mock_request: mock.MagicMock) -> None:
    client = _client()
    with freeze_time("2025-01-01") as frozen_time:
        _send(client)
        frozen_time.shift(timedelta(minutes=39))
        _send(client)
        frozen_time.shift(timedelta(minutes=1))
        _send(client)

    first, second, third = [_sent_jwt(call) for call in mock_request.call_args_list]
    assert first == second
    assert first != third


def test_dead_token(mock_request: mock.MagicMock) -> None:
    mock_request.return_value = _response(
        410, {"reason": "Unregistered", "timestamp": 1735689600123}
    )

    assert _send() == ApnsDeadToken(dead_since=datetime(2025, 1, 1, microsecond=123000, tzinfo=UTC))


@freeze_time("2025-01-01")
def test_dead_token_without_timestamp(mock_request: mock.MagicMock) -> None:
    mock_request.return_value = _response(410)

    assert _send() == ApnsDeadToken(dead_since=datetime(2025, 1, 1, tzinfo=UTC))


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (400, "BadDeviceToken"),
        (400, "DeviceTokenNotForTopic"),
        (403, "InvalidProviderToken"),
        (429, "TooManyRequests"),
        (503, "ServiceUnavailable"),
    ],
)
def test_other_errors_are_not_dead_tokens(
    mock_request: mock.MagicMock, status: int, reason: str
) -> None:
    mock_request.return_value = _response(status, {"reason": reason})

    assert _send() == ApnsFailure(reason=reason, status_code=status)


@pytest.mark.parametrize("body", [None, [], {}, {"reason": 1}, {"reason": f"Bad token {TOKEN}"}])
def test_unexpected_error_body(mock_request: mock.MagicMock, body: Any) -> None:
    mock_request.return_value = _response(500, body)

    assert _send() == ApnsFailure(reason="Unknown", status_code=500)


@pytest.mark.parametrize(
    "error", [httpcore.ReadError, httpcore.WriteError, httpcore.RemoteProtocolError]
)
def test_retries_on_a_stale_connection(
    mock_request: mock.MagicMock, error: type[Exception]
) -> None:
    mock_request.side_effect = [error("closed"), _response(200)]

    assert _send() == ApnsSuccess(apns_id=None)


def test_does_not_retry_forever(mock_request: mock.MagicMock) -> None:
    mock_request.side_effect = httpcore.ReadError("closed")

    assert _send() == ApnsFailure(reason="ReadError")
    assert mock_request.call_count == 2


def test_does_not_retry_timeouts(mock_request: mock.MagicMock) -> None:
    mock_request.side_effect = httpcore.ReadTimeout("timed out")

    assert _send() == ApnsFailure(reason="ReadTimeout")
    assert mock_request.call_count == 1


def test_does_not_expose_secrets(
    mock_request: mock.MagicMock, caplog: pytest.LogCaptureFixture
) -> None:
    mock_request.side_effect = ValueError(f"{TOKEN} {PRIVATE_KEY}")

    with caplog.at_level(logging.DEBUG):
        results = [_send(), _send(_client(private_key="not a key"))]

    assert all(isinstance(result, ApnsFailure) for result in results)
    for output in (repr(results), caplog.text):
        assert TOKEN not in output
        assert PRIVATE_KEY not in output
        assert "not a key" not in output


def test_only_sends_to_allowed_bundle_ids(mock_request: mock.MagicMock) -> None:
    device = _device(bundle_id="com.example.app")

    assert _send(device=device) == ApnsFailure(reason="BundleIdNotAllowed")
    assert not mock_request.called
    with override_settings(SENTRY_APNS_BUNDLE_IDS=["com.example.app"]):
        assert isinstance(_send(device=device), ApnsSuccess)


def test_does_not_send_payloads_over_the_limit(mock_request: mock.MagicMock) -> None:
    assert _send(payload={"a": "x" * 4096}) == ApnsFailure(reason="PayloadTooLarge")
    assert not mock_request.called


def test_get_apns_client() -> None:
    credentials = {
        "SENTRY_APNS_KEY_ID": "KEY1234567",
        "SENTRY_APNS_TEAM_ID": "TEAM123456",
        "SENTRY_APNS_PRIVATE_KEY": PRIVATE_KEY,
    }
    assert get_apns_client() is None
    with override_settings(**credentials):
        client = get_apns_client()
        assert client is not None
        assert get_apns_client() is client
    for name in credentials:
        with override_settings(**{**credentials, name: ""}):
            assert get_apns_client() is None


class DeadlineExceeded(BaseException):
    """Like a task's deadline, this isn't an Exception, so the client doesn't catch it."""


def _get_error_event(error: BaseException) -> Any:
    event, _ = event_from_exception(error)
    return event


def test_deadline_during_request_does_not_expose_secrets(mock_request: mock.MagicMock) -> None:
    mock_request.side_effect = DeadlineExceeded("deadline exceeded")

    with pytest.raises(DeadlineExceeded) as exc_info:
        _send()

    sent_jwt = _sent_jwt(mock_request.call_args)
    event = _get_error_event(exc_info.value)
    assert TOKEN in repr(event)
    assert sent_jwt in repr(event)

    filtered = sdk.before_send(event, {})
    assert TOKEN not in repr(filtered)
    assert sent_jwt not in repr(filtered)
    assert "deadline exceeded" in repr(filtered)
    assert "'function': '_post'" in repr(filtered)


def test_deadline_during_signing_does_not_expose_the_key() -> None:
    with (
        mock.patch.object(jwt.algorithms.ECAlgorithm, "sign", side_effect=DeadlineExceeded),
        pytest.raises(DeadlineExceeded) as exc_info,
    ):
        _send()

    key_line = PRIVATE_KEY.splitlines()[1]
    event = _get_error_event(exc_info.value)
    assert key_line in repr(event)
    assert key_line not in repr(sdk.before_send(event, {}))


def test_chained_error_outside_the_client_does_not_expose_secrets(
    mock_request: mock.MagicMock,
) -> None:
    def request(method: str, url: str, **kwargs: Any) -> None:
        try:
            raise httpcore.ReadError
        except httpcore.ReadError:
            raise DeadlineExceeded

    mock_request.side_effect = request

    with pytest.raises(DeadlineExceeded) as exc_info:
        _send()

    event = _get_error_event(exc_info.value)
    assert len(event["exception"]["values"]) == 2
    assert TOKEN not in repr(sdk.before_send(event, {}))
