"""The session regressions endpoint: Postgres only, never Snuba."""

from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.urls import reverse
from django.utils import timezone

from sentry.models.group import Group, GroupStatus
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.sessions_v2.endpoints.organization_session_regressions import parse_subtitle
from sentry.sessions_v2.grouptype import SessionHealthRegressionGroupType
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature

FEATURE = "organizations:sessions-v2"


def test_parse_subtitle() -> None:
    assert parse_subtitle(
        "Errored +7.9 pts in web-shop@2.4.0: 10.1% vs 2.2% over the previous week, "
        "driven by flags.new_checkout=true × browser.name=Safari"
    ) == (
        "web-shop@2.4.0",
        [
            {"key": "flags.new_checkout", "value": "true"},
            {"key": "browser.name", "value": "Safari"},
        ],
    )
    assert parse_subtitle(
        "Sessions 1635 vs 40 a day over the previous week, driven by user.id=ci-bot-7"
    ) == (None, [{"key": "user.id", "value": "ci-bot-7"}])
    assert parse_subtitle("Errored +7.9 pts: 10.1% vs 2.2% over the previous week") == (None, [])


class OrganizationSessionRegressionsEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        # Groups send attribute snapshots to Snuba on save; keep the local Snuba out of it.
        patcher = patch("sentry.issues.attributes.produce_snapshot_to_kafka")
        patcher.start()
        self.addCleanup(patcher.stop)

    def url(self) -> str:
        return reverse(
            "sentry-api-0-organization-session-regressions",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )

    def regression(self, title: str, subtitle: str, **kwargs: Any) -> Group:
        return self.create_group(
            project=self.project,
            type=SessionHealthRegressionGroupType.type_id,
            message=f"Session health regression: {title}",
            data={
                "type": "generic",
                "metadata": {"title": f"Session health regression: {title}", "value": subtitle},
            },
            **kwargs,
        )

    def test_without_feature(self) -> None:
        assert self.client.get(self.url()).status_code == 404

    @with_feature(FEATURE)
    def test_open_regressions_in_range(self) -> None:
        now = timezone.now()
        open_group = self.regression(
            "Errored",
            "Errored +7.9 pts in web-shop@2.4.0: 10.1% vs 2.2% over the previous week, "
            "driven by browser.name=Safari",
            first_seen=now - timedelta(hours=3),
            last_seen=now - timedelta(hours=3),
        )
        resolved = self.regression(
            "Session volume",
            "Sessions 1635 vs 40 a day over the previous week",
            status=GroupStatus.RESOLVED,
            substatus=None,
            resolved_at=now - timedelta(hours=1),
            first_seen=now - timedelta(hours=5),
            last_seen=now - timedelta(hours=5),
        )
        # An error issue is never a session regression.
        self.create_group(project=self.project, first_seen=now - timedelta(hours=1))
        # Closed before the range.
        old = self.regression("ANR", "ANR +3.0 pts: 4% vs 1% over the previous week")
        GroupOpenPeriod.objects.filter(group=old).update(
            date_started=now - timedelta(days=5), date_ended=now - timedelta(days=4)
        )
        old.update(status=GroupStatus.RESOLVED, substatus=None)

        response = self.client.get(self.url(), {"statsPeriod": "24h"})
        assert response.status_code == 200, response.data
        (row,) = response.data
        assert row["id"] == str(open_group.id)
        assert row["title"] == "Errored"
        assert row["status"] == "ongoing"
        assert row["release"] == "web-shop@2.4.0"
        assert row["split"] == [{"key": "browser.name", "value": "Safari"}]
        assert row["openPeriods"][0]["end"] is None

        response = self.client.get(self.url(), {"statsPeriod": "24h", "status": "all"})
        assert [r["id"] for r in response.data] == [str(open_group.id), str(resolved.id)]
        assert response.data[1]["status"] == "resolved"
        assert response.data[1]["openPeriods"][0]["end"] is not None

    @with_feature(FEATURE)
    def test_other_projects_left_out(self) -> None:
        other = self.create_project(organization=self.organization)
        self.regression("Errored", "Errored +7.9 pts: 10.1% vs 2.2% over the previous week")
        response = self.client.get(self.url(), {"statsPeriod": "24h", "project": other.id})
        assert response.status_code == 200
        assert response.data == []

    @with_feature(FEATURE)
    def test_invalid_status(self) -> None:
        response = self.client.get(self.url(), {"status": "nope"})
        assert response.status_code == 400
