from unittest.mock import patch

from sentry.models.group import GroupStatus
from sentry.models.project import Project
from sentry.seer.workflows.agentic_triage import DEFAULT_MAX_CANDIDATES, select_issue_candidates
from sentry.tasks.seer.agentic_triage.simple_triage import ScoredCandidate
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.types.group import PriorityLevel

STRATEGY = "sentry.seer.workflows.agentic_triage.fixability_score_strategy"


class SelectIssueCandidatesTest(TestCase):
    def create_project_with_repo(self, **kwargs: object) -> Project:
        project = self.create_project(organization=self.organization, **kwargs)
        repo = self.create_repo(project=project, name=f"example/{project.slug}", provider="github")
        self.create_seer_project_repository(project, repository=repo)
        return project

    def test_candidate_shape(self) -> None:
        project = self.create_project_with_repo(slug="checkout")
        first_seen = before_now(days=2)
        group = self.create_group(
            project=project,
            message="Payment failed",
            culprit="checkout.views.pay",
            times_seen=7,
            first_seen=first_seen,
            priority=PriorityLevel.HIGH,
        )

        assert select_issue_candidates(self.organization, [project]) == [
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
        project = self.create_project_with_repo()
        self.create_group(project=project, culprit="", priority=None)

        [candidate] = select_issue_candidates(self.organization, [project])

        assert candidate["culprit"] is None
        assert candidate["priority"] is None

    def test_best_candidates_come_first_across_projects(self) -> None:
        project = self.create_project_with_repo()
        other_project = self.create_project_with_repo()
        medium = self.create_group(project=project, seer_fixability_score=0.7)
        best = self.create_group(project=other_project, seer_fixability_score=0.9)
        good = self.create_group(project=project, seer_fixability_score=0.8)

        candidates = select_issue_candidates(self.organization, [project, other_project])

        assert [c["group_id"] for c in candidates] == [best.id, good.id, medium.id]
        assert [c["project_id"] for c in candidates] == [
            other_project.id,
            project.id,
            project.id,
        ]

    def test_max_candidates_is_shared_by_all_projects(self) -> None:
        project = self.create_project_with_repo()
        other_project = self.create_project_with_repo()
        best = self.create_group(project=project, seer_fixability_score=0.9)
        good = self.create_group(project=project, seer_fixability_score=0.8)
        self.create_group(project=other_project, seer_fixability_score=0.7)

        candidates = select_issue_candidates(
            self.organization, [project, other_project], max_candidates=2
        )

        assert [c["group_id"] for c in candidates] == [best.id, good.id]

    def test_leaves_out_projects_without_a_connected_repo(self) -> None:
        with_repo = self.create_project_with_repo()
        without_repo = self.create_project(organization=self.organization)
        group = self.create_group(project=with_repo)
        self.create_group(project=without_repo)

        candidates = select_issue_candidates(self.organization, [with_repo, without_repo])

        assert [c["group_id"] for c in candidates] == [group.id]

    def test_uses_agentic_triage_issue_filters(self) -> None:
        project = self.create_project_with_repo()
        eligible = self.create_group(project=project)
        self.create_group(project=project, status=GroupStatus.RESOLVED)
        self.create_group(project=project, last_seen=before_now(days=15))
        self.create_group(project=project, seer_explorer_autofix_last_triggered=before_now(days=1))

        candidates = select_issue_candidates(self.organization, [project])

        assert [c["group_id"] for c in candidates] == [eligible.id]

    def test_only_searches_projects_with_a_connected_repo(self) -> None:
        with_repo = self.create_project_with_repo()
        without_repo = self.create_project(organization=self.organization)

        with patch(STRATEGY, return_value=[]) as strategy:
            assert select_issue_candidates(self.organization, [with_repo, without_repo]) == []

        strategy.assert_called_once_with([with_repo], DEFAULT_MAX_CANDIDATES)

    def test_does_not_search_when_no_project_has_a_connected_repo(self) -> None:
        without_repo = self.create_project(organization=self.organization)
        self.create_group(project=without_repo)

        with patch(STRATEGY) as strategy:
            assert select_issue_candidates(self.organization, [without_repo]) == []
            assert select_issue_candidates(self.organization, []) == []

        strategy.assert_not_called()

    def test_leaves_out_issues_without_a_short_id(self) -> None:
        project = self.create_project_with_repo()
        with_short_id = self.create_group(project=project)
        without_short_id = self.create_group(project=project, short_id=None)

        with patch(
            STRATEGY,
            return_value=[
                ScoredCandidate(group=without_short_id),
                ScoredCandidate(group=with_short_id),
            ],
        ):
            candidates = select_issue_candidates(self.organization, [project])

        assert [c["group_id"] for c in candidates] == [with_short_id.id]
