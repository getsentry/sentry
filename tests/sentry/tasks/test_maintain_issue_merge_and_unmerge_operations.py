from datetime import timedelta
from unittest.mock import call, patch
from uuid import uuid4

import pytest
from django.utils import timezone

from sentry.issues.merge_completion import SnubaCompletion
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    OperationFailureReason,
    OperationStatus,
)
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import (
    MAX_RECOVERY_ATTEMPTS,
    maintain_issue_merge_and_unmerge_operations,
    poll_issue_merge_operation,
)
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.tasks.run_merge_operation import run_merge_operation
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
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

        def complete_during_check(merge: IssueMergeOperation) -> SnubaCompletion:
            merge.update(status=OperationStatus.COMPLETE)
            return SnubaCompletion(complete=True)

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

    def test_stale_timeout_cannot_mark_a_completed_merge_as_failed(self) -> None:
        operation = self.create_merge_for_polling()
        operation.update(historical_cutoff=before_now(days=2))

        def complete_during_check(merge: IssueMergeOperation) -> SnubaCompletion:
            assert merge.on_snuba_completion()
            return SnubaCompletion(complete=False)

        with patch.object(
            IssueMergeOperation,
            "check_for_snuba_completion",
            autospec=True,
            side_effect=complete_during_check,
        ):
            poll_issue_merge_operation("merge", operation.id, operation.project_id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.COMPLETE
        assert operation.failure_reason is None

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

    def test_polling_does_not_retry_refreshes_when_recovery_is_off(self) -> None:
        waiting = self.create_merge_for_polling()
        refresh = self.create_issue_unmerge_operation(
            1, [], status=OperationStatus.REFRESHING_SOURCE
        )
        refresh.update(date_updated=before_now(minutes=20))
        for size in (0, -1):
            with (
                self.options(
                    {
                        "issues.merge-recovery.batch-size": size,
                        "issues.merge-completion.poll-batch-size": 1,
                    }
                ),
                patch.object(poll_issue_merge_operation, "delay") as poll,
                patch.object(refresh_unmerge_source_group_records, "delay") as retry,
            ):
                maintain_issue_merge_and_unmerge_operations()
            poll.assert_called_once_with("merge", waiting.id, waiting.project_id)
            retry.assert_not_called()
        refresh.refresh_from_db()
        assert refresh.retries_without_progress == 0

    def test_recover_missed_dispatch_and_expired_lease(self) -> None:
        overdue = before_now(minutes=20)
        merge = self.create_issue_merge_operation([1], 2, batch_cursor={"eventstream_state": {}})
        unmerge = self.create_issue_unmerge_operation(3, ["a" * 32], destination_group_id=4)
        merge.update(date_updated=overdue)
        old_token = uuid4()
        unmerge.update(
            status=OperationStatus.MOVING,
            worker_token=old_token,
            lease_expires_at=overdue,
            date_updated=overdue,
        )
        with (
            self.assertLogs(
                "sentry.tasks.maintain_issue_merge_and_unmerge_operations", level="INFO"
            ) as logs,
            self.options({"issues.merge-recovery.batch-size": 5}),
            patch.object(run_merge_operation, "delay") as run_merge,
            patch.object(run_unmerge_operation, "delay") as run_unmerge,
        ):
            maintain_issue_merge_and_unmerge_operations()
            maintain_issue_merge_and_unmerge_operations()
        run_merge.assert_called_once_with(merge.project_id, merge.id)
        run_unmerge.assert_called_once_with(unmerge.project_id, unmerge.id)
        assert [r.msg for r in logs.records] == [
            "issue_merge.recovery_retry_requested",
            "issue_unmerge.recovery_retry_requested",
        ]
        merge_retry, unmerge_retry = (vars(r) for r in logs.records)
        assert (merge_retry["kind"], merge_retry["operation_id"]) == ("merge", merge.id)
        assert merge_retry["batch_cursor"] == {}
        assert merge_retry["lease_expires_at"] is None
        assert (unmerge_retry["kind"], unmerge_retry["operation_id"]) == ("unmerge", unmerge.id)
        assert unmerge_retry["lease_expires_at"] == overdue.isoformat()
        assert (
            merge_retry["retries_without_progress"]
            == unmerge_retry["retries_without_progress"]
            == 1
        )
        merge.refresh_from_db()
        unmerge.refresh_from_db()
        assert merge.failure_reason is None
        assert unmerge.failure_reason is None
        assert merge.retries_without_progress == unmerge.retries_without_progress == 1
        assert unmerge.destination_group_id == 4
        lease = timedelta(minutes=10)
        new_token = unmerge.claim(lease_duration=lease)
        assert new_token is not None
        assert not unmerge.renew_move_lease(old_token, lease)
        with unmerge.apply_batch(
            worker_token=new_token, next_cursor={"eventstream_state": {}}, lease_duration=lease
        ):
            pass
        unmerge.refresh_from_db()
        assert unmerge.retries_without_progress == 0

    def test_recovery_records_the_attempt_even_when_dispatch_fails(self) -> None:
        operation = self.create_issue_unmerge_operation(3, ["a" * 32])
        operation.update(date_updated=before_now(minutes=20))
        with (
            self.options({"issues.merge-recovery.batch-size": 1}),
            self.assertLogs("sentry.tasks.maintain_issue_merge_and_unmerge_operations") as logs,
            patch.object(
                run_unmerge_operation, "delay", side_effect=RuntimeError("enqueue failed")
            ),
            pytest.raises(RuntimeError, match="enqueue failed"),
        ):
            maintain_issue_merge_and_unmerge_operations()
        [requested] = logs.records
        assert requested.msg == "issue_unmerge.recovery_retry_requested"
        assert vars(requested)["operation_id"] == operation.id
        operation.refresh_from_db()
        assert (
            vars(requested)["retries_without_progress"] == operation.retries_without_progress == 1
        )

    def test_recovers_queued_unmerge_with_empty_cursor(self) -> None:
        unmerge = self.create_issue_unmerge_operation(3, ["a" * 32])
        assert unmerge.status == OperationStatus.QUEUED
        assert unmerge.batch_cursor == {}
        unmerge.update(date_updated=before_now(minutes=20))
        with (
            self.options({"issues.merge-recovery.batch-size": 1}),
            patch.object(run_unmerge_operation, "delay") as dispatch,
        ):
            maintain_issue_merge_and_unmerge_operations()
        dispatch.assert_called_once_with(unmerge.project_id, unmerge.id)
        unmerge.refresh_from_db()
        assert unmerge.retries_without_progress == 1

    def test_recovery_skips_tracking_only_active_and_historical_work(self) -> None:
        overdue = before_now(minutes=20)
        complete = self.create_merge_for_polling(OperationStatus.COMPLETE)
        legacy_in_flight = self.create_issue_unmerge_operation(
            4,
            ["b" * 32],
            status=OperationStatus.MOVING,
            destination_group_id=5,
            batch_cursor={"timestamp": "2020-01-01", "event_id": "e" * 32},
        )
        live = self.create_issue_merge_operation(
            [6],
            7,
            status=OperationStatus.MOVING,
            worker_token=uuid4(),
            lease_expires_at=timezone.now() + timedelta(minutes=5),
            batch_cursor={"eventstream_state": {}},
        )
        waiting = self.create_merge_for_polling()
        waiting.update(batch_cursor={"eventstream_state": {}})
        repair = self.create_issue_unmerge_operation(
            8,
            ["d" * 32],
            status=OperationStatus.NEEDS_ATTENTION,
        )
        for operation in (complete, legacy_in_flight, live, waiting, repair):
            operation.update(date_updated=overdue)
        with (
            self.options(
                {
                    "issues.merge-recovery.batch-size": 10,
                    "issues.merge-completion.poll-batch-size": 5,
                }
            ),
            patch.object(run_merge_operation, "delay") as run_merge,
            patch.object(run_unmerge_operation, "delay") as run_unmerge,
            patch.object(poll_issue_merge_operation, "delay") as poll,
        ):
            maintain_issue_merge_and_unmerge_operations()
        run_merge.assert_not_called()
        run_unmerge.assert_not_called()
        poll.assert_called_once_with("merge", waiting.id, waiting.project_id)
        for operation in (complete, legacy_in_flight, live, waiting, repair):
            operation.refresh_from_db()
            assert operation.retries_without_progress == 0

    def test_paused_project_does_not_consume_retries_or_starve_another_project(self) -> None:
        eligible = self.create_issue_unmerge_operation(1, [])
        paused = self.create_issue_unmerge_operation(2, [], project=self.create_project())
        for operation in (eligible, paused):
            operation.update(date_updated=before_now(minutes=20))
        with (
            self.options({"issues.merge-recovery.batch-size": 1}),
            patch.object(run_unmerge_operation, "delay") as run,
        ):
            with self.options({"unmerge.killswitch-projects": [{"project_id": paused.project_id}]}):
                maintain_issue_merge_and_unmerge_operations()
                run.assert_not_called()
                maintain_issue_merge_and_unmerge_operations()
                run.assert_called_once_with(eligible.project_id, eligible.id)
                paused.refresh_from_db()
                assert paused.retries_without_progress == 0
            maintain_issue_merge_and_unmerge_operations()
            assert run.call_args == call(paused.project_id, paused.id)

    def test_stalled_refresh_has_one_retry_budget_even_when_polling_is_on(self) -> None:
        refresh = self.create_issue_unmerge_operation(
            5,
            [],
            status=OperationStatus.REFRESHING_SOURCE,
            historical_cutoff=before_now(),
        )
        refresh.update(date_updated=before_now(minutes=20))
        with (
            self.options(
                {
                    "issues.merge-recovery.batch-size": 2,
                    "issues.merge-completion.poll-batch-size": 2,
                }
            ),
            patch.object(refresh_unmerge_source_group_records, "delay") as dispatch,
        ):
            maintain_issue_merge_and_unmerge_operations()
            maintain_issue_merge_and_unmerge_operations()
        dispatch.assert_called_once_with(refresh.project_id, refresh.id)
        refresh.refresh_from_db()
        assert refresh.retries_without_progress == 1
        assert refresh.status == OperationStatus.REFRESHING_SOURCE

    def test_exhausted_queued_merge_and_source_refresh_record_distinct_reasons(self) -> None:
        merge = self.create_issue_merge_operation([1], 2)
        refresh = self.create_issue_unmerge_operation(
            3, [], status=OperationStatus.REFRESHING_SOURCE
        )
        for operation in (merge, refresh):
            operation.update(
                date_updated=before_now(minutes=20), retries_without_progress=MAX_RECOVERY_ATTEMPTS
            )
        with self.options({"issues.merge-recovery.batch-size": 2}):
            maintain_issue_merge_and_unmerge_operations()
        merge.refresh_from_db()
        refresh.refresh_from_db()
        assert merge.status == refresh.status == OperationStatus.NEEDS_ATTENTION
        assert merge.failure_reason == OperationFailureReason.MOVE_RETRIES_EXHAUSTED
        assert refresh.failure_reason == OperationFailureReason.SOURCE_REFRESH_RETRIES_EXHAUSTED

    def test_unmerge_worker_dies_on_final_attempt(self) -> None:
        operation = self.create_issue_unmerge_operation(
            1, ["a" * 32], status=OperationStatus.MOVING
        )
        expired = before_now(minutes=20)
        operation.update(
            worker_token=uuid4(),
            lease_expires_at=expired,
            date_updated=expired,
            retries_without_progress=MAX_RECOVERY_ATTEMPTS,
        )
        with (
            self.options({"issues.merge-recovery.batch-size": 1}),
            patch.object(run_unmerge_operation, "delay") as dispatch,
            patch("sentry.tasks.maintain_issue_merge_and_unmerge_operations.logger.error") as alert,
        ):
            maintain_issue_merge_and_unmerge_operations()
            maintain_issue_merge_and_unmerge_operations()

        dispatch.assert_not_called()
        alert.assert_called_once_with(
            "issue_unmerge.needs_attention",
            extra={
                "kind": "unmerge",
                "operation_id": operation.id,
                "project_id": operation.project_id,
                "status": OperationStatus.MOVING,
                "batch_cursor": {},
                "lease_expires_at": expired.isoformat(),
                "reason": "retries_exhausted",
                "retries_without_progress": MAX_RECOVERY_ATTEMPTS,
            },
        )
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.MOVE_RETRIES_EXHAUSTED
        assert operation.worker_token is None
        assert operation.lease_expires_at is None

    def test_live_worker_renewing_during_recovery_keeps_its_last_attempt(self) -> None:
        operation = self.create_issue_merge_operation(
            [1],
            2,
            batch_cursor={"eventstream_state": {}},
            status=OperationStatus.MOVING,
        )
        token = uuid4()
        overdue = before_now(minutes=20)
        operation.update(
            worker_token=token,
            lease_expires_at=overdue,
            date_updated=overdue,
            retries_without_progress=MAX_RECOVERY_ATTEMPTS,
        )

        def renew_before_recovery(*args: object) -> bool:
            assert operation.renew_move_lease(token, timedelta(minutes=10))
            return False

        with (
            self.options({"issues.merge-recovery.batch-size": 1}),
            patch(
                "sentry.tasks.maintain_issue_merge_and_unmerge_operations.killswitch_matches_context",
                side_effect=renew_before_recovery,
            ),
            patch("sentry.tasks.maintain_issue_merge_and_unmerge_operations.logger.error") as alert,
        ):
            maintain_issue_merge_and_unmerge_operations()
        alert.assert_not_called()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.MOVING
        assert operation.failure_reason is None
        assert operation.worker_token == token
