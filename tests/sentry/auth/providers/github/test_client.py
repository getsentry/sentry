from unittest import mock

import pytest
import responses
from responses import matchers

from sentry.auth.providers.github.client import (
    MAX_ORG_PAGES,
    ORGS_PER_PAGE,
    GitHubApiError,
    GitHubClient,
)
from sentry.auth.providers.github.constants import API_DOMAIN


@pytest.fixture
def client() -> GitHubClient:
    return GitHubClient("accessToken")


@responses.activate
def test_request_sends_access_token(client: GitHubClient) -> None:
    responses.add(responses.GET, f"https://{API_DOMAIN}/", json={"status": "SUCCESS"}, status=200)
    client._request("/")

    assert len(responses.calls) == 1
    assert responses.calls[0].request.headers["Authorization"] == "token accessToken"


ORGS_URL = f"https://{API_DOMAIN}/user/orgs"


def _add_orgs_page(org_ids: list[int], page: int, next_url: str | None = None) -> None:
    headers = {"Link": f'<{next_url}>; rel="next"'} if next_url else {}
    responses.add(
        responses.GET,
        ORGS_URL,
        match=[
            matchers.query_param_matcher(
                {"per_page": str(ORGS_PER_PAGE)} | ({"page": str(page)} if page > 1 else {})
            )
        ],
        json=[{"id": org_id, "login": f"org-{org_id}"} for org_id in org_ids],
        headers=headers,
    )


@responses.activate
def test_get_org_list_follows_next_link(client: GitHubClient) -> None:
    _add_orgs_page([1, 2], page=1, next_url=f"{ORGS_URL}?per_page={ORGS_PER_PAGE}&page=2")
    _add_orgs_page([3], page=2)

    assert [o["id"] for o in client.get_org_list()] == [1, 2, 3]
    assert len(responses.calls) == 2
    assert all(c.request.headers["Authorization"] == "token accessToken" for c in responses.calls)


@pytest.mark.parametrize(
    "next_url",
    [
        "https://example.com/user/orgs?page=2",
        f"https://{API_DOMAIN}.example.com/user/orgs?page=2",
        f"http://{API_DOMAIN}/user/orgs?page=2",
    ],
)
@responses.activate
def test_get_org_list_ignores_next_link_to_other_host(client: GitHubClient, next_url: str) -> None:
    _add_orgs_page([1], page=1, next_url=next_url)

    assert [o["id"] for o in client.get_org_list()] == [1]
    assert len(responses.calls) == 1


@pytest.mark.parametrize(
    ("pages_available", "truncated"),
    [(MAX_ORG_PAGES, False), (MAX_ORG_PAGES + 1, True)],
)
@responses.activate
def test_get_org_list_page_limit(
    client: GitHubClient, pages_available: int, truncated: bool
) -> None:
    for page in range(1, pages_available):
        _add_orgs_page(
            [page], page=page, next_url=f"{ORGS_URL}?per_page={ORGS_PER_PAGE}&page={page + 1}"
        )
    _add_orgs_page([pages_available], page=pages_available)

    assert [o["id"] for o in client.get_org_list()] == list(range(1, MAX_ORG_PAGES + 1))
    assert len(responses.calls) == MAX_ORG_PAGES
    assert client.org_list_truncated is truncated


@responses.activate
def test_get_org_list_raises_on_error(client: GitHubClient) -> None:
    responses.add(responses.GET, ORGS_URL, status=401, json={"message": "Bad credentials"})

    with pytest.raises(GitHubApiError) as exc_info:
        client.get_org_list()
    assert exc_info.value.status == 401


@mock.patch.object(GitHubClient, "_request")
def test_get_user(mock_request: mock.MagicMock, client: GitHubClient) -> None:
    client.get_user()
    mock_request.assert_called_once_with("/user")


@mock.patch.object(GitHubClient, "_request")
def test_get_user_emails(mock_request: mock.MagicMock, client: GitHubClient) -> None:
    client.get_user_emails()
    mock_request.assert_called_once_with("/user/emails")


@responses.activate
def test_is_org_member_stops_fetching_once_found(client: GitHubClient) -> None:
    _add_orgs_page([1396951], page=1, next_url=f"{ORGS_URL}?per_page={ORGS_PER_PAGE}&page=2")
    _add_orgs_page([2], page=2)

    assert client.is_org_member(1396951) is True
    assert len(responses.calls) == 1


@responses.activate
def test_is_org_member_not_found_logs(client: GitHubClient) -> None:
    _add_orgs_page([1, 2], page=1, next_url=f"{ORGS_URL}?per_page={ORGS_PER_PAGE}&page=2")
    _add_orgs_page([3], page=2)

    with mock.patch("sentry.auth.providers.github.client.logger") as mock_logger:
        assert client.is_org_member(1396951) is False

    mock_logger.info.assert_called_once_with(
        "auth.github.org_membership_not_found",
        extra={
            "github_org_id": "1396951",
            "orgs_seen": 3,
            "pages_fetched": 2,
            "truncated": False,
        },
    )
