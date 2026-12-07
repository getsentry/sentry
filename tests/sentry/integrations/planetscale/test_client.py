from collections.abc import Iterator
from typing import Any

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
        None,
        [],
        "read_databases",
        " ".join(PLANETSCALE.scopes) + " write_databases",
        " ".join(PLANETSCALE.scopes) + " organization:manage_passwords",
        " ".join(PLANETSCALE.scopes) + " read_members",
        " ".join(PLANETSCALE.scopes) + " read_deploy_requests",
    ],
)
def test_rejects_incorrect_scopes(scope: Any) -> None:
    body = PLANETSCALE_SPEC.token_response(scope=scope)
    if scope is None:
        del body["scope"]
    responses.add(responses.POST, PLANETSCALE.token_url, json=body)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.refresh_access_token("refresh-token")
    assert str(excinfo.value) == PLANETSCALE.permissions_error


@responses.activate
def test_accepts_level_prefixed_scopes_and_observed_lifetime() -> None:
    responses.add(
        responses.POST,
        PLANETSCALE.token_url,
        json=PLANETSCALE_SPEC.token_response(
            expires_in=2629746,
            scope=" ".join(f"organization:{scope}" for scope in PLANETSCALE.scopes),
        ),
    )
    assert PLANETSCALE.refresh_access_token("refresh-token").access_token.get_secret_value() == (
        "planetscale-access-token"
    )
