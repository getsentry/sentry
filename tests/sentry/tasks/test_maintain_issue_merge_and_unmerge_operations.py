from unittest.mock import call, patch

from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    OperationStatus,
    OperationStep,
)
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import (
    maintain_issue_merge_and_unmerge_operations,
    poll_issue_merge_operation,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now


class MaintainIssueMergeAndUnmergeOperationsTest(TestCase):
    def create_merge_at_poll_step(
        self, status: OperationStatus = OperationStatus.RUNNING
    ) -> IssueMergeOperation:
        return self.create_issue_merge_operation(
            [1], 2, status=status, step=OperationStep.WAIT_FOR_SNUBA, historical_cutoff=before_now()
        )

    def test_poll_records_no_metrics_if_another_worker_completed_the_move(self) -> None:
        operation = self.create_merge_at_poll_step()

        def complete_during_check(merge: IssueMergeOperation) -> OperationStatus:
            merge.update(status=OperationStatus.COMPLETE)
            return OperationStatus.COMPLETE

        with (
            patch(
                "sentry.issues.merge_completion._merge_poll_status",
                side_effect=complete_during_check,
            ),
            patch("sentry.tasks.maintain_issue_merge_and_unmerge_operations.metrics") as metrics,
        ):
            poll_issue_merge_operation("merge", operation.id, operation.project_id)
        metrics.incr.assert_not_called()
        metrics.timing.assert_not_called()

    def test_pages_each_table_and_revisits_pending_rows(self) -> None:
        older = self.create_merge_at_poll_step()
        newer = self.create_merge_at_poll_step()
        unmerge = self.create_issue_unmerge_operation(
            5,
            ["a" * 32],
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=before_now(),
        )
        self.create_issue_merge_operation([6], 7)
        self.create_issue_unmerge_operation(8, ["b" * 32], status=OperationStatus.RUNNING)
        for status in (OperationStatus.COMPLETE, OperationStatus.NEEDS_ATTENTION):
            self.create_merge_at_poll_step(status)

        with (
            self.options({"issues.merge-completion.poll-batch-size": 1}),
            patch.object(poll_issue_merge_operation, "delay") as dispatch,
        ):
            maintain_issue_merge_and_unmerge_operations()
            assert dispatch.call_args_list == [
                call("merge", newer.id, newer.project_id),
                call("unmerge", unmerge.id, unmerge.project_id),
            ]
            dispatch.reset_mock()
            newest = self.create_merge_at_poll_step()
            maintain_issue_merge_and_unmerge_operations()
            assert dispatch.call_args_list == [
                call("merge", older.id, older.project_id),
                call("unmerge", unmerge.id, unmerge.project_id),
            ]
            dispatch.reset_mock()
            maintain_issue_merge_and_unmerge_operations()
            assert dispatch.call_args_list == [
                call("merge", newest.id, newest.project_id),
                call("unmerge", unmerge.id, unmerge.project_id),
            ]

    def test_disabled_schedule_dispatches_nothing(self) -> None:
        self.create_merge_at_poll_step()
        with (
            self.options({"issues.merge-completion.poll-batch-size": 0}),
            patch.object(poll_issue_merge_operation, "delay") as dispatch,
        ):
            maintain_issue_merge_and_unmerge_operations()
        dispatch.assert_not_called()
