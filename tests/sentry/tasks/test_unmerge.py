import pytest

from sentry.issues.models.issuemergeoperation import OperationStatus
from sentry.models.group import Group
from sentry.tasks.unmerge import unmerge
from sentry.testutils.cases import TestCase


class UnmergeTaskTest(TestCase):
    def test_missing_source_marks_unmerge_as_needing_attention(self) -> None:
        source = self.create_group()
        hashes = ["a" * 32]
        operation = self.create_issue_unmerge_operation(
            source.id, hashes, status=OperationStatus.RUNNING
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
