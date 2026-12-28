"""Release health returning EAP with organizations:sessions-v2, with Snuba mocked."""

from typing import Any
from unittest.mock import MagicMock, patch

from django.urls import reverse

from sentry.testutils.cases import APITestCase

ROLLOUT = "sentry.release_health.eap_sessions_rollout"
ENDPOINT = "sentry.releases.endpoints.organization_release_health_data"


def eap_result(groups: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "start": "2026-12-20T00:00:00Z",
        "end": "2026-12-21T00:00:00Z",
        "intervals": ["2026-12-20T00:00:00Z"],
        "groups": groups,
        "query": "",
    }


class OrganizationReleaseHealthDataEapTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.url = reverse(
            "sentry-api-0-organization-metrics-data",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        self.params = {
            "project": [self.project.id],
            "field": ["session.crash_free_rate", "session.all"],
            "groupBy": "flags.new_checkout",
            "statsPeriod": "1d",
            "interval": "1d",
            "includeSeries": "0",
        }

    @patch(f"{ENDPOINT}.get_series")
    @patch(f"{ROLLOUT}.get_series_eap")
    def test_returns_eap_with_sessions_v2(
        self, get_series_eap: MagicMock, get_series: MagicMock
    ) -> None:
        groups = [
            {"by": {"flags.new_checkout": "true"}, "totals": {"session.all": 3.0}},
            {"by": {"flags.new_checkout": "false"}, "totals": {"session.all": 5.0}},
        ]
        get_series_eap.return_value = eap_result(groups)

        with self.feature("organizations:sessions-v2"):
            response = self.client.get(self.url, {**self.params, "per_page": 1})

        assert response.status_code == 200, response.data
        assert response.data["groups"] == groups[:1]
        assert 'rel="next"; results="true"' in response["Link"]
        get_series.assert_not_called()
        metrics_query = get_series_eap.call_args[0][0]
        assert [groupby.name for groupby in metrics_query.groupby] == ["flags.new_checkout"]

    @patch(f"{ENDPOINT}.get_series")
    @patch(f"{ROLLOUT}.get_series_eap", return_value=None)
    def test_falls_back_to_metrics_when_eap_cannot_answer(
        self, get_series_eap: MagicMock, get_series: MagicMock
    ) -> None:
        get_series.return_value = eap_result([])
        with self.feature("organizations:sessions-v2"):
            response = self.client.get(self.url, self.params)
        assert response.status_code == 200, response.data
        get_series_eap.assert_called_once()
        get_series.assert_called_once()

    @patch(f"{ENDPOINT}.get_series")
    @patch(f"{ROLLOUT}.get_series_eap")
    def test_metrics_without_sessions_v2(
        self, get_series_eap: MagicMock, get_series: MagicMock
    ) -> None:
        get_series.return_value = eap_result([])
        response = self.client.get(self.url, {**self.params, "groupBy": "release"})
        assert response.status_code == 200, response.data
        get_series.assert_called_once()
        get_series_eap.assert_not_called()
