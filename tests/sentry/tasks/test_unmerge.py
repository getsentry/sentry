import pytest

from sentry.issues.models.issuemergeoperation import OperationFailureReason, OperationStatus
from sentry.models.group import Group
from sentry.tasks.unmerge import unmerge
from sentry.testutils.cases import TestCase


class UnmergeTaskTest(TestCase):
    def test_tracked_unmerge_stopped_by_killswitch(self) -> None:
        source = self.create_group()
        hashes = ["a" * 32]
        operation = self.create_issue_unmerge_operation(source.id, hashes)
        with self.options({"unmerge.killswitch-projects": [{"project_id": source.project_id}]}):
            unmerge(source.project_id, source.id, None, hashes, None, operation_id=operation.id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.LEGACY_KILLSWITCH

    def test_missing_source_marks_unmerge_as_needing_attention(self) -> None:
        source = self.create_group()
        hashes = ["a" * 32]
        operation = self.create_issue_unmerge_operation(
            source.id, hashes, status=OperationStatus.MOVING
        )
        source.delete()

        with pytest.raises(Group.DoesNotExist):
            unmerge(
                self.project.id,
                operation.source_group_id,
                None,
                hashes,
                None,
                operation_id=operation.id,
            )

        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.SOURCE_MISSING
