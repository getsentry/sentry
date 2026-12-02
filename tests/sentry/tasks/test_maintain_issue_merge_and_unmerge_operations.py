from datetime import timedelta
from unittest.mock import call, patch
from uuid import uuid4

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
from sentry.types.cell import get_local_cell


class MaintainIssueMergeAndUnmergeOperationsTest(TestCase):
    def create_merge_at_poll_step(
        self, status: OperationStatus = OperationStatus.RUNNING
    ) -> IssueMergeOperation:
        return self.create_issue_merge_operation(
            [1], 2, status=status, step=OperationStep.WAIT_FOR_SNUBA, historical_cutoff=before_now()
        )

    def test_poll_skips_completion_timing_if_another_worker_completed_the_move(self) -> None:
        operation = self.create_merge_at_poll_step()

        def complete_during_check(merge: IssueMergeOperation) -> OperationStatus:
            merge.update(status=OperationStatus.COMPLETE)
            return OperationStatus.COMPLETE

        with (
            patch(
                "sentry.issues.merge_completion._merge_poll_status",
                side_effect=complete_during_check,
            ),
            patch(
                "sentry.tasks.maintain_issue_merge_and_unmerge_operations.metrics.timing"
            ) as timing,
        ):
            poll_issue_merge_operation("merge", operation.id, operation.project_id)
        timing.assert_not_called()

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

    def test_interrupted_end_send_needs_attention_only_after_lease_expiry(self) -> None:
        cursor = {"phase": "sending_end_unmerge", "eventstream_state": {"destination": 2}}
        operation = self.create_issue_unmerge_operation(
            1,
            ["a" * 32],
            is_resumable=True,
            status=OperationStatus.RUNNING,
            batch_cursor=cursor,
            lease_expires_at=before_now() + timedelta(minutes=10),
            worker_token=uuid4(),
        )
        with self.options({"issues.merge-completion.poll-batch-size": 1}):
            maintain_issue_merge_and_unmerge_operations()
            operation.refresh_from_db()
            assert operation.status == OperationStatus.RUNNING

            operation.update(lease_expires_at=before_now(minutes=1))
            maintain_issue_merge_and_unmerge_operations()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.worker_token is None
        assert operation.lease_expires_at is None
        assert operation.batch_cursor == cursor

    def test_merge_lost_during_send_needs_attention(self) -> None:
        operation = self.create_issue_merge_operation(
            [1],
            2,
            is_resumable=True,
            status=OperationStatus.RUNNING,
            batch_cursor={"phase": "sending_end_merge"},
            lease_expires_at=before_now(minutes=1),
            worker_token=uuid4(),
        )
        with self.options({"issues.merge-completion.poll-batch-size": 1}):
            maintain_issue_merge_and_unmerge_operations()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.worker_token is None

    def test_reports_all_operations_even_when_the_poll_batch_is_full(self) -> None:
        self.create_merge_at_poll_step()
        self.create_merge_at_poll_step()
        self.create_issue_merge_operation([3], 4, status=OperationStatus.RUNNING)
        self.create_issue_unmerge_operation(5, ["a" * 32], status=OperationStatus.NEEDS_ATTENTION)
        cell = get_local_cell().name
        with (
            self.options({"issues.merge-completion.poll-batch-size": 1}),
            patch.object(poll_issue_merge_operation, "delay"),
            patch(
                "sentry.tasks.maintain_issue_merge_and_unmerge_operations.metrics.gauge"
            ) as gauge,
        ):
            maintain_issue_merge_and_unmerge_operations()
        gauge.assert_has_calls(
            [
                call(
                    "issue_merge.operations",
                    3,
                    tags={"kind": "merge", "cell": cell, "status": "running"},
                    sample_rate=1.0,
                ),
                call(
                    "issue_merge.operations.waiting_for_snuba",
                    2,
                    tags={"kind": "merge", "cell": cell},
                    sample_rate=1.0,
                ),
                call(
                    "issue_merge.operations",
                    1,
                    tags={"kind": "unmerge", "cell": cell, "status": "needs_attention"},
                    sample_rate=1.0,
                ),
                call(
                    "issue_merge.operations",
                    0,
                    tags={"kind": "unmerge", "cell": cell, "status": "complete"},
                    sample_rate=1.0,
                ),
                call(
                    "issue_merge.operations.waiting_for_snuba",
                    0,
                    tags={"kind": "unmerge", "cell": cell},
                    sample_rate=1.0,
                ),
            ],
            any_order=True,
        )

    def test_disabled_schedule_dispatches_nothing(self) -> None:
        self.create_merge_at_poll_step()
        with (
            self.options({"issues.merge-completion.poll-batch-size": 0}),
            patch.object(poll_issue_merge_operation, "delay") as dispatch,
        ):
            maintain_issue_merge_and_unmerge_operations()
        dispatch.assert_not_called()
