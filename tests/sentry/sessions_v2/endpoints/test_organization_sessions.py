"""The sessions v2 endpoints with their reads mocked: these never touch Snuba or ClickHouse.

test_organization_sessions_snuba.py runs the same endpoints against Snuba.
"""

from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.urls import reverse
from django.utils import timezone

from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature

FEATURE = "organizations:sessions-v2"
QUERY = "sentry.sessions_v2.endpoints.organization_sessions"


def session_row(session_id: str, **overrides: Any) -> dict[str, Any]:
    return {"sessionId": session_id, "status": "exited", **overrides}


class OrganizationSessionsV2EndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.project  # noqa: B018  the org needs a project to have something to read

    def url(self) -> str:
        return reverse(
            "sentry-api-0-organization-sessions-v2",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def test_without_feature(self) -> None:
        response = self.client.get(self.url())
        assert response.status_code == 404

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_sessions")
    @patch(f"{QUERY}.fetch_session_ids")
    def test_list(self, fetch_ids: MagicMock, fetch_sessions: MagicMock) -> None:
        ids = [str(uuid4()), str(uuid4())]
        fetch_ids.return_value = ids
        fetch_sessions.return_value = [session_row(session_id) for session_id in ids]

        response = self.client.get(
            self.url(),
            {"query": "flags.new_checkout:true", "sort": "-errors", "flag": "beta"},
        )

        assert response.status_code == 200, response.data
        assert [row["sessionId"] for row in response.data] == ids
        params, query, sort, offset, limit = fetch_ids.call_args[0]
        assert (query, sort, offset, limit) == ("flags.new_checkout:true", "-errors", 0, 26)
        assert params.projects == [self.project]
        assert fetch_sessions.call_args[0][1] == ids
        assert fetch_sessions.call_args[0][2] == ["beta", "new_checkout"]

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_sessions", return_value=[])
    @patch(f"{QUERY}.fetch_session_ids", return_value=[])
    def test_defaults(self, fetch_ids: MagicMock, fetch_sessions: MagicMock) -> None:
        response = self.client.get(self.url())
        assert response.status_code == 200, response.data
        assert response.data == []
        _, query, sort, _, _ = fetch_ids.call_args[0]
        assert (query, sort) == ("", "-started")

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_sessions", return_value=[])
    @patch(f"{QUERY}.fetch_session_ids", return_value=[])
    def test_range_is_clamped_to_retention(
        self, fetch_ids: MagicMock, fetch_sessions: MagicMock
    ) -> None:
        response = self.client.get(self.url(), {"statsPeriod": "90d"})
        assert response.status_code == 200, response.data
        params = fetch_ids.call_args[0][0]
        assert params.start >= timezone.now() - timedelta(days=30, minutes=1)

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_session_ids")
    def test_invalid_sort(self, fetch_ids: MagicMock) -> None:
        response = self.client.get(self.url(), {"sort": "nope"})
        assert response.status_code == 400
        fetch_ids.assert_not_called()

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_session_ids")
    def test_no_projects(self, fetch_ids: MagicMock) -> None:
        other = self.create_organization(owner=self.user)
        response = self.client.get(
            reverse(
                "sentry-api-0-organization-sessions-v2",
                kwargs={"organization_id_or_slug": other.slug},
            )
        )
        assert response.status_code == 200, response.data
        assert response.data == []
        fetch_ids.assert_not_called()


class OrganizationUserSessionsEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.project  # noqa: B018

    def url(self, user_id: str) -> str:
        return reverse(
            "sentry-api-0-organization-user-sessions",
            kwargs={"organization_id_or_slug": self.organization.slug, "user_id": user_id},
        )

    def test_without_feature(self) -> None:
        response = self.client.get(self.url("cust-1"))
        assert response.status_code == 404

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_sessions", return_value=[])
    @patch(f"{QUERY}.fetch_session_ids", return_value=[])
    def test_scopes_to_user(self, fetch_ids: MagicMock, fetch_sessions: MagicMock) -> None:
        response = self.client.get(self.url("a*"), {"query": "session.status:crashed"})
        assert response.status_code == 200, response.data
        query = fetch_ids.call_args[0][1]
        # The user id is matched exactly: `*` is no wildcard.
        assert query == 'user.id:"a\\*" session.status:crashed'


class OrganizationSessionTelemetryEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.project  # noqa: B018

    def url(self, session_id: str) -> str:
        return reverse(
            "sentry-api-0-organization-session-telemetry",
            kwargs={"organization_id_or_slug": self.organization.slug, "session_id": session_id},
        )

    def telemetry(self, session_id: str, **overrides: Any) -> dict[str, Any]:
        return {
            "sessionId": session_id,
            "items": [{"kind": "session"}],
            "counts": {"session": 1},
            "traceIds": [],
            "conversationIds": [],
            "replayIds": [],
            "issueIds": [],
            "truncated": False,
            **overrides,
        }

    def test_without_feature(self) -> None:
        response = self.client.get(self.url(str(uuid4())))
        assert response.status_code == 404

    @with_feature(FEATURE)
    def test_not_a_uuid(self) -> None:
        response = self.client.get(self.url("not-a-uuid"))
        assert response.status_code == 400

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_session_telemetry")
    def test_returns_telemetry(self, fetch: MagicMock) -> None:
        session_id = str(uuid4())
        fetch.return_value = self.telemetry(session_id)

        response = self.client.get(
            self.url(session_id.replace("-", "")),
            {"kind": ["log", "error"], "limit": "50", "attributes": "1"},
        )

        assert response.status_code == 200, response.data
        assert response.data == self.telemetry(session_id)
        args, kwargs = fetch.call_args
        assert args[1] == session_id
        assert kwargs == {"kinds": ["log", "error"], "limit": 50, "include_attributes": True}

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_session_telemetry")
    def test_defaults(self, fetch: MagicMock) -> None:
        session_id = str(uuid4())
        fetch.return_value = self.telemetry(session_id)
        response = self.client.get(self.url(session_id))
        assert response.status_code == 200, response.data
        kwargs = fetch.call_args.kwargs
        assert kwargs["kinds"] == [
            "session",
            "span",
            "log",
            "metric",
            "error",
            "classifier",
            "enrichment",
        ]
        assert kwargs["limit"] == 1000
        assert kwargs["include_attributes"] is False

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_session_telemetry")
    def test_unknown_session(self, fetch: MagicMock) -> None:
        session_id = str(uuid4())
        fetch.return_value = self.telemetry(session_id, items=[], counts={"session": 0})
        response = self.client.get(self.url(session_id))
        assert response.status_code == 404

    @with_feature(FEATURE)
    @patch(f"{QUERY}.fetch_session_telemetry")
    def test_invalid_params(self, fetch: MagicMock) -> None:
        session_id = str(uuid4())
        assert self.client.get(self.url(session_id), {"kind": "nope"}).status_code == 400
        assert self.client.get(self.url(session_id), {"limit": "0"}).status_code == 400
        assert self.client.get(self.url(session_id), {"limit": "9999"}).status_code == 400
        fetch.assert_not_called()
