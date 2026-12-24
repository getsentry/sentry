from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from sentry.auth.access import ServiceAccountAccess
from sentry.flags.models import ActionEnum, FlagAuditLogModel
from sentry.models.deploy import Deploy
from sentry.models.environment import Environment
from sentry.models.release import Release
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope
from sentry.seer.anomaly_context.nearby_changes import NearbyChanges
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now


class TestNearbyChanges(TestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        now = before_now().replace(second=0, microsecond=0)
        self.start = now - timedelta(minutes=10)
        self.production = self.create_environment(project=self.project, name="production")
        self.staging = self.create_environment(project=self.project, name="staging")
        self.changes = NearbyChanges(
            InvestigationScope(
                organization=self.organization,
                project=self.project,
                environment="production",
                access=ServiceAccountAccess(
                    service_account_id=1,
                    organization_id=self.organization.id,
                    scopes=["org:read", "project:read"],
                    all_projects=True,
                ),
                windows=IncidentWindows.from_start(self.start, now),
            )
        )

    def test_deploys_prefer_the_triggering_environment_and_exclude_other_projects(self) -> None:
        other = self.create_project(organization=self.organization)
        shared = self.create_release(self.project, version="before", additional_projects=[other])
        self._deploy(shared, self.production, -5)
        self._deploy(self.create_release(self.project, version="after"), self.production, 1)
        self._deploy(self.create_release(self.project, version="other"), self.staging, -2)
        self._deploy(self.create_release(self.project, version="older"), self.staging, -9)
        self._deploy(self.create_release(other, version="unrelated"), self.production, 0)

        summary, deploys = self.changes.deploys()

        assert [(d["release"], d["environment"]) for d in deploys] == [
            ("before", "production"),
            ("after", "production"),
            ("other", "staging"),
        ]
        assert deploys[0]["projects"] == [self.project.slug]
        assert "5.0 min before the start" in summary

    def test_old_release_uses_its_deploy_here_even_after_a_later_deploy_elsewhere(self) -> None:
        release = self.create_release(
            self.project,
            version="v1",
            environments=[self.production, self.staging],
            date_added=self.start - timedelta(days=9),
        )
        self._deploy(release, self.production, -5)
        self._deploy(release, self.staging, -1)
        self.create_release(self.project, version="elsewhere", environments=[self.staging])

        _, releases = self.changes.releases()

        assert releases["latest"] == "v1"
        [near] = releases["near"]
        assert near["version"] == "v1"
        assert near["minutesBeforeStart"] == 5

    def test_flags_are_ranked_by_incident_errors_here(self) -> None:
        self._log("beta", {"environments": "staging, production"})
        self._log("elsewhere", {"environment": "staging"})
        self._log("unknown", {})
        for environment in ("production", "staging"):
            self.store_event(
                data={
                    "message": "Failure",
                    "timestamp": self.start.isoformat(),
                    "environment": environment,
                    "contexts": {"flags": {"values": [{"flag": "beta", "result": True}]}},
                },
                project_id=self.project.id,
            )

        _, changes = self.changes.feature_flags()

        assert [(c["flag"], c["incidentErrorsWithFlag"]) for c in changes] == [
            ("beta", 1),
            ("unknown", None),
        ]

    def test_flag_changes_survive_unavailable_error_counts(self) -> None:
        self._log("beta", {})
        with patch(
            "sentry.tagstore.flag_backend.get_tag_keys_for_projects", side_effect=TimeoutError
        ):
            _, [flag] = self.changes.feature_flags()

        assert flag["flag"] == "beta"
        assert flag["incidentErrorsWithFlag"] is None

    def _deploy(self, release: Release, environment: Environment, offset: int) -> None:
        Deploy.objects.create(
            organization_id=self.organization.id,
            release=release,
            environment_id=environment.id,
            date_finished=self.start + timedelta(minutes=offset),
        )

    def _log(self, flag: str, tags: dict[str, str]) -> None:
        FlagAuditLogModel.objects.create(
            organization_id=self.organization.id,
            flag=flag,
            tags=tags,
            created_at=self.start,
            action=ActionEnum.UPDATED.value,
        )
