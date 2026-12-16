from unittest.mock import MagicMock, patch

import pytest
import responses
from requests.exceptions import Timeout

from sentry.api.helpers.oauth_cimd import (
    CIMDError,
    CIMDTransientError,
    fetch_metadata,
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


def test_fetches_bounded_json_without_redirects() -> None:
    response = MagicMock()
    response.status_code = 200
    response.headers = {"Content-Type": "application/json", "Cache-Control": "max-age=60"}
    response.iter_content.return_value = [json.dumps(DOCUMENT).encode()]
    response.__enter__.return_value = response
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", return_value=response) as opener:
        metadata = fetch_metadata(CLIENT_ID)
    assert metadata.cache_control == "max-age=60"
    opener.assert_called_once_with(
        CLIENT_ID,
        method="GET",
        headers={"Accept": "application/json"},
        allow_redirects=False,
        timeout=5,
        stream=True,
    )


def test_fetches_query_bearing_client_id_without_rewriting_it() -> None:
    client_id = f"{CLIENT_ID}?version=2"
    response = MagicMock()
    response.status_code = 200
    response.headers = {"Content-Type": "text/plain"}
    response.iter_content.return_value = [json.dumps(DOCUMENT | {"client_id": client_id}).encode()]
    response.__enter__.return_value = response
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", return_value=response) as opener:
        assert fetch_metadata(client_id).client_id == client_id
        assert opener.call_args.args == (client_id,)
        with pytest.raises(CIMDError, match="Client ID mismatch"):
            fetch_metadata(CLIENT_ID)


def test_rejects_oversized_document() -> None:
    response = MagicMock()
    response.status_code = 200
    response.headers = {"Content-Type": "application/json"}
    response.iter_content.return_value = [b"x" * 65536, b"x"]
    response.__enter__.return_value = response
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", return_value=response):
        with pytest.raises(CIMDError, match="too large"):
            fetch_metadata(CLIENT_ID)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("location", ["/other.json", "https://other.example/client.json"])
@responses.activate
def test_rejects_redirect_without_following_it(status: int, location: str) -> None:
    responses.get(CLIENT_ID, status=status, headers={"Location": location})

    with pytest.raises(CIMDError, match="returned an error"):
        fetch_metadata(CLIENT_ID)

    assert len(responses.calls) == 1


def test_rejects_non_json_response() -> None:
    response = MagicMock()
    response.status_code = 200
    response.headers = {"Content-Type": "text/html"}
    response.iter_content.return_value = [b"<html>Not a client document</html>"]
    response.__enter__.return_value = response
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", return_value=response):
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


def test_classifies_timeout_as_transient() -> None:
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", side_effect=Timeout):
        with pytest.raises(CIMDTransientError):
            fetch_metadata(CLIENT_ID)
