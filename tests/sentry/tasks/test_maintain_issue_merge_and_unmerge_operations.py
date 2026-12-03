from unittest.mock import call, patch

from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    OperationStatus,
)
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import (
    maintain_issue_merge_and_unmerge_operations,
    poll_issue_merge_operation,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.types.cell import get_local_cell


class MaintainIssueMergeAndUnmergeOperationsTest(TestCase):
    def create_merge_for_polling(
        self, status: OperationStatus = OperationStatus.WAITING_FOR_SNUBA
    ) -> IssueMergeOperation:
        return self.create_issue_merge_operation(
            [1], 2, status=status, historical_cutoff=before_now()
        )

    def test_poll_skips_completion_timing_if_another_worker_completed_the_move(self) -> None:
        operation = self.create_merge_for_polling()

        def complete_during_check(merge: IssueMergeOperation) -> bool:
            merge.update(status=OperationStatus.COMPLETE)
            return True

        with (
            patch.object(
                IssueMergeOperation,
                "check_for_snuba_completion",
                autospec=True,
                side_effect=complete_during_check,
            ),
            patch(
                "sentry.tasks.maintain_issue_merge_and_unmerge_operations.metrics.timing"
            ) as timing,
        ):
            poll_issue_merge_operation("merge", operation.id, operation.project_id)
        timing.assert_not_called()

    def test_pages_each_table_and_revisits_pending_rows(self) -> None:
        older = self.create_merge_for_polling()
        newer = self.create_merge_for_polling()
        unmerge = self.create_issue_unmerge_operation(
            5,
            ["a" * 32],
            status=OperationStatus.WAITING_FOR_SNUBA,
            historical_cutoff=before_now(),
        )
        self.create_issue_merge_operation([6], 7)
        self.create_issue_unmerge_operation(8, ["b" * 32], status=OperationStatus.MOVING)
        for status in (OperationStatus.COMPLETE, OperationStatus.NEEDS_ATTENTION):
            self.create_merge_for_polling(status)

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
            newest = self.create_merge_for_polling()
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

    def test_reports_all_operations_even_when_the_poll_batch_is_full(self) -> None:
        self.create_merge_for_polling()
        self.create_merge_for_polling()
        self.create_issue_merge_operation([3], 4, status=OperationStatus.MOVING)
        self.create_issue_unmerge_operation(5, ["a" * 32], status=OperationStatus.NEEDS_ATTENTION)
        self.create_issue_unmerge_operation(6, ["b" * 32], status=OperationStatus.REFRESHING_SOURCE)
        cell = get_local_cell().name
        with (
            self.options({"issues.merge-completion.poll-batch-size": 1}),
            patch.object(poll_issue_merge_operation, "delay"),
            patch("sentry.tasks.refresh_unmerge_source.refresh_unmerge_source_group_records.delay"),
            patch(
                "sentry.tasks.maintain_issue_merge_and_unmerge_operations.metrics.gauge"
            ) as gauge,
        ):
            maintain_issue_merge_and_unmerge_operations()
        gauge.assert_has_calls(
            [
                call(
                    "issue_merge.operations",
                    1,
                    tags={"kind": "merge", "cell": cell, "status": "moving"},
                    sample_rate=1.0,
                ),
                call(
                    "issue_merge.operations",
                    2,
                    tags={"kind": "merge", "cell": cell, "status": "waiting_for_snuba"},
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
                    1,
                    tags={"kind": "unmerge", "cell": cell, "status": "refreshing_source"},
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
        self.create_merge_for_polling()
        with (
            self.options({"issues.merge-completion.poll-batch-size": 0}),
            patch.object(poll_issue_merge_operation, "delay") as dispatch,
        ):
            maintain_issue_merge_and_unmerge_operations()
        dispatch.assert_not_called()
