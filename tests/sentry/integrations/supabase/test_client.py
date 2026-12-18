from collections.abc import Iterator
from typing import Any

import pytest
import responses
from django.test import override_settings

from sentry.integrations.supabase.client import SUPABASE
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from tests.sentry.integrations.seer_context.test_base import SUPABASE_SPEC

# Shared OAuth behaviour is tested in tests/sentry/integrations/seer_context/.


@pytest.fixture(autouse=True)
def supabase_settings() -> Iterator[None]:
    with override_settings(**SUPABASE_SPEC.settings):
        yield


def test_endpoints() -> None:
    # The shared tests read URLs from the app, so a wrong URL would only fail here.
    assert SUPABASE.api_url == "https://api.supabase.com/v1"
    assert SUPABASE.authorize_url == "https://api.supabase.com/v1/oauth/authorize"
    assert SUPABASE.token_url == "https://api.supabase.com/v1/oauth/token"
    assert SUPABASE.revoke_url == "https://api.supabase.com/v1/oauth/revoke"
    assert SUPABASE.organizations_url == "https://api.supabase.com/v1/organizations"


@responses.activate
def test_an_organization_listed_twice_is_one_organization() -> None:
    # Supabase grants a single organization, so a repeated listing mustn't look like two.
    organization = SUPABASE_SPEC.organization()
    responses.add(
        responses.GET,
        SUPABASE.organizations_url,
        json=SUPABASE_SPEC.organizations_body(organization, organization),
    )
    assert SUPABASE.fetch_organizations("token") == [
        {"external_id": SUPABASE_SPEC.external_id, "name": "Example"}
    ]


@responses.activate
@pytest.mark.parametrize("status", [200, 201])
def test_accepts_both_documented_token_statuses(status: int) -> None:
    responses.add(
        responses.POST, SUPABASE.token_url, status=status, json=SUPABASE_SPEC.token_response()
    )
    assert SUPABASE.refresh_access_token("refresh-token").access_token.get_secret_value() == (
        "supabase-access-token"
    )


@responses.activate
@pytest.mark.parametrize(
    "scope",
    [
        None,
        [],
        "projects:read",
        "organizations:read projects:read analytics:read database:read",
        " ".join(SUPABASE.scopes) + " projects:write",
        " ".join(SUPABASE.scopes) + " analytics_config:read",
        " ".join(SUPABASE.scopes) + " environment:read",
    ],
)
def test_rejects_incorrect_scopes_when_returned(scope: Any) -> None:
    responses.add(
        responses.POST, SUPABASE.token_url, json=SUPABASE_SPEC.token_response(scope=scope)
    )
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        SUPABASE.refresh_access_token("refresh-token")
    assert str(excinfo.value) == SUPABASE.permissions_error


@responses.activate
@pytest.mark.parametrize("scope", ["analytics:read projects:read organizations:read", "absent"])
def test_accepts_observability_scopes_or_none(scope: str) -> None:
    body = SUPABASE_SPEC.token_response(scope=scope)
    if scope == "absent":
        del body["scope"]
    responses.add(responses.POST, SUPABASE.token_url, json=body)
    assert SUPABASE.refresh_access_token("refresh-token").access_token.get_secret_value() == (
        "supabase-access-token"
    )
