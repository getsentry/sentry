from threading import Barrier
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from django.db import connections

from sentry import buffer, eventstream
from sentry.issues.models.groupderiveddata import GroupDerivedData
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    OperationFailureReason,
    OperationStatus,
)
from sentry.models.group import Group
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.grouphash import GroupHash
from sentry.models.groupmeta import GroupMeta
from sentry.models.groupredirect import GroupRedirect
from sentry.models.grouprelease import GroupRelease
from sentry.models.userreport import UserReport
from sentry.services import eventstore
from sentry.similarity import _make_index_backend, features
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import advance_if_events_moved
from sentry.tasks.merge import merge_groups, next_merge_object_batch, start_merge_groups
from sentry.tasks.post_process import fetch_buffered_group_stats
from sentry.tasks.run_merge_operation import LEASE, run_merge_operation
from sentry.taskworker.selfchain_idempotency import already_spawned, mark_spawned
from sentry.testutils.cases import SnubaTestCase, TestCase, TransactionTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.redis import mock_redis_buffer
from sentry.utils import redis
from sentry.utils.cache import cache
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor

# Use the default redis client as a cluster client in the similarity index
index = _make_index_backend(redis.redis_clusters.get_binary("default"))


class ResumableMergeTest(TestCase):
    def create_merge(self, sources: list[Group], survivor: Group) -> IssueMergeOperation:
        return self.create_issue_merge_operation(
            [source.id for source in sources],
            survivor.id,
            batch_cursor={
                "eventstream_state": {"transaction_id": "test-merge"},
            },
        )

    def test_resume_on_either_side_of_source_deletion(self) -> None:
        first = self.create_group(times_seen=3, num_comments=1, first_seen=before_now(days=4))
        second = self.create_group(times_seen=5, num_comments=2, last_seen=before_now())
        survivor = self.create_group(
            times_seen=10,
            num_comments=1,
            first_seen=before_now(days=2),
            last_seen=before_now(days=1),
        )
        operation = self.create_merge([first, second], survivor)
        later_hash = GroupHash.objects.create(project=self.project, group=first, hash="a" * 32)
        samples = {
            str(first.id): None,
            str(second.id): {"event_id": "b" * 32, "event_day": before_now().date().isoformat()},
        }
        original_delete = Group.delete

        def interrupted_delete(group: Group) -> None:
            original_delete(group)
            raise RuntimeError("worker interrupted before commit")

        with (
            patch(
                "sentry.tasks.run_merge_operation.get_merge_samples", return_value=samples
            ) as sample,
            patch.object(run_merge_operation, "delay") as dispatch,
        ):
            run_merge_operation(self.project.id, operation.id)
            args = dispatch.call_args.args
            operation.update(lease_expires_at=before_now(minutes=1))
            run_merge_operation(*args)
            later_hash.refresh_from_db()
            assert later_hash.group_id == survivor.id
            with (
                patch.object(Group, "delete", interrupted_delete),
                pytest.raises(RuntimeError, match="before commit"),
            ):
                run_merge_operation(*args)
            survivor.refresh_from_db()
            operation.refresh_from_db()
            assert survivor.times_seen == 10
            assert Group.objects.filter(id=first.id).exists()
            assert not GroupRedirect.objects.filter(previous_group_id=first.id).exists()
            assert operation.batch_cursor["source_index"] == 0

            operation.update(lease_expires_at=before_now(minutes=1))
            with (
                patch.object(
                    run_merge_operation, "delay", side_effect=RuntimeError("lost continuation")
                ),
                pytest.raises(RuntimeError, match="lost continuation"),
            ):
                run_merge_operation(self.project.id, operation.id)
            survivor.refresh_from_db()
            operation.refresh_from_db()
            assert survivor.times_seen == 13
            assert survivor.first_seen == first.first_seen
            assert not Group.objects.filter(id=first.id).exists()
            assert operation.batch_cursor["source_index"] == 1

            run_merge_operation(*args)  # Redelivery from the original worker.
            operation.update(lease_expires_at=before_now(minutes=1))
            run_merge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            assert operation.batch_cursor["source_index"] == len(operation.source_group_ids)
            assert operation.historical_cutoff is None
            state = operation.batch_cursor["eventstream_state"]
            operation.update(lease_expires_at=before_now(minutes=1))
            cutoff = before_now()
            with (
                freeze_time(cutoff),
                patch.object(eventstream.backend, "end_merge", return_value=cutoff) as send,
            ):
                run_merge_operation(self.project.id, operation.id)
                run_merge_operation(*dispatch.call_args.args)
            send.assert_called_once_with(state, cutoff=cutoff)
        sample.assert_called_once()
        survivor.refresh_from_db()
        operation.refresh_from_db()
        assert survivor.times_seen == 18
        assert survivor.num_comments == 4
        assert survivor.last_seen == second.last_seen
        assert (
            GroupRedirect.objects.filter(
                group=survivor, previous_group_id__in=[first.id, second.id]
            ).count()
            == 2
        )
        assert operation.sample_event_ids_by_source == samples
        assert operation.historical_cutoff == cutoff
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA

    def test_release_batches_follow_destination_key_order(self) -> None:
        survivor = self.create_group()
        first, second = self.create_release(), self.create_release()
        production = self.create_environment(name="production")
        staging = self.create_environment(name="staging")
        keys = [(first, production), (first, staging), (second, production)]
        seen = before_now()

        for order in (keys, keys[::-1]):
            source = self.create_group()
            rows = [
                GroupRelease.get_or_create(source, release, environment, seen)
                for release, environment in order
            ]

            batch = next_merge_object_batch(source, survivor, limit=2)
            assert batch is not None
            expected = sorted(rows, key=lambda row: (row.release_id, row.environment))
            assert batch.objects == expected[:2]

    def test_environment_batches_follow_destination_key_order(self) -> None:
        survivor = self.create_group()
        environments = [self.create_environment(), self.create_environment()]

        for order in (environments, environments[::-1]):
            source = self.create_group()
            rows = [GroupEnvironment.get_or_create(source.id, env.id)[0] for env in order]

            batch = next_merge_object_batch(source, survivor)
            assert batch is not None
            assert batch.objects == sorted(rows, key=lambda row: row.environment_id)

    def test_merge_moves_release_and_refreshes_last_release(self) -> None:
        source, survivor = self.create_group(), self.create_group()
        older, newer = self.create_release(), self.create_release()
        environment = self.create_environment()
        GroupRelease.get_or_create(survivor, older, environment, before_now(days=2))
        link = GroupRelease.get_or_create(source, newer, environment, before_now(days=1))
        assert survivor.get_last_release() == older.version

        operation = self.create_merge([source], survivor)
        with (
            self.capture_on_commit_callbacks(execute=True),
            self.tasks(),
            patch(
                "sentry.tasks.run_merge_operation.get_merge_samples",
                return_value={str(source.id): None},
            ),
            patch.object(eventstream.backend, "end_merge", return_value=before_now()),
        ):
            run_merge_operation(self.project.id, operation.id)

        link.refresh_from_db()
        assert link.group_id == survivor.id
        assert cache.get(GroupRelease.get_cache_key(source.id, newer.id, environment.name)) is None
        assert survivor.get_last_release() == newer.version
        assert survivor.get_first_release() == older.version

    def test_logs_a_successful_batch(self) -> None:
        source, survivor = self.create_group(), self.create_group()
        group_hash = GroupHash.objects.create(project=self.project, group=source, hash="b" * 32)
        operation = self.create_merge([source], survivor)
        operation.update(
            batch_cursor={"eventstream_state": {}, "source_index": 0},
            sample_event_ids_by_source={str(source.id): None},
        )
        with (
            patch.object(run_merge_operation, "delay"),
            self.assertLogs("sentry.issues.merge_logging", level="INFO") as logs,
        ):
            run_merge_operation(self.project.id, operation.id)

        [batch] = [record for record in logs.records if record.msg == "issue_merge.batch_complete"]
        fields = vars(batch)
        assert fields["operation_id"] == operation.id
        assert fields["kind"] == "merge"
        assert fields["source_group_id"] == source.id
        assert fields["destination_group_id"] == survivor.id
        assert fields["rows_processed"] == 1
        assert fields["last_object_id"] == group_hash.id

    def test_uncertain_send_waits_for_polling_without_resending(self) -> None:
        state = {"transaction_id": "saved"}
        cutoff = before_now(minutes=1)
        event_id = "b" * 32
        operation = self.create_issue_merge_operation(
            [1],
            self.create_group().id,
            sample_event_ids_by_source={
                "1": {"event_id": event_id, "event_day": cutoff.date().isoformat()}
            },
            batch_cursor={"source_index": 1, "eventstream_state": state},
        )

        def interrupted_send(*args: Any, **kwargs: Any) -> None:
            operation.refresh_from_db()
            assert operation.status == OperationStatus.WAITING_FOR_SNUBA
            assert operation.historical_cutoff == kwargs["cutoff"] == cutoff
            assert operation.worker_token is None
            raise RuntimeError("send interrupted")

        with (
            freeze_time(cutoff),
            patch.object(eventstream.backend, "end_merge", side_effect=interrupted_send) as send,
        ):
            with pytest.raises(RuntimeError, match="send interrupted"):
                run_merge_operation(self.project.id, operation.id)
            run_merge_operation(self.project.id, operation.id)
        send.assert_called_once_with(state, cutoff=cutoff)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA
        assert operation.batch_cursor == {"eventstream_state": state}
        assert operation.historical_cutoff == cutoff
        with patch(
            "sentry.issues.merge_completion.raw_snql_query",
            return_value={"data": [{"event_id": event_id}]},
        ):
            assert advance_if_events_moved(operation)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.COMPLETE
        assert operation.batch_cursor == {}

    def test_redelivered_continuation_does_not_move_the_next_source(self) -> None:
        first, second = self.create_group(), self.create_group()
        operation = self.create_issue_merge_operation(
            [first.id, second.id],
            self.create_group().id,
            sample_event_ids_by_source={str(first.id): None, str(second.id): None},
            batch_cursor={"source_index": 0, "eventstream_state": {}},
        )
        token = operation.claim(lease_duration=LEASE)
        assert token is not None
        with (
            patch(
                "sentry.tasks.run_merge_operation.current_task",
                return_value=SimpleNamespace(id=uuid4().hex),
            ),
            patch.object(run_merge_operation, "delay") as dispatch,
        ):
            run_merge_operation(self.project.id, operation.id, str(token))
            run_merge_operation(self.project.id, operation.id, str(token))

        dispatch.assert_called_once_with(self.project.id, operation.id, str(token))
        operation.refresh_from_db()
        assert operation.batch_cursor["source_index"] == 1
        assert not Group.objects.filter(id=first.id).exists()
        assert Group.objects.filter(id=second.id).exists()

    def test_missing_source_reports_failure_once(self) -> None:
        source = self.create_group()
        operation = self.create_merge([source], self.create_group())
        source.delete()
        with patch("sentry.tasks.base.metrics.incr") as incr:
            with self.assertLogs("sentry.issues.merge_logging", level="WARNING") as logs:
                assert run_merge_operation(operation.project_id, operation.id) is False
            [failure] = logs.records
            assert failure.msg == "issue_merge.needs_attention"
            assert vars(failure)["operation_id"] == operation.id
            assert vars(failure)["reason"] == "source_missing"
            incr.assert_any_call(
                "group.update.async_response", sample_rate=1.0, tags={"status": 500}
            )
            incr.reset_mock()
            run_merge_operation(operation.project_id, operation.id)
            incr.assert_any_call(
                "group.update.async_response", sample_rate=1.0, tags={"status": 200}
            )
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.SOURCE_MISSING

    def test_destination_deleted_after_sampling(self) -> None:
        source = self.create_group()
        destination = self.create_group()
        operation = self.create_issue_merge_operation(
            [source.id],
            destination.id,
            sample_event_ids_by_source={str(source.id): None},
            batch_cursor={"source_index": 0, "eventstream_state": {}},
        )
        destination.delete()

        assert run_merge_operation(operation.project_id, operation.id) is False

        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.DESTINATION_MISSING
        assert operation.batch_cursor["source_index"] == 0
        assert Group.objects.filter(id=source.id).exists()

    def test_backend_without_a_historical_move_reports_failure(self) -> None:
        operation = self.create_issue_merge_operation(
            [1],
            self.create_group().id,
            sample_event_ids_by_source={"1": None},
            batch_cursor={"eventstream_state": {}, "source_index": 1},
        )
        with (
            patch.object(eventstream.backend, "end_merge", return_value=None),
            patch("sentry.tasks.base.metrics.incr") as incr,
        ):
            assert run_merge_operation(operation.project_id, operation.id) is False
        incr.assert_any_call("group.update.async_response", sample_rate=1.0, tags={"status": 500})
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.END_MERGE_UNSUPPORTED

    def test_timed_out_merge_keeps_its_saved_command_for_investigation(self) -> None:
        cutoff = before_now(hours=26)
        cursor = {"eventstream_state": {"transaction_id": "saved"}}
        operation = self.create_issue_merge_operation(
            [1],
            self.create_group().id,
            status=OperationStatus.WAITING_FOR_SNUBA,
            historical_cutoff=cutoff,
            sample_event_ids_by_source={
                "1": {"event_id": "b" * 32, "event_day": cutoff.date().isoformat()}
            },
            batch_cursor=cursor,
        )
        with patch("sentry.issues.merge_completion.raw_snql_query", return_value={"data": []}):
            assert not advance_if_events_moved(operation)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.SNUBA_MOVE_CONFIRMATION_TIMED_OUT
        assert operation.batch_cursor == cursor

    def test_tracking_only_merge_cannot_be_claimed_by_the_new_worker(self) -> None:
        operation = self.create_issue_merge_operation([1], self.create_group().id)
        run_merge_operation(operation.project_id, operation.id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.QUEUED
        assert operation.worker_token is None

    def test_paused_worker_can_resume_without_sampling_again(self) -> None:
        source = self.create_group()
        operation = self.create_merge([source], self.create_group())
        with (
            patch(
                "sentry.tasks.run_merge_operation.get_merge_samples",
                return_value={str(source.id): None},
            ) as sample,
            patch.object(run_merge_operation, "delay") as dispatch,
        ):
            run_merge_operation(self.project.id, operation.id)
            operation.update(lease_expires_at=before_now(minutes=1))
            with patch(
                "sentry.tasks.run_merge_operation.killswitch_matches_context", return_value=True
            ):
                run_merge_operation(*dispatch.call_args.args)
                operation.refresh_from_db()
                assert operation.status == OperationStatus.QUEUED
                assert operation.failure_reason is None
                assert operation.worker_token is None
                assert operation.lease_expires_at is None
                run_merge_operation(self.project.id, operation.id)
                assert Group.objects.filter(id=source.id).exists()
            run_merge_operation(self.project.id, operation.id)
        sample.assert_called_once()
        assert not Group.objects.filter(id=source.id).exists()

    def test_paused_task_cannot_release_a_replacement_workers_claim(self) -> None:
        operation = self.create_merge([self.create_group()], self.create_group())
        first_token = operation.claim(lease_duration=LEASE)
        assert first_token is not None
        operation.update(lease_expires_at=before_now(minutes=1))
        replacement_token = operation.claim(lease_duration=LEASE)
        assert replacement_token is not None

        with patch(
            "sentry.tasks.run_merge_operation.killswitch_matches_context", return_value=True
        ):
            run_merge_operation(self.project.id, operation.id, str(first_token))

        operation.refresh_from_db()
        assert operation.status == OperationStatus.MOVING
        assert operation.worker_token == replacement_token


class ConcurrentMergeTest(TransactionTestCase):
    def test_two_merges_contribute_to_the_same_survivor(self) -> None:
        survivor = self.create_group(times_seen=8)
        sources = [self.create_group(times_seen=count) for count in (2, 4)]
        operations = [
            self.create_issue_merge_operation(
                [source.id],
                survivor.id,
                sample_event_ids_by_source={str(source.id): None},
                batch_cursor={
                    "source_index": 0,
                    "eventstream_state": {},
                },
            )
            for source in sources
        ]
        ready = Barrier(2)

        def finish_scan(source: Group, destination: Group) -> None:
            # Both workers have already read the same survivor count.
            assert destination.times_seen == 8
            ready.wait(timeout=10)

        def finish_source(operation: IssueMergeOperation) -> None:
            try:
                run_merge_operation(operation.project_id, operation.id)
            finally:
                connections.close_all()

        with (
            patch(
                "sentry.tasks.run_merge_operation.next_merge_object_batch", side_effect=finish_scan
            ),
            patch.object(run_merge_operation, "delay"),
            ContextPropagatingThreadPoolExecutor(max_workers=2) as executor,
        ):
            list(executor.map(finish_source, operations))
        survivor.refresh_from_db()
        assert survivor.times_seen == 14
        assert GroupRedirect.objects.filter(group=survivor).count() == 2


@patch.object(features, "index", new=index)
class MergeGroupTest(TestCase, SnubaTestCase):
    @patch("sentry.eventstream.backend")
    def test_merge_calls_eventstream(self, mock_eventstream: MagicMock) -> None:
        group1 = self.create_group(self.project)
        group2 = self.create_group(self.project)

        eventstream_state: dict[str, Any] = {"key": "value"}

        with self.tasks():
            merge_groups([group1.id], group2.id, eventstream_state=eventstream_state)

        mock_eventstream.end_merge.assert_called_once_with(eventstream_state)

    def test_sampling_failure_still_sends_end_message(self) -> None:
        source = self.create_group()
        survivor = self.create_group()
        operation = self.create_issue_merge_operation([source.id], survivor.id)
        state = {"previous_group_ids": [source.id]}
        cutoff = before_now(seconds=1)
        with (
            self.tasks(),
            patch(
                "sentry.issues.merge_tracking.bulk_get_latest_event_samples",
                side_effect=RuntimeError("unavailable"),
            ) as sample,
            patch.object(eventstream.backend, "end_merge", return_value=cutoff) as send,
        ):
            start_merge_groups(
                [source.id], survivor.id, eventstream_state=state, operation_id=operation.id
            )
        sample.assert_called_once()
        send.assert_called_once_with(state)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA
        assert operation.historical_cutoff == cutoff
        assert operation.sample_event_ids_by_source == {}

    def test_tracked_merge_stopped_by_killswitch(self) -> None:
        source = self.create_group()
        destination = self.create_group()
        operation = self.create_issue_merge_operation([source.id], destination.id)
        with self.options({"merge.killswitch-projects": [{"project_id": source.project_id}]}):
            assert merge_groups([source.id], destination.id, operation_id=operation.id) is False
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.LEGACY_KILLSWITCH

    def test_merge_without_an_end_message_needs_attention(self) -> None:
        source = self.create_group()
        survivor = self.create_group()
        operation = self.create_issue_merge_operation([source.id], survivor.id)
        with self.tasks(), patch.object(eventstream.backend, "end_merge") as send:
            merge_groups([source.id], survivor.id, operation_id=operation.id)
        send.assert_not_called()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.HISTORICAL_CUTOFF_MISSING

        assert operation.historical_cutoff is None

    def test_missing_destination_marks_merge_as_needing_attention(self) -> None:
        source = self.create_group()
        destination = self.create_group()
        operation = self.create_issue_merge_operation([source.id], destination.id)
        destination.delete()

        assert (
            merge_groups([source.id], operation.destination_group_id, operation_id=operation.id)
            is False
        )

        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.DESTINATION_MISSING

    @patch("sentry.tasks.merge.current_task")
    def test_selfchain_skips_when_already_spawned(self, mock_current_task: MagicMock) -> None:
        # A prior delivery of this activation already spawned its continuation.
        mock_current_task.return_value = SimpleNamespace(id="merge-act-skip")
        mark_spawned("merge_groups", "merge-act-skip")

        with patch.object(merge_groups, "delay") as mock_delay:
            # Ids need not exist: the guard short-circuits before any DB access.
            result = merge_groups([111, 222], 333, transaction_id="txn")

        assert result is True
        assert mock_delay.call_count == 0

    @patch("sentry.tasks.merge.current_task")
    def test_selfchain_marks_and_dedupes_across_deliveries(
        self, mock_current_task: MagicMock
    ) -> None:
        group1 = self.create_group(self.project)
        group2 = self.create_group(self.project)
        target = self.create_group(self.project)
        mock_current_task.return_value = SimpleNamespace(id="merge-act-dedupe")

        with patch.object(merge_groups, "delay") as mock_delay:
            # First delivery processes group1, leaves group2 -> spawns the continuation once.
            merge_groups([group1.id, group2.id], target.id)
            assert mock_delay.call_count == 1
            assert already_spawned("merge_groups", "merge-act-dedupe") is True

            # Broker re-pend: same activation id, same original payload -> no-op, no new spawn.
            merge_groups([group1.id, group2.id], target.id)
            assert mock_delay.call_count == 1

    @patch("sentry.tasks.merge.mark_spawned")
    @patch("sentry.tasks.merge.current_task", return_value=None)
    def test_selfchain_noop_without_activation(
        self, mock_current_task: MagicMock, mock_mark: MagicMock
    ) -> None:
        # Synchronous/eager path (e.g. the initial direct call) has no current activation, so the
        # guard is inert and existing behavior is preserved.
        group1 = self.create_group(self.project)
        group2 = self.create_group(self.project)
        target = self.create_group(self.project)

        with patch.object(merge_groups, "delay") as mock_delay:
            merge_groups([group1.id, group2.id], target.id)
            assert mock_delay.call_count == 1

        assert mock_mark.call_count == 0

    def test_merge_group_environments(self) -> None:
        group1 = self.create_group(self.project)

        GroupEnvironment.objects.create(group_id=group1.id, environment_id=1)

        group2 = self.create_group(self.project)

        GroupEnvironment.objects.create(group_id=group2.id, environment_id=1)

        GroupEnvironment.objects.create(group_id=group2.id, environment_id=2)

        with self.tasks():
            merge_groups([group1.id], group2.id)

        assert list(
            GroupEnvironment.objects.filter(group_id=group2.id)
            .order_by("environment")
            .values_list("environment_id", flat=True)
        ) == [1, 2]

    def test_merge_makes_progress_during_ingestion(self) -> None:
        source, survivor = self.create_group(), self.create_group()
        release = self.create_release()
        environment = self.create_environment()
        fingerprint = GroupHash.objects.create(project=self.project, group=source, hash="a" * 32)
        GroupEnvironment.get_or_create(source.id, environment.id)
        GroupRelease.get_or_create(source, release, environment, before_now(days=2))

        # One batch each for the fingerprint, environment and release, with an
        # incoming event resolving its issue through the fingerprint after each batch.
        for _ in range(3):
            batch = next_merge_object_batch(source, survivor)
            assert batch is not None
            with self.capture_on_commit_callbacks(execute=True):
                batch.move(survivor, None)

            fingerprint.refresh_from_db()
            current_group = fingerprint.group
            assert current_group is not None
            GroupEnvironment.get_or_create(current_group.id, environment.id)
            GroupRelease.get_or_create(current_group, release, environment, before_now(minutes=1))

        assert fingerprint.group_id == survivor.id
        assert next_merge_object_batch(source, survivor) is None

    def test_merge_combines_release_dates_per_environment(self) -> None:
        source, survivor = self.create_group(), self.create_group()
        release = self.create_release()
        production, staging = self.create_environment(), self.create_environment()
        first, last = before_now(days=4), before_now(days=1)
        link = GroupRelease.get_or_create(source, release, production, first)
        link.update(last_seen=last)
        shared = GroupRelease.get_or_create(survivor, release, production, before_now(days=2))
        separate = GroupRelease.get_or_create(source, release, staging, before_now(days=3))

        with self.capture_on_commit_callbacks(execute=True), self.tasks():
            merge_groups([source.id], survivor.id)

        assert not GroupRelease.objects.filter(group_id=source.id).exists()
        separate.refresh_from_db()
        assert separate.group_id == survivor.id
        merged = GroupRelease.get_or_create(survivor, release, production, first)
        assert merged.id == shared.id
        assert (merged.first_seen, merged.last_seen) == (first, last)

    def test_merge_keeps_environment_first_seen_and_release_together(self) -> None:
        source, survivor = self.create_group(), self.create_group()
        env, other = self.create_environment(), self.create_environment()
        first, later = before_now(days=3), before_now(days=1)
        release = self.create_release()
        GroupEnvironment.get_or_create(source.id, env.id, defaults={"first_seen": first})
        GroupEnvironment.get_or_create(
            survivor.id,
            env.id,
            defaults={"first_seen": later, "first_release": release},
        )
        GroupEnvironment.get_or_create(source.id, other.id, defaults={"first_seen": later})
        GroupEnvironment.get_or_create(
            survivor.id, other.id, defaults={"first_seen": first, "first_release": release}
        )

        with self.capture_on_commit_callbacks(execute=True), self.tasks():
            merge_groups([source.id], survivor.id)

        merged, created = GroupEnvironment.get_or_create(survivor.id, env.id)
        assert not created
        assert merged.first_seen == first
        assert merged.first_release_id is None
        unchanged, _ = GroupEnvironment.get_or_create(survivor.id, other.id)
        assert (unchanged.first_seen, unchanged.first_release_id) == (first, release.id)

    def test_merge_with_event_integrity(self) -> None:
        project = self.create_project()
        event1 = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": before_now(seconds=1).isoformat(),
                "fingerprint": ["group-1"],
                "extra": {"foo": "bar"},
            },
            project_id=project.id,
        )
        group1 = event1.group
        assert group1 is not None
        event2 = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": before_now(seconds=1).isoformat(),
                "fingerprint": ["group-2"],
                "extra": {"foo": "baz"},
            },
            project_id=project.id,
        )
        group2 = event2.group
        assert group2 is not None

        with self.tasks():
            eventstream_state = eventstream.backend.start_merge(project.id, [group1.id], group2.id)
            merge_groups([group1.id], group2.id)
            eventstream.backend.end_merge(eventstream_state)

        assert not Group.objects.filter(id=group1.id).exists()

        fetched_event1 = eventstore.backend.get_event_by_id(project.id, event1.event_id)
        assert fetched_event1 is not None
        assert fetched_event1.group_id == group2.id
        assert fetched_event1.data["extra"]["foo"] == "bar"

        fetched_event2 = eventstore.backend.get_event_by_id(project.id, event2.event_id)
        assert fetched_event2 is not None
        assert fetched_event2.group_id == group2.id
        assert fetched_event2.data["extra"]["foo"] == "baz"

    def test_merge_creates_redirect(self) -> None:
        groups = [self.create_group() for _ in range(0, 3)]

        with self.tasks():
            merge_groups([groups[0].id], groups[1].id)

        assert not Group.objects.filter(id=groups[0].id).exists()
        assert (
            GroupRedirect.objects.filter(
                group_id=groups[1].id, previous_group_id=groups[0].id
            ).count()
            == 1
        )

        with self.tasks():
            merge_groups([groups[1].id], groups[2].id)

        assert not Group.objects.filter(id=groups[1].id).exists()
        assert GroupRedirect.objects.filter(group_id=groups[2].id).count() == 2

    def test_merge_updates_tag_values_seen(self) -> None:
        project = self.create_project()
        event1 = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": before_now(seconds=1).isoformat(),
                "fingerprint": ["group-1"],
                "tags": {"foo": "bar"},
                "environment": self.environment.name,
            },
            project_id=project.id,
        )
        event2 = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": before_now(seconds=1).isoformat(),
                "fingerprint": ["group-2"],
                "tags": {"foo": "bar"},
                "environment": self.environment.name,
            },
            project_id=project.id,
        )
        target = event1.group
        assert target is not None
        other = event2.group
        assert other is not None

        with self.tasks():
            merge_groups([other.id], target.id)

        assert not Group.objects.filter(id=other.id).exists()

    def test_merge_with_group_meta(self) -> None:
        project1 = self.create_project()
        event1 = self.store_event(data={}, project_id=project1.id)
        group1 = event1.group
        assert group1 is not None

        project2 = self.create_project()
        event2 = self.store_event(data={}, project_id=project2.id)
        group2 = event2.group
        assert group2 is not None

        GroupMeta.objects.create(group=group1, key="github:tid", value="134")

        GroupMeta.objects.create(group=group1, key="other:tid", value="567")

        GroupMeta.objects.create(group=group2, key="other:tid", value="abc")

        GroupMeta.objects.populate_cache([group1, group2])

        assert GroupMeta.objects.get_value(group1, "github:tid") == "134"
        assert GroupMeta.objects.get_value(group2, "other:tid") == "abc"
        assert not GroupMeta.objects.get_value(group2, "github:tid")
        assert GroupMeta.objects.get_value(group1, "other:tid") == "567"

        with self.tasks():
            merge_groups([group1.id], group2.id)

        assert not Group.objects.filter(id=group1.id).exists()

        GroupMeta.objects.clear_local_cache()
        GroupMeta.objects.populate_cache([group1, group2])

        assert not GroupMeta.objects.get_value(group1, "github:tid")
        assert not GroupMeta.objects.get_value(group1, "other:tid")
        assert GroupMeta.objects.get_value(group2, "github:tid") == "134"
        assert GroupMeta.objects.get_value(group2, "other:tid") == "abc"

    def test_user_report_merge(self) -> None:
        project1 = self.create_project()
        event1 = self.store_event(data={}, project_id=project1.id)
        group1 = event1.group
        assert group1 is not None

        project2 = self.create_project()
        group2 = self.create_group(project2)
        ur = UserReport.objects.create(
            project_id=project1.id, group_id=group1.id, event_id=event1.event_id
        )

        with self.tasks():
            merge_groups([group1.id], group2.id)

        assert not Group.objects.filter(id=group1.id).exists()

        assert UserReport.objects.get(id=ur.id).group_id == group2.id

    @mock_redis_buffer()
    def test_merge_includes_pending_buffer_increments(self) -> None:
        project = self.create_project()
        old_group = self.create_group(project)
        new_group = self.create_group(project)

        old_group.update(times_seen=100)
        new_group.update(times_seen=50)

        buffer.backend.incr(Group, {"times_seen": 10}, {"id": old_group.id})
        buffer.backend.incr(Group, {"times_seen": 5}, {"id": old_group.id})

        buffer.backend.incr(Group, {"times_seen": 3}, {"id": new_group.id})

        with self.tasks():
            merge_groups([old_group.id], new_group.id)

        assert Group.objects.filter(id=old_group.id).exists() is False

        new_group.refresh_from_db()
        assert new_group.times_seen == 165  # 50 + 100 + 15
        fetch_buffered_group_stats(new_group)
        assert new_group.times_seen_pending == 3
        assert new_group.times_seen_with_pending == 168

    def test_merge_invalidates_derived_data(self) -> None:
        project = self.create_project()
        old_group = self.create_group(project)
        new_group = self.create_group(project)

        # new_group has a log entry that its GDD cursor already reflects.
        new_entry = self.create_group_action_log_entry(
            group=new_group, date_added=before_now(minutes=5)
        )
        derived = GroupDerivedData.objects.create(
            group=new_group,
            cursor_date=new_entry.date_added,
            cursor_id=new_entry.id,
        )
        # old_group has a historical entry that will be reassigned to
        # new_group by the merge — a history rewrite from new_group's view.
        old_entry = self.create_group_action_log_entry(
            group=old_group, date_added=before_now(minutes=10)
        )

        with self.tasks():
            merge_groups([old_group.id], new_group.id)

        assert Group.objects.filter(id=old_group.id).exists() is False

        # The derived data is rebuilt to reflect both merged log entries.
        rebuilt = GroupDerivedData.objects.get(group_id=new_group.id)
        assert rebuilt.id == derived.id  # soft rebuild: same row, updated
        old_entry.refresh_from_db()
        # Latest entry (new_entry) determines the final cursor.
        assert rebuilt.cursor_date == new_entry.date_added
        assert rebuilt.cursor_id == new_entry.id

    @mock_redis_buffer()
    def test_merge_original_group_id(self) -> None:
        project = self.create_project()
        old_group = self.create_group(project)
        new_group = self.create_group(project)

        gale = self.create_group_action_log_entry(group=old_group)

        with self.tasks():
            merge_groups([old_group.id], new_group.id)

        assert Group.objects.filter(id=old_group.id).exists() is False

        gale.refresh_from_db()
        assert gale.group_id == new_group.id
        assert gale.original_group_id == old_group.id


class StartMergeGroupsTest(TestCase):
    def test_saves_samples_before_first_batch_and_reuses_them_on_redelivery(self) -> None:
        source = self.create_group()
        survivor = self.create_group()
        operation = self.create_issue_merge_operation([source.id], survivor.id)
        state = {"previous_group_ids": [source.id]}
        event_sample = {"event_id": "a" * 32, "event_day": before_now().date().isoformat()}
        with (
            patch.object(merge_groups, "delay") as dispatch,
            patch(
                "sentry.issues.merge_tracking.bulk_get_latest_event_samples",
                return_value={source.id: event_sample},
            ) as sample,
        ):
            start_merge_groups(
                [source.id], survivor.id, eventstream_state=state, operation_id=operation.id
            )
            dispatch.assert_called_once()
            operation.refresh_from_db()
            assert operation.sample_event_ids_by_source == {str(source.id): event_sample}

            start_merge_groups(
                [source.id], survivor.id, eventstream_state=state, operation_id=operation.id
            )
            sample.assert_called_once()

    def test_delegates_to_merge_groups(self) -> None:
        group1 = self.create_group(self.project)
        group2 = self.create_group(self.project)
        target = self.create_group(self.project)

        with patch.object(merge_groups, "delay") as mock_delay:
            result = start_merge_groups(
                from_object_ids=[group1.id, group2.id],
                to_object_id=target.id,
                transaction_id="txn-123",
                eventstream_state={"key": "value"},
            )

        assert result is True
        mock_delay.assert_called_once_with(
            from_object_ids=[group1.id, group2.id],
            to_object_id=target.id,
            transaction_id="txn-123",
            eventstream_state={"key": "value"},
        )

    def test_validates_missing_params(self) -> None:
        assert start_merge_groups(from_object_ids=None, to_object_id=1) is False
        assert start_merge_groups(from_object_ids=[], to_object_id=1) is False
        assert start_merge_groups(from_object_ids=[1], to_object_id=None) is False
