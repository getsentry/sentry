from unittest.mock import patch

from sentry.models.group import GroupStatus
from sentry.seer.workflows.agentic_triage import fetch_issue_candidates
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.types.group import PriorityLevel

FETCH_AND_SCORE_ISSUES = "sentry.seer.workflows.agentic_triage._fetch_and_score_issues"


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

        assert fetch_issue_candidates(self.organization, [project]) == [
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

        [candidate] = fetch_issue_candidates(self.organization, [project])

        assert candidate["culprit"] is None
        assert candidate["priority"] is None

    def test_best_candidates_come_first_across_projects(self) -> None:
        project = self.create_project(organization=self.organization)
        other_project = self.create_project(organization=self.organization)
        medium = self.create_group(project=project, seer_fixability_score=0.7)
        best = self.create_group(project=other_project, seer_fixability_score=0.9)
        good = self.create_group(project=project, seer_fixability_score=0.8)

        candidates = fetch_issue_candidates(self.organization, [project, other_project])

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

        candidates = fetch_issue_candidates(self.organization, [project])

        assert [c["group_id"] for c in candidates] == [eligible.id]

    def test_does_not_search_without_projects(self) -> None:
        with patch(FETCH_AND_SCORE_ISSUES) as fetch_and_score_issues:
            assert fetch_issue_candidates(self.organization, []) == []

        fetch_and_score_issues.assert_not_called()

    def test_leaves_out_issues_without_a_short_id(self) -> None:
        project = self.create_project(organization=self.organization)
        with_short_id = self.create_group(project=project)
        without_short_id = self.create_group(project=project, short_id=None)

        with patch(
            FETCH_AND_SCORE_ISSUES,
            return_value=[
                without_short_id,
                with_short_id,
            ],
        ):
            candidates = fetch_issue_candidates(self.organization, [project])

        assert [c["group_id"] for c in candidates] == [with_short_id.id]
