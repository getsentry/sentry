"""The live sessions endpoint with its read mocked: these never touch Snuba or ClickHouse."""

from unittest.mock import MagicMock, patch

from django.urls import reverse

from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature

FEATURE = "organizations:sessions-v2"
LIVE = "sentry.sessions_v2.endpoints.organization_sessions.fetch_live_sessions"


class OrganizationLiveSessionsEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.project  # noqa: B018  the org needs a project to have something to read

    def url(self) -> str:
        return reverse(
            "sentry-api-0-organization-live-sessions",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def test_without_feature(self) -> None:
        assert self.client.get(self.url()).status_code == 404

    @with_feature(FEATURE)
    @patch(LIVE)
    def test_live(self, fetch: MagicMock) -> None:
        fetch.return_value = {"activeSessions": 3}

        response = self.client.get(
            self.url(), {"query": "release:1.0", "window": "15", "statsPeriod": "14d"}
        )

        assert response.status_code == 200, response.data
        assert response.data == {"activeSessions": 3}
        params, _now = fetch.call_args[0]
        assert params.projects == [self.project]
        assert fetch.call_args.kwargs == {"window_minutes": 15, "query": "release:1.0"}

    @with_feature(FEATURE)
    @patch(LIVE)
    def test_default_window(self, fetch: MagicMock) -> None:
        fetch.return_value = {}

        assert self.client.get(self.url()).status_code == 200
        assert fetch.call_args.kwargs["window_minutes"] == 5

    @with_feature(FEATURE)
    @patch(LIVE)
    def test_invalid_window(self, fetch: MagicMock) -> None:
        response = self.client.get(self.url(), {"window": "7"})

        assert response.status_code == 400
        fetch.assert_not_called()
