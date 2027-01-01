from collections.abc import Iterator
from typing import Any

import pytest
import requests
import responses
from django.test import override_settings
from responses import matchers

from sentry.integrations.seer_context.oauth import MAX_ORGANIZATIONS
from sentry.integrations.vercelseer.client import VERCEL_SEER
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from tests.sentry.integrations.seer_context.test_base import VERCEL_SEER_SPEC

# Shared OAuth behaviour is tested in tests/sentry/integrations/seer_context/.

PROJECTS_URL = "https://api.vercel.com/v10/projects"


@pytest.fixture(autouse=True)
def vercel_settings() -> Iterator[None]:
    with override_settings(**VERCEL_SEER_SPEC.settings):
        yield


def test_endpoints() -> None:
    # The shared tests read URLs from the app, so a wrong URL would only fail here.
    assert VERCEL_SEER.api_url == "https://api.vercel.com"
    assert VERCEL_SEER.authorize_url == "https://vercel.com/oauth/authorize"
    assert VERCEL_SEER.token_url == "https://api.vercel.com/login/oauth/token"
    assert VERCEL_SEER.revoke_url == "https://api.vercel.com/login/oauth/token/revoke"
    assert VERCEL_SEER.organizations_url == "https://api.vercel.com/v2/teams"


def test_requests_a_refresh_token_and_the_consent_screen() -> None:
    assert VERCEL_SEER.authorize_params() == {
        "scope": "openid offline_access",
        "prompt": "consent",
    }


def test_revokes_with_client_authentication() -> None:
    assert VERCEL_SEER.revoke_request("refresh-token", "app-id", "app-secret") == {
        "data": {"token": "refresh-token"},
        "headers": {"Authorization": "Basic YXBwLWlkOmFwcC1zZWNyZXQ="},
    }


@responses.activate
@pytest.mark.parametrize(
    "scope",
    [
        "openid offline_access",
        "offline_access openid",
        "openid offline_access read:team read:project read:deployment",
    ],
)
def test_accepts_read_only_scopes(scope: str) -> None:
    responses.add(
        responses.POST, VERCEL_SEER.token_url, json=VERCEL_SEER_SPEC.token_response(scope=scope)
    )
    token = VERCEL_SEER.refresh_access_token("refresh-token")
    assert token.access_token.get_secret_value() == "vercelseer-access-token"


@responses.activate
@pytest.mark.parametrize(
    "scope",
    [
        [],
        ["openid", "offline_access"],
        "openid",
        "offline_access read:project",
        "openid offline_access read-write:project",
        "openid offline_access read:project read-write:deployment",
        "openid offline_access manage:web-analytics",
        "openid offline_access use:kms",
        "openid offline_access something-new",
    ],
)
def test_rejects_other_scopes(scope: Any) -> None:
    responses.add(
        responses.POST, VERCEL_SEER.token_url, json=VERCEL_SEER_SPEC.token_response(scope=scope)
    )
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        VERCEL_SEER.refresh_access_token("refresh-token")
    assert str(excinfo.value) == VERCEL_SEER.permissions_error


def mock_teams_page(teams: list[dict[str, Any]], next_page: Any = None, until: Any = None) -> None:
    query = {"limit": "100"} if until is None else {"limit": "100", "until": str(until)}
    responses.add(
        responses.GET,
        VERCEL_SEER.organizations_url,
        json={
            "teams": teams,
            "pagination": {"count": len(teams), "next": next_page, "prev": None},
        },
        match=[matchers.query_param_matcher(query)],
    )


def mock_grant_check(team_id: str, **kwargs: Any) -> None:
    responses.add(
        responses.GET,
        PROJECTS_URL,
        match=[matchers.query_param_matcher({"teamId": team_id, "limit": "1"})],
        **{"json": {}, **kwargs},
    )


def team(suffix: str, **fields: Any) -> dict[str, Any]:
    return {"id": f"team_{suffix}", "slug": suffix, "name": suffix.title(), **fields}


@responses.activate
def test_finds_the_selected_team_on_a_later_page() -> None:
    mock_teams_page([team("unselected"), team("hidden")], next_page=1700000000000)
    # The listing can shift between pages and repeat a team.
    mock_teams_page([team("hidden"), team("selected")], until=1700000000000)
    mock_grant_check("team_unselected", status=403)
    mock_grant_check("team_hidden", status=404)
    mock_grant_check("team_selected")
    assert VERCEL_SEER.fetch_organizations("token") == [
        {"external_id": "team_selected", "name": "Selected"}
    ]
    assert len(responses.calls) == 5


@responses.activate
def test_refuses_a_grant_for_several_teams() -> None:
    mock_teams_page([team("first"), team("second")])
    mock_grant_check("team_first")
    mock_grant_check("team_second")
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        VERCEL_SEER.fetch_organizations("token")
    assert str(excinfo.value) == VERCEL_SEER.multiple_organizations_error


@responses.activate
def test_refuses_a_grant_that_reads_no_team() -> None:
    mock_teams_page([team("first")])
    mock_grant_check("team_first", status=403)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        VERCEL_SEER.fetch_organizations("token")
    assert str(excinfo.value) == VERCEL_SEER.no_granted_organizations_error


@responses.activate
def test_explains_an_empty_list_of_teams() -> None:
    mock_teams_page([])
    with pytest.raises(IntegrationConfigurationError, match="Vercel didn't share a team"):
        VERCEL_SEER.fetch_organizations("access-token")


@responses.activate
@pytest.mark.parametrize(
    ("error", "message"),
    [
        ({"code": "forbidden", "invalidToken": True}, "authorization_error"),
        ({"code": "forbidden"}, "permissions_error"),
    ],
)
def test_tells_an_invalid_token_from_a_missing_permission(
    error: dict[str, Any], message: str
) -> None:
    responses.add(responses.GET, VERCEL_SEER.organizations_url, json={"error": error}, status=403)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        VERCEL_SEER.fetch_organizations("access-token")
    assert str(excinfo.value) == getattr(VERCEL_SEER, message)


@responses.activate
def test_refuses_more_teams_than_it_can_check() -> None:
    mock_teams_page([team(f"t{i}") for i in range(MAX_ORGANIZATIONS)], next_page=1700000000000)
    mock_teams_page([team("onetoomany")], until=1700000000000)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        VERCEL_SEER.fetch_organizations("token")
    assert str(excinfo.value) == VERCEL_SEER.too_many_organizations_error
    assert len(responses.calls) == 2


@responses.activate
def test_names_an_unnamed_team_by_its_slug() -> None:
    mock_teams_page([team("example", name=None)])
    mock_grant_check("team_example")
    assert VERCEL_SEER.fetch_organizations("token") == [
        {"external_id": "team_example", "name": "example"}
    ]


@responses.activate
@pytest.mark.parametrize("next_page", ["1700000000000", 1.5, True])
def test_rejects_malformed_next_page(next_page: Any) -> None:
    mock_teams_page([team("first")], next_page=next_page)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        VERCEL_SEER.fetch_organizations("token")
    assert str(excinfo.value) == VERCEL_SEER.response_error


@responses.activate
@pytest.mark.parametrize(
    "body",
    [
        {"teams": [team("first")]},
        {"teams": [team("first", id="example")], "pagination": {"next": None}},
    ],
    ids=["no-pagination", "not-a-team-id"],
)
def test_rejects_malformed_teams(body: Any) -> None:
    responses.add(responses.GET, VERCEL_SEER.organizations_url, json=body)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        VERCEL_SEER.fetch_organizations("token")
    assert str(excinfo.value) == VERCEL_SEER.response_error


@responses.activate
@pytest.mark.parametrize(
    ("response", "message"),
    [
        ({"status": 401}, "authorization_error"),
        ({"status": 500}, "response_error"),
        ({"json": None, "body": requests.ConnectionError()}, "unreachable_error"),
    ],
    ids=["unauthorized", "server-error", "network-error"],
)
def test_grant_check_errors(response: dict[str, Any], message: str) -> None:
    mock_teams_page([team("first")])
    mock_grant_check("team_first", **response)
    with pytest.raises(IntegrationConfigurationError) as excinfo:
        VERCEL_SEER.fetch_organizations("token")
    assert str(excinfo.value) == getattr(VERCEL_SEER, message)


@pytest.mark.parametrize("metadata", [{}, {"team_id": None}, {"team_id": ""}])
def test_unknown_team_gives_seer_no_team(metadata: dict[str, Any]) -> None:
    assert VERCEL_SEER.granted_organization_names(metadata) == []
