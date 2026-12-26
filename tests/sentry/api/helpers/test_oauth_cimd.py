import socket
from collections.abc import Iterator
from threading import Event, Thread
from time import monotonic
from unittest.mock import MagicMock, call, patch

import pytest
import responses
from requests import Response
from requests.exceptions import ConnectionError, Timeout
from urllib3.exceptions import ReadTimeoutError

from sentry.api.helpers.oauth_cimd import (
    CIMDError,
    CIMDTransientError,
    fetch_metadata,
    parse_cimd_redirect_uri,
    validate_client_id_url,
    validate_metadata,
)
from sentry.utils import json

CLIENT_ID = "https://client.example.com/oauth/client.json"
DOCUMENT = {
    "client_id": CLIENT_ID,
    "client_name": "Example client",
    "redirect_uris": ["https://client.example.com/callback"],
    "token_endpoint_auth_methods_supported": ["none"],
}


@pytest.mark.parametrize(
    "url",
    [
        "https://cliënt.example.com/client.json",
        "http://client.example.com/client.json",
        "https://client.example.com/",
        "https://user@client.example.com/client.json",
        "https://client.example.com/client.json#fragment",
        "https://client.example.com/../client.json",
        "https://client.example.com/%2e%2e/client.json",
        "https://client.example.com/client.json#",
        "https://client.example.com/client%GG.json",
        "https://client.example.com/client%FF.json",
        "https://client.example.com:0/client.json",
        "https://client.example.com:bad/client.json",
        "https://client.example.com/client.json\n",
        "https://client.example.com\\@other.example.com/client.json",
    ],
)
def test_rejects_invalid_client_id_urls(url: str) -> None:
    with pytest.raises(CIMDError):
        validate_client_id_url(url)


def test_client_id_url_length_boundary() -> None:
    prefix = "https://client.example.com/"
    client_id = prefix + "a" * (2048 - len(prefix))
    validate_client_id_url(client_id)
    with pytest.raises(CIMDError, match="Invalid client ID URL"):
        validate_client_id_url(client_id + "a")


def test_validates_public_client_document() -> None:
    metadata = validate_metadata(CLIENT_ID, DOCUMENT)
    assert metadata.client_id == CLIENT_ID
    assert metadata.client_name == "Example client"
    assert metadata.redirect_uris == ("https://client.example.com/callback",)


def test_ignores_unused_display_metadata() -> None:
    document = DOCUMENT | {
        "client_uri": "example.com",
        "logo_uri": "/logo.png",
        "policy_uri": "/policy",
        "tos_uri": "/terms",
        "contacts": None,
        "client_name#fr": 1,
    }
    assert validate_metadata(CLIENT_ID, document) == validate_metadata(CLIENT_ID, DOCUMENT)


def test_rejects_document_without_client_name() -> None:
    document = DOCUMENT.copy()
    del document["client_name"]
    with pytest.raises(CIMDError, match="Invalid client name"):
        validate_metadata(CLIENT_ID, document)


def test_preserves_client_name_at_storage_limit() -> None:
    name = " " + "a" * 62 + " "
    assert validate_metadata(CLIENT_ID, DOCUMENT | {"client_name": name}).client_name == name


def test_selects_none_when_client_also_offers_private_key_jwt() -> None:
    metadata = validate_metadata(
        CLIENT_ID,
        DOCUMENT
        | {
            "token_endpoint_auth_method": "private_key_jwt",
            "token_endpoint_auth_methods_supported": ["none", "private_key_jwt"],
            "jwks_uri": "https://client.example.com/oauth/jwks.json",
        },
    )
    assert metadata.client_id == CLIENT_ID


def test_selects_none_with_an_unsupported_preferred_method() -> None:
    document = DOCUMENT | {
        "token_endpoint_auth_method": "tls_client_auth",
        "token_endpoint_auth_methods_supported": ["tls_client_auth", "none"],
        "jwks": {"keys": [{"kty": "RSA", "n": "public", "e": "AQAB"}]},
        "redirect_uris": ["http://127.0.0.2:1234/callback"],
    }
    assert validate_metadata(CLIENT_ID, document).redirect_uris == (
        "http://127.0.0.2:1234/callback",
    )


@pytest.mark.parametrize(
    "change",
    [
        {"client_id": "https://other.example.com/client.json"},
        {"client_name": None},
        {"client_name": ""},
        {"client_name": " \t"},
        {"client_name": "a" * 65},
        {"redirect_uris": ["https://client.example.com/" + "a" * 256]},
        {"redirect_uris": []},
        {"redirect_uris": ["http://other.example.com/callback"]},
        {"token_endpoint_auth_method": "client_secret_basic"},
        {"token_endpoint_auth_methods_supported": ["none", "client_secret_basic"]},
        {"token_endpoint_auth_methods_supported": ["private_key_jwt"]},
        {"token_endpoint_auth_methods_supported": ["none", None]},
        {"token_endpoint_auth_methods_supported": None},
        {"token_endpoint_auth_method": None},
        {"token_endpoint_auth_method": "tls_client_auth"},
        {
            "token_endpoint_auth_signing_alg": "RS256",
            "token_endpoint_auth_signing_alg_values_supported": ["ES256"],
        },
        {"jwks": {}, "jwks_uri": "https://client.example.com/jwks.json"},
        {"jwks_uri": "/jwks.json"},
        {"jwks": {"keys": [{"kty": "oct", "k": "example"}]}},
        {"jwks": {"keys": [{"kty": "RSA", "d": "example"}]}},
        {"jwks": {"keys": [None]}},
        {"client_secret": "secret"},
        {"grant_types": ["client_credentials"]},
        {"grant_types": ["authorization_code", 1]},
        {"response_types": ["token"]},
        {"response_types": None},
        {"redirect_uris": ["https://client.example.com/callback\nhttps://other.example/callback"]},
    ],
)
def test_rejects_invalid_document(change: dict[str, object]) -> None:
    with pytest.raises(CIMDError):
        validate_metadata(CLIENT_ID, DOCUMENT | change)


@pytest.mark.parametrize("control", ["\x00", "\n", "\x7f", "\x85", "\x9f"])
def test_rejects_control_characters_in_client_name(control: str) -> None:
    with pytest.raises(CIMDError, match="Invalid client name"):
        validate_metadata(CLIENT_ID, DOCUMENT | {"client_name": f"Example{control}client"})


def test_keeps_only_usable_callbacks() -> None:
    callbacks = ["https://client.example.com/callback", "http://127.0.0.1/callback"]
    unsupported = [
        "cursor://oauth/callback",
        "vscode:/callback",
        "https://example.com/" + "a" * 256,
    ]
    metadata = validate_metadata(CLIENT_ID, DOCUMENT | {"redirect_uris": unsupported + callbacks})
    assert metadata.redirect_uris == tuple(callbacks)

    with pytest.raises(CIMDError, match="Invalid redirect URIs"):
        validate_metadata(CLIENT_ID, DOCUMENT | {"redirect_uris": unsupported})
    for uri in unsupported:
        with pytest.raises(CIMDError, match="Invalid redirect URIs"):
            parse_cimd_redirect_uri(uri)


@pytest.mark.parametrize(
    "uri",
    [
        "javascript:invalid",
        "data:,invalid",
        "http://example.com/cb",
        "/cb",
        "vscode://user@example.com/cb",
    ],
)
def test_rejects_invalid_callback_even_with_usable_callback(uri: str) -> None:
    with pytest.raises(CIMDError, match="Invalid redirect URIs"):
        validate_metadata(CLIENT_ID, DOCUMENT | {"redirect_uris": ["https://example.com/cb", uri]})


@pytest.fixture
def fetch_metrics() -> Iterator[MagicMock]:
    with (
        patch("sentry.api.helpers.oauth_cimd.sentry_sdk.metrics.count") as count,
        patch("sentry.utils.metrics.incr") as dual_write,
    ):
        yield count
        dual_write.assert_not_called()


@pytest.fixture
def mock_session() -> Iterator[MagicMock]:
    with patch("sentry.api.helpers.oauth_cimd.SafeSession") as session:
        session.return_value.__enter__.return_value = session.return_value
        session.return_value.prepare_request.return_value.url = CLIENT_ID
        yield session


@pytest.fixture
def response(mock_session: MagicMock) -> MagicMock:
    response = mock_session.return_value.send.return_value
    response.__enter__.return_value = response
    response.status_code = 200
    response.headers = {}
    return response


def test_fetches_bounded_json_without_redirects(
    mock_session: MagicMock, response: MagicMock
) -> None:
    response.headers = {
        "Content-Type": "application/json",
        "Cache-Control": "max-age=60",
        "Content-Length": "65536",
    }
    response.iter_content.return_value = [json.dumps(DOCUMENT).encode().ljust(65536)]
    metadata = fetch_metadata(CLIENT_ID)
    assert metadata.cache_control == "max-age=60"
    mock_session.assert_called_once_with(max_retries=0)
    mock_session.return_value.send.assert_called_once_with(
        mock_session.return_value.prepare_request.return_value,
        allow_redirects=False,
        timeout=5,
        stream=True,
    )


@responses.activate
def test_fetches_query_bearing_client_id_without_rewriting_it() -> None:
    client_id = f"{CLIENT_ID}?version=2"
    body = json.dumps(DOCUMENT | {"client_id": client_id})
    responses.get(client_id, body=body, content_type="text/plain")
    responses.get(CLIENT_ID, body=body, content_type="text/plain")
    assert fetch_metadata(client_id).client_id == client_id
    assert responses.calls[0].request.url == client_id
    with pytest.raises(CIMDError, match="Client ID mismatch"):
        fetch_metadata(CLIENT_ID)


@pytest.mark.parametrize("length", ["65537", "-1", "invalid", "1_000"])
def test_rejects_invalid_content_length_before_reading(response: MagicMock, length: str) -> None:
    response.headers = {"Content-Length": length}
    with pytest.raises(CIMDError, match="too large|Invalid Content-Length"):
        fetch_metadata(CLIENT_ID)
    response.iter_content.assert_not_called()


@pytest.mark.parametrize("headers", [{}, {"Content-Length": "12"}])
def test_rejects_oversized_document(response: MagicMock, headers: dict[str, str]) -> None:
    response.headers = headers
    response.iter_content.return_value = [b"x" * 65536, b"x"]
    with pytest.raises(CIMDError, match="too large"):
        fetch_metadata(CLIENT_ID)


def test_deadline_interrupts_blocked_stream_read(fetch_metrics: MagicMock) -> None:
    client, server = socket.socketpair()
    stop = Event()
    reader_started = Event()

    def serve() -> None:
        with server:
            server.settimeout(2)
            request = b""
            while not request.endswith(b"\r\n\r\n"):
                chunk = server.recv(4096)
                if not chunk:
                    return
                request += chunk
            server.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 8192\r\n\r\n ")
            reader_started.set()
            end = monotonic() + 1.5
            while monotonic() < end and not stop.wait(0.02):
                try:
                    server.sendall(b" ")
                except OSError:
                    return

    peer = Thread(target=serve)
    peer.start()
    try:
        with (
            patch("sentry.api.helpers.oauth_cimd.FETCH_TIMEOUT", 0.3),
            patch("sentry.api.helpers.oauth_cimd.validate_client_id_url"),
            patch("sentry.net.http.safe_create_connection", return_value=client),
        ):
            started = monotonic()
            with pytest.raises(CIMDTransientError, match="timed out"):
                fetch_metadata("http://client.example.com/client.json")
            elapsed = monotonic() - started
            assert reader_started.is_set()
            assert 0.25 <= elapsed < 1
            peer.join(timeout=0.5)
            assert not peer.is_alive()
    finally:
        stop.set()
        peer.join(timeout=2)
        client.close()
    assert fetch_metrics.call_args_list == [
        call("sentry.oauth_cimd.fetch.attempt", 1),
        call("sentry.oauth_cimd.fetch.timeout", 1, attributes={"reason": "deadline"}),
    ]


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("location", ["/other.json", "https://other.example/client.json"])
@responses.activate
def test_rejects_redirect_without_following_it(status: int, location: str) -> None:
    responses.get(CLIENT_ID, status=status, headers={"Location": location})

    with pytest.raises(CIMDError, match="returned an error"):
        fetch_metadata(CLIENT_ID)

    assert len(responses.calls) == 1


def test_rejects_redirect_without_reading_body() -> None:
    response = Response()
    response.status_code = 302
    response.headers["Location"] = "/other.json"
    response.raw = MagicMock()
    with patch("sentry.net.http.BlacklistAdapter.send", return_value=response):
        with pytest.raises(CIMDError, match="returned an error"):
            fetch_metadata(CLIENT_ID)
    response.raw.stream.assert_not_called()
    response.raw.read.assert_not_called()
    response.raw.close.assert_called_once()


@responses.activate
def test_rejects_client_id_requests_would_rewrite_before_sending() -> None:
    client_id = CLIENT_ID.replace("/client.json", "/%7Eclient.json")
    responses.get(client_id.replace("%7E", "~"), json=DOCUMENT | {"client_id": client_id})
    with pytest.raises(CIMDError, match="Invalid client ID URL"):
        fetch_metadata(client_id)
    assert len(responses.calls) == 0


@responses.activate
def test_rejects_non_json_response() -> None:
    responses.get(CLIENT_ID, body="<html>Not a client document</html>", content_type="text/html")
    with pytest.raises(CIMDError, match="Invalid client document"):
        fetch_metadata(CLIENT_ID)


@pytest.mark.parametrize("status", [408, 429, 500, 502, 503, 504, 599])
@responses.activate
def test_classifies_transient_http_errors(status: int) -> None:
    responses.get(CLIENT_ID, status=status)

    with pytest.raises(CIMDTransientError):
        fetch_metadata(CLIENT_ID)


@pytest.mark.parametrize("status", [204, 400, 403, 404, 410, 499])
@responses.activate
def test_classifies_terminal_http_errors(status: int) -> None:
    responses.get(CLIENT_ID, status=status)

    with pytest.raises(CIMDError) as exc:
        fetch_metadata(CLIENT_ID)
    assert not isinstance(exc.value, CIMDTransientError)


@pytest.mark.parametrize("streaming", [False, True])
def test_classifies_timeout_as_transient(
    mock_session: MagicMock, response: MagicMock, fetch_metrics: MagicMock, streaming: bool
) -> None:
    if streaming:
        response.iter_content.side_effect = ConnectionError(
            ReadTimeoutError(MagicMock(), CLIENT_ID, "timeout")
        )
    else:
        mock_session.return_value.send.side_effect = Timeout()
    with pytest.raises(CIMDTransientError, match="timed out"):
        fetch_metadata(CLIENT_ID)
    assert fetch_metrics.call_args_list == [
        call("sentry.oauth_cimd.fetch.attempt", 1),
        call("sentry.oauth_cimd.fetch.timeout", 1, attributes={"reason": "network"}),
    ]


@responses.activate
def test_only_counts_local_timeouts(fetch_metrics: MagicMock) -> None:
    responses.get(CLIENT_ID, json=DOCUMENT)
    responses.get(CLIENT_ID, status=408)
    responses.get(CLIENT_ID, body=ConnectionError("connection refused"))

    fetch_metadata(CLIENT_ID)
    for _ in range(2):
        with pytest.raises(CIMDTransientError):
            fetch_metadata(CLIENT_ID)

    assert fetch_metrics.call_args_list == [call("sentry.oauth_cimd.fetch.attempt", 1)] * 3
