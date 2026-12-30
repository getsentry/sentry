from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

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
                windows=IncidentWindows.from_start(self.start, now=now),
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

        deploys = self.changes.deploys()["changes"]
        releases = self.changes.releases()["changes"]

        assert [(d["release"], d["environment"]) for d in deploys] == [
            ("v1", "production"),
            ("v1", "staging"),
        ]
        assert deploys[0]["projects"] == [self.project.slug]
        [near] = releases["near"]
        assert (near["version"], near["minutes_before_start"]) == ("v1", 5)

    def test_untagged_events_do_not_claim_other_environments_deploys(self) -> None:
        release = self.create_release(self.project, version="v1", environments=[self.production])
        self._deploy(release, self.production, -5)
        untagged = NearbyChanges(replace(self.changes.scope, environment=""))

        group = untagged.deploys()
        summary, [deploy] = group["summary"], group["changes"]

        assert summary.startswith("No deploy recorded. Nearest to other environments: ")
        assert deploy["environment"] == "production"

    def test_deploys_without_an_environment_match_untagged_events_only(self) -> None:
        release = self.create_release(self.project, version="v1")
        untagged = self.create_environment(project=self.project, name="")
        deleted = self.create_environment(project=self.project, name="deleted")
        self._deploy(release, untagged, -30)
        self._deploy(release, deleted, -5)
        deleted.delete()

        deploys = NearbyChanges(replace(self.changes.scope, environment="")).deploys()["changes"]

        assert [d["environment"] for d in deploys] == ["", None]

    def test_deploys_shortly_after_the_start_come_after_earlier_ones(self) -> None:
        start = self.start - timedelta(minutes=20)
        windows = IncidentWindows.from_start(start, now=self.start)
        for version, offset in (("before", -80), ("just after", -19.5), ("too late", -4)):
            release = self.create_release(self.project, version=version)
            self._deploy(release, self.production, offset)

        group = NearbyChanges(replace(self.changes.scope, windows=windows)).deploys()
        summary, deploys = group["summary"], group["changes"]

        assert [(d["release"], d["minutes_before_start"]) for d in deploys] == [
            ("before", 60),
            ("just after", -0.5),
        ]
        assert "(0.5 min after the start)" in summary

    def test_only_the_nearest_deploys_are_listed(self) -> None:
        for minutes in range(1, 13):
            release = self.create_release(self.project, version=f"v{minutes}")
            self._deploy(release, self.production, -minutes)
        for minutes in range(1, 7):
            environment = self.create_environment(project=self.project, name=f"other-{minutes}")
            self._deploy(release, environment, -minutes)

        group = self.changes.deploys()
        summary, deploys = group["summary"], group["changes"]

        assert [d["release"] for d in deploys[:10]] == [f"v{n}" for n in range(1, 11)]
        assert [d["environment"] for d in deploys[10:]] == [f"other-{n}" for n in range(1, 6)]
        assert "; and 9 more. Nearest to other environments: " in summary

    def test_a_full_page_of_deploys_says_that_older_ones_were_not_read(self) -> None:
        release = self.create_release(self.project, version="v1")
        self._deploy(release, self.production, -60)
        for _ in range(100):
            self._deploy(release, self.staging, -1)

        group = self.changes.deploys()
        summary, [deploy] = group["summary"], group["changes"]

        assert deploy["environment"] == "staging"
        assert summary.startswith("No deploy recorded under the environment name production")
        assert summary.endswith("(only the newest 100 were read)")

    def test_releases_without_a_deploy_use_their_creation_time(self) -> None:
        for version, offset in (("old", -300), ("new", -5)):
            self.create_release(
                self.project,
                version=version,
                environments=[self.production],
                date_added=self.start + timedelta(minutes=offset),
            )

        deploys = self.changes.deploys()["changes"]
        releases = self.changes.releases()["changes"]

        assert deploys == []
        [near] = releases["near"]
        assert (near["version"], near["minutes_before_start"], near["deploys"]) == ("new", 5, 0)
        assert releases["latest"] == "new"

    def test_new_issues_count_events_and_users_in_this_environment(self) -> None:
        for message, environment, user, offset in (
            ("New", "production", "one", 0),
            ("New", "production", "one", 1),
            ("New", "production", "two", 1),
            ("New", "staging", "three", 1),
            ("Old", "production", "one", -60),
            ("Old", "production", "one", 0),
        ):
            self.store_event(
                data={
                    "message": message,
                    "environment": environment,
                    "user": {"id": user},
                    "timestamp": (self.start + timedelta(minutes=offset)).isoformat(),
                },
                project_id=self.project.id,
            )

        [issue] = self.changes.new_issues()["changes"]

        assert (issue["title"], issue["count"], issue["user_count"]) == ("New", "3", 2)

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

        changes = self.changes.feature_flags()["changes"]

        assert [(c["flag"], c["incident_errors_with_flag"]) for c in changes] == [
            ("beta", 1),
            ("unknown", None),
        ]

    def test_flag_changes_survive_unavailable_error_counts(self) -> None:
        self._log("beta", {})
        # Counting errors needs the environment's record.
        unknown = NearbyChanges(replace(self.changes.scope, environment="unknown"))

        [flag] = unknown.feature_flags()["changes"]

        assert flag["flag"] == "beta"
        assert flag["incident_errors_with_flag"] is None

    def _deploy(self, release: Release, environment: Environment, offset: float) -> None:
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
