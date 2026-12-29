import re
from collections.abc import Iterator
from typing import Any

import pytest
import requests
import responses
from django.test import override_settings
from responses import matchers

from sentry.integrations.planetscale.client import PLANETSCALE
from sentry.integrations.seer_context.oauth import MAX_ORGANIZATIONS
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


def mock_organizations(*names: str) -> None:
    responses.add(
        responses.GET,
        PLANETSCALE.organizations_url,
        json={"data": [{"id": f"{name}-id", "name": name} for name in names]},
    )


@responses.activate
def test_keeps_only_organizations_the_grant_can_read() -> None:
    # The organization list includes ones not selected on the consent screen.
    mock_organizations("selected", "unselected", "hidden")
    responses.add(responses.GET, f"{PLANETSCALE.organizations_url}/selected/databases", json={})
    responses.add(
        responses.GET, f"{PLANETSCALE.organizations_url}/unselected/databases", status=403
    )
    responses.add(responses.GET, f"{PLANETSCALE.organizations_url}/hidden/databases", status=404)
    assert PLANETSCALE.fetch_organizations("token") == [
        {"external_id": "selected-id", "name": "selected"}
    ]
    assert responses.calls[1].request.params == {"per_page": "1"}


def mock_organization_page(page: int, names: list[str], next_page: Any) -> None:
    query = {"per_page": "100"} if page == 1 else {"page": str(page), "per_page": "100"}
    responses.add(
        responses.GET,
        PLANETSCALE.organizations_url,
        json={
            "type": "list",
            "current_page": page,
            "next_page": next_page,
            "data": [{"id": f"{name}-id", "name": name} for name in names],
        },
        match=[matchers.query_param_matcher(query)],
    )


@responses.activate
def test_reads_every_page_of_organizations() -> None:
    mock_organization_page(1, ["first", "unselected"], next_page=2)
    # The listing can shift between pages and repeat an organization.
    mock_organization_page(2, ["unselected", "second"], next_page=None)
    for name in ("first", "second"):
        responses.add(responses.GET, f"{PLANETSCALE.organizations_url}/{name}/databases", json={})
    responses.add(
        responses.GET, f"{PLANETSCALE.organizations_url}/unselected/databases", status=403
    )
    assert PLANETSCALE.fetch_organizations("token") == [
        {"external_id": "first-id", "name": "first"},
        {"external_id": "second-id", "name": "second"},
    ]
    assert len(responses.calls) == 5


@responses.activate
def test_checks_as_many_organizations_as_the_limit() -> None:
    names = [f"org-{i}" for i in range(MAX_ORGANIZATIONS)]
    mock_organization_page(1, names, next_page=None)
    responses.add(
        responses.GET,
        re.compile(rf"{re.escape(PLANETSCALE.organizations_url)}/org-\d+/databases"),
        json={},
    )
    assert [o["name"] for o in PLANETSCALE.fetch_organizations("token")] == names
    assert len(responses.calls) == 1 + MAX_ORGANIZATIONS


@responses.activate
def test_refuses_more_organizations_than_it_can_check() -> None:
    mock_organization_page(1, [f"org-{i}" for i in range(MAX_ORGANIZATIONS)], next_page=2)
    mock_organization_page(2, ["one-too-many"], next_page=3)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.fetch_organizations("token")
    assert str(excinfo.value) == PLANETSCALE.too_many_organizations_error
    # No organization is checked, and no page past the limit is read.
    assert len(responses.calls) == 2


@responses.activate
def test_an_empty_page_ends_the_listing() -> None:
    mock_organization_page(1, ["first"], next_page=2)
    # A provider could keep naming a next page after the last one.
    mock_organization_page(2, [], next_page=3)
    responses.add(responses.GET, f"{PLANETSCALE.organizations_url}/first/databases", json={})
    assert PLANETSCALE.fetch_organizations("token") == [
        {"external_id": "first-id", "name": "first"}
    ]
    assert len(responses.calls) == 3


@responses.activate
@pytest.mark.parametrize("next_page", ["2", 2.0, True])
def test_rejects_malformed_next_page(next_page: Any) -> None:
    mock_organization_page(1, ["first"], next_page=next_page)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.fetch_organizations("token")
    assert str(excinfo.value) == PLANETSCALE.response_error


@responses.activate
@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "authorization_error"), (500, "response_error")],
)
def test_grant_check_errors(status: int, message: str) -> None:
    mock_organizations("selected")
    responses.add(
        responses.GET, f"{PLANETSCALE.organizations_url}/selected/databases", status=status
    )
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.fetch_organizations("token")
    assert str(excinfo.value) == getattr(PLANETSCALE, message)


@responses.activate
def test_grant_check_network_error() -> None:
    mock_organizations("selected")
    responses.add(
        responses.GET,
        f"{PLANETSCALE.organizations_url}/selected/databases",
        body=requests.ConnectionError(),
    )
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        PLANETSCALE.fetch_organizations("token")
    assert str(excinfo.value) == PLANETSCALE.unreachable_error


def test_organization_names_for_seer() -> None:
    assert PLANETSCALE.granted_organization_names({"organization_names": ["a", "b"]}) == ["a", "b"]
    assert PLANETSCALE.granted_organization_names({"organization_name": "a"}) == ["a"]
    assert PLANETSCALE.granted_organization_names({}) == []
