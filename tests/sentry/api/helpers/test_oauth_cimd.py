from unittest.mock import MagicMock, patch

import pytest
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
        "https://client.example.com/client.json?next=1",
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
    validate_client_id_url(prefix + "a" * (255 - len(prefix)))
    with pytest.raises(CIMDError, match="Invalid client ID URL"):
        validate_client_id_url(prefix + "a" * (256 - len(prefix)))


def test_validates_public_client_document() -> None:
    metadata = validate_metadata(CLIENT_ID, DOCUMENT)
    assert metadata.client_id == CLIENT_ID
    assert metadata.client_name == "Example client"
    assert metadata.redirect_uris == ("https://client.example.com/callback",)


def test_accepts_document_without_client_name() -> None:
    document = DOCUMENT.copy()
    del document["client_name"]
    assert validate_metadata(CLIENT_ID, document).client_name == ""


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


@pytest.mark.parametrize(
    "change",
    [
        {"client_id": "https://other.example.com/client.json"},
        {"client_name": None},
        {"client_name": ""},
        {"client_name": "a" * 65},
        {"redirect_uris": ["https://client.example.com/" + "a" * 256]},
        {"redirect_uris": []},
        {"redirect_uris": ["http://other.example.com/callback"]},
        {"token_endpoint_auth_method": "client_secret_basic"},
        {"token_endpoint_auth_methods_supported": ["none", "client_secret_basic"]},
        {"token_endpoint_auth_methods_supported": ["private_key_jwt"]},
        {"jwks": {}, "jwks_uri": "https://client.example.com/jwks.json"},
        {"client_secret": "secret"},
        {"grant_types": ["client_credentials"]},
        {"response_types": ["token"]},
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


def test_rejects_oversized_document() -> None:
    response = MagicMock()
    response.status_code = 200
    response.headers = {"Content-Type": "application/json"}
    response.iter_content.return_value = [b"x" * 65536, b"x"]
    response.__enter__.return_value = response
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", return_value=response):
        with pytest.raises(CIMDError, match="too large"):
            fetch_metadata(CLIENT_ID)


def test_rejects_redirect_response() -> None:
    response = MagicMock()
    response.status_code = 302
    response.headers = {"Location": "https://other.example/client.json"}
    response.__enter__.return_value = response
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", return_value=response):
        with pytest.raises(CIMDError, match="returned an error"):
            fetch_metadata(CLIENT_ID)


def test_rejects_non_json_response() -> None:
    response = MagicMock()
    response.status_code = 200
    response.headers = {"Content-Type": "text/html"}
    response.__enter__.return_value = response
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", return_value=response):
        with pytest.raises(CIMDError, match="not JSON"):
            fetch_metadata(CLIENT_ID)


def test_classifies_timeout_as_transient() -> None:
    with patch("sentry.api.helpers.oauth_cimd.safe_urlopen", side_effect=Timeout):
        with pytest.raises(CIMDTransientError):
            fetch_metadata(CLIENT_ID)
