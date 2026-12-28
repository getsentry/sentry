from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from sentry.models.group import Group, GroupStatus
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.project import Project
from sentry.seer.models.workflow import (
    SeerWorkflowRun,
    SeerWorkflowRunSource,
    SeerWorkflowRunStatus,
    SeerWorkflowStrategy,
)
from sentry.seer.workflows.agentic_triage import (
    AGENTIC_TRIAGE_DEFAULT_LOOKBACK,
    MAX_LOOKBACK,
    _fetch_and_score_issues,
    fetch_issue_candidates,
    last_run_delta,
)
from sentry.snuba.referrer import Referrer
from sentry.tasks.seer.agentic_triage.skip_cache import mark_skipped
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.types.group import PriorityLevel

FETCH_AND_SCORE_ISSUES = "sentry.seer.workflows.agentic_triage._fetch_and_score_issues"
MAX_CANDIDATES = 10
NOW = datetime(2024, 3, 10, 10, 0, tzinfo=UTC)
SNUBA_FACTORS = "sentry.seer.workflows.agentic_triage.agentic_triage_snuba_factors"


class FetchIssueCandidatesTest(TestCase):
    def test_candidate_shape(self) -> None:
        project = self.create_project(organization=self.organization, slug="checkout")
        first_seen = before_now(days=2)
        group = self.create_group(
            project=project,
            message="Payment failed",
            culprit="checkout.views.pay",
            times_seen=7,
            first_seen=first_seen,
            priority=PriorityLevel.HIGH,
        )

        assert fetch_issue_candidates(
            self.organization, [project], max_candidates=MAX_CANDIDATES
        ) == [
            {
                "group_id": group.id,
                "short_id": "CHECKOUT-1",
                "project_id": project.id,
                "title": "Payment failed",
                "culprit": "checkout.views.pay",
                "times_seen": 7,
                "first_seen": first_seen.isoformat(),
                "priority": "high",
            }
        ]

    def test_empty_culprit_and_missing_priority_are_none(self) -> None:
        project = self.create_project(organization=self.organization)
        self.create_group(project=project, culprit="", priority=None)

        [candidate] = fetch_issue_candidates(
            self.organization, [project], max_candidates=MAX_CANDIDATES
        )

        assert candidate["culprit"] is None
        assert candidate["priority"] is None

    def test_best_candidates_come_first_across_projects(self) -> None:
        project = self.create_project(organization=self.organization)
        other_project = self.create_project(organization=self.organization)
        medium = self.create_group(project=project, seer_fixability_score=0.7)
        best = self.create_group(project=other_project, seer_fixability_score=0.9)
        good = self.create_group(project=project, seer_fixability_score=0.8)

        candidates = fetch_issue_candidates(
            self.organization, [project, other_project], max_candidates=MAX_CANDIDATES
        )

        assert [c["group_id"] for c in candidates] == [best.id, good.id, medium.id]
        assert [c["project_id"] for c in candidates] == [
            other_project.id,
            project.id,
            project.id,
        ]

    def test_max_candidates_is_shared_by_all_projects(self) -> None:
        project = self.create_project(organization=self.organization)
        other_project = self.create_project(organization=self.organization)
        best = self.create_group(project=project, seer_fixability_score=0.9)
        good = self.create_group(project=project, seer_fixability_score=0.8)
        self.create_group(project=other_project, seer_fixability_score=0.7)

        candidates = fetch_issue_candidates(
            self.organization, [project, other_project], max_candidates=2
        )

        assert [c["group_id"] for c in candidates] == [best.id, good.id]

    def test_leaves_out_resolved_and_stale_issues(self) -> None:
        project = self.create_project(organization=self.organization)
        eligible = self.create_group(project=project)
        self.create_group(project=project, status=GroupStatus.RESOLVED)
        self.create_group(project=project, last_seen=before_now(days=15))

        candidates = fetch_issue_candidates(
            self.organization, [project], max_candidates=MAX_CANDIDATES
        )

        assert [c["group_id"] for c in candidates] == [eligible.id]

    def test_does_not_search_without_projects(self) -> None:
        with patch(FETCH_AND_SCORE_ISSUES) as fetch_and_score_issues:
            assert (
                fetch_issue_candidates(self.organization, [], max_candidates=MAX_CANDIDATES) == []
            )

        fetch_and_score_issues.assert_not_called()


class FetchAndScoreIssuesTest(TestCase):
    def fetch_and_score(
        self,
        projects: Sequence[Project],
        *,
        environments: Sequence[str] = (),
        lookback: timedelta = MAX_LOOKBACK,
    ) -> list[Group]:
        with patch(SNUBA_FACTORS, return_value={}):
            return _fetch_and_score_issues(
                self.organization,
                projects,
                environments=environments,
                lookback=lookback,
                max_candidates=MAX_CANDIDATES,
            )

    def test_leaves_out_issues_that_are_not_unresolved(self) -> None:
        unresolved = self.create_group(project=self.project)
        self.create_group(project=self.project, status=GroupStatus.RESOLVED)
        self.create_group(project=self.project, status=GroupStatus.IGNORED)

        assert self.fetch_and_score([self.project]) == [unresolved]

    def test_leaves_out_issues_last_seen_before_the_lookback(self) -> None:
        recent = self.create_group(project=self.project, last_seen=before_now(days=1))
        older = self.create_group(project=self.project, last_seen=before_now(days=10))
        self.create_group(project=self.project, last_seen=before_now(days=20))

        assert self.fetch_and_score([self.project]) == [recent, older]
        assert self.fetch_and_score([self.project], lookback=timedelta(days=7)) == [recent]

    def test_only_returns_issues_in_the_given_projects(self) -> None:
        other_project = self.create_project(organization=self.organization)
        group = self.create_group(project=self.project)
        self.create_group(project=other_project)

        assert self.fetch_and_score([self.project]) == [group]

    def test_keeps_issues_that_agentic_triage_history_would_hide(self) -> None:
        recently_run = self.create_group(
            project=self.project, seer_explorer_autofix_last_triggered=before_now(days=1)
        )
        skipped = self.create_group(project=self.project)
        mark_skipped(skipped.id)
        has_seer_pr = self.create_group(project=self.project)
        repository = self.create_repo(project=self.project)
        pull_request = self.create_pull_request(
            repository_id=repository.id, organization_id=self.organization.id
        )
        run = self.create_seer_run(organization=self.organization)
        self.create_seer_agent_run(
            run=run, project=self.project, group=has_seer_pr, source="autofix"
        )
        self.create_seer_run_pull_request(run=run, pull_request=pull_request)

        groups = self.fetch_and_score([self.project])

        assert {group.id for group in groups} == {recently_run.id, skipped.id, has_seer_pr.id}

    def test_keeps_issues_seen_in_one_of_the_environments(self) -> None:
        production = self.create_environment(project=self.project, name="production")
        staging = self.create_environment(project=self.project, name="staging")
        self.create_environment(project=self.project, name="development")
        in_production = self.create_group(project=self.project)
        GroupEnvironment.get_or_create(in_production.id, production.id)
        in_staging = self.create_group(project=self.project)
        GroupEnvironment.get_or_create(in_staging.id, staging.id)
        in_both = self.create_group(project=self.project)
        GroupEnvironment.get_or_create(in_both.id, production.id)
        GroupEnvironment.get_or_create(in_both.id, staging.id)
        in_none = self.create_group(project=self.project)

        def group_ids(environments: Sequence[str]) -> set[int]:
            return {
                group.id
                for group in self.fetch_and_score([self.project], environments=environments)
            }

        assert group_ids(["production"]) == {in_production.id, in_both.id}
        assert group_ids(["production", "staging"]) == {
            in_production.id,
            in_staging.id,
            in_both.id,
        }
        assert group_ids(["development"]) == set()
        assert group_ids([]) == {in_production.id, in_staging.id, in_both.id, in_none.id}

    def test_unknown_environments_return_nothing_without_scoring(self) -> None:
        self.create_group(project=self.project)

        with patch(SNUBA_FACTORS) as snuba_factors:
            groups = _fetch_and_score_issues(
                self.organization,
                [self.project],
                environments=["nonexistent"],
                lookback=MAX_LOOKBACK,
                max_candidates=MAX_CANDIDATES,
            )

        assert groups == []
        snuba_factors.assert_not_called()

    def test_scores_with_the_environments_and_lookback(self) -> None:
        production = self.create_environment(project=self.project, name="production")
        group = self.create_group(project=self.project)
        GroupEnvironment.get_or_create(group.id, production.id)

        with patch(SNUBA_FACTORS, return_value={}) as snuba_factors:
            _fetch_and_score_issues(
                self.organization,
                [self.project],
                environments=["production"],
                lookback=timedelta(days=7),
                max_candidates=MAX_CANDIDATES,
            )

        snuba_factors.assert_called_once_with(
            [group.id],
            [self.project.id],
            self.organization.id,
            environments=["production"],
            max_lookback=timedelta(days=7),
            referrer=Referrer.SEER_AUTOMATION_AGENTIC_TRIAGE,
        )


class AgenticTriageLookbackTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
        )
        self.current_run = self.create_run(timedelta(), status=SeerWorkflowRunStatus.RUNNING)

    def create_run(
        self,
        age: timedelta,
        *,
        source: SeerWorkflowRunSource = SeerWorkflowRunSource.CRON,
        status: SeerWorkflowRunStatus = SeerWorkflowRunStatus.COMPLETE,
    ) -> SeerWorkflowRun:
        run = Factories.create_seer_workflow_run(
            self.organization, workflow_config=self.config, source=source, status=status
        )
        # date_added is set on insert, so it has to be changed afterwards.
        run.update(date_added=NOW - age)
        return run

    def lookback(self) -> timedelta:
        with freeze_time(NOW):
            return last_run_delta(self.config, self.current_run.id)

    def test_falls_back_without_an_earlier_run(self) -> None:
        assert self.lookback() == AGENTIC_TRIAGE_DEFAULT_LOOKBACK == timedelta(hours=24)

    def test_reaches_back_to_the_last_successful_scheduled_run(self) -> None:
        self.create_run(timedelta(hours=5))
        self.create_run(timedelta(hours=2))

        assert self.lookback() == timedelta(hours=2, minutes=1)

    def test_ignores_manual_failed_and_running_runs(self) -> None:
        self.create_run(timedelta(hours=1), source=SeerWorkflowRunSource.MANUAL)
        self.create_run(timedelta(hours=2), status=SeerWorkflowRunStatus.FAILED)
        self.create_run(timedelta(hours=3), status=SeerWorkflowRunStatus.RUNNING)
        self.create_run(timedelta(hours=4))

        assert self.lookback() == timedelta(hours=4, minutes=1)

    def test_ignores_runs_of_other_automations(self) -> None:
        other_config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
        )
        other_run = Factories.create_seer_workflow_run(
            self.organization,
            workflow_config=other_config,
            source=SeerWorkflowRunSource.CRON,
            status=SeerWorkflowRunStatus.COMPLETE,
        )
        other_run.update(date_added=NOW - timedelta(hours=1))

        assert self.lookback() == AGENTIC_TRIAGE_DEFAULT_LOOKBACK

    def test_is_capped_at_the_max_lookback(self) -> None:
        self.create_run(timedelta(days=30))

        assert self.lookback() == MAX_LOOKBACK == timedelta(days=14)

    def test_never_reaches_back_to_the_current_run(self) -> None:
        self.current_run.update(status=SeerWorkflowRunStatus.COMPLETE)
        self.create_run(timedelta(hours=3))

        assert self.lookback() == timedelta(hours=3, minutes=1)
