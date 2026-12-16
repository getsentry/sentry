from __future__ import annotations

import functools
import hashlib
import itertools
import logging
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest import mock
from unittest.mock import patch

import pytest
from django.db import OperationalError, connections, router
from django.utils import timezone

from sentry import eventstream, nodestore, release_health, tsdb
from sentry.db.models.fields.bounded import BoundedPositiveIntegerField
from sentry.issues.action_log.types import (
    ActionSource,
    GroupActionType,
    first_seen_idempotency_key,
)
from sentry.issues.models.groupactionlogentry import GroupActionLogEntry
from sentry.issues.models.issuemergeoperation import (
    IssueUnmergeOperation,
    OperationFailureReason,
    OperationStatus,
)
from sentry.models.activity import Activity
from sentry.models.environment import Environment
from sentry.models.group import Group
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.grouphash import GroupHash
from sentry.models.grouprelease import GroupRelease
from sentry.models.release import Release
from sentry.models.userreport import UserReport
from sentry.services.eventstore.models import GroupEvent
from sentry.similarity import _make_index_backend, features
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import (
    MAX_RECOVERY_ATTEMPTS,
    maintain_issue_merge_and_unmerge_operations,
    poll_issue_merge_operation,
)
from sentry.tasks.merge import merge_groups
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
from sentry.tasks.unmerge import (
    get_caches,
    get_fingerprint,
    get_group_backfill_attributes,
    get_group_creation_attributes,
    publish_destination_first_seen,
    repair_denormalizations,
    start_unmerge,
    unmerge,
)
from sentry.taskworker.selfchain_idempotency import mark_spawned
from sentry.testutils.cases import SnubaTestCase, TestCase, TransactionTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.tsdb.base import TSDBModel
from sentry.utils import redis

# Use the default redis client as a cluster client in the similarity index
index = _make_index_backend(redis.redis_clusters.get_binary("default"))


@patch.object(features, "index", new=index)
class UnmergeTestCase(TestCase, SnubaTestCase):
    def test_resume_at_each_committed_boundary(self) -> None:
        timestamp = before_now(minutes=2).replace(microsecond=0)
        data = {
            "message": "selected",
            "environment": "prod",
            "release": "v1",
            "timestamp": timestamp.isoformat(),
        }
        first = self.store_group_event(dict(data))
        second = self.store_group_event(dict(data))
        source = first.group
        group_hash = GroupHash.objects.get(project=self.project, group=source)
        GroupHash.objects.create(project=self.project, group_id=source.id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(source.id, [group_hash.hash])
        report = self.create_userreport(project=self.project)
        report.update(group_id=source.id, event_id=first.event_id)

        with (
            patch.object(run_unmerge_operation, "delay") as dispatch,
            patch("sentry.tasks.run_unmerge_operation.MAX_EVENTS", 1),
            patch.object(
                eventstream.backend, "end_unmerge", wraps=eventstream.backend.end_unmerge
            ) as end,
        ):
            with (
                patch.object(Group.objects, "create", side_effect=RuntimeError("interrupted")),
                pytest.raises(RuntimeError, match="interrupted"),
            ):
                run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            group_hash.refresh_from_db()
            assert operation.destination_group_id is None
            assert group_hash.state == GroupHash.State.UNLOCKED
            operation.update(lease_expires_at=before_now(minutes=1))
            run_unmerge_operation(self.project.id, operation.id)
            operation = IssueUnmergeOperation.objects.get(project=self.project, id=operation.id)
            group_hash.refresh_from_db()
            assert group_hash.state == GroupHash.State.LOCKED_IN_MIGRATION
            old_token = str(operation.worker_token)
            destination_id = operation.destination_group_id
            assert destination_id is not None
            assert operation.batch_cursor == {}
            destination = Group.objects.get(id=destination_id)
            assert destination.times_seen == 0
            # Lose the worker after its start message, before the hash move commits.
            with (
                patch(
                    "sentry.tasks.run_unmerge_operation.move_hashes_and_record_activity",
                    side_effect=RuntimeError,
                ),
                pytest.raises(RuntimeError),
            ):
                run_unmerge_operation(self.project.id, operation.id, str(operation.worker_token))
            group_hash.refresh_from_db()
            assert group_hash.group_id == source.id
            operation.update(lease_expires_at=before_now(minutes=1))
            run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            assert GroupHash.objects.get(id=group_hash.id).group_id == destination_id
            committed_state = operation.batch_cursor["eventstream_state"]
            token = str(operation.worker_token)
            run_unmerge_operation(self.project.id, operation.id, old_token)
            with (
                self.assertLogs("sentry.issues.merge_logging", level="INFO") as failed_batch,
                patch(
                    "sentry.tasks.run_unmerge_operation.repair_group_release_data",
                    side_effect=RuntimeError,
                ),
                pytest.raises(RuntimeError),
            ):
                run_unmerge_operation(self.project.id, operation.id, token)
            destination.refresh_from_db()
            assert "issue_unmerge.batch_complete" not in [
                record.msg for record in failed_batch.records
            ]
            assert destination.times_seen == 0
            operation.refresh_from_db()
            assert "position" not in operation.batch_cursor

            operation.update(lease_expires_at=before_now(minutes=1))
            with patch.object(
                nodestore.backend, "get", side_effect=AssertionError("batch fetched a payload")
            ):
                run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            destination.refresh_from_db()
            assert destination.times_seen == 1
            assert operation.batch_cursor["position"]["event_id"] == max(
                first.event_id, second.event_id
            )
            operation.update(lease_expires_at=before_now(minutes=1))
            run_unmerge_operation(self.project.id, operation.id)
            run_unmerge_operation(*dispatch.call_args.args)
            operation.refresh_from_db()
            assert operation.status == OperationStatus.WAITING_FOR_SNUBA
            assert operation.historical_cutoff is not None
            assert operation.batch_cursor["samples_by_hash"] == {
                group_hash.hash: {
                    "event_id": max(first.event_id, second.event_id),
                    "event_day": timestamp.date().isoformat(),
                }
            }
            dispatch.reset_mock()
            run_unmerge_operation(self.project.id, operation.id)
            dispatch.assert_not_called()
            end.assert_called_once_with(committed_state, cutoff=operation.historical_cutoff)
        assert operation.destination_group_id == destination_id
        assert Activity.objects.filter(group=destination).count() == 1
        destination.refresh_from_db()
        assert destination.times_seen == 2
        assert destination.first_release and destination.first_release.version == "v1"
        assert GroupRelease.objects.get(group_id=destination_id).environment == "prod"
        report.refresh_from_db()
        assert report.group_id == destination_id
        group_hash.refresh_from_db()
        assert group_hash.state == GroupHash.State.UNLOCKED

    def test_disjoint_unmerges_from_one_source(self) -> None:
        source = self.store_group_event({"message": "stays"}).group
        a = self.store_group_event({"message": "moves to A"}).get_primary_hash()
        b = self.store_group_event({"message": "moves to B"}).get_primary_hash()
        GroupHash.objects.filter(project=self.project, hash__in=[a, b]).update(group_id=source.id)
        assert self.store_group_event({"message": "moves to A"}).group_id == source.id
        assert self.store_group_event({"message": "moves to B"}).group_id == source.id
        first = self.create_issue_unmerge_operation(source.id, [a])
        second = self.create_issue_unmerge_operation(source.id, [b])
        with patch.object(run_unmerge_operation, "delay"):
            run_unmerge_operation(self.project.id, first.id)
            run_unmerge_operation(self.project.id, second.id)
        first.refresh_from_db()
        second.refresh_from_db()
        with self.tasks():
            run_unmerge_operation(self.project.id, first.id, str(first.worker_token))
            run_unmerge_operation(self.project.id, second.id, str(second.worker_token))
        first.refresh_from_db()
        second.refresh_from_db()
        assert first.status == second.status == OperationStatus.WAITING_FOR_SNUBA
        assert first.destination_group_id != second.destination_group_id
        assert (
            GroupHash.objects.get(project=self.project, hash=a).group_id
            == first.destination_group_id
        )
        assert (
            GroupHash.objects.get(project=self.project, hash=b).group_id
            == second.destination_group_id
        )
        assert Group.objects.get(id=first.destination_group_id).times_seen == 1
        assert Group.objects.get(id=second.destination_group_id).times_seen == 1
        with patch.object(refresh_unmerge_source_group_records, "delay") as refresh:
            poll_issue_merge_operation("unmerge", first.id, self.project.id)
            poll_issue_merge_operation("unmerge", first.id, self.project.id)
        refresh.assert_called_once_with(self.project.id, first.id)
        with (
            patch.object(refresh_unmerge_source_group_records, "delay", side_effect=RuntimeError),
            pytest.raises(RuntimeError),
        ):
            poll_issue_merge_operation("unmerge", second.id, self.project.id)
        second.refresh_from_db()
        assert second.status == OperationStatus.REFRESHING_SOURCE
        assert second.batch_cursor == {}
        assert second.worker_token is None
        for operation in (first, second):
            operation.update(date_updated=before_now(minutes=20))
        with (
            self.options({"issues.merge-recovery.batch-size": 5}),
            self.tasks(),
            patch("sentry.issues.merge_completion.raw_snql_query") as historical_check,
        ):
            maintain_issue_merge_and_unmerge_operations()
        historical_check.assert_not_called()
        first.refresh_from_db()
        second.refresh_from_db()
        assert first.status == OperationStatus.COMPLETE
        assert second.status == OperationStatus.COMPLETE

    def test_delayed_continuation_renews_its_lease(self) -> None:
        event = self.store_group_event({"message": "selected"})
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [event.get_primary_hash()])
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            run_unmerge_operation(self.project.id, operation.id)
            continuation = dispatch.call_args.args
            operation.update(lease_expires_at=before_now(minutes=1))
            dispatch.reset_mock()
            run_unmerge_operation(*continuation)
            dispatch.assert_called_once_with(*continuation)
        operation.refresh_from_db()
        assert "eventstream_state" in operation.batch_cursor
        assert operation.lease_expires_at is not None
        assert operation.lease_expires_at > timezone.now()

    def test_redelivered_continuation_does_not_run_another_batch(self) -> None:
        event = self.store_group_event({"message": "selected"})
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [event.get_primary_hash()])
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            run_unmerge_operation(self.project.id, operation.id)
            continuation = dispatch.call_args.args
            dispatch.reset_mock()
            with patch(
                "sentry.tasks.run_unmerge_operation.current_task",
                return_value=SimpleNamespace(id=uuid.uuid4().hex),
            ):
                run_unmerge_operation(*continuation)
                operation.refresh_from_db()
                cursor_after_first_delivery = operation.batch_cursor
                run_unmerge_operation(*continuation)
            dispatch.assert_called_once_with(*continuation)
            operation.refresh_from_db()
            assert operation.batch_cursor == cursor_after_first_delivery

    def test_moves_events_that_reference_a_deleted_release(self) -> None:
        now = before_now(minutes=2).replace(microsecond=0)
        selected = self.store_group_event(
            {"message": "selected", "release": "kept", "timestamp": now.isoformat()}
        )
        for timestamp in (now - timedelta(minutes=1), now + timedelta(minutes=1)):
            self.store_group_event(
                {
                    "message": "selected",
                    "environment": "staging",
                    "release": "removed",
                    "timestamp": timestamp.isoformat(),
                }
            )
        removed = Release.objects.get(organization=self.organization, version="removed")
        with patch.object(release_health.backend, "check_has_health_data", return_value=False):
            removed.safe_delete()

        GroupHash.objects.create(project=self.project, group_id=selected.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(
            selected.group_id, [selected.get_primary_hash()]
        )
        with self.tasks():
            run_unmerge_operation(self.project.id, operation.id)

        operation.refresh_from_db()
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA
        destination = Group.objects.get(id=operation.destination_group_id)
        assert destination.times_seen == 3
        assert destination.first_release and destination.first_release.version == "kept"
        assert (
            GroupRelease.objects.get(group_id=destination.id).release_id
            == destination.first_release_id
        )
        staging = GroupEnvironment.objects.get(group=destination, environment__name="staging")
        assert staging.first_release_id is None
        assert staging.first_seen == now - timedelta(minutes=1)
        assert GroupHash.objects.get(group=destination).state == GroupHash.State.UNLOCKED

    def test_destination_last_seen_includes_events_arriving_after_creation(self) -> None:
        seed_time = before_now(minutes=3).replace(microsecond=0)
        later_time = seed_time + timedelta(minutes=1)
        self.store_group_event(
            {"message": "selected", "timestamp": (seed_time - timedelta(minutes=1)).isoformat()}
        )
        seed = self.store_group_event({"message": "selected", "timestamp": seed_time.isoformat()})
        GroupHash.objects.create(project=self.project, group_id=seed.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(seed.group_id, [seed.get_primary_hash()])
        with (
            patch.object(run_unmerge_operation, "delay") as dispatch,
            patch("sentry.tasks.run_unmerge_operation.MAX_EVENTS", 2),
        ):
            run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            destination = Group.objects.get(id=operation.destination_group_id)
            assert destination.last_seen == seed_time
            later = self.store_group_event(
                {"message": "selected", "timestamp": later_time.isoformat()}
            )
            assert later.group_id == seed.group_id
            run_unmerge_operation(*dispatch.call_args.args)  # Move the hashes.
            run_unmerge_operation(*dispatch.call_args.args)  # Copy the newest two events.
            run_unmerge_operation(*dispatch.call_args.args)  # Copy the oldest event.
        destination.refresh_from_db()
        assert destination.times_seen == 3
        assert destination.last_seen == later_time

    def test_requeued_unmerge_must_lock_every_selected_hash(self) -> None:
        event = self.store_group_event({"message": "selected"})
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        other = self.store_group_event({"message": "other fingerprint"})
        other_hash = GroupHash.objects.get(project=self.project, group_id=other.group_id)
        other_hash.update(group_id=event.group_id, state=GroupHash.State.LOCKED_IN_MIGRATION)
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(
            event.group_id, [group_hash.hash, other_hash.hash]
        )
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            assert operation.status == OperationStatus.NEEDS_ATTENTION
            assert (
                operation.failure_reason == OperationFailureReason.SELECTED_FINGERPRINTS_UNAVAILABLE
            )
            assert operation.batch_cursor == {}
            assert operation.worker_token is None
            assert operation.lease_expires_at is None

            operation.update(status=OperationStatus.QUEUED, failure_reason=None)
            run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            group_hash.refresh_from_db()
            assert operation.status == OperationStatus.NEEDS_ATTENTION
            assert (
                operation.failure_reason == OperationFailureReason.SELECTED_FINGERPRINTS_UNAVAILABLE
            )
            assert operation.batch_cursor == {}
            assert operation.destination_group_id is None
            assert group_hash.state != GroupHash.State.LOCKED_IN_MIGRATION
            dispatch.assert_not_called()

            other_hash.update(state=GroupHash.State.UNLOCKED)
            operation.update(status=OperationStatus.QUEUED, failure_reason=None)
            run_unmerge_operation(self.project.id, operation.id)
            dispatch.assert_called_once()
        operation = IssueUnmergeOperation.objects.get(project=self.project, id=operation.id)
        assert operation.batch_cursor == {}
        assert operation.destination_group_id is not None
        assert (
            GroupHash.objects.filter(
                project=self.project,
                group_id=event.group_id,
                state=GroupHash.State.LOCKED_IN_MIGRATION,
            ).count()
            == 2
        )

    def test_missing_source_stops_without_retrying(self) -> None:
        event = self.store_group_event({"message": "selected"})
        source = event.group
        GroupHash.objects.create(project=self.project, group_id=source.id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(source.id, [event.get_primary_hash()])
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            run_unmerge_operation(self.project.id, operation.id)
            source.delete()
            dispatch.reset_mock()
            operation.refresh_from_db()
            run_unmerge_operation(self.project.id, operation.id, str(operation.worker_token))
            dispatch.assert_not_called()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.SOURCE_MISSING
        assert operation.worker_token is None
        assert operation.batch_cursor == {}

    def test_maintenance_recovers_unmerge_after_nodestore_read_error(self) -> None:
        event = self.store_group_event({"message": "selected"})
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [group_hash.hash])
        with (
            patch.object(nodestore.backend, "get", side_effect=TimeoutError("Nodestore timed out")),
            pytest.raises(TimeoutError, match="Nodestore timed out"),
        ):
            run_unmerge_operation(self.project.id, operation.id)
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.MOVING
        assert operation.destination_group_id is None
        assert group_hash.group_id == event.group_id
        assert group_hash.state == GroupHash.State.UNLOCKED

        operation.update(
            date_updated=before_now(minutes=20), lease_expires_at=before_now(minutes=1)
        )
        with self.options({"issues.merge-recovery.batch-size": 1}), self.tasks():
            maintain_issue_merge_and_unmerge_operations()
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA
        assert operation.destination_group_id == group_hash.group_id != event.group_id
        assert operation.retries_without_progress == 0

    def test_maintenance_retries_missing_destination_event_payload(self) -> None:
        event = self.store_group_event({"message": "selected"})
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [group_hash.hash])
        with (
            patch.object(nodestore.backend, "get", return_value=None),
            patch.object(run_unmerge_operation, "delay") as dispatch,
        ):
            run_unmerge_operation(self.project.id, operation.id)
        dispatch.assert_not_called()
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.MOVING
        assert operation.failure_reason is None
        assert operation.destination_group_id is None
        assert operation.batch_cursor == {}
        assert group_hash.group_id == event.group_id
        assert group_hash.state == GroupHash.State.UNLOCKED

        operation.update(
            date_updated=before_now(minutes=20), lease_expires_at=before_now(minutes=1)
        )
        with self.options({"issues.merge-recovery.batch-size": 1}), self.tasks():
            maintain_issue_merge_and_unmerge_operations()
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA
        assert operation.failure_reason is None
        assert operation.destination_group_id == group_hash.group_id != event.group_id
        assert operation.retries_without_progress == 0

    def test_persistently_missing_destination_event_payload_exhausts_recovery(self) -> None:
        event = self.store_group_event({"message": "selected"})
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        operation = self.create_issue_unmerge_operation(event.group_id, [group_hash.hash])
        with (
            self.options({"issues.merge-recovery.batch-size": 1}),
            patch.object(nodestore.backend, "get", return_value=None),
            self.tasks(),
        ):
            run_unmerge_operation(self.project.id, operation.id)
            for attempt in range(1, MAX_RECOVERY_ATTEMPTS + 1):
                operation.update(
                    date_updated=before_now(minutes=20), lease_expires_at=before_now(minutes=1)
                )
                maintain_issue_merge_and_unmerge_operations()
                operation.refresh_from_db()
                assert operation.status == OperationStatus.MOVING
                assert operation.failure_reason is None
                assert operation.retries_without_progress == attempt

            operation.update(
                date_updated=before_now(minutes=20), lease_expires_at=before_now(minutes=1)
            )
            with self.assertLogs(
                "sentry.tasks.maintain_issue_merge_and_unmerge_operations", level="ERROR"
            ) as logs:
                maintain_issue_merge_and_unmerge_operations()
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.MOVE_RETRIES_EXHAUSTED
        assert operation.worker_token is None
        assert operation.destination_group_id is None
        assert group_hash.group_id == event.group_id
        assert group_hash.state == GroupHash.State.UNLOCKED
        [record] = logs.records
        assert record.getMessage() == "issue_unmerge.needs_attention"
        assert record.__dict__["reason"] == "retries_exhausted"
        assert record.__dict__["operation_id"] == operation.id

    def test_no_matching_event_before_destination_needs_attention_immediately(self) -> None:
        source = self.create_group()
        operation = self.create_issue_unmerge_operation(source.id, ["a" * 32])
        with self.options({"issues.merge-recovery.batch-size": 1}):
            run_unmerge_operation(self.project.id, operation.id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.NO_MATCHING_EVENTS
        assert operation.retries_without_progress == 0
        assert operation.worker_token is None
        assert operation.destination_group_id is None

    def test_killswitch_pauses_and_resumes_into_the_same_destination(self) -> None:
        event = self.store_group_event({"message": "selected"})
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [group_hash.hash])
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            run_unmerge_operation(self.project.id, operation.id)
            run_unmerge_operation(*dispatch.call_args.args)
            run_unmerge_operation(*dispatch.call_args.args)
            operation.refresh_from_db()
            cursor = operation.batch_cursor
            destination_id = operation.destination_group_id
            continuation = dispatch.call_args.args
            dispatch.reset_mock()
            with (
                self.options({"unmerge.killswitch-projects": [{"project_id": self.project.id}]}),
                patch.object(eventstream.backend, "end_unmerge") as end,
            ):
                run_unmerge_operation(*continuation)
                run_unmerge_operation(self.project.id, operation.id)
            end.assert_not_called()
            dispatch.assert_not_called()
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.QUEUED
        assert operation.failure_reason is None
        assert operation.worker_token is None
        assert operation.lease_expires_at is None
        assert operation.batch_cursor == cursor
        assert group_hash.state == GroupHash.State.LOCKED_IN_MIGRATION
        assert group_hash.group_id == destination_id

        with self.tasks():
            run_unmerge_operation(self.project.id, operation.id)
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA
        assert operation.destination_group_id == destination_id
        assert group_hash.state == GroupHash.State.UNLOCKED

    def test_missing_destination_stops_before_moving_hashes(self) -> None:
        event = self.store_group_event({"message": "selected"})
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        other = self.store_group_event({"message": "different fingerprint"})
        other_hash = GroupHash.objects.get(project=self.project, group_id=other.group_id)
        other_hash.update(group_id=event.group_id, state=GroupHash.State.LOCKED_IN_MIGRATION)
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [group_hash.hash])
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            Group.objects.get(id=operation.destination_group_id).delete()
            dispatch.reset_mock()
            with patch.object(eventstream.backend, "start_unmerge") as start:
                run_unmerge_operation(self.project.id, operation.id, str(operation.worker_token))
            start.assert_not_called()
            dispatch.assert_not_called()
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.DESTINATION_MISSING
        assert group_hash.group_id == event.group_id
        assert group_hash.state == GroupHash.State.UNLOCKED
        other_hash.refresh_from_db()
        assert other_hash.state == GroupHash.State.LOCKED_IN_MIGRATION

    def test_destination_deleted_during_start_releases_selected_hash(self) -> None:
        event = self.store_group_event({"message": "selected"})
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [group_hash.hash])
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            destination = Group.objects.get(id=operation.destination_group_id)

            def delete_destination(*args: Any) -> dict[str, str]:
                destination.delete()
                return {"transaction_id": "test"}

            with patch.object(eventstream.backend, "start_unmerge", side_effect=delete_destination):
                run_unmerge_operation(*dispatch.call_args.args)
            assert dispatch.call_count == 1
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.DESTINATION_MISSING
        assert operation.batch_cursor == {}
        assert group_hash.group_id == event.group_id
        assert group_hash.state == GroupHash.State.UNLOCKED

    def test_destination_deleted_after_last_batch_prevents_historical_move(self) -> None:
        event = self.store_group_event({"message": "selected"})
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [event.get_primary_hash()])
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            run_unmerge_operation(self.project.id, operation.id)
            run_unmerge_operation(*dispatch.call_args.args)  # Move the hashes.
            run_unmerge_operation(*dispatch.call_args.args)  # Process the matching event.
            operation.refresh_from_db()
            Group.objects.get(id=operation.destination_group_id).delete()
            with patch.object(eventstream.backend, "end_unmerge") as end:
                run_unmerge_operation(*dispatch.call_args.args)
            end.assert_not_called()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.DESTINATION_MISSING

    def test_missing_eventstream_state_releases_hashes(self) -> None:
        event = self.store_group_event({"message": "selected"})
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [group_hash.hash])
        with (
            self.tasks(),
            patch.object(eventstream.backend, "start_unmerge", return_value=None),
            patch.object(eventstream.backend, "end_unmerge") as send,
        ):
            run_unmerge_operation(self.project.id, operation.id)
        send.assert_not_called()
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.failure_reason == OperationFailureReason.END_UNMERGE_INPUTS_MISSING
        assert group_hash.state == GroupHash.State.UNLOCKED
        assert group_hash.group_id == operation.destination_group_id

    def test_unconfirmed_end_unmerge_keeps_command_without_resending(self) -> None:
        event = self.store_group_event({"message": "selected"})
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(event.group_id, [event.get_primary_hash()])
        with patch.object(eventstream.backend, "end_unmerge", side_effect=RuntimeError) as send:
            with self.tasks(), pytest.raises(RuntimeError):
                run_unmerge_operation(self.project.id, operation.id)
            operation.refresh_from_db()
            assert operation.status == OperationStatus.WAITING_FOR_SNUBA
            assert operation.historical_cutoff == send.call_args.kwargs["cutoff"]
            assert operation.batch_cursor["eventstream_state"] == send.call_args.args[0]
            assert (
                operation.batch_cursor["samples_by_hash"][event.get_primary_hash()]["event_id"]
                == event.event_id
            )
            assert operation.worker_token is None
            assert operation.lease_expires_at is None
            run_unmerge_operation(self.project.id, operation.id)
            send.assert_called_once()
        assert operation.historical_cutoff is not None
        with freeze_time(operation.historical_cutoff + timedelta(hours=72)):
            poll_issue_merge_operation("unmerge", operation.id, self.project.id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION

    def test_unmerge_waits_for_historical_samples_across_batches(self) -> None:
        source = self.store_group_event({"message": "stays"}).group
        first_hash = self.store_group_event({"message": "first"}).get_primary_hash()
        second_hash = self.store_group_event({"message": "second"}).get_primary_hash()
        GroupHash.objects.filter(project=self.project, hash__in=[first_hash, second_hash]).update(
            group=source
        )
        first = self.store_group_event({"message": "first"})
        second = self.store_group_event({"message": "second"})
        operation = self.create_issue_unmerge_operation(source.id, [first_hash, second_hash])
        with (
            self.tasks(),
            patch("sentry.tasks.run_unmerge_operation.MAX_EVENTS", 1),
            patch.object(eventstream.backend, "end_unmerge"),
        ):
            run_unmerge_operation(self.project.id, operation.id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA
        assert operation.batch_cursor["samples_by_hash"] == {
            first_hash: {
                "event_id": first.event_id,
                "event_day": first.datetime.date().isoformat(),
            },
            second_hash: {
                "event_id": second.event_id,
                "event_day": second.datetime.date().isoformat(),
            },
        }
        # Ingestion already routes both fingerprints to the destination.
        for message in ("first", "second"):
            new_event = self.store_group_event({"message": message})
            assert new_event.group_id == operation.destination_group_id
        assert not operation.check_for_snuba_completion().complete

    def test_refresh_source_from_remaining_events(self) -> None:
        timestamp = before_now(minutes=5).replace(microsecond=0)
        first = self.store_group_event(
            {
                "message": "remaining",
                "fingerprint": ["stays-on-source"],
                "environment": "prod",
                "release": "earlier",
                "timestamp": timestamp.isoformat(),
            }
        )
        last = self.store_group_event(
            {
                "message": "newest remaining event",
                "fingerprint": ["stays-on-source"],
                "level": "warning",
                "environment": "prod",
                "release": "later",
                "timestamp": (timestamp + timedelta(minutes=1)).isoformat(),
            }
        )
        source = first.group
        moved = self.store_group_event({"message": "moved event"})
        moved_hash = GroupHash.objects.get(project=self.project, group=moved.group)
        moved_hash.update(group=source)
        stale = self.store_group_event(
            {
                "message": "moved event",
                "environment": "moved",
                "release": "moved",
                "timestamp": (timestamp + timedelta(minutes=2)).isoformat(),
            }
        )
        assert stale.group_id == source.id
        moved_hash.update(group=moved.group)
        old_env = Environment.objects.get(organization_id=self.organization.id, name="moved")
        assert GroupEnvironment.objects.filter(group=source, environment=old_env).exists()
        source.update(
            times_seen=100,
            message="moved event",
            culprit="moved culprit",
            data=None,
            level=logging.ERROR,
        )
        operation = self.create_issue_unmerge_operation(
            source.id,
            [moved_hash.hash],
            status=OperationStatus.REFRESHING_SOURCE,
        )
        with (
            patch.object(Group, "update", side_effect=RuntimeError("write failed")),
            pytest.raises(RuntimeError, match="write failed"),
        ):
            refresh_unmerge_source_group_records(self.project.id, operation.id)
        operation.refresh_from_db()
        source.refresh_from_db()
        assert operation.status == OperationStatus.REFRESHING_SOURCE
        assert source.times_seen == 100
        assert GroupEnvironment.objects.filter(group=source, environment=old_env).exists()
        operation.update(
            date_updated=before_now(minutes=20), lease_expires_at=before_now(minutes=1)
        )
        with self.options({"issues.merge-recovery.batch-size": 1}), self.tasks():
            maintain_issue_merge_and_unmerge_operations()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.COMPLETE
        assert operation.worker_token is None
        assert operation.lease_expires_at is None
        source.refresh_from_db()
        assert source.times_seen == 2
        assert source.first_seen == first.datetime
        assert source.last_seen == last.datetime
        assert source.title == last.title
        assert source.message == last.search_message
        assert source.get_event_metadata() == last.get_event_metadata()
        assert source.level == logging.WARNING
        assert source.culprit != "moved culprit"
        assert source.first_release and source.first_release.version == "earlier"
        assert (
            GroupEnvironment.objects.get(group=source).first_release_id == source.first_release_id
        )
        assert GroupRelease.objects.filter(group_id=source.id).count() == 2

    def test_refresh_caps_source_times_seen(self) -> None:
        source = self.create_group()
        operation = self.create_issue_unmerge_operation(
            source.id,
            ["a" * 32],
            status=OperationStatus.REFRESHING_SOURCE,
        )
        limit = BoundedPositiveIntegerField.MAX_VALUE
        timestamp = before_now(minutes=5).isoformat()
        row = {"release": None, "first_seen": timestamp, "last_seen": timestamp}
        rows = [
            {**row, "environment": "prod", "times_seen": limit - 1},
            {**row, "environment": "staging", "times_seen": 2},
        ]
        with patch("sentry.tasks.refresh_unmerge_source.raw_query", return_value={"data": rows}):
            refresh_unmerge_source_group_records(self.project.id, operation.id)

        source.refresh_from_db()
        operation.refresh_from_db()
        assert source.times_seen == limit
        assert operation.status == OperationStatus.COMPLETE

    def test_refresh_preserves_links_created_during_the_snuba_read(self) -> None:
        source = self.create_group()
        operation = self.create_issue_unmerge_operation(
            source.id, ["a" * 32], status=OperationStatus.REFRESHING_SOURCE
        )
        environment = self.create_environment(project=self.project, name="new-environment")
        release = self.create_release(project=self.project)

        def ingest_during_read(**kwargs: Any) -> dict[str, Any]:
            GroupEnvironment.get_or_create(source.id, environment.id)
            GroupRelease.get_or_create(source, release, environment, timezone.now())
            return {"data": []}

        with patch("sentry.tasks.refresh_unmerge_source.raw_query", side_effect=ingest_during_read):
            refresh_unmerge_source_group_records(self.project.id, operation.id)

        operation.refresh_from_db()
        assert operation.status == OperationStatus.COMPLETE
        assert GroupEnvironment.objects.filter(group=source, environment=environment).exists()
        assert GroupRelease.objects.filter(
            group_id=source.id, release_id=release.id, environment=environment.name
        ).exists()

    def test_ingestion_can_recreate_a_release_link_deleted_by_refresh(self) -> None:
        source = self.create_group()
        operation = self.create_issue_unmerge_operation(
            source.id, ["a" * 32], status=OperationStatus.REFRESHING_SOURCE
        )
        environment = self.create_environment(project=self.project)
        release = self.create_release(project=self.project)
        original = GroupRelease.get_or_create(source, release, environment, timezone.now())

        with self.capture_on_commit_callbacks(execute=True):
            refresh_unmerge_source_group_records(self.project.id, operation.id)
        assert not GroupRelease.objects.filter(id=original.id).exists()

        recreated = GroupRelease.get_or_create(source, release, environment, timezone.now())
        assert recreated.id != original.id
        assert GroupRelease.objects.filter(id=recreated.id).exists()

    def test_killswitch_leaves_refresh_unclaimed_until_maintenance_resumes_it(self) -> None:
        source = self.create_group()
        operation = self.create_issue_unmerge_operation(
            source.id, ["a" * 32], status=OperationStatus.REFRESHING_SOURCE
        )
        with (
            self.options({"unmerge.killswitch-projects": [{"project_id": self.project.id}]}),
            patch("sentry.tasks.refresh_unmerge_source.raw_query") as query,
        ):
            refresh_unmerge_source_group_records(self.project.id, operation.id)
        query.assert_not_called()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.REFRESHING_SOURCE
        assert operation.worker_token is None
        assert operation.lease_expires_at is None

        operation.update(date_updated=before_now(minutes=20))
        with self.options({"issues.merge-recovery.batch-size": 1}), self.tasks():
            maintain_issue_merge_and_unmerge_operations()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.COMPLETE

    def test_replaced_refresh_worker_discards_its_results(self) -> None:
        source = self.create_group(times_seen=15)
        operation = self.create_issue_unmerge_operation(
            source.id,
            ["a" * 32],
            status=OperationStatus.REFRESHING_SOURCE,
        )

        def take_over(**kwargs: Any) -> dict[str, Any]:
            operation.update(lease_expires_at=before_now(minutes=1))
            assert operation.claim(
                status=OperationStatus.REFRESHING_SOURCE, lease_duration=timedelta(minutes=10)
            )
            return {"data": []}

        with patch("sentry.tasks.refresh_unmerge_source.raw_query", side_effect=take_over):
            refresh_unmerge_source_group_records(self.project.id, operation.id)
        source.refresh_from_db()
        operation.refresh_from_db()
        assert source.times_seen == 15
        assert operation.status == OperationStatus.REFRESHING_SOURCE
        assert operation.worker_token is not None
        operation.update(date_updated=before_now(minutes=20))
        with (
            self.options({"issues.merge-recovery.batch-size": 1}),
            patch.object(refresh_unmerge_source_group_records, "delay") as dispatch,
            patch("sentry.tasks.refresh_unmerge_source.raw_query") as query,
        ):
            maintain_issue_merge_and_unmerge_operations()
            refresh_unmerge_source_group_records(self.project.id, operation.id)
        dispatch.assert_not_called()
        query.assert_not_called()

    def test_missing_refresh_source_needs_attention(self) -> None:
        operation = self.create_issue_unmerge_operation(
            555,
            ["a" * 32],
            status=OperationStatus.REFRESHING_SOURCE,
        )
        refresh_unmerge_source_group_records(self.project.id, operation.id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert (
            operation.failure_reason == OperationFailureReason.SOURCE_ISSUE_MISSING_DURING_REFRESH
        )
        assert operation.worker_token is None
        assert operation.lease_expires_at is None

    def store_group_event(self, data: dict[str, Any]) -> GroupEvent:
        event = self.store_event(data=data, project_id=self.project.id)
        assert event.group is not None
        return event.for_group(event.group)

    @patch("sentry.tasks.unmerge.Group")
    @patch("sentry.tasks.unmerge.current_task")
    def test_selfchain_skips_when_already_spawned(
        self, mock_current_task: mock.MagicMock, mock_group: mock.MagicMock
    ) -> None:
        # A prior delivery of this activation already spawned its continuation; a broker re-pend
        # must short-circuit before touching the DB (proving no re-processing / no fork).
        mock_current_task.return_value = SimpleNamespace(id="unmerge-act-skip")
        mark_spawned("unmerge", "unmerge-act-skip")

        unmerge(self.project.id, 123, 456, ["abcabc"], None, batch_size=5)

        assert mock_group.objects.get.call_count == 0

    def test_get_fingerprint(self) -> None:
        event = self.store_event(data={"message": "Hello world"}, project_id=self.project.id)
        assert event.group is not None
        assert (
            get_fingerprint(event.for_group(event.group)) == hashlib.md5(b"Hello world").hexdigest()
        )

        fingerprint_event = self.store_event(
            data={"message": "Hello world", "fingerprint": ["Not hello world"]},
            project_id=self.project.id,
        )
        assert fingerprint_event.group is not None
        assert (
            get_fingerprint(fingerprint_event.for_group(fingerprint_event.group))
            == hashlib.md5(b"Not hello world").hexdigest()
        )

    def test_get_group_creation_attributes(self) -> None:
        now = timezone.now().replace(microsecond=0)
        e1 = self.store_event(
            data={
                "fingerprint": ["group1"],
                "platform": "javascript",
                "message": "Hello from JavaScript",
                "type": "default",
                "level": "info",
                "tags": {"logger": "javascript"},
                "timestamp": now.isoformat(),
            },
            project_id=self.project.id,
        )
        e2 = self.store_event(
            data={
                "fingerprint": ["group1"],
                "platform": "python",
                "message": "Hello from Python",
                "type": "default",
                "level": "error",
                "tags": {"logger": "python"},
                "timestamp": now.isoformat(),
            },
            project_id=self.project.id,
        )
        e3 = self.store_event(
            data={
                "fingerprint": ["group1"],
                "platform": "java",
                "message": "Hello from Java",
                "type": "default",
                "level": "debug",
                "tags": {"logger": "java"},
                "timestamp": now.isoformat(),
            },
            project_id=self.project.id,
        )
        assert e1.group is not None
        assert e2.group is not None
        assert e3.group is not None
        events = [
            e1.for_group(e1.group),
            e2.for_group(e2.group),
            e3.for_group(e3.group),
        ]

        assert get_group_creation_attributes(get_caches(), e1.group, events) == {
            "active_at": now,
            "first_seen": now,
            "last_seen": now,
            "platform": "java",
            "message": "Hello from JavaScript",
            "level": logging.INFO,
            "logger": "java",
            "times_seen": 3,
            "first_release": None,
            "culprit": "",
            "data": {
                "type": "default",
                "last_received": e1.data["received"],
                "metadata": {"title": "Hello from JavaScript"},
            },
            "status": e1.group.status,
            "substatus": e1.group.substatus,
        }

    def test_get_group_backfill_attributes(self) -> None:
        now = timezone.now().replace(microsecond=0)

        assert get_group_backfill_attributes(
            get_caches(),
            Group(
                active_at=now,
                first_seen=now,
                last_seen=now,
                platform="javascript",
                message="Hello from JavaScript",
                level=logging.INFO,
                logger="javascript",
                times_seen=1,
                first_release=None,
                culprit="",
                data={"type": "default", "last_received": now.timestamp(), "metadata": {}},
            ),
            [
                self.store_group_event(
                    data={
                        "platform": "python",
                        "message": "Hello from Python",
                        "timestamp": (now - timedelta(hours=1)).isoformat(),
                        "type": "default",
                        "level": "debug",
                        "tags": {"logger": "java"},
                    },
                ),
                self.store_group_event(
                    data={
                        "platform": "java",
                        "message": "Hello from Java",
                        "timestamp": (now - timedelta(hours=2)).isoformat(),
                        "type": "default",
                        "level": "debug",
                        "tags": {"logger": "java"},
                    },
                ),
            ],
        ) == {
            "active_at": now - timedelta(hours=2),
            "first_seen": now - timedelta(hours=2),
            "platform": "java",
            "logger": "java",
            "times_seen": 3,
            "first_release": None,
        }

    @with_feature("projects:similarity-indexing")
    def test_unmerge(self) -> None:
        # Replace second=0 to ensure all 17 events (now+0s to now+17s)
        # stay within the same hour bucket. Without this, if now is within
        # 17 seconds of an hour boundary, events can cross into the next
        # bucket causing count mismatches.
        now = before_now(minutes=5).replace(second=0, microsecond=0)

        def time_from_now(offset: int = 0) -> datetime:
            return now + timedelta(seconds=offset)

        project = self.create_project()
        project.date_added = timezone.now() - timedelta(minutes=10)
        project.save()
        sequence = itertools.count(0)
        tag_values = itertools.cycle(["red", "green", "blue"])
        user_values = itertools.cycle([{"id": 1}, {"id": 2}])

        def create_message_event(
            template: str,
            parameters: object,
            environment: str,
            release: str | None,
            fingerprint: str = "group1",
        ) -> GroupEvent:
            i = next(sequence)

            event_id = uuid.UUID(fields=(i, 0x0, 0x1000, 0x80, 0x80, 0x808080808080)).hex

            tags = [["color", next(tag_values)]]

            if release:
                tags.append(["sentry:release", release])

            event = self.store_event(
                data={
                    "event_id": event_id,
                    "message": template % parameters,
                    "type": "default",
                    "user": next(user_values),
                    "tags": tags,
                    "fingerprint": [fingerprint],
                    "timestamp": (now + timedelta(seconds=i)).isoformat(),
                    "environment": environment,
                    "release": release,
                },
                project_id=project.id,
            )

            assert event.group is not None
            UserReport.objects.create(
                project_id=project.id,
                group_id=event.group.id,
                event_id=event_id,
                name="Log Hat",
                email="ceo@corptron.com",
                comments="Quack",
            )

            features.record([event])

            return event.for_group(event.group)

        events: dict[str | None, list[GroupEvent]] = {}

        for event in (
            create_message_event(
                "This is message #%s.", i, environment="production", release="version"
            )
            for i in range(10)
        ):
            events.setdefault(get_fingerprint(event), []).append(event)

        for event in (
            create_message_event(
                "This is message #%s!",
                i,
                environment="production",
                release="version2",
                fingerprint="group2",
            )
            for i in range(10, 16)
        ):
            events.setdefault(get_fingerprint(event), []).append(event)

        event = create_message_event(
            "This is message #%s!",
            17,
            environment="staging",
            release="version3",
            fingerprint="group3",
        )

        events.setdefault(get_fingerprint(event), []).append(event)

        merge_source, source, destination = list(Group.objects.all().order_by("id"))

        assert len(events) == 3
        assert sum(len(x) for x in events.values()) == 17

        production_environment = Environment.objects.get(
            organization_id=project.organization_id, name="production"
        )

        with self.tasks():
            eventstream_state = eventstream.backend.start_merge(
                project.id, [merge_source.id], source.id
            )
            merge_groups.delay([merge_source.id], source.id)
            eventstream.backend.end_merge(eventstream_state)

        similar_items = features.compare(source)
        assert len(similar_items) == 2
        assert similar_items[0][0] == source.id
        assert similar_items[0][1]["message:message:character-shingles"] == 1.0
        assert similar_items[1][0] == destination.id
        similar_message_score = similar_items[1][1]["message:message:character-shingles"]
        assert similar_message_score is not None
        assert similar_message_score < 1.0

        with self.tasks():
            unmerge.delay(
                project.id, source.id, destination.id, [list(events.keys())[0]], None, batch_size=5
            )

        assert (
            list(
                Group.objects.filter(id=merge_source.id).values_list(
                    "times_seen", "first_seen", "last_seen"
                )
            )
            == []
        )

        assert list(
            Group.objects.filter(id=source.id).values_list("times_seen", "first_seen", "last_seen")
        ) == [(6, time_from_now(10), time_from_now(15))]

        assert list(
            Group.objects.filter(id=destination.id).values_list(
                "times_seen", "first_seen", "last_seen"
            )
        ) == [(11, time_from_now(0), time_from_now(16))]

        assert source.id != destination.id
        assert source.project == destination.project

        destination_event_ids = set(map(lambda event: event.event_id, list(events.values())[1]))

        assert destination_event_ids == set(
            UserReport.objects.filter(group_id=source.id).values_list("event_id", flat=True)
        )

        assert list(
            GroupHash.objects.filter(group_id=source.id).values_list("hash", flat=True)
        ) == [list(events.keys())[1]]

        assert set(
            GroupRelease.objects.filter(group_id=source.id).values_list(
                "environment", "first_seen", "last_seen"
            )
        ) == {("production", time_from_now(10), time_from_now(15))}

        destination_event_ids = set(
            map(lambda event: event.event_id, list(events.values())[0] + list(events.values())[2])
        )

        assert destination_event_ids == set(
            UserReport.objects.filter(group_id=destination.id).values_list("event_id", flat=True)
        )

        assert set(
            GroupHash.objects.filter(group_id=destination.id).values_list("hash", flat=True)
        ) == {list(events.keys())[0], list(events.keys())[2]}

        assert set(
            GroupRelease.objects.filter(group_id=destination.id).values_list(
                "environment", "first_seen", "last_seen"
            )
        ) == {
            ("production", time_from_now(0), time_from_now(9)),
            ("staging", time_from_now(16), time_from_now(16)),
        }

        staging_environment = Environment.objects.get(
            organization_id=project.organization_id, name="staging"
        )

        assert set(
            GroupEnvironment.objects.filter(group_id=source.id).values_list(
                "environment_id", "first_seen"
            )
        ) == {(production_environment.id, time_from_now(10))}

        assert set(
            GroupEnvironment.objects.filter(group_id=destination.id).values_list(
                "environment_id", "first_seen"
            )
        ) == {
            (production_environment.id, time_from_now(0)),
            (staging_environment.id, time_from_now(16)),
        }

        rollup_duration = 3600

        time_series = tsdb.backend.get_range(
            TSDBModel.group,
            [source.id, destination.id],
            now - timedelta(seconds=rollup_duration),
            time_from_now(17),
            rollup_duration,
            tenant_ids={"referrer": "get_range", "organization_id": 1},
        )

        environment_time_series = tsdb.backend.get_range(
            TSDBModel.group,
            [source.id, destination.id],
            now - timedelta(seconds=rollup_duration),
            time_from_now(17),
            rollup_duration,
            environment_ids=[production_environment.id],
            tenant_ids={"referrer": "get_range", "organization_id": 1},
        )

        def get_expected_series_values(
            rollup: int,
            events: Sequence[GroupEvent],
            function: Callable[[Any, GroupEvent], Any] | None = None,
        ) -> dict[float, Any]:
            if function is None:

                def function(aggregate: Any, event: GroupEvent) -> Any:
                    return (aggregate if aggregate is not None else 0) + 1

            expected: dict[float, float] = {}
            for event in events:
                k = float((event.datetime.timestamp() // rollup_duration) * rollup_duration)
                expected[k] = function(expected.get(k), event)

            return expected

        def assert_series_contains(
            expected: Mapping[float, Any],
            actual: Iterable[tuple[float, Any]],
            default: Any = 0,
        ) -> None:
            actual_dict = dict(actual)

            for key, value in expected.items():
                assert actual_dict.get(key, 0) == value

            for key in set(actual_dict.keys()) - set(expected.keys()):
                assert actual_dict.get(key, 0) == default

        assert_series_contains(
            get_expected_series_values(rollup_duration, list(events.values())[1]),
            time_series[source.id],
            0,
        )

        assert_series_contains(
            get_expected_series_values(
                rollup_duration, list(events.values())[0] + list(events.values())[2]
            ),
            time_series[destination.id],
            0,
        )

        assert_series_contains(
            get_expected_series_values(rollup_duration, list(events.values())[1]),
            environment_time_series[source.id],
            0,
        )

        assert_series_contains(
            get_expected_series_values(
                rollup_duration, list(events.values())[0][:-1] + list(events.values())[2]
            ),
            environment_time_series[destination.id],
            0,
        )

        time_series = tsdb.backend.get_distinct_counts_series(
            TSDBModel.users_affected_by_group,
            [source.id, destination.id],
            now - timedelta(seconds=rollup_duration),
            time_from_now(17),
            rollup_duration,
            tenant_ids={"referrer": "r", "organization_id": 1234},
        )

        environment_time_series = tsdb.backend.get_distinct_counts_series(
            TSDBModel.users_affected_by_group,
            [source.id, destination.id],
            now - timedelta(seconds=rollup_duration),
            time_from_now(17),
            rollup_duration,
            environment_id=production_environment.id,
            tenant_ids={"referrer": "r", "organization_id": 1234},
        )

        def collect_by_user_tag(aggregate: Any, event: GroupEvent) -> Any:
            aggregate = aggregate if aggregate is not None else set()
            aggregate.add(event.get_tag("sentry:user"))
            return aggregate

        for series in [time_series, environment_time_series]:
            assert_series_contains(
                {
                    timestamp: len(values)
                    for timestamp, values in get_expected_series_values(
                        rollup_duration, list(events.values())[1], collect_by_user_tag
                    ).items()
                },
                series[source.id],
            )

            assert_series_contains(
                {
                    timestamp: len(values)
                    for timestamp, values in get_expected_series_values(
                        rollup_duration,
                        list(events.values())[0] + list(events.values())[2],
                        collect_by_user_tag,
                    ).items()
                },
                time_series[destination.id],
            )

        def strip_zeroes(
            data: dict[int, list[tuple[float, dict[int, float]]]],
        ) -> dict[int, list[tuple[float, dict[int, float]]]]:
            for group_id, series in data.items():
                for _, values in series:
                    for key, val in list(values.items()):
                        if val == 0:
                            values.pop(key)

            return data

        def collect_by_release(group: Group, aggregate: Any, event: GroupEvent) -> Any:
            aggregate = aggregate if aggregate is not None else {}
            release = event.get_tag("sentry:release")
            assert release
            release_id = GroupRelease.objects.get(
                group_id=group.id,
                environment=event.data["environment"],
                release_id=Release.objects.get(
                    organization_id=project.organization_id, version=release
                ).id,
            ).id
            aggregate[release_id] = aggregate.get(release_id, 0) + 1
            return aggregate

        items = {}
        for i in [source.id, destination.id]:
            items[i] = list(GroupRelease.objects.filter(group_id=i).values_list("id", flat=True))

        frequency_time_series = strip_zeroes(
            tsdb.backend.get_frequency_series(
                TSDBModel.frequent_releases_by_group,
                items,
                now - timedelta(seconds=rollup_duration),
                time_from_now(17),
                rollup_duration,
                tenant_ids={"referrer": "r", "organization_id": 1234},
            )
        )

        assert_series_contains(
            get_expected_series_values(
                rollup_duration,
                list(events.values())[1],
                functools.partial(collect_by_release, source),
            ),
            frequency_time_series[source.id],
            {},
        )

        assert_series_contains(
            get_expected_series_values(
                rollup_duration,
                list(events.values())[0] + list(events.values())[2],
                functools.partial(collect_by_release, destination),
            ),
            frequency_time_series[destination.id],
            {},
        )

        items = {}
        for i in [source.id, destination.id]:
            items[i] = list(Environment.objects.all().values_list("id", flat=True))

        frequency_time_series = strip_zeroes(
            tsdb.backend.get_frequency_series(
                TSDBModel.frequent_environments_by_group,
                items,
                now - timedelta(seconds=rollup_duration),
                time_from_now(17),
                rollup_duration,
                tenant_ids={"referrer": "r", "organization_id": 1234},
            )
        )

        def collect_by_environment(aggregate: Any, event: GroupEvent) -> Any:
            aggregate = aggregate if aggregate is not None else {}
            environment = Environment.objects.get(
                organization_id=project.organization_id, name=event.data["environment"]
            ).id
            aggregate[environment] = aggregate.get(environment, 0) + 1
            return aggregate

        assert_series_contains(
            get_expected_series_values(
                rollup_duration, list(events.values())[1], collect_by_environment
            ),
            frequency_time_series[source.id],
            {},
        )

        assert_series_contains(
            get_expected_series_values(
                rollup_duration,
                list(events.values())[0] + list(events.values())[2],
                collect_by_environment,
            ),
            frequency_time_series[destination.id],
            {},
        )

        source_similar_items = features.compare(source)
        assert source_similar_items[0] == (
            source.id,
            {
                "exception:message:character-shingles": None,
                "exception:stacktrace:application-chunks": None,
                "exception:stacktrace:pairs": None,
                "message:message:character-shingles": 1.0,
            },
        )
        assert source_similar_items[1][0] == destination.id
        source_message_score = source_similar_items[1][1]["message:message:character-shingles"]
        assert source_message_score is not None
        assert source_message_score < 1.0

        destination_similar_items = features.compare(destination)
        assert destination_similar_items[0] == (
            destination.id,
            {
                "exception:message:character-shingles": None,
                "exception:stacktrace:application-chunks": None,
                "exception:stacktrace:pairs": None,
                "message:message:character-shingles": 1.0,
            },
        )
        assert destination_similar_items[1][0] == source.id
        destination_message_score = destination_similar_items[1][1][
            "message:message:character-shingles"
        ]
        assert destination_message_score is not None
        assert destination_message_score < 1.0

    def test_unmerge_logs_first_seen_for_new_destination(self) -> None:
        now = before_now(minutes=5).replace(microsecond=0)

        def store(fingerprint: str, offset: int) -> GroupEvent:
            return self.store_group_event(
                data={
                    "message": f"{fingerprint} {offset}",
                    "fingerprint": [fingerprint],
                    "timestamp": (now + timedelta(seconds=offset)).isoformat(),
                },
            )

        moved = [store("moved", offset) for offset in range(5)]
        kept = [store("kept", offset) for offset in range(5, 7)]
        merge_source = moved[0].group
        source = kept[0].group
        assert merge_source is not None and source is not None

        with self.tasks():
            eventstream_state = eventstream.backend.start_merge(
                self.project.id, [merge_source.id], source.id
            )
            merge_groups.delay([merge_source.id], source.id)
            eventstream.backend.end_merge(eventstream_state)

        # Events are scanned newest-first, so the batch that creates the destination
        # doesn't contain its oldest event.
        with outbox_runner(), self.tasks():
            unmerge.delay(
                self.project.id, source.id, None, [get_fingerprint(moved[0])], None, batch_size=2
            )

        destination = Group.objects.exclude(id=source.id).get(project_id=self.project.id)
        assert destination.first_seen == now

        entry = GroupActionLogEntry.objects.get(
            group_id=destination.id, type=GroupActionType.FIRST_SEEN
        )
        assert entry.idempotency_key == first_seen_idempotency_key(destination.id)
        assert entry.source == ActionSource.SYSTEM
        assert entry.date_added == now
        assert entry.data == {"first_seen": now.isoformat()}
        # The activity feed only serves a logged FIRST_SEEN when it's the oldest entry,
        # and UNMERGE_DESTINATION was logged before the scan finished.
        log = list(
            GroupActionLogEntry.objects.user_visible()
            .filter(group_id=destination.id)
            .order_by("-date_added", "-id")[:100]
        )
        assert GroupActionType.UNMERGE_DESTINATION in {e.type for e in log}
        assert log[-1].id == entry.id

    @mock.patch("sentry.tasks.unmerge.similarity")
    def test_repair_denormalizations_skips_similarity_when_backfilled_to_seer(
        self, mock_similarity: mock.MagicMock
    ) -> None:
        project = self.create_project()
        project.update_option("sentry:similarity_backfill_completed", True)

        event = self.store_event(
            data={"message": "Test event", "fingerprint": ["test-group"]},
            project_id=project.id,
        )

        assert event.group is not None
        repair_denormalizations(get_caches(), project, [event.for_group(event.group)])

        mock_similarity.record.assert_not_called()

    @mock.patch("sentry.tasks.unmerge.similarity")
    def test_repair_denormalizations_records_similarity_when_not_backfilled(
        self, mock_similarity: mock.MagicMock
    ) -> None:
        project = self.create_project()

        event = self.store_event(
            data={"message": "Test event", "fingerprint": ["test-group"]},
            project_id=project.id,
        )

        assert event.group is not None
        group_event = event.for_group(event.group)
        repair_denormalizations(get_caches(), project, [group_event])

        mock_similarity.record.assert_called_once_with(project, [group_event])


class ConcurrentUnmergeTest(TransactionTestCase, SnubaTestCase):
    def test_two_unmerges_cannot_take_the_last_two_hashes(self) -> None:
        event = self.store_event(data={"message": "selected"}, project_id=self.project.id)
        source = event.group
        assert source is not None
        selected = GroupHash.objects.get(project=self.project, group=source)
        other = GroupHash.objects.create(project=self.project, group=source, hash="f" * 32)
        operation = self.create_issue_unmerge_operation(source.id, [selected.hash])
        db = router.db_for_write(Group)

        # Hold the other unmerge's source and fingerprint locks until its transaction commits.
        with closing(connections[db].copy()) as first:
            first.set_autocommit(False)
            with first.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM sentry_groupedmessage WHERE id = %s FOR NO KEY UPDATE",
                    [source.id],
                )
                cursor.execute(
                    "UPDATE sentry_grouphash SET state = %s WHERE id = %s",
                    [GroupHash.State.LOCKED_IN_MIGRATION, other.id],
                )
            with connections[db].cursor() as cursor:
                cursor.execute("SET lock_timeout = '250ms'")
                try:
                    with pytest.raises(OperationalError, match="lock timeout"):
                        run_unmerge_operation(self.project.id, operation.id)
                finally:
                    cursor.execute("RESET lock_timeout")
            first.commit()

        operation.refresh_from_db()
        run_unmerge_operation(self.project.id, operation.id, str(operation.worker_token))
        operation.refresh_from_db()
        selected.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.destination_group_id is None
        assert selected.group_id == source.id
        assert selected.state == GroupHash.State.UNLOCKED


class StartUnmergeTest(TestCase):
    def test_delegates_to_unmerge(self) -> None:
        with patch.object(unmerge, "delay") as mock_delay:
            start_unmerge(
                project_id=1,
                source_id=2,
                destination_id=None,
                fingerprints=["abc", "def"],
                actor_id=3,
                batch_size=500,
            )

        mock_delay.assert_called_once_with(1, 2, None, ["abc", "def"], 3, batch_size=500)


class PublishDestinationFirstSeenTest(TestCase):
    def _entries(self, group_id: int) -> list[GroupActionLogEntry]:
        return list(
            GroupActionLogEntry.objects.filter(group_id=group_id, type=GroupActionType.FIRST_SEEN)
        )

    def test_dated_at_first_seen(self) -> None:
        first_seen = before_now(days=3).replace(microsecond=0)
        group = self.create_group(project=self.project, first_seen=first_seen)

        publish_destination_first_seen(self.project, [group.id])

        [entry] = self._entries(group.id)
        assert entry.idempotency_key == first_seen_idempotency_key(group.id)
        assert entry.source == ActionSource.SYSTEM
        assert entry.date_added == first_seen
        assert entry.data == {"first_seen": first_seen.isoformat()}

    def test_idempotent(self) -> None:
        group = self.create_group(project=self.project)

        publish_destination_first_seen(self.project, [group.id])
        publish_destination_first_seen(self.project, [group.id])

        assert len(self._entries(group.id)) == 1

    def test_ignores_other_projects(self) -> None:
        other_group = self.create_group(project=self.create_project())

        publish_destination_first_seen(self.project, [other_group.id])

        assert self._entries(other_group.id) == []

    @with_feature({"projects:issue-action-log-write-to-db": False})
    def test_skipped_when_write_disabled(self) -> None:
        group = self.create_group(project=self.project)

        publish_destination_first_seen(self.project, [group.id])

        assert self._entries(group.id) == []
