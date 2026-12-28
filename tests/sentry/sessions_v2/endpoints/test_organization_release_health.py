"""The Releases pages' sessions v2 endpoints with their reads mocked: these never touch Snuba."""

from unittest.mock import MagicMock, patch

from django.urls import reverse

from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature

FEATURE = "organizations:sessions-v2"
ENDPOINT = "sentry.sessions_v2.endpoints.organization_release_health"


class OrganizationReleaseHealthV2EndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.url = reverse(
            "sentry-api-0-organization-sessions-v2-release-health",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    @patch(f"{ENDPOINT}.fetch_release_health")
    def test_without_feature(self, fetch: MagicMock) -> None:
        response = self.client.get(self.url, {"release": "app@1.0", "project": self.project.id})
        assert response.status_code == 404
        fetch.assert_not_called()

    @with_feature(FEATURE)
    @patch(f"{ENDPOINT}.fetch_release_health")
    def test_reads_releases(self, fetch: MagicMock) -> None:
        fetch.return_value = [{"release": "app@2.0", "projectId": self.project.id}]

        response = self.client.get(
            self.url,
            {"release": ["app@2.0", "app@1.0"], "project": self.project.id, "statsPeriod": "7d"},
        )

        assert response.status_code == 200, response.data
        assert response.data == fetch.return_value
        params, releases, compare = fetch.call_args[0]
        assert releases == ["app@2.0", "app@1.0"]
        assert compare is True
        assert params.projects == [self.project]

    @with_feature(FEATURE)
    @patch(f"{ENDPOINT}.fetch_release_health", return_value=[])
    def test_compare_off(self, fetch: MagicMock) -> None:
        response = self.client.get(
            self.url, {"release": "app@2.0", "project": self.project.id, "compare": "0"}
        )
        assert response.status_code == 200, response.data
        assert fetch.call_args[0][2] is False

    @with_feature(FEATURE)
    @patch(f"{ENDPOINT}.fetch_release_health")
    def test_needs_a_release(self, fetch: MagicMock) -> None:
        response = self.client.get(self.url, {"project": self.project.id})
        assert response.status_code == 400
        fetch.assert_not_called()


class OrganizationReleaseAdoptionV2EndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.url = reverse(
            "sentry-api-0-organization-sessions-v2-release-adoption",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    @with_feature(FEATURE)
    @patch(f"{ENDPOINT}.fetch_release_adoption")
    def test_series(self, fetch: MagicMock) -> None:
        point = {
            "timestamp": 1000,
            "sessions": 5,
            "users": 3,
            "projectSessions": 20,
            "adoption": 0.25,
        }
        fetch.return_value = [point]

        response = self.client.get(
            self.url,
            {"release": "app@2.0", "project": self.project.id, "statsPeriod": "1d"},
        )

        assert response.status_code == 200, response.data
        assert response.data["series"] == [point]
        params, release, granularity = fetch.call_args[0]
        assert release == "app@2.0"
        assert granularity == response.data["interval"]
        assert granularity >= 1800

    @with_feature(FEATURE)
    @patch(f"{ENDPOINT}.fetch_release_adoption", return_value=[])
    def test_interval(self, fetch: MagicMock) -> None:
        response = self.client.get(
            self.url, {"release": "app@2.0", "project": self.project.id, "interval": "3600"}
        )
        assert response.status_code == 200, response.data
        assert fetch.call_args[0][2] == 3600

    @with_feature(FEATURE)
    @patch(f"{ENDPOINT}.fetch_release_adoption")
    def test_invalid_interval(self, fetch: MagicMock) -> None:
        response = self.client.get(
            self.url, {"release": "app@2.0", "project": self.project.id, "interval": "7"}
        )
        assert response.status_code == 400
        fetch.assert_not_called()
