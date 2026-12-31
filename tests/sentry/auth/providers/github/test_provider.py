import pytest
import responses

from sentry.auth.exceptions import IdentityNotValid
from sentry.auth.providers.github.client import GitHubApiError
from sentry.auth.providers.github.constants import API_DOMAIN
from sentry.auth.providers.github.provider import GitHubOAuth2Provider
from sentry.models.authidentity import AuthIdentity

ORGS_URL = f"https://{API_DOMAIN}/user/orgs"


def _refresh() -> None:
    provider = GitHubOAuth2Provider(org={"id": 1})
    provider.refresh_identity(AuthIdentity(data={"access_token": "token"}))


@pytest.mark.parametrize("status", [401, 403])
@responses.activate
def test_refresh_identity_rejected(status: int) -> None:
    responses.add(responses.GET, ORGS_URL, status=status, json={})

    with pytest.raises(IdentityNotValid):
        _refresh()


@responses.activate
def test_refresh_identity_not_org_member() -> None:
    responses.add(responses.GET, ORGS_URL, json=[{"id": 2}])

    with pytest.raises(IdentityNotValid):
        _refresh()


@pytest.mark.parametrize("status", [429, 500, 503])
@responses.activate
def test_refresh_identity_github_unavailable(status: int) -> None:
    responses.add(responses.GET, ORGS_URL, status=status, json={})

    with pytest.raises(GitHubApiError):
        _refresh()


@pytest.mark.parametrize(
    ("remaining", "message"),
    [
        ("0", "API rate limit exceeded for user ID 1."),
        ("4999", "You have exceeded a secondary rate limit."),
    ],
)
@responses.activate
def test_refresh_identity_rate_limited_with_403(remaining: str, message: str) -> None:
    responses.add(
        responses.GET,
        ORGS_URL,
        status=403,
        headers={"x-ratelimit-remaining": remaining},
        json={"message": message},
    )

    with pytest.raises(GitHubApiError):
        _refresh()


@responses.activate
def test_refresh_identity_connection_error() -> None:
    # No response is registered, so the request fails to connect.
    with pytest.raises(GitHubApiError):
        _refresh()
