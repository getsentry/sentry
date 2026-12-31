from datetime import datetime, timedelta
from time import time
from unittest.mock import MagicMock, patch

import pytest
from django.db import OperationalError, router, transaction
from django.utils import timezone
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry.analytics.events.issue_auto_resolved import IssueAutoResolvedEvent
from sentry.issues.action_log import ActionSource
from sentry.issues.action_log.types import GroupActionType
from sentry.issues.grouptype import (
    PerformanceP95EndpointRegressionGroupType,
    PerformanceSlowDBQueryGroupType,
)
from sentry.issues.models.groupactionlogentry import GroupActionLogEntry
from sentry.issues.models.groupactionlogoutbox import GroupActionLogOutbox
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.grouphistory import GroupHistory, GroupHistoryStatus
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.models.options.project_option import ProjectOption
from sentry.models.project import Project
from sentry.tasks.auto_resolve_issues import auto_resolve_project_issues, schedule_auto_resolution
from sentry.tasks.clear_expired_snoozes import clear_expired_snoozes
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.analytics import assert_any_analytics_event
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.types.activity import ActivityType


@django_db_all
@pytest.mark.parametrize(
    "activity_type",
    [ActivityType.AUTO_SET_ONGOING, ActivityType.SET_REGRESSION, ActivityType.SET_ESCALATING],
)
def test_regression_escalation_and_auto_ongoing_do_not_reset_the_clock(
    factories: Factories, default_project: Project, activity_type: ActivityType
) -> None:
    default_project.update_option("sentry:resolve_age", 1)
    group = factories.create_group(
        project=default_project, last_seen=timezone.now() - timedelta(days=1)
    )
    factories.create_group_activity(group, type=activity_type.value)

    auto_resolve_project_issues(default_project.id)

    group.refresh_from_db()
    assert group.status == GroupStatus.RESOLVED


@django_db_all
def test_deleted_project_is_skipped(default_project: Project) -> None:
    default_project.update_option("sentry:resolve_age", 1)
    project_id = default_project.id
    default_project.delete()

    auto_resolve_project_issues(project_id)

    assert not ProjectOption.objects.filter(project_id=project_id).exists()


class ScheduleAutoResolutionTest(TestCase):
    def test_task_persistent_name(self) -> None:
        assert schedule_auto_resolution.name == "sentry.tasks.schedule_auto_resolution"

    @patch("sentry.analytics.record")
    @patch("sentry.tasks.auto_resolve_issues.kick_off_status_syncs")
    def test_simple(self, mock_kick_off_status_syncs: MagicMock, mock_record: MagicMock) -> None:
        project = self.create_project()
        project2 = self.create_project()
        project3 = self.create_project()
        project4 = self.create_project()

        current_ts = int(time()) - 1

        project.update_option("sentry:resolve_age", 1)
        project3.update_option("sentry:resolve_age", 1)
        project3.update_option("sentry:_last_auto_resolve", current_ts)
        project4.update_option("sentry:_last_auto_resolve", current_ts)

        group1 = self.create_group(
            project=project,
            status=GroupStatus.UNRESOLVED,
            last_seen=timezone.now() - timedelta(days=1),
        )

        group2 = self.create_group(
            project=project, status=GroupStatus.UNRESOLVED, last_seen=timezone.now()
        )

        group3 = self.create_group(
            project=project3,
            status=GroupStatus.UNRESOLVED,
            last_seen=timezone.now() - timedelta(days=1),
        )

        with self.tasks():
            schedule_auto_resolution()

        assert Group.objects.get(id=group1.id).status == GroupStatus.RESOLVED

        assert Group.objects.get(id=group2.id).status == GroupStatus.UNRESOLVED

        assert Group.objects.get(id=group3.id).status == GroupStatus.UNRESOLVED

        mock_kick_off_status_syncs.apply_async.assert_called_once_with(
            kwargs={"project_id": group1.project_id, "group_id": group1.id}
        )

        assert project.get_option("sentry:_last_auto_resolve") > current_ts
        assert not project2.get_option("sentry:_last_auto_resolve")
        assert project3.get_option("sentry:_last_auto_resolve") == current_ts
        # this should get cleaned up since it had no resolve age set
        assert not project4.get_option("sentry:_last_auto_resolve")
        assert_any_analytics_event(
            mock_record,
            IssueAutoResolvedEvent(
                project_id=project.id,
                organization_id=project.organization_id,
                group_id=group1.id,
                issue_type="error",
                issue_category="error",
            ),
        )

    @patch("sentry.tasks.auto_resolve_issues.kick_off_status_syncs")
    def test_records_action_log_as_system(self, mock_kick_off_status_syncs: MagicMock) -> None:
        project = self.create_project()
        project.update_option("sentry:resolve_age", 1)

        group = self.create_group(
            project=project,
            status=GroupStatus.UNRESOLVED,
            last_seen=timezone.now() - timedelta(days=1),
        )

        with self.assertLogs("sentry.issues.action_log", level="INFO") as action_logs:
            with self.tasks():
                schedule_auto_resolution()

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED

        records = [
            r
            for r in action_logs.records
            if r.message == "group.action_log" and getattr(r, "group_id") == str(group.id)
        ]
        assert records, "expected the auto-resolve to emit group.action_log records"
        # Attributed to the system, never the unknown fallback.
        assert {getattr(r, "source") for r in records} == {ActionSource.SYSTEM}
        # The resolve itself is recorded, even though it bypasses update_group_status.
        assert "set_resolved_by_age" in {getattr(r, "action") for r in records}

    @patch("sentry.tasks.auto_resolve_issues.kick_off_status_syncs")
    def test_single_event_performance(self, mock_kick_off_status_syncs: MagicMock) -> None:
        project = self.create_project()

        current_ts = int(time()) - 1

        project.update_option("sentry:resolve_age", 1)

        group = self.create_group(
            project=project,
            status=GroupStatus.UNRESOLVED,
            last_seen=timezone.now() - timedelta(days=1),
            type=PerformanceSlowDBQueryGroupType.type_id,  # Test that auto_resolve is enabled for legacy performance issues
        )

        with self.tasks():
            schedule_auto_resolution()

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED

        mock_kick_off_status_syncs.apply_async.assert_called_once_with(
            kwargs={"project_id": group.project_id, "group_id": group.id}
        )

        assert project.get_option("sentry:_last_auto_resolve") > current_ts

    def test_aggregate_performance(self) -> None:
        project = self.create_project()

        project.update_option("sentry:resolve_age", 1)

        group = self.create_group(
            project=project,
            status=GroupStatus.UNRESOLVED,
            last_seen=timezone.now() - timedelta(days=1),
            type=PerformanceP95EndpointRegressionGroupType.type_id,  # Test that auto_resolve is disabled for SD
        )

        with self.tasks():
            schedule_auto_resolution()

        assert Group.objects.get(id=group.id).status == GroupStatus.UNRESOLVED

    @patch("sentry.tasks.auto_resolve_issues.kick_off_status_syncs")
    def test_project_missed_on_lookup_is_scheduled_again(
        self, mock_kick_off_status_syncs: MagicMock
    ) -> None:
        project = self.create_project()
        project.update_option("sentry:resolve_age", 1)
        group = self.create_group(
            project=project,
            status=GroupStatus.UNRESOLVED,
            last_seen=timezone.now() - timedelta(days=1),
        )

        # A read replica that does not have the project yet.
        with patch.object(Project.objects, "get_from_cache", side_effect=Project.DoesNotExist):
            auto_resolve_project_issues(project.id)

        assert not project.get_option("sentry:_last_auto_resolve")
        assert Group.objects.get(id=group.id).status == GroupStatus.UNRESOLVED

        with self.tasks():
            schedule_auto_resolution()

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED

    def test_project_lookup_database_error_propagates(self) -> None:
        project = self.create_project()
        project.update_option("sentry:resolve_age", 1)

        with (
            patch.object(Project.objects, "get_from_cache", side_effect=OperationalError),
            pytest.raises(OperationalError),
        ):
            auto_resolve_project_issues(project.id)

        assert not project.get_option("sentry:_last_auto_resolve")


class AutoResolutionBatchTest(TestCase):
    def test_reuses_project_across_resolutions(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        for _ in range(2):
            self.create_group(last_seen=timezone.now() - timedelta(days=1))

        with patch("sentry.tasks.auto_resolve_issues.issue_resolved") as signal:
            auto_resolve_project_issues(self.project.id)

        first, second = signal.send_robust.call_args_list
        assert first.kwargs["group"].project is second.kwargs["group"].project

    @freeze_time("2026-12-15T12:00:00Z")
    def test_deadline_continues_a_short_page_with_the_original_cutoff(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        cutoff = timezone.now() - timedelta(hours=1)
        for _ in range(2):
            self.create_group(last_seen=cutoff - timedelta(minutes=1))
        recent = self.create_group(last_seen=cutoff + timedelta(minutes=1))
        resolved = Group.objects.filter(project=self.project, status=GroupStatus.RESOLVED)

        with (
            patch("sentry.tasks.auto_resolve_issues.monotonic", side_effect=[0, 1, 60]),
            patch.object(auto_resolve_project_issues, "apply_async") as enqueue,
        ):
            auto_resolve_project_issues(self.project.id)

        assert resolved.count() == 1
        enqueue.assert_called_once()
        child = enqueue.call_args.kwargs
        assert child["kwargs"] == {"cutoff": int(cutoff.timestamp()), "chunk_size": 1000}

        with freeze_time(timezone.now() + timedelta(minutes=5)):
            auto_resolve_project_issues(*child["args"], **child["kwargs"])

        assert resolved.count() == 2
        recent.refresh_from_db()
        assert recent.status == GroupStatus.UNRESOLVED

    @freeze_time("2026-12-15T12:00:00.500000Z")
    def test_continuation_preserves_fractional_cutoff(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        cutoff = timezone.now() - timedelta(hours=1)
        self.create_group(last_seen=cutoff - timedelta(minutes=1))
        boundary = self.create_group(last_seen=cutoff)

        with self.tasks():
            auto_resolve_project_issues(self.project.id, chunk_size=1)

        boundary.refresh_from_db()
        assert boundary.status == GroupStatus.RESOLVED

    def test_exact_page_does_not_schedule_empty_task(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        self.create_group(last_seen=timezone.now() - timedelta(days=1))

        with patch.object(auto_resolve_project_issues, "apply_async") as enqueue:
            auto_resolve_project_issues(self.project.id, chunk_size=1)
        enqueue.assert_not_called()

    def test_no_progress_waits_for_periodic_sweep(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        group = self.create_group(last_seen=timezone.now() - timedelta(days=1))
        with (
            patch("sentry.tasks.auto_resolve_issues.monotonic", side_effect=[0, 60]),
            patch.object(auto_resolve_project_issues, "apply_async") as enqueue,
        ):
            auto_resolve_project_issues(self.project.id)

        enqueue.assert_not_called()
        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED

    def test_disabling_auto_resolution_stops_continuation(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        last_seen = timezone.now() - timedelta(hours=3)
        self.create_group(last_seen=last_seen)
        second = self.create_group(last_seen=last_seen)

        with patch.object(auto_resolve_project_issues, "apply_async") as enqueue:
            auto_resolve_project_issues(self.project.id, chunk_size=1)
            enqueue.assert_called_once()
            child = enqueue.call_args.kwargs
            self.project.update_option("sentry:resolve_age", 0)
            auto_resolve_project_issues(*child["args"], **child["kwargs"])

        second.refresh_from_db()
        assert second.status == GroupStatus.UNRESOLVED

    def test_continuation_resolves_oldest_first_with_original_cutoff(self) -> None:
        self.project.update_option("sentry:resolve_age", 2)
        now = timezone.now()
        cutoff = int((now - timedelta(hours=1)).timestamp())
        newer = self.create_group(last_seen=now - timedelta(minutes=75))
        older = self.create_group(last_seen=now - timedelta(minutes=90))

        with patch.object(auto_resolve_project_issues, "apply_async") as enqueue:
            auto_resolve_project_issues(self.project.id, cutoff=cutoff, chunk_size=1)

        enqueue.assert_called_once()
        assert enqueue.call_args.kwargs["kwargs"] == {"cutoff": cutoff, "chunk_size": 1}
        older.refresh_from_db()
        newer.refresh_from_db()
        assert older.status == GroupStatus.RESOLVED
        assert newer.status == GroupStatus.UNRESOLVED

    def test_redelivery_does_not_fork_the_chain(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        for _ in range(3):
            self.create_group(last_seen=timezone.now() - timedelta(days=1))

        with (
            patch("sentry.tasks.auto_resolve_issues.current_task") as task,
            patch.object(auto_resolve_project_issues, "apply_async") as enqueue,
        ):
            task.return_value.id = "auto-resolve-redelivery"
            auto_resolve_project_issues(self.project.id, chunk_size=1)
            with self.assertNumQueries(0):
                auto_resolve_project_issues(self.project.id, chunk_size=1)

        enqueue.assert_called_once()
        assert Group.objects.filter(project=self.project, status=GroupStatus.RESOLVED).count() == 1


class AutoResolutionTransactionTest(TestCase):
    def test_deadline_rolls_back_resolution_and_allows_retry(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        group = self.create_group(last_seen=timezone.now() - timedelta(days=1))
        period = GroupOpenPeriod.objects.get(group=group)
        activities = Activity.objects.filter(
            group=group, type=ActivityType.SET_RESOLVED_BY_AGE.value
        )
        history = GroupHistory.objects.filter(group=group, status=GroupHistoryStatus.AUTO_RESOLVED)
        actions = GroupActionLogEntry.objects.filter(
            group_id=group.id, type=GroupActionType.SET_RESOLVED_BY_AGE
        )

        with (
            self.feature("projects:issue-action-log-write-to-db"),
            patch("sentry.issues.attributes.produce_snapshot_to_kafka") as snapshot,
            patch("sentry.tasks.auto_resolve_issues.kick_off_status_syncs") as sync,
            patch("sentry.tasks.auto_resolve_issues.issue_resolved") as signal,
        ):
            with (
                patch(
                    "sentry.tasks.auto_resolve_issues.update_group_open_period",
                    side_effect=ProcessingDeadlineExceeded,
                ),
                pytest.raises(ProcessingDeadlineExceeded),
            ):
                auto_resolve_project_issues(self.project.id)

            group.refresh_from_db()
            assert group.status == GroupStatus.UNRESOLVED
            assert group.resolved_at is None
            assert not activities.exists()
            assert not history.exists()
            assert not actions.exists()
            assert not GroupActionLogOutbox.objects.filter(shard_identifier=group.id).exists()
            snapshot.assert_not_called()
            sync.apply_async.assert_not_called()
            signal.send_robust.assert_not_called()

            with outbox_runner():
                with transaction.atomic(using=router.db_for_write(Group)):
                    auto_resolve_project_issues(self.project.id)
                    snapshot.assert_not_called()
                    sync.apply_async.assert_not_called()
                    signal.send_robust.assert_not_called()

                assert GroupActionLogOutbox.objects.filter(shard_identifier=group.id).exists()
                assert not actions.exists()

        group.refresh_from_db()
        period.refresh_from_db()
        assert group.status == GroupStatus.RESOLVED
        assert period.date_ended == group.resolved_at
        assert activities.count() == history.count() == actions.count() == 1
        snapshot.assert_called_once()
        assert snapshot.call_args.args[0]["status"] == GroupStatus.RESOLVED
        sync.apply_async.assert_called_once()
        signal.send_robust.assert_called_once()

    def test_slack_failure_does_not_stop_the_batch(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        for _ in range(3):
            self.create_group(last_seen=timezone.now() - timedelta(days=1))

        with (
            patch(
                "sentry.integrations.slack.tasks.send_notifications_on_activity."
                "send_activity_notifications_to_slack_threads.apply_async",
                autospec=True,
                side_effect=RuntimeError("dispatch failed"),
            ) as slack,
            patch("sentry.tasks.auto_resolve_issues.kick_off_status_syncs") as sync,
            patch("sentry.tasks.auto_resolve_issues.issue_resolved") as signal,
            patch.object(auto_resolve_project_issues, "apply_async") as enqueue,
            self.assertLogs("sentry.safe", level="ERROR"),
        ):
            auto_resolve_project_issues(self.project.id, chunk_size=2)

        assert slack.call_count == 2
        assert sync.apply_async.call_count == 2
        assert signal.send_robust.call_count == 2
        assert self.project.group_set.filter(status=GroupStatus.RESOLVED).count() == 2
        enqueue.assert_called_once()

    def test_failed_action_log_insert_rolls_back_resolution(self) -> None:
        self.project.update_option("sentry:resolve_age", 1)
        group = self.create_group(last_seen=timezone.now() - timedelta(days=1))
        with (
            self.feature("projects:issue-action-log-write-to-db"),
            patch("sentry.models.activity.in_test_environment", return_value=False),
            patch.object(GroupActionLogOutbox, "save", side_effect=RuntimeError("outbox failure")),
            pytest.raises(RuntimeError, match="outbox failure"),
        ):
            auto_resolve_project_issues(self.project.id)

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert not Activity.objects.filter(
            group=group, type=ActivityType.SET_RESOLVED_BY_AGE.value
        ).exists()


class AutoResolutionReopeningTest(APITestCase):
    @freeze_time()
    def test_api_reopening_resets_the_clock(self) -> None:
        self.login_as(self.user)
        self.project.update_option("sentry:resolve_age", 1)
        last_seen = timezone.now() - timedelta(days=1)
        group = self.create_group(last_seen=last_seen)
        auto_resolve_project_issues(self.project.id)
        group.refresh_from_db()
        assert group.status == GroupStatus.RESOLVED

        response = self.client.put(
            f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/",
            data={"status": "unresolved"},
            format="json",
        )
        assert response.status_code == 200
        reopened_at = timezone.now()

        other_issues = [self.create_group(last_seen=last_seen) for _ in range(2)]
        with freeze_time(reopened_at + timedelta(minutes=59)), self.tasks():
            auto_resolve_project_issues(self.project.id, chunk_size=1)
        assert set(
            Group.objects.filter(id__in=[issue.id for issue in other_issues]).values_list(
                "status", flat=True
            )
        ) == {GroupStatus.RESOLVED}
        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert group.last_seen == last_seen

        with freeze_time(reopened_at + timedelta(hours=1)):
            auto_resolve_project_issues(self.project.id)
        group.refresh_from_db()
        assert group.status == GroupStatus.RESOLVED

    def test_reopening_after_selection_preserves_status(self) -> None:
        self.login_as(self.user)
        self.project.update_option("sentry:resolve_age", 1)
        now = timezone.now()
        group = self.create_group(last_seen=now - timedelta(days=1))

        def reopen_before_update() -> datetime:
            group.update(status=GroupStatus.RESOLVED)
            response = self.client.put(
                f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/",
                data={"status": "unresolved"},
                format="json",
            )
            assert response.status_code == 200
            return now

        # The resolution timestamp is read after selection, before the UPDATE.
        with patch("sentry.tasks.auto_resolve_issues.django_timezone") as task_clock:
            task_clock.now.side_effect = reopen_before_update
            auto_resolve_project_issues(
                self.project.id, cutoff=int((now - timedelta(hours=1)).timestamp())
            )

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert not Activity.objects.filter(
            group=group, type=ActivityType.SET_RESOLVED_BY_AGE.value
        ).exists()

    @freeze_time()
    def test_expired_snooze_resets_the_clock(self) -> None:
        self.login_as(self.user)
        self.project.update_option("sentry:resolve_age", 1)
        group = self.create_group(last_seen=timezone.now() - timedelta(days=1))
        response = self.client.put(
            f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/",
            data={"status": "ignored", "statusDetails": {"ignoreDuration": 60}},
            format="json",
        )
        assert response.status_code == 200

        with freeze_time(timezone.now() + timedelta(hours=1, seconds=1)):
            clear_expired_snoozes()
            auto_resolve_project_issues(self.project.id)

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
