from __future__ import annotations

import time
from dataclasses import replace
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
                project=self.project,
                environment="production",
                access=ServiceAccountAccess(
                    service_account_id=1,
                    organization_id=self.organization.id,
                    scopes=["org:read", "project:read", "event:read"],
                    all_projects=True,
                ),
                windows=IncidentWindows.from_start(self.start, now),
            )
        )

    def test_shared_release_uses_the_deploy_in_the_triggering_environment(self) -> None:
        other = self.create_project(organization=self.organization)
        shared = self.create_release(
            self.project,
            version="v1",
            environments=[self.production, self.staging],
            date_added=self.start - timedelta(days=9),
        )
        shared.add_project(other)
        self._deploy(shared, self.production, -5)
        self._deploy(shared, self.staging, -1)
        staging_only = self.create_release(self.project, version="v2", environments=[self.staging])
        self._deploy(staging_only, self.staging, -9)
        self._deploy(self.create_release(other, version="unrelated"), self.production, 0)

        _, deploys = self.changes.deploys()
        _, releases = self.changes.releases()

        assert [(d["release"], d["environment"]) for d in deploys] == [
            ("v1", "production"),
            ("v1", "staging"),
        ]
        assert deploys[0]["projects"] == [self.project.slug]
        [near] = releases["near"]
        assert (near["version"], near["minutesBeforeStart"]) == ("v1", 5)

    def test_untagged_events_do_not_claim_other_environments_deploys(self) -> None:
        release = self.create_release(self.project, version="v1", environments=[self.production])
        self._deploy(release, self.production, -5)
        untagged = NearbyChanges(replace(self.changes.scope, environment=""))

        summary, [deploy] = untagged.deploys()

        assert summary.startswith("No deploy recorded. Nearest to other environments: ")
        assert deploy["environment"] == "production"

    def test_deploys_say_where_they_went_and_what_recorded_them(self) -> None:
        release = self.create_release(self.project, version="v1", environments=[self.production])
        url = "https://storefront-abc123.vercel.app"
        self._deploy(release, self.production, -1, url=url, user_agent="sentry_vercel/1.0")
        self._deploy(release, self.production, -2, user_agent="sentry-cli/2.40.0 (linux; x64)")
        self._deploy(release, self.production, -3, user_agent="")
        self._deploy(release, self.production, -4)
        self._deploy(release, self.staging, -5, url=url, user_agent="sentry_vercel/1.0")

        _, deploys = self.changes.deploys()

        assert [(d["environment"], d["url"], d["userAgent"]) for d in deploys] == [
            ("production", url, "sentry_vercel/1.0"),
            ("production", None, "sentry-cli/2.40.0"),
            ("production", None, None),
            ("production", None, None),
            ("staging", url, "sentry_vercel/1.0"),
        ]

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

    def test_lookups_cannot_restart_the_read_budget(self) -> None:
        with patch("sentry.seer.anomaly_context.investigation_scope.time") as clock:
            clock.monotonic.return_value = time.monotonic() + 60
            lookups = self.changes.lookups()

        assert {part["error"] for part in lookups} == {"TimeoutError"}

    def _deploy(
        self,
        release: Release,
        environment: Environment,
        offset: int,
        url: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        Deploy.objects.create(
            organization_id=self.organization.id,
            release=release,
            environment_id=environment.id,
            date_finished=self.start + timedelta(minutes=offset),
            url=url,
            user_agent=user_agent,
        )

    def _log(self, flag: str, tags: dict[str, str]) -> None:
        FlagAuditLogModel.objects.create(
            organization_id=self.organization.id,
            flag=flag,
            tags=tags,
            created_at=self.start,
            action=ActionEnum.UPDATED.value,
        )
