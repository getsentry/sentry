from typing import Any
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from sentry.models.project import Project
from sentry.seer.issue_detection import create_issue_occurrence
from sentry.tasks.llm_issue_detection.detection import MAX_LLM_FIELD_LENGTH
from sentry.testutils.cases import TestCase


class TestCreateIssueOccurrence(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization = self.create_organization(owner=self.user)
        self.project = self.create_project(organization=self.organization)

    @patch("sentry.seer.issue_detection.create_issue_occurrence_from_detection")
    def test_create_issue_occurrence_success(self, mock_create: Any) -> None:
        detected_issue = {
            "explanation": "Test explanation",
            "impact": "Test impact",
            "evidence": "Test evidence",
            "offender_span_ids": ["span1", "span2"],
            "title": "Test Issue",
            "verification_reason": "test reason",
            "trace_id": "abc123",
            "transaction_name": "/api/test",
            "group_for_fingerprint": "test-group-key",
        }

        result = create_issue_occurrence(
            organization_id=self.organization.id,
            project_id=self.project.id,
            detected_issue=detected_issue,
        )

        assert result == {"success": True}
        mock_create.assert_called_once()
        call_args = mock_create.call_args
        assert call_args.kwargs["project"] == self.project
        assert call_args.kwargs["detected_issue"].title == "Test Issue"

    @patch("sentry.tasks.llm_issue_detection.detection.produce_occurrence_to_kafka")
    def test_create_issue_occurrence_shortens_long_text(self, mock_produce: Any) -> None:
        long_text = "x" * (MAX_LLM_FIELD_LENGTH + 1)

        create_issue_occurrence(
            organization_id=self.organization.id,
            project_id=self.project.id,
            detected_issue={
                "title": "Inefficient HTTP Requests",
                "explanation": long_text,
                "impact": long_text,
                "evidence": long_text,
                "offender_span_ids": ["span1"],
                "transaction_name": long_text,
                "verification_reason": long_text,
                "group_for_fingerprint": long_text,
                "trace_id": "abc123",
            },
        )

        occurrence = mock_produce.call_args.kwargs["occurrence"]
        shortened = "x" * (MAX_LLM_FIELD_LENGTH - 3) + "..."
        assert occurrence.culprit == shortened
        assert occurrence.subtitle == shortened
        assert occurrence.evidence_data["impact"] == shortened
        assert occurrence.evidence_data["evidence"] == shortened

    @patch("sentry.tasks.llm_issue_detection.detection.produce_occurrence_to_kafka")
    def test_create_issue_occurrence_groups_long_names_that_differ_by_id(
        self, mock_produce: Any
    ) -> None:
        # The IDs start inside the limit and end past it.
        prefix = "x" * (MAX_LLM_FIELD_LENGTH - 20)

        for transaction_id in (
            "11111111-1111-4111-8111-111111111111",
            "22222222-2222-4222-8222-222222222222",
        ):
            create_issue_occurrence(
                organization_id=self.organization.id,
                project_id=self.project.id,
                detected_issue={
                    "title": "Inefficient HTTP Requests",
                    "explanation": "Explanation",
                    "impact": "Impact",
                    "evidence": "Evidence",
                    "offender_span_ids": ["span1"],
                    "transaction_name": f"{prefix}/{transaction_id}",
                    "verification_reason": "Reason",
                    "group_for_fingerprint": "Group",
                    "trace_id": "abc123",
                },
            )

        first, second = (call.kwargs["occurrence"] for call in mock_produce.call_args_list)
        assert first.fingerprint == second.fingerprint

    def test_create_issue_occurrence_invalid_data(self) -> None:
        with pytest.raises(ValidationError):
            create_issue_occurrence(
                organization_id=self.organization.id,
                project_id=self.project.id,
                detected_issue={"invalid": "data"},
            )

    def test_create_issue_occurrence_project_not_in_organization(self) -> None:
        other_project = self.create_project(organization=self.create_organization(owner=self.user))

        detected_issue = {
            "explanation": "Test explanation",
            "impact": "Test impact",
            "evidence": "Test evidence",
            "offender_span_ids": ["span1", "span2"],
            "title": "Test Issue",
            "verification_reason": "test reason",
            "trace_id": "abc123",
            "transaction_name": "/api/test",
            "group_for_fingerprint": "test-group-key",
        }

        with pytest.raises(Project.DoesNotExist):
            create_issue_occurrence(
                organization_id=self.organization.id,
                project_id=other_project.id,
                detected_issue=detected_issue,
            )

    @patch("sentry.seer.issue_detection.create_issue_occurrence_from_detection")
    def test_create_issue_occurrence_uses_issue_project_id(self, mock_create: Any) -> None:
        other_project = self.create_project(organization=self.organization)

        detected_issue = {
            "explanation": "Test explanation",
            "impact": "Test impact",
            "evidence": "Test evidence",
            "offender_span_ids": ["span1", "span2"],
            "title": "Test Issue",
            "verification_reason": "test reason",
            "trace_id": "abc123",
            "transaction_name": "/api/test",
            "group_for_fingerprint": "test-group-key",
            "project_id": other_project.id,
        }

        result = create_issue_occurrence(
            organization_id=self.organization.id,
            project_id=self.project.id,
            detected_issue=detected_issue,
        )

        assert result == {"success": True}
        mock_create.assert_called_once()
        call_args = mock_create.call_args
        assert call_args.kwargs["project"] == other_project

    @patch("sentry.seer.issue_detection.logger")
    @patch("sentry.seer.issue_detection.create_issue_occurrence_from_detection")
    def test_create_issue_occurrence_creation_fails(
        self, mock_create: Any, mock_logger: Any
    ) -> None:
        detected_issue = {
            "explanation": "Test explanation",
            "impact": "Test impact",
            "evidence": "Test evidence",
            "offender_span_ids": ["span1", "span2"],
            "title": "Test Issue",
            "verification_reason": "test reason",
            "trace_id": "abc123",
            "transaction_name": "/api/test",
            "group_for_fingerprint": "test-group-key",
        }

        mock_create.side_effect = Exception("Failed to create occurrence")

        with pytest.raises(Exception, match="Failed to create occurrence"):
            create_issue_occurrence(
                organization_id=self.organization.id,
                project_id=self.project.id,
                detected_issue=detected_issue,
            )

        mock_logger.info.assert_not_called()
