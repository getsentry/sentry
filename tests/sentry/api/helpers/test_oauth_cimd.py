from unittest.mock import MagicMock, patch

import pytest
from requests.exceptions import Timeout

from sentry.api.helpers.oauth_cimd import (
    CIMDClientIdMismatch,
    CIMDError,
    CIMDTransientError,
    fetch_metadata,
    get_cimd_application,
    get_metadata,
    metadata_cache_ttl,
    validate_client_id_url,
    validate_metadata,
)
from sentry.models.apiapplication import ApiApplicationStatus
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import control_silo_test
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
        "https://client.example.com/" + "a" * 512,
        "https://cliënt.example.com/client.json",
    ],
)
def test_rejects_invalid_client_id_urls(url: str) -> None:
    with pytest.raises(CIMDError):
        validate_client_id_url(url)


def test_validates_public_client_document() -> None:
    metadata = validate_metadata(CLIENT_ID, DOCUMENT)
    assert metadata.client_id == CLIENT_ID
    assert metadata.client_name == "Example client"
    assert metadata.redirect_uris == ("https://client.example.com/callback",)


@pytest.mark.parametrize(
    "change",
    [
        {"client_id": "https://other.example.com/client.json"},
        {"redirect_uris": []},
        {"redirect_uris": ["http://other.example.com/callback"]},
        {"token_endpoint_auth_method": "client_secret_basic"},
        {"token_endpoint_auth_methods_supported": ["none", "client_secret_basic"]},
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


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, 60),
        ("max-age=300", 300),
        ("public, max-age=99999", 3600),
        ("max-age=0", 60),
        ("no-store, max-age=300", None),
        ("no-cache", None),
    ],
)
def test_metadata_cache_ttl(header: str | None, expected: int | None) -> None:
    assert metadata_cache_ttl(header) == expected


def test_metadata_cache_reuses_valid_entry() -> None:
    metadata = validate_metadata(CLIENT_ID, DOCUMENT, "max-age=300")
    with (
        patch("sentry.api.helpers.oauth_cimd.cache") as cache,
        patch("sentry.api.helpers.oauth_cimd.fetch_metadata", return_value=metadata) as fetch,
    ):
        cache.get.side_effect = [None, metadata]
        assert get_metadata(CLIENT_ID) == metadata
        assert get_metadata(CLIENT_ID) == metadata
    fetch.assert_called_once_with(CLIENT_ID)
    assert cache.set.call_args.kwargs["timeout"] == 300


def test_metadata_cache_does_not_store_failure() -> None:
    with (
        patch("sentry.api.helpers.oauth_cimd.cache") as cache,
        patch("sentry.api.helpers.oauth_cimd.fetch_metadata", side_effect=CIMDTransientError),
    ):
        cache.get.return_value = None
        with pytest.raises(CIMDTransientError):
            get_metadata(CLIENT_ID)
    cache.set.assert_not_called()


@control_silo_test
class CIMDApplicationTest(TestCase):
    def test_creates_public_application_with_stable_internal_id(self) -> None:
        metadata = validate_metadata(CLIENT_ID, DOCUMENT)
        with patch("sentry.api.helpers.oauth_cimd.get_metadata", return_value=metadata):
            application = get_cimd_application(CLIENT_ID)
        assert application.client_id != CLIENT_ID
        assert len(application.client_id) == 64
        assert application.oauth_client_id == CLIENT_ID
        assert application.is_public
        assert application.version == 1

    def test_refreshes_metadata_on_existing_application(self) -> None:
        original = validate_metadata(CLIENT_ID, DOCUMENT)
        updated = validate_metadata(
            CLIENT_ID,
            DOCUMENT
            | {
                "client_name": "Renamed client",
                "redirect_uris": ["https://client.example.com/new"],
            },
        )
        with patch("sentry.api.helpers.oauth_cimd.get_metadata", side_effect=[original, updated]):
            application = get_cimd_application(CLIENT_ID)
            same_application = get_cimd_application(CLIENT_ID)
        assert same_application.id == application.id
        assert same_application.name == "Renamed client"
        assert same_application.get_redirect_uris() == ["https://client.example.com/new"]

    def test_client_id_mismatch_disables_refresh(self) -> None:
        application = self.create_api_application(
            cimd_url=CLIENT_ID,
            redirect_uris="https://client.example.com/callback",
            client_secret=None,
        )
        with patch("sentry.api.helpers.oauth_cimd.get_metadata", side_effect=CIMDClientIdMismatch):
            with pytest.raises(CIMDClientIdMismatch):
                get_cimd_application(CLIENT_ID)
        application.refresh_from_db()
        assert application.status == ApiApplicationStatus.inactive

    def test_transient_failure_preserves_existing_client(self) -> None:
        application = self.create_api_application(
            cimd_url=CLIENT_ID,
            redirect_uris="https://client.example.com/callback",
            client_secret=None,
        )
        with patch("sentry.api.helpers.oauth_cimd.get_metadata", side_effect=CIMDTransientError):
            with pytest.raises(CIMDTransientError):
                get_cimd_application(CLIENT_ID)
        application.refresh_from_db()
        assert application.status == ApiApplicationStatus.active
