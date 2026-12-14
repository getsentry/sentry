from collections.abc import Iterator
from typing import Any
from unittest import mock

import pytest
import responses
from django.test import override_settings

from sentry.integrations.planetscale.client import PLANETSCALE
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from tests.sentry.integrations.seer_context.test_base import PLANETSCALE_SPEC

# Shared OAuth behaviour is tested in tests/sentry/integrations/seer_context/.


@pytest.fixture(autouse=True)
def planetscale_settings() -> Iterator[None]:
    with override_settings(**PLANETSCALE_SPEC.settings):
        yield


def test_endpoints() -> None:
    # The shared tests read URLs from the app, so a wrong URL would only fail here.
    assert PLANETSCALE.api_url == "https://api.planetscale.com/v1"
    assert PLANETSCALE.authorize_url == "https://app.planetscale.com/oauth/authorize"
    assert PLANETSCALE.token_url == "https://auth.planetscale.com/oauth/token"
    assert PLANETSCALE.revoke_url == "https://auth.planetscale.com/oauth/revoke"
    assert PLANETSCALE.organizations_url == "https://api.planetscale.com/v1/organizations"


@responses.activate
@pytest.mark.parametrize(
    "scope",
    [
        [],
        "read_databases",
        " ".join(PLANETSCALE.scopes) + " write_databases",
        " ".join(PLANETSCALE.scopes) + " organization:manage_passwords",
        " ".join(PLANETSCALE.scopes) + " organization:write_databases",
        "user:read_organizations organization:read_databases organization:read_branches "
        "organization:write_insights_agents",
        " ".join(PLANETSCALE.scopes) + " read_members",
        " ".join(PLANETSCALE.scopes) + " read_deploy_requests",
    ],
)
def test_rejects_incorrect_scopes(scope: Any) -> None:
    responses.add(
        responses.POST, PLANETSCALE.token_url, json=PLANETSCALE_SPEC.token_response(scope=scope)
    )
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.refresh_access_token("refresh-token")
    assert str(excinfo.value) == PLANETSCALE.permissions_error


@responses.activate
@mock.patch("sentry.integrations.seer_context.oauth.logger")
def test_unexpected_scope_is_logged_for_the_operator(logger: mock.MagicMock) -> None:
    # The person connecting can't fix Sentry's OAuth app, so the fix goes to the log.
    granted = " ".join(PLANETSCALE.scopes) + " read_deploy_requests"
    responses.add(
        responses.POST, PLANETSCALE.token_url, json=PLANETSCALE_SPEC.token_response(scope=granted)
    )
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.exchange_authorization_code(
            "authorization-code", "https://example.com/extensions/planetscale/setup/", "verifier"
        )
    assert "OAuth app settings" not in str(excinfo.value)
    logger.warning.assert_called_once()
    message, extra = logger.warning.call_args.args[0], logger.warning.call_args.kwargs["extra"]
    assert message == "seer_context.oauth.unexpected_scope"
    assert extra["provider"] == "planetscale"
    assert extra["granted_scope"] == granted
    assert extra["expected_scopes"] == list(PLANETSCALE.scopes)
    assert "read_insights" in extra["fix"]


@responses.activate
def test_code_exchange_rejects_missing_scope() -> None:
    # Refresh responses have no scope, so the code exchange is where the grant is checked.
    body = PLANETSCALE_SPEC.token_response()
    del body["scope"]
    responses.add(responses.POST, PLANETSCALE.token_url, json=body)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.exchange_authorization_code(
            "authorization-code", "https://example.com/extensions/planetscale/setup/", "verifier"
        )
    assert str(excinfo.value) == PLANETSCALE.permissions_error


@responses.activate
@pytest.mark.parametrize(
    "scope",
    [
        " ".join(PLANETSCALE.scopes),
        "user:read_organizations organization:read_databases organization:read_branches "
        "organization:read_insights",
    ],
    ids=["unprefixed", "level-prefixed"],
)
def test_accepts_exact_scopes(scope: str) -> None:
    responses.add(
        responses.POST, PLANETSCALE.token_url, json=PLANETSCALE_SPEC.token_response(scope=scope)
    )
    assert PLANETSCALE.refresh_access_token("refresh-token").access_token.get_secret_value() == (
        "planetscale-access-token"
    )


@responses.activate
@pytest.mark.parametrize(
    "expires_in",
    # 2629746 is the lifetime PlanetScale issues; 2678400 is 31 days.
    [2629746, 2678400],
)
def test_accepts_token_lifetimes_up_to_31_days(expires_in: int) -> None:
    responses.add(
        responses.POST,
        PLANETSCALE.token_url,
        json=PLANETSCALE_SPEC.token_response(expires_in=expires_in),
    )
    assert PLANETSCALE.refresh_access_token("refresh-token").access_token.get_secret_value() == (
        "planetscale-access-token"
    )


@responses.activate
def test_rejects_token_lifetime_over_31_days() -> None:
    responses.add(
        responses.POST,
        PLANETSCALE.token_url,
        json=PLANETSCALE_SPEC.token_response(expires_in=2678401),
    )
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.refresh_access_token("refresh-token")
    assert str(excinfo.value) == PLANETSCALE.response_error
