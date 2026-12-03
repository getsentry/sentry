from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest
from sentry_protos.taskbroker.v1.taskbroker_pb2 import RetryState
from taskbroker_client.state import CurrentTaskState
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry.debug_files.artifact_bundle_objectstore_migration.tasks import (
    enqueue_shard,
    migrate_shard,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.utils.locking import UnableToAcquireLock

TASKS = "sentry.debug_files.artifact_bundle_objectstore_migration.tasks"
KILLSWITCH = "artifact-bundles.objectstore-migration.enabled"


def task_state(retries_remaining: bool) -> CurrentTaskState:
    return CurrentTaskState(
        id="activation-id",
        namespace="debug-files-migration",
        taskname="migrate_shard",
        attempt=0,
        processing_deadline_duration=600,
        retries_remaining=retries_remaining,
    )


class ArtifactBundleObjectstoreMigrationTaskTest(TestCase):
    def test_page_self_chains_or_completes(self) -> None:
        bundles = [self.create_artifact_bundle(use_objectstore=False) for _ in range(3)]
        ordered_ids = sorted(bundle.id for bundle in bundles)

        with (
            patch(f"{TASKS}._BUNDLES_PER_ACTIVATION", 2),
            patch(f"{TASKS}.migrate_artifact_bundle") as migrate_one,
            patch.object(migrate_shard, "apply_async_with_future") as enqueue_successor,
        ):
            # full page → self-chain with inclusive cursor below lowest processed
            migrate_shard(shard_id=0, num_shards=1, cursor=ordered_ids[-1])
            assert [c.args[0].id for c in migrate_one.call_args_list] == [
                ordered_ids[2],
                ordered_ids[1],
            ]
            enqueue_successor.assert_called_once()
            assert enqueue_successor.call_args.kwargs["kwargs"] == {
                "shard_id": 0,
                "num_shards": 1,
                "cursor": ordered_ids[1] - 1,
            }
            # the delivery of the successor is awaited
            enqueue_successor.return_value.result.assert_called_once_with()

            migrate_one.reset_mock()
            enqueue_successor.reset_mock()

            # short page → done, no successor
            migrate_shard(shard_id=0, num_shards=1, cursor=ordered_ids[1] - 1)
            assert [c.args[0].id for c in migrate_one.call_args_list] == [ordered_ids[0]]
            enqueue_successor.assert_not_called()

    def test_only_migrates_file_backed_bundles_of_its_shard(self) -> None:
        bundles = [self.create_artifact_bundle(use_objectstore=False) for _ in range(4)]
        migrated = self.create_artifact_bundle(use_objectstore=False)
        migrated.update(file=None, storage_path="migrated")

        with (
            patch(f"{TASKS}.migrate_artifact_bundle") as migrate_one,
            patch.object(migrate_shard, "apply_async_with_future"),
        ):
            migrate_shard(shard_id=1, num_shards=2, cursor=migrated.id)

        assert [c.args[0].id for c in migrate_one.call_args_list] == sorted(
            (bundle.id for bundle in bundles if bundle.id % 2 == 1), reverse=True
        )

    def test_successor_is_enqueued_after_releasing_the_lock(self) -> None:
        self.create_artifact_bundle(use_objectstore=False)
        bundle = self.create_artifact_bundle(use_objectstore=False)
        events: list[str] = []

        @contextmanager
        def acquire() -> Generator[None]:
            events.append("acquired")
            try:
                yield
            finally:
                events.append("released")

        with (
            patch(f"{TASKS}._BUNDLES_PER_ACTIVATION", 1),
            patch(f"{TASKS}.locks.get") as get_lock,
            patch(
                f"{TASKS}.migrate_artifact_bundle",
                side_effect=lambda _: events.append("migrated"),
            ),
            patch.object(
                migrate_shard,
                "apply_async_with_future",
                side_effect=lambda **_: events.append("enqueued"),
            ),
        ):
            get_lock.return_value.acquire = acquire
            migrate_shard(shard_id=0, num_shards=1, cursor=bundle.id)

        assert events == ["acquired", "migrated", "released", "enqueued"]

    def test_successor_is_recorded_only_once_delivered(self) -> None:
        self.create_artifact_bundle(use_objectstore=False)
        bundle = self.create_artifact_bundle(use_objectstore=False)

        with (
            patch(f"{TASKS}._BUNDLES_PER_ACTIVATION", 1),
            patch(f"{TASKS}.current_task", return_value=task_state(retries_remaining=True)),
            patch(f"{TASKS}.migrate_artifact_bundle"),
            patch(f"{TASKS}.mark_spawned") as mark_spawned,
            patch("sentry.utils.retries.time.sleep"),
            patch.object(migrate_shard, "apply_async_with_future") as enqueue_successor,
        ):
            enqueue_successor.return_value.result.side_effect = RuntimeError("not delivered")
            with pytest.raises(RuntimeError, match="not delivered"):
                migrate_shard(shard_id=0, num_shards=1, cursor=bundle.id)
            # the produce is retried before the activation fails
            assert enqueue_successor.call_count == 3
            mark_spawned.assert_not_called()

            enqueue_successor.return_value.result.side_effect = None
            migrate_shard(shard_id=0, num_shards=1, cursor=bundle.id)
            mark_spawned.assert_called_once_with(
                "artifact_bundles_objectstore_migration_shard", "activation-id"
            )

    def test_redelivered_activation_does_not_enqueue_a_second_successor(self) -> None:
        bundle = self.create_artifact_bundle(use_objectstore=False)

        with (
            patch(f"{TASKS}.current_task", return_value=task_state(retries_remaining=True)),
            patch(f"{TASKS}.already_spawned", return_value=True),
            patch(f"{TASKS}.migrate_artifact_bundle") as migrate_one,
            patch.object(migrate_shard, "apply_async_with_future") as enqueue_successor,
        ):
            migrate_shard(shard_id=0, num_shards=1, cursor=bundle.id)

        migrate_one.assert_not_called()
        enqueue_successor.assert_not_called()

    def test_held_lock_fails_the_activation(self) -> None:
        with (
            patch(f"{TASKS}.locks.get") as get_lock,
            patch(f"{TASKS}.migrate_artifact_bundle") as migrate_one,
            patch.object(migrate_shard, "apply_async_with_future") as enqueue_successor,
        ):
            get_lock.return_value.acquire.side_effect = UnableToAcquireLock()
            with pytest.raises(UnableToAcquireLock):
                migrate_shard(shard_id=2, num_shards=64, cursor=100)

        migrate_one.assert_not_called()
        enqueue_successor.assert_not_called()

    def test_failure_is_logged_and_raised(self) -> None:
        bundle = self.create_artifact_bundle(use_objectstore=False)
        extra = {
            "shard_id": 0,
            "num_shards": 1,
            "cursor": bundle.id,
            "activation_attempt": 0,
            "failed_artifact_bundle_id": bundle.id,
        }

        with (
            patch(f"{TASKS}.migrate_artifact_bundle", side_effect=RuntimeError("boom")),
            patch(f"{TASKS}.logger") as logger,
            patch(f"{TASKS}.current_task") as current_task,
            patch.object(migrate_shard, "apply_async_with_future") as enqueue_successor,
        ):
            current_task.return_value = task_state(retries_remaining=True)
            with pytest.raises(RuntimeError, match="boom"):
                migrate_shard(shard_id=0, num_shards=1, cursor=bundle.id)
            logger.warning.assert_called_once_with(
                "artifact_bundles.objectstore_migration.shard_retrying",
                extra=extra,
                exc_info=True,
            )
            logger.exception.assert_not_called()

            current_task.return_value = task_state(retries_remaining=False)
            with pytest.raises(RuntimeError, match="boom"):
                migrate_shard(shard_id=0, num_shards=1, cursor=bundle.id)
            logger.exception.assert_called_once_with(
                "artifact_bundles.objectstore_migration.shard_failed", extra=extra
            )

        enqueue_successor.assert_not_called()

    def test_retries_any_failure(self) -> None:
        retry = migrate_shard.retry
        assert retry is not None
        first_attempt = RetryState(attempts=0, max_attempts=60)

        assert retry.should_retry(first_attempt, RuntimeError())
        assert retry.should_retry(first_attempt, UnableToAcquireLock())
        assert retry.should_retry(first_attempt, ProcessingDeadlineExceeded())
        assert not retry.should_retry(RetryState(attempts=59, max_attempts=60), RuntimeError())

    def test_killswitch_stops_the_shard(self) -> None:
        self.create_artifact_bundle(use_objectstore=False)
        bundle = self.create_artifact_bundle(use_objectstore=False)

        with (
            patch(f"{TASKS}.migrate_artifact_bundle") as migrate_one,
            patch.object(migrate_shard, "apply_async_with_future") as enqueue_successor,
        ):
            with override_options({KILLSWITCH: False}):
                migrate_shard(shard_id=0, num_shards=1, cursor=bundle.id)
            migrate_one.assert_not_called()

            # the killswitch is also checked before each bundle
            enabled = iter([True, True, False])
            with patch(f"{TASKS}._is_enabled", side_effect=lambda: next(enabled)):
                migrate_shard(shard_id=0, num_shards=1, cursor=bundle.id)
            migrate_one.assert_called_once()

        enqueue_successor.assert_not_called()

    def test_enqueue_shard_raises_when_delivery_fails(self) -> None:
        delivery = MagicMock()
        delivery.result.side_effect = RuntimeError("not delivered")

        with (
            patch("sentry.utils.retries.time.sleep"),
            patch.object(migrate_shard, "apply_async_with_future", return_value=delivery),
            pytest.raises(RuntimeError, match="not delivered"),
        ):
            enqueue_shard(shard_id=0, num_shards=1, cursor=10)
