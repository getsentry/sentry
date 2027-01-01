import meteorjson as orjson
import pytest
import requests
import responses

from sentry.exceptions import RestrictedIPAddress
from sentry.integrations.cloudflare.client import (
    CLOUDFLARE_ERROR_MESSAGE,
    CLOUDFLARE_INVALID_ACCOUNT_ID_MESSAGE,
    CLOUDFLARE_INVALID_TOKEN_MESSAGE,
    CLOUDFLARE_MISSING_TELEMETRY_PERMISSION_MESSAGE,
    CLOUDFLARE_MISSING_WORKERS_PERMISSION_MESSAGE,
    CLOUDFLARE_UNREACHABLE_MESSAGE,
    normalize_account_id,
    validate_cloudflare_connection,
)
from sentry.shared_integrations.exceptions import IntegrationConfigurationError

ACCOUNT_ID = "0123456789abcdef0123456789abcdef"
TOKEN = "cfat_token"
ACCOUNT_URL = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}"
VERIFY_URL = f"{ACCOUNT_URL}/tokens/verify"
KEYS_URL = f"{ACCOUNT_URL}/workers/observability/telemetry/keys"
WORKERS_URL = f"{ACCOUNT_URL}/workers/workers"
AUTHENTICATION_ERROR = {
    "success": False,
    "errors": [{"code": 10000, "message": "Authentication error"}],
    "messages": [],
    "result": None,
}


def mock_cloudflare(*, token_status: str = "active") -> None:
    responses.add(
        responses.GET,
        VERIFY_URL,
        json={"success": True, "result": {"id": "token-id", "status": token_status}},
    )
    responses.add(responses.POST, KEYS_URL, json={"success": True, "result": []})
    responses.add(responses.GET, WORKERS_URL, json={"success": True, "result": []})


def validation_error() -> str:
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        validate_cloudflare_connection(ACCOUNT_ID, TOKEN)
    return str(excinfo.value)


class TestNormalizeAccountId:
    @pytest.mark.parametrize("account_id", [ACCOUNT_ID, f"  {ACCOUNT_ID.upper()}\n"])
    def test_returns_lowercase_account_id(self, account_id: str) -> None:
        assert normalize_account_id(account_id) == ACCOUNT_ID

    @pytest.mark.parametrize(
        "account_id",
        [
            "",
            ACCOUNT_ID[:-1],
            f"{ACCOUNT_ID}0",
            f"{ACCOUNT_ID[:-1]}g",
            f"{ACCOUNT_ID[:-3]}/..",
            f"{ACCOUNT_ID[:-1]}?",
            f"{ACCOUNT_ID[:-1]}٣",
            f"https://dash.cloudflare.com/{ACCOUNT_ID}",
        ],
    )
    def test_raises_for_anything_else(self, account_id: str) -> None:
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            normalize_account_id(account_id)

        assert str(excinfo.value) == CLOUDFLARE_INVALID_ACCOUNT_ID_MESSAGE


class TestValidateCloudflareConnection:
    @responses.activate
    def test_checks_token_then_each_kind_of_access(self) -> None:
        mock_cloudflare()

        validate_cloudflare_connection(ACCOUNT_ID, TOKEN)

        assert [(call.request.method, call.request.url) for call in responses.calls] == [
            ("GET", VERIFY_URL),
            ("POST", KEYS_URL),
            ("GET", f"{WORKERS_URL}?per_page=1"),
        ]
        assert orjson.loads(responses.calls[1].request.body) == {"limit": 1}
        for call in responses.calls:
            assert call.request.headers["Authorization"] == f"Bearer {TOKEN}"

    # Cloudflare answers 401 to an unknown token and 400 to one that isn't in its format.
    @pytest.mark.parametrize("status", [400, 401, 403, 404])
    @responses.activate
    def test_rejected_token_or_wrong_account(self, status: int) -> None:
        responses.add(responses.GET, VERIFY_URL, status=status, json=AUTHENTICATION_ERROR)

        assert validation_error() == CLOUDFLARE_INVALID_TOKEN_MESSAGE
        assert len(responses.calls) == 1

    @pytest.mark.parametrize("token_status", ["disabled", "expired"])
    @responses.activate
    def test_inactive_token(self, token_status: str) -> None:
        mock_cloudflare(token_status=token_status)

        assert validation_error() == CLOUDFLARE_INVALID_TOKEN_MESSAGE
        assert len(responses.calls) == 1

    @pytest.mark.parametrize("token", ["", "two tokens", "cfat_\r\nHost: example.com", "cfat_é"])
    @responses.activate
    def test_token_that_cannot_be_a_header(self, token: str) -> None:
        with pytest.raises(IntegrationConfigurationError) as excinfo:
            validate_cloudflare_connection(ACCOUNT_ID, token)

        assert str(excinfo.value) == CLOUDFLARE_INVALID_TOKEN_MESSAGE
        assert len(responses.calls) == 0

    @pytest.mark.parametrize("status", [401, 403])
    @pytest.mark.parametrize(
        ("method", "url", "message"),
        [
            (responses.POST, KEYS_URL, CLOUDFLARE_MISSING_TELEMETRY_PERMISSION_MESSAGE),
            (responses.GET, WORKERS_URL, CLOUDFLARE_MISSING_WORKERS_PERMISSION_MESSAGE),
        ],
    )
    @responses.activate
    def test_missing_permission(self, method: str, url: str, message: str, status: int) -> None:
        mock_cloudflare()
        responses.replace(method, url, status=status, json=AUTHENTICATION_ERROR)

        assert validation_error() == message

    @pytest.mark.parametrize("error", [requests.ConnectionError("boom"), RestrictedIPAddress("no")])
    @responses.activate
    def test_unreachable(self, error: Exception) -> None:
        responses.add(responses.GET, VERIFY_URL, body=error)

        assert validation_error() == CLOUDFLARE_UNREACHABLE_MESSAGE

    @pytest.mark.parametrize(
        ("status", "body"),
        [
            (302, "{}"),
            (429, "{}"),
            (500, "{}"),
            (200, "<html>"),
            (200, "[]"),
            (200, '{"success": false}'),
        ],
    )
    @responses.activate
    def test_unexpected_response(self, status: int, body: str) -> None:
        responses.add(responses.GET, VERIFY_URL, status=status, body=body)

        assert validation_error() == CLOUDFLARE_ERROR_MESSAGE
