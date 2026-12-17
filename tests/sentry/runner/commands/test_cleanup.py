from __future__ import annotations

import os
import tempfile
import time
from datetime import datetime, timedelta
from io import BytesIO
from typing import Any
from unittest.mock import patch

import click
import pytest
from django.db import DatabaseError
from django.test import override_settings

from sentry.ai_monitoring.models import AIConversationMetadata
from sentry.constants import ObjectStatus
from sentry.models.artifactbundle import ArtifactBundle
from sentry.models.files.file import File
from sentry.models.group import Group
from sentry.models.groupopenperiodactivity import GroupOpenPeriodActivity
from sentry.notifications.models.notificationmessage import NotificationMessage
from sentry.notifications.models.notificationrecord import NotificationRecord
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.notifications.platform.threading import ThreadingConfig, ThreadingService
from sentry.notifications.platform.types import NotificationProviderKey, NotificationSource
from sentry.preprod.models import PreprodArtifact
from sentry.runner.commands.cleanup import (
    CleanupExecutionAborted,
    _cleanup,
    generate_bulk_query_deletes,
    models_which_use_deletions_code_path,
    models_which_use_expiry_deletions,
    prepare_deletes_by_project,
    remove_cross_project_bulk_query_models,
    remove_cross_project_models,
    remove_expired_timeseries_annotations,
    remove_inactive_notification_threads,
    remove_old_notification_messages,
    remove_old_replay_recordings,
    run_bulk_deletes_by_project,
    run_bulk_deletes_in_deletes,
    run_bulk_query_deletes,
    task_execution,
)
from sentry.seer.models.agentic_triage import SeerAgenticTriageRunResult
from sentry.seer.models.run import SeerAgentRun, SeerRun, SeerRunPullRequest
from sentry.seer.models.workflow import (
    SeerWorkflowRun,
    SeerWorkflowRunExecution,
    SeerWorkflowStrategy,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode
from sentry.timeseries_annotations.models import AnnotationType, TimeseriesAnnotation
from sentry.uptime.models import UptimeResponseCapture, UptimeSubscription
from sentry.viewer_context import ActorType, get_viewer_context
from sentry.workflow_engine.models.workflow_fire_history import WorkflowFireHistory


class SynchronousTaskQueue:
    """Mock task queue that partially implements the _WorkQueue protocol but executes tasks synchronously."""

    def __init__(self) -> None:
        # You can use this to inspect the calls to the queue.
        self.put_calls: list[tuple[Any, ...]] = []

    def put(self, item: tuple[Any, ...]) -> None:
        self.put_calls.append(item)
        task_execution(*item)

    def join(self) -> None:
        pass


class PrepareDeletesByProjectTest(TestCase):
    def test_no_filters(self) -> None:
        """Test that without filters, all active projects are included."""
        project1 = self.create_project()
        project2 = self.create_project()
        project3 = self.create_project()

        query, _ = prepare_deletes_by_project(is_filtered=lambda model: False)

        assert query is not None
        project_ids = list(query.values_list("id", flat=True))
        # We sort the project IDs since the query set is unordered.
        # Adding an order would be useless since the query from prepare_deletes_by_project is used
        # by RangeQuerySetWrapper, which ignores order_by.
        assert sorted(project_ids) == [project1.id, project2.id, project3.id]

    def test_with_specific_project(self) -> None:
        """Test that when a specific project is provided, only that project is included."""
        project1 = self.create_project()
        self.create_project()

        query, _ = prepare_deletes_by_project(
            project_id=project1.id, is_filtered=lambda model: False
        )

        assert query is not None
        project_ids = list(query.values_list("id", flat=True))
        assert sorted(project_ids) == [project1.id]

    def test_with_start_from_id(self) -> None:
        """Test that when start_from_project_id is provided, projects >= that ID are included."""
        # Create projects in specific order
        self.create_project()
        project2 = self.create_project()
        project3 = self.create_project()

        query, _ = prepare_deletes_by_project(
            start_from_project_id=project2.id,
            is_filtered=lambda model: False,
        )

        assert query is not None
        project_ids = list(query.values_list("id", flat=True))
        assert sorted(project_ids) == [project2.id, project3.id]

    def test_specific_project_overrides_start_from(self) -> None:
        """Test that specific project_id takes precedence over start_from_project_id."""
        project1 = self.create_project()
        project2 = self.create_project()

        query, _ = prepare_deletes_by_project(
            project_id=project1.id,
            start_from_project_id=project2.id,  # This should be ignored
            is_filtered=lambda model: False,
        )

        assert query is not None
        project_ids = list(query.values_list("id", flat=True))
        # Only project1 should be included, start_from_project_id is ignored
        assert sorted(project_ids) == [project1.id]

    def test_only_active_projects(self) -> None:
        """Test that only active projects are included."""
        active_project = self.create_project()
        deleted_project = self.create_project()
        # Mark one project as deleted
        deleted_project.update(status=ObjectStatus.PENDING_DELETION)

        query, _ = prepare_deletes_by_project(is_filtered=lambda model: False)

        assert query is not None
        project_ids = list(query.values_list("id", flat=True))
        assert sorted(project_ids) == [active_project.id]

    def test_control_silo_mode_returns_none(self) -> None:
        """Test that in CONTROL silo mode, the function returns None for query and empty list."""
        self.create_project()

        with assume_test_silo_mode(SiloMode.CONTROL):
            query, to_delete = prepare_deletes_by_project(is_filtered=lambda model: False)

        assert query is None
        assert to_delete == []

    def test_region_silo_mode_returns_projects(self) -> None:
        """Test that in REGION silo mode, the function returns projects as expected."""
        project1 = self.create_project()
        project2 = self.create_project()

        with assume_test_silo_mode(SiloMode.CELL):
            query, to_delete = prepare_deletes_by_project(is_filtered=lambda model: False)

        assert query is not None
        project_ids = list(query.values_list("id", flat=True))
        assert sorted(project_ids) == [project1.id, project2.id]
        # Should have model tuples to delete
        assert len(to_delete) > 0


class RunBulkQueryDeletesByProjectTest(TestCase):
    def test_run_bulk_query_deletes_by_project(self) -> None:
        """Test that the function runs bulk query deletes by project as expected."""
        days = 30
        project = self.project  # Get the default project for verification
        # Creating the groups in out of order to test that the chunks are created in the correct order.
        self.create_group(last_seen=before_now(days=days + 4))
        self.create_group()
        self.create_group(last_seen=before_now(days=days + 2))
        self.create_group(last_seen=before_now(days=days + 3))

        assert Group.objects.count() == 4
        assert Group.objects.filter(last_seen__lt=before_now(days=days)).count() == 3
        ids = list(
            Group.objects.filter(last_seen__lt=before_now(days=days)).values_list("id", flat=True)
        )

        with (
            assume_test_silo_mode(SiloMode.CELL),
            patch("sentry.runner.commands.cleanup.DELETES_BY_PROJECT_CHUNK_SIZE", 2),
        ):
            task_queue = SynchronousTaskQueue()

            models_attempted: set[str] = set()
            run_bulk_deletes_by_project(
                task_queue=task_queue,  # type: ignore[arg-type]  # It partially implements the queue protocol
                project_id=None,
                start_from_project_id=None,
                is_filtered=lambda model: False,
                days=days,
                models_attempted=models_attempted,
            )
            assert models_attempted == {"group", "projectdebugfile"}

        assert len(task_queue.put_calls) == 2
        # Verify we deleted all expected groups (order may vary due to non-unique last_seen)
        all_deleted_ids: set[int] = set()
        for call in task_queue.put_calls:
            model_name, chunk_ids, call_project_id, deferred_filter, call_organization_id = call
            assert model_name == "sentry.models.group.Group"
            assert call_project_id == project.id
            assert call_organization_id == project.organization_id
            assert deferred_filter == {}
            all_deleted_ids.update(chunk_ids)
        assert all_deleted_ids == set(ids)

        assert Group.objects.all().count() == 1

    def test_project_id_passed_to_task_queue(self) -> None:
        """Test that the correct project_id is passed for each chunk."""
        days = 30
        # Create two projects with groups
        project1 = self.create_project()
        project2 = self.create_project()

        # Create groups for project1 (old enough to delete)
        self.create_group(project=project1, last_seen=before_now(days=days + 1))
        self.create_group(project=project1, last_seen=before_now(days=days + 2))

        # Create groups for project2 (old enough to delete)
        self.create_group(project=project2, last_seen=before_now(days=days + 1))

        # Create a group that should NOT be deleted (too recent)
        self.create_group(project=project1)

        with (
            assume_test_silo_mode(SiloMode.CELL),
            patch("sentry.runner.commands.cleanup.DELETES_BY_PROJECT_CHUNK_SIZE", 10),
        ):
            task_queue = SynchronousTaskQueue()

            models_attempted: set[str] = set()
            run_bulk_deletes_by_project(
                task_queue=task_queue,  # type: ignore[arg-type]
                project_id=None,
                start_from_project_id=None,
                is_filtered=lambda model: False,
                days=days,
                models_attempted=models_attempted,
            )

        # Collect project_ids from task queue calls for Group model
        group_calls = [call for call in task_queue.put_calls if "Group" in call[0]]

        # Verify each call has the correct project_id
        project_ids_seen: set[int] = set()
        for call in group_calls:
            model_name, chunk_ids, call_project_id, deferred_filter, call_organization_id = call
            assert call_project_id is not None
            assert call_organization_id is not None
            assert deferred_filter == {}
            project_ids_seen.add(call_project_id)

        # Should have seen both projects
        assert project1.id in project_ids_seen
        assert project2.id in project_ids_seen

    def test_group_cleanup_sets_system_viewer_context(self) -> None:
        days = 30
        self.project.update_option("sentry:similarity_backfill_completed", 1)
        event = self.store_event(data={"message": "old error"}, project_id=self.project.id)
        assert event.group is not None
        event.group.update(last_seen=before_now(days=days + 1))

        def assert_viewer_context(*_args: object, **_kwargs: object) -> None:
            viewer_context = get_viewer_context()
            assert viewer_context is not None
            assert viewer_context.organization_id == self.organization.id
            assert viewer_context.project_id == self.project.id
            assert viewer_context.actor.actor_id is None
            assert viewer_context.actor.type == ActorType.SYSTEM

        with (
            assume_test_silo_mode(SiloMode.CELL),
            patch(
                "sentry.tasks.seer.delete_seer_grouping_records.delete_seer_grouping_records_by_hash.apply_async",
                side_effect=assert_viewer_context,
            ) as mock_delete_seer_grouping_records,
        ):
            run_bulk_deletes_by_project(
                task_queue=SynchronousTaskQueue(),  # type: ignore[arg-type]
                project_id=self.project.id,
                start_from_project_id=None,
                is_filtered=lambda model: model is not Group,
                days=days,
                models_attempted=set(),
            )

        mock_delete_seer_grouping_records.assert_called()
        assert get_viewer_context() is None


class RemoveCrossProjectModelsTest(TestCase):
    def test_removes_seer_run(self) -> None:
        # SeerRun is organization-scoped (no project_id), so it must be dropped
        # from the deletes list when cleanup is scoped to a single project.
        deletes = models_which_use_deletions_code_path()
        assert SeerRun in {m for m, _, _ in deletes}

        remove_cross_project_models(deletes)
        assert SeerRun not in {m for m, _, _ in deletes}


class RemoveCrossProjectBulkQueryModelsTest(TestCase):
    def test_removes_cross_project_models(self) -> None:
        bulk_query_deletes = generate_bulk_query_deletes()
        models_before = {m for m, _, _ in bulk_query_deletes}
        assert GroupOpenPeriodActivity in models_before
        assert WorkflowFireHistory in models_before

        remove_cross_project_bulk_query_models(bulk_query_deletes)
        models_after = {m for m, _, _ in bulk_query_deletes}
        assert GroupOpenPeriodActivity not in models_after
        assert WorkflowFireHistory not in models_after


class AIConversationMetadataCleanupTest(TestCase):
    @assume_test_silo_mode(SiloMode.CELL)
    def test_deletes_metadata_older_than_retention(self) -> None:
        old = self.create_ai_conversation_metadata(self.project, "old-conversation")
        recent = self.create_ai_conversation_metadata(self.project, "recent-conversation")
        AIConversationMetadata.objects.filter(id=old.id).update(date_updated=before_now(days=32))
        AIConversationMetadata.objects.filter(id=recent.id).update(date_updated=before_now(days=30))

        run_bulk_query_deletes(
            generate_bulk_query_deletes(),
            lambda model: model is not AIConversationMetadata,
            31,
            None,
            None,
            set(),
        )

        assert not AIConversationMetadata.objects.filter(id=old.id).exists()
        assert AIConversationMetadata.objects.filter(id=recent.id).exists()


class TimeseriesAnnotationCleanupTest(TestCase):
    def _create_annotation(
        self, start_timestamp: datetime, end_timestamp: datetime | None = None
    ) -> TimeseriesAnnotation:
        return TimeseriesAnnotation.objects.create(
            organization=self.organization,
            start_timestamp=start_timestamp,
            end_timestamp=end_timestamp,
            annotation_type=AnnotationType.INBOUND_FILTER_CHANGE,
            description="filter changed",
        )

    def test_reaps_on_effective_end(self) -> None:
        expired_point = self._create_annotation(before_now(days=40))
        recent_point = self._create_annotation(before_now(days=20))
        # Future maintenance window created now: start is ahead of the cutoff, so it stays.
        future_point = self._create_annotation(before_now(days=-5))
        # Resolved range that started before the window but ended inside it: the read
        # path still shows it, so it must survive even though start is 100d old.
        live_range = self._create_annotation(before_now(days=100), before_now(days=20))
        # Resolved range fully behind the window.
        expired_range = self._create_annotation(before_now(days=100), before_now(days=40))
        # Ongoing range (null end) older than the window: falls back to start, reaped.
        stale_ongoing = self._create_annotation(before_now(days=40))

        remove_expired_timeseries_annotations(lambda model: False, 30, set())

        survivors = set(TimeseriesAnnotation.objects.values_list("id", flat=True))
        assert survivors == {recent_point.id, future_point.id, live_range.id}
        assert expired_point.id not in survivors
        assert expired_range.id not in survivors
        assert stale_ongoing.id not in survivors

    def test_respects_is_filtered(self) -> None:
        annotation = self._create_annotation(before_now(days=40))

        remove_expired_timeseries_annotations(lambda model: True, 30, set())

        assert TimeseriesAnnotation.objects.filter(id=annotation.id).exists()


class UptimeResponseCaptureCleanupTest(TestCase):
    def test_cleanup_deletes_file(self) -> None:
        """Test that UptimeResponseCapture cleanup also deletes the associated File."""
        subscription = UptimeSubscription.objects.create(
            status=UptimeSubscription.Status.ACTIVE.value,
            url="https://example.com",
            interval_seconds=60,
            timeout_ms=5000,
        )

        file = File.objects.create(name="test-response", type="uptime.response")
        file.putfile(BytesIO(b"test response content"))

        capture = UptimeResponseCapture.objects.create(
            uptime_subscription=subscription,
            file_id=file.id,
            scheduled_check_time_ms=1234567890,
        )
        capture_id = capture.id
        file_id = file.id

        assert UptimeResponseCapture.objects.filter(id=capture_id).exists()
        assert File.objects.filter(id=file_id).exists()

        task_execution("sentry.uptime.models.UptimeResponseCapture", (capture_id,), None)

        assert not UptimeResponseCapture.objects.filter(id=capture_id).exists()
        assert not File.objects.filter(id=file_id).exists()


class SeerRunCleanupTest(TestCase):
    def _run_seer_run_cleanup(self, days: int) -> None:
        run_bulk_deletes_in_deletes(
            SynchronousTaskQueue(),  # type: ignore[arg-type]  # It partially implements the queue protocol
            models_which_use_deletions_code_path(),
            lambda model: model is not SeerRun,
            days,
            None,
            None,
            set(),
        )

    @assume_test_silo_mode(SiloMode.CELL)
    def test_deletes_runs_older_than_retention(self) -> None:
        old = self.create_seer_run(
            organization=self.organization, last_triggered_at=before_now(days=31)
        )
        recent = self.create_seer_run(
            organization=self.organization, last_triggered_at=before_now(days=29)
        )

        self._run_seer_run_cleanup(days=30)

        assert not SeerRun.objects.filter(id=old.id).exists()
        assert SeerRun.objects.filter(id=recent.id).exists()

    @assume_test_silo_mode(SiloMode.CELL)
    def test_cascades_to_children(self) -> None:
        run = self.create_seer_run(
            organization=self.organization, last_triggered_at=before_now(days=31)
        )
        agent = SeerAgentRun.objects.create(run=run, title="t", source="autofix")
        repo = self.create_repo(project=self.create_project())
        pr = self.create_pull_request(organization_id=self.organization.id, repository_id=repo.id)
        link = SeerRunPullRequest.objects.create(seer_run=run, pull_request=pr)

        self._run_seer_run_cleanup(days=30)

        assert not SeerRun.objects.filter(id=run.id).exists()
        assert not SeerAgentRun.objects.filter(id=agent.id).exists()
        assert not SeerRunPullRequest.objects.filter(id=link.id).exists()

    @assume_test_silo_mode(SiloMode.CELL)
    def test_agentic_triage_links_survive_with_null_seer_run(self) -> None:
        run = self.create_seer_run(
            organization=self.organization, last_triggered_at=before_now(days=31)
        )
        agentic_triage_run = SeerWorkflowRun.objects.create(organization=self.organization)
        shard = SeerWorkflowRunExecution.objects.create(run=agentic_triage_run, seer_run=run)
        result = SeerAgenticTriageRunResult.objects.create(
            run=agentic_triage_run,
            kind=SeerWorkflowStrategy.AGENTIC_TRIAGE,
            result_seer_run=run,
        )

        self._run_seer_run_cleanup(days=30)

        assert not SeerRun.objects.filter(id=run.id).exists()
        shard.refresh_from_db()
        result.refresh_from_db()
        assert not shard.seer_run_id
        assert not result.result_seer_run_id


class PartitionValidationTest(TestCase):
    """Tests for --partition-bucket and --partition-total flag validation in the cleanup command."""

    def _run_cleanup_with_partition(
        self,
        partition_bucket: int | None = None,
        partition_total: int | None = None,
    ) -> None:
        _cleanup(
            model=(),
            days=30,
            concurrency=1,
            silent=True,
            router=None,
            partition_bucket=partition_bucket,
            partition_total=partition_total,
            partition_key="id",
        )

    def test_partition_bucket_without_total(self) -> None:
        with pytest.raises(
            click.ClickException,
            match="--partition-bucket and --partition-total must be used together",
        ):
            self._run_cleanup_with_partition(partition_bucket=0)

    def test_partition_total_without_bucket(self) -> None:
        with pytest.raises(
            click.ClickException,
            match="--partition-bucket and --partition-total must be used together",
        ):
            self._run_cleanup_with_partition(partition_total=4)

    def test_partition_bucket_exceeds_total(self) -> None:
        with pytest.raises(
            click.ClickException,
            match="--partition-bucket: 4 must be less than --partition-total 4",
        ):
            self._run_cleanup_with_partition(partition_bucket=4, partition_total=4)

    def test_partition_negative_bucket(self) -> None:
        with pytest.raises(click.ClickException, match="--partition-bucket: must be non-negative"):
            self._run_cleanup_with_partition(partition_bucket=-1, partition_total=4)

    def test_partition_zero_total(self) -> None:
        with pytest.raises(click.ClickException, match="--partition-total: must be greater than 0"):
            self._run_cleanup_with_partition(partition_bucket=0, partition_total=0)


class ArtifactBundleCleanupTest(TestCase):
    def _create_bundle(self, days_old: int) -> ArtifactBundle:
        bundle = self.create_artifact_bundle()
        ArtifactBundle.objects.filter(id=bundle.id).update(date_added=before_now(days=days_old))
        return bundle

    def _run_artifact_bundle_cleanup(self, days: int) -> None:
        run_bulk_deletes_in_deletes(
            SynchronousTaskQueue(),  # type: ignore[arg-type]  # It partially implements the queue protocol
            models_which_use_deletions_code_path(),
            lambda model: model is not ArtifactBundle,
            days,
            None,
            None,
            set(),
        )

    @override_options({"system.debug-files-renewal-age-threshold-days": 7})
    def test_days_below_retention_keeps_bundles_until_retention(self) -> None:
        within_retention = self._create_bundle(days_old=95)
        past_retention = self._create_bundle(days_old=98)

        self._run_artifact_bundle_cleanup(days=90)

        assert ArtifactBundle.objects.filter(id=within_retention.id).exists()
        assert not ArtifactBundle.objects.filter(id=past_retention.id).exists()

    @override_options({"system.debug-files-renewal-age-threshold-days": 7})
    def test_days_above_retention_extends_cutoff(self) -> None:
        kept = self._create_bundle(days_old=105)
        deleted = self._create_bundle(days_old=111)

        self._run_artifact_bundle_cleanup(days=110)

        assert ArtifactBundle.objects.filter(id=kept.id).exists()
        assert not ArtifactBundle.objects.filter(id=deleted.id).exists()

    @override_options({"system.debug-files-renewal-age-threshold-days": 30})
    def test_cutoff_follows_renewal_threshold(self) -> None:
        kept = self._create_bundle(days_old=115)
        deleted = self._create_bundle(days_old=121)

        self._run_artifact_bundle_cleanup(days=97)

        assert ArtifactBundle.objects.filter(id=kept.id).exists()
        assert not ArtifactBundle.objects.filter(id=deleted.id).exists()


class ExpiryDeletionsCodePathTest(TestCase):
    def test_event_attachment_in_expiry_path(self) -> None:
        from sentry.models.eventattachment import EventAttachment

        expiry_deletes = models_which_use_expiry_deletions()
        models = [m for m, _, _ in expiry_deletes]
        assert EventAttachment in models

    def test_event_attachment_not_in_age_based_path(self) -> None:
        from sentry.models.eventattachment import EventAttachment
        from sentry.runner.commands.cleanup import models_which_use_deletions_code_path

        age_deletes = models_which_use_deletions_code_path()
        models = [m for m, _, _ in age_deletes]
        assert EventAttachment not in models

    def test_expiry_path_uses_date_expires_field(self) -> None:
        expiry_deletes = models_which_use_expiry_deletions()
        for _, dtfield, _ in expiry_deletes:
            assert dtfield == "date_expires", f"Expected date_expires, got {dtfield}"

    def test_expiry_cleanup_ignores_days_flag(self) -> None:
        """Expiry-based models are deleted when expired regardless of --days."""
        from django.utils import timezone

        from sentry.models.eventattachment import EventAttachment
        from sentry.runner.commands.cleanup import run_bulk_deletes_in_deletes

        project = self.create_project()
        event = self.store_event(data={}, project_id=project.id)

        # Attachment that expired yesterday
        expired = EventAttachment.objects.create(
            project_id=project.id,
            event_id=event.event_id,
            name="expired.txt",
            content_type="text/plain",
            type="event.attachment",
            date_expires=timezone.now() - timedelta(days=1),
        )
        # Attachment that expires in the future
        fresh = EventAttachment.objects.create(
            project_id=project.id,
            event_id=event.event_id,
            name="fresh.txt",
            content_type="text/plain",
            type="event.attachment",
            date_expires=timezone.now() + timedelta(days=90),
        )

        queue = SynchronousTaskQueue()
        run_bulk_deletes_in_deletes(
            queue,  # type: ignore[arg-type]  # It partially implements the queue protocol
            models_which_use_expiry_deletions(),
            lambda model: False,  # nothing filtered
            0,  # days=0: delete anything with date_expires < now()
            None,
            None,
            set(),
        )

        assert not EventAttachment.objects.filter(id=expired.id).exists()
        assert EventAttachment.objects.filter(id=fresh.id).exists()


@patch("sentry.preprod.helpers.deletion.snuba_rpc.delete_trace_items_rpc")
class PreprodArtifactCleanupTest(TestCase):
    """A `PreprodArtifact` is deleted when it expires, whatever --days is."""

    def run_cleanup(self) -> None:
        # The two passes `cleanup --days=90 --model=PreprodArtifact` makes over the models
        # with a deletion task.
        queue = SynchronousTaskQueue()
        for deletes, days in (
            (models_which_use_deletions_code_path(), 90),
            (models_which_use_expiry_deletions(), 0),
        ):
            run_bulk_deletes_in_deletes(
                queue,  # type: ignore[arg-type]  # It partially implements the queue protocol
                deletes,
                lambda model: model is not PreprodArtifact,
                days,
                None,
                None,
                set(),
            )

    def is_deleted(self, artifact: PreprodArtifact) -> bool:
        return not PreprodArtifact.objects.filter(id=artifact.id).exists()

    def test_artifact_is_only_in_expiry_path(self, mock_delete_eap: Any) -> None:
        assert PreprodArtifact not in [m for m, _, _ in models_which_use_deletions_code_path()]
        assert (PreprodArtifact, "date_expires", "date_expires") in (
            models_which_use_expiry_deletions()
        )

    def test_deletes_artifact_past_its_expiry(self, mock_delete_eap: Any) -> None:
        # Younger than --days, and expired.
        artifact = self.create_preprod_artifact(
            project=self.project,
            date_added=before_now(days=31),
            date_expires=before_now(days=1),
        )

        self.run_cleanup()

        assert self.is_deleted(artifact)
        mock_delete_eap.assert_called_once()

    def test_keeps_artifact_until_its_expiry(self, mock_delete_eap: Any) -> None:
        # Older than --days, and not expired.
        artifact = self.create_preprod_artifact(
            project=self.project,
            date_added=before_now(days=300),
            date_expires=before_now(days=300 - 396),
        )

        self.run_cleanup()

        assert not self.is_deleted(artifact)
        mock_delete_eap.assert_not_called()


class RemoveOldNotificationMessagesTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.NOTIFICATION_MESSAGE_TTL_IN_DAYS = 90
        self.NotificationMessage = NotificationMessage
        self.action = self.create_action()
        self.group = self.create_group()

    def _create_message(self, days_old: int, **kwargs: Any) -> NotificationMessage:
        from django.utils import timezone

        kwargs.setdefault("action", self.action)
        kwargs.setdefault("group", self.group)
        message = self.NotificationMessage.objects.create(**kwargs)
        self.NotificationMessage.objects.filter(id=message.id).update(
            date_added=timezone.now() - timedelta(days=days_old)
        )
        message.refresh_from_db()
        return message

    def test_deletes_messages_older_than_retention(self) -> None:
        self._create_message(days_old=self.NOTIFICATION_MESSAGE_TTL_IN_DAYS + 1)
        self._create_message(days_old=self.NOTIFICATION_MESSAGE_TTL_IN_DAYS + 365)
        recent = self._create_message(days_old=self.NOTIFICATION_MESSAGE_TTL_IN_DAYS - 1)
        brand_new = self._create_message(days_old=0)

        remove_old_notification_messages(lambda model: False, set())

        remaining_ids = set(self.NotificationMessage.objects.values_list("id", flat=True))
        assert remaining_ids == {recent.id, brand_new.id}

    def test_no_op_when_nothing_to_delete(self) -> None:
        recent = self._create_message(days_old=1)

        remove_old_notification_messages(lambda model: False, set())

        assert self.NotificationMessage.objects.filter(id=recent.id).exists()

    def test_cascades_self_reference(self) -> None:
        parent = self._create_message(days_old=self.NOTIFICATION_MESSAGE_TTL_IN_DAYS + 5)
        child = self._create_message(
            days_old=self.NOTIFICATION_MESSAGE_TTL_IN_DAYS + 5,
            parent_notification_message=parent,
        )

        remove_old_notification_messages(lambda model: False, set())

        assert not self.NotificationMessage.objects.filter(id__in=[parent.id, child.id]).exists()

    def test_keeps_old_parent_with_in_retention_child(self) -> None:
        parent = self._create_message(days_old=self.NOTIFICATION_MESSAGE_TTL_IN_DAYS + 5)
        child = self._create_message(
            days_old=self.NOTIFICATION_MESSAGE_TTL_IN_DAYS - 1,
            parent_notification_message=parent,
        )

        remove_old_notification_messages(lambda model: False, set())

        remaining_ids = set(self.NotificationMessage.objects.values_list("id", flat=True))
        assert remaining_ids == {parent.id, child.id}

    def test_respects_is_filtered(self) -> None:
        old = self._create_message(days_old=self.NOTIFICATION_MESSAGE_TTL_IN_DAYS + 1)

        remove_old_notification_messages(lambda model: True, set())

        assert self.NotificationMessage.objects.filter(id=old.id).exists()

    def test_records_models_attempted(self) -> None:
        models_attempted: set[str] = set()
        remove_old_notification_messages(lambda model: False, models_attempted)

        assert "notificationmessage" in models_attempted


class RemoveInactiveNotificationThreadsTest(TestCase):
    RETENTION_DAYS = 90

    def setUp(self) -> None:
        super().setUp()
        self._thread_counter = 0

    def _threading_config(self, key: int) -> ThreadingConfig:
        return ThreadingConfig(
            key_type=NotificationSource.TEST,
            key_data={"key": key},
            provider_key=NotificationProviderKey.SLACK,
            target_id="C1234",
            thread_identifier=f"1700000000.{key:06d}",
            provider_data=None,
        )

    def _create_thread(self, days_old: int) -> NotificationThread:
        self._thread_counter += 1
        thread, record = ThreadingService.store_new_thread(
            threading_config=self._threading_config(self._thread_counter),
            external_message_id=f"msg-{self._thread_counter}",
        )
        self._age(thread, days_old)
        self._age(record, days_old)
        return thread

    def _create_record(
        self, thread: NotificationThread, days_old: int, failed: bool = False
    ) -> NotificationRecord:
        if failed:
            record = ThreadingService.store_error(
                thread=thread,
                provider_key=NotificationProviderKey.SLACK,
                target_id=thread.target_id,
                error_details={"error": "channel_not_found"},
            )
        else:
            _, record = ThreadingService.store_existing_thread(
                thread=thread, external_message_id=f"reply-{thread.id}-{days_old}"
            )
        self._age(record, days_old)
        return record

    def _age(self, obj: NotificationThread | NotificationRecord, days_old: int) -> None:
        type(obj).objects.filter(id=obj.id).update(date_added=before_now(days=days_old))

    def _run(self, **option_overrides: Any) -> None:
        opts = {"cleanup.notification-thread.dry-run": False, **option_overrides}
        with self.options(opts):
            remove_inactive_notification_threads(lambda model: False, set())

    def test_deletes_inactive_thread_and_all_records(self) -> None:
        thread = self._create_thread(days_old=self.RETENTION_DAYS + 30)
        self._create_record(thread, days_old=self.RETENTION_DAYS + 10)

        self._run()

        assert not NotificationThread.objects.filter(id=thread.id).exists()
        assert not NotificationRecord.objects.filter(thread_id=thread.id).exists()

    def test_keeps_active_thread_with_all_records(self) -> None:
        thread = self._create_thread(days_old=self.RETENTION_DAYS + 200)
        old_reply = self._create_record(thread, days_old=self.RETENTION_DAYS + 100)
        recent_reply = self._create_record(thread, days_old=self.RETENTION_DAYS - 1)

        self._run()

        assert NotificationThread.objects.filter(id=thread.id).exists()
        remaining = set(
            NotificationRecord.objects.filter(thread_id=thread.id).values_list("id", flat=True)
        )
        assert {old_reply.id, recent_reply.id} <= remaining
        assert len(remaining) == 3

    def test_keeps_new_thread(self) -> None:
        thread = self._create_thread(days_old=1)

        self._run()

        assert NotificationThread.objects.filter(id=thread.id).exists()

    def test_recent_failed_send_does_not_keep_thread_active(self) -> None:
        thread = self._create_thread(days_old=self.RETENTION_DAYS + 30)
        self._create_record(thread, days_old=1, failed=True)

        self._run()

        assert not NotificationThread.objects.filter(id=thread.id).exists()
        assert not NotificationRecord.objects.filter(thread_id=thread.id).exists()

    def test_next_notification_after_expiry_starts_new_thread(self) -> None:
        config = self._threading_config(key=999)
        thread, record = ThreadingService.store_new_thread(
            threading_config=config, external_message_id="original"
        )
        self._age(thread, self.RETENTION_DAYS + 1)
        self._age(record, self.RETENTION_DAYS + 1)

        self._run()

        assert ThreadingService.resolve(threading_lookup=config) is None
        new_config = ThreadingConfig(**{**config, "thread_identifier": "1700000001.000001"})
        new_thread, _ = ThreadingService.store_new_thread(
            threading_config=new_config, external_message_id="fresh"
        )
        assert new_thread.id != thread.id
        assert new_thread.thread_identifier == "1700000001.000001"
        assert ThreadingService.resolve(threading_lookup=config) == new_thread

    def test_processes_multiple_batches(self) -> None:
        inactive = [self._create_thread(days_old=self.RETENTION_DAYS + 5) for _ in range(3)]
        active = self._create_thread(days_old=self.RETENTION_DAYS + 5)
        self._create_record(active, days_old=1)

        self._run(**{"cleanup.notification-thread.batch-size": 1})

        assert not NotificationThread.objects.filter(id__in=[t.id for t in inactive]).exists()
        assert NotificationThread.objects.filter(id=active.id).exists()

    def test_respects_retention_days_option(self) -> None:
        thread = self._create_thread(days_old=40)

        self._run(**{"cleanup.notification-thread.retention-days": 30})

        assert not NotificationThread.objects.filter(id=thread.id).exists()

    @patch("sentry.utils.metrics.incr")
    def test_dry_run_deletes_nothing_and_reports_counts(self, mock_incr: Any) -> None:
        thread = self._create_thread(days_old=self.RETENTION_DAYS + 5)
        self._create_record(thread, days_old=self.RETENTION_DAYS + 1)

        with self.options({"cleanup.notification-thread.dry-run": True}):
            remove_inactive_notification_threads(lambda model: False, set())

        assert NotificationThread.objects.filter(id=thread.id).exists()
        assert NotificationRecord.objects.filter(thread_id=thread.id).count() == 2
        mock_incr.assert_any_call(
            "cleanup.notification_thread.threads_deleted",
            amount=1,
            tags={"dry_run": "true"},
            sample_rate=1.0,
        )
        mock_incr.assert_any_call(
            "cleanup.notification_thread.records_deleted",
            amount=2,
            tags={"dry_run": "true"},
            sample_rate=1.0,
        )

    def test_dry_run_is_default(self) -> None:
        thread = self._create_thread(days_old=self.RETENTION_DAYS + 5)

        remove_inactive_notification_threads(lambda model: False, set())

        assert NotificationThread.objects.filter(id=thread.id).exists()

    @patch("sentry.utils.metrics.incr")
    def test_abort_execution_stops_cleanup(self, mock_incr: Any) -> None:
        thread = self._create_thread(days_old=self.RETENTION_DAYS + 5)

        with self.options(
            {"cleanup.notification-thread.dry-run": False, "cleanup.abort_execution": True}
        ):
            with pytest.raises(CleanupExecutionAborted):
                remove_inactive_notification_threads(lambda model: False, set())

        assert NotificationThread.objects.filter(id=thread.id).exists()
        mock_incr.assert_any_call(
            "cleanup.notification_thread.run",
            tags={"outcome": "aborted", "dry_run": "false"},
            sample_rate=1.0,
        )

    @patch("sentry.utils.metrics.incr")
    def test_reports_completed_run(self, mock_incr: Any) -> None:
        self._create_thread(days_old=self.RETENTION_DAYS + 5)

        self._run()

        mock_incr.assert_any_call(
            "cleanup.notification_thread.run",
            tags={"outcome": "completed", "dry_run": "false"},
            sample_rate=1.0,
        )

    @patch("sentry.utils.metrics.incr")
    def test_reports_failed_run(self, mock_incr: Any) -> None:
        thread = self._create_thread(days_old=self.RETENTION_DAYS + 5)

        queryset_class = type(NotificationThread.objects.none())
        with patch.object(queryset_class, "delete", side_effect=DatabaseError("boom")):
            self._run()

        assert NotificationThread.objects.filter(id=thread.id).exists()
        mock_incr.assert_any_call(
            "cleanup.notification_thread.run",
            tags={"outcome": "failed", "dry_run": "false"},
            sample_rate=1.0,
        )
        mock_incr.assert_any_call(
            "cleanup.error",
            tags={"type": "specialized_cleanup_notification_threads"},
            sample_rate=1.0,
        )
        run_names = [c.args[0] for c in mock_incr.call_args_list]
        assert "cleanup.notification_thread.threads_deleted" not in run_names

    def test_respects_is_filtered(self) -> None:
        thread = self._create_thread(days_old=self.RETENTION_DAYS + 5)

        with self.options({"cleanup.notification-thread.dry-run": False}):
            remove_inactive_notification_threads(lambda model: True, set())

        assert NotificationThread.objects.filter(id=thread.id).exists()

    def test_records_models_attempted(self) -> None:
        models_attempted: set[str] = set()
        remove_inactive_notification_threads(lambda model: False, models_attempted)

        assert {"notificationthread", "notificationrecord"} <= models_attempted


class RemoveOldReplayRecordingsTest(TestCase):
    RECORDING = "90/42/0123456789abcdef0123456789abcdef"

    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.location = tmp.name

    def _write(self, path: str, days_old: int) -> str:
        full_path = os.path.join(self.location, path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w") as f:
            f.write("data")
        mtime = time.time() - days_old * 86400
        os.utime(full_path, (mtime, mtime))
        return full_path

    def _run(self, backend: str = "filesystem") -> None:
        with override_settings(
            SENTRY_REPLAY_STORAGE_BACKEND=backend,
            SENTRY_REPLAY_STORAGE_OPTIONS={"location": self.location},
        ):
            remove_old_replay_recordings(30)

    def test_deletes_segments_older_than_days(self) -> None:
        expired = self._write(f"{self.RECORDING}/0", days_old=31)
        expired_video = self._write(f"{self.RECORDING}/0.video", days_old=31)
        fresh = self._write(f"{self.RECORDING}/1", days_old=1)

        self._run()

        assert not os.path.exists(expired)
        assert not os.path.exists(expired_video)
        assert os.path.exists(fresh)

    def test_removes_replay_directory_once_empty(self) -> None:
        self._write(f"{self.RECORDING}/0", days_old=31)

        self._run()

        assert not os.path.exists(os.path.join(self.location, self.RECORDING))

    def test_keeps_files_outside_recording_layout(self) -> None:
        blob = self._write("ab/cdef/0123456789abcdefghijklmnop", days_old=31)
        other = self._write("90/42/not-a-replay-id/0", days_old=31)

        self._run()

        assert os.path.exists(blob)
        assert os.path.exists(other)

    def test_noop_without_replay_storage_backend(self) -> None:
        expired = self._write(f"{self.RECORDING}/0", days_old=31)

        self._run(backend="")

        assert os.path.exists(expired)

    def test_noop_for_non_filesystem_backend(self) -> None:
        expired = self._write(f"{self.RECORDING}/0", days_old=31)

        with patch("sentry.models.files.utils.get_storage") as mock_get_storage:
            self._run(backend="s3")

        mock_get_storage.assert_called_once()
        assert os.path.exists(expired)
