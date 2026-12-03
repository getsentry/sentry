from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from snuba_sdk import Column, Condition, Function, Op

from sentry.issues.merge_completion import advance_if_events_moved
from sentry.issues.models.issuemergeoperation import OperationStatus, OperationStep
from sentry.models.grouphash import GroupHash
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import (
    maintain_issue_merge_and_unmerge_operations,
    poll_issue_merge_operation,
)
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.utils.snuba import SnubaError, raw_snql_query


class MergeCompletionTest(TestCase, SnubaTestCase):
    def test_background_polls_revisit_failed_check_and_complete_both_kinds(self) -> None:
        with freeze_time(before_now(days=2)):
            moved = self.store_event(data={"message": "on destination"}, project_id=self.project.id)
        assert moved.group_id
        source = self.create_group()
        moved_hash = GroupHash.objects.get(project=self.project, group_id=moved.group_id)
        merge = self.create_issue_merge_operation(
            [source.id],
            moved.group_id,
            sample_event_ids_by_source={
                str(source.id): {
                    "event_id": moved.event_id,
                    "event_day": moved.datetime.date().isoformat(),
                }
            },
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=before_now(hours=26),
        )
        unmerge = self.create_issue_unmerge_operation(
            source.id,
            [moved_hash.hash],
            destination_group_id=moved.group_id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=before_now(),
        )
        with (
            patch("sentry.issues.merge_completion.raw_snql_query", side_effect=SnubaError),
            pytest.raises(SnubaError),
        ):
            poll_issue_merge_operation("merge", merge.id, merge.project_id)
        merge.refresh_from_db()
        assert merge.status == OperationStatus.RUNNING

        with self.options({"issues.merge-completion.poll-batch-size": 1}), self.tasks():
            maintain_issue_merge_and_unmerge_operations()
        merge.refresh_from_db()
        unmerge.refresh_from_db()
        assert merge.status == OperationStatus.COMPLETE
        assert unmerge.status == OperationStatus.COMPLETE
        with patch("sentry.issues.merge_completion.raw_snql_query") as query:
            poll_issue_merge_operation("merge", merge.id, merge.project_id)
        query.assert_not_called()

    def test_waits_for_sample_from_every_nonempty_source(self) -> None:
        first_source = self.create_group()
        second_source = self.create_group()
        late_event = self.store_event(
            data={"message": "source was empty at sampling"}, project_id=self.project.id
        )
        assert late_event.group_id
        second_day = before_now(days=1).replace(hour=0, minute=0, second=0, microsecond=0)
        first_day = second_day - timedelta(days=2)
        first = self.store_event(
            data={"message": "survivor", "timestamp": first_day.isoformat()},
            project_id=self.project.id,
        )
        assert first.group_id
        second_event_id = uuid4().hex
        operation = self.create_issue_merge_operation(
            [first_source.id, second_source.id, late_event.group_id],
            first.group_id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=before_now(),
            sample_event_ids_by_source={
                str(first_source.id): {
                    "event_id": first.event_id,
                    "event_day": first_day.date().isoformat(),
                },
                str(second_source.id): {
                    "event_id": second_event_id,
                    "event_day": second_day.date().isoformat(),
                },
                str(late_event.group_id): None,
            },
        )
        assert not advance_if_events_moved(operation)
        second = self.store_event(
            data={
                "event_id": second_event_id,
                "message": "survivor",
                "timestamp": second_day.isoformat(),
            },
            project_id=self.project.id,
        )
        assert second.group_id == first.group_id
        # Model the next poll so Snuba can return a fresh query result.
        with (
            freeze_time(before_now() + timedelta(minutes=5)),
            patch("sentry.issues.merge_completion.raw_snql_query", wraps=raw_snql_query) as poll,
        ):
            assert advance_if_events_moved(operation)
        poll.assert_called_once()
        assert (
            Condition(
                Function("toStartOfDay", [Column("timestamp")]), Op.IN, [first_day, second_day]
            )
            in poll.call_args.args[0].query.where
        )
        operation.refresh_from_db()
        assert operation.status == OperationStatus.COMPLETE
        with patch("sentry.issues.merge_completion.raw_snql_query") as query:
            assert not advance_if_events_moved(operation)
        query.assert_not_called()

    def test_all_sources_empty_at_sampling_completes_without_querying_snuba(self) -> None:
        first = self.create_group()
        second = self.create_group()
        unrelated = self.create_group()
        operation = self.create_issue_merge_operation(
            [first.id, second.id],
            self.create_group().id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=before_now(),
            sample_event_ids_by_source={
                str(first.id): None,
                str(second.id): None,
                str(unrelated.id): {
                    "event_id": uuid4().hex,
                    "event_day": before_now().date().isoformat(),
                },
            },
        )
        with patch("sentry.issues.merge_completion.raw_snql_query") as query:
            assert advance_if_events_moved(operation)
        query.assert_not_called()
        operation.refresh_from_db()
        assert operation.status == OperationStatus.COMPLETE

    def test_missing_sampling_result_waits_until_the_normal_timeout(self) -> None:
        unsampled = self.create_group()
        empty = self.create_group()
        destination = self.create_group()
        cutoff = before_now()
        for samples in ({}, {str(empty.id): None, str(destination.id): None}):
            operation = self.create_issue_merge_operation(
                [empty.id, unsampled.id],
                destination.id,
                status=OperationStatus.RUNNING,
                step=OperationStep.WAIT_FOR_SNUBA,
                historical_cutoff=cutoff,
                sample_event_ids_by_source=samples,
            )
            with patch("sentry.issues.merge_completion.raw_snql_query") as query:
                with freeze_time(cutoff + timedelta(hours=25, seconds=-1)):
                    assert not advance_if_events_moved(operation)
                operation.refresh_from_db()
                assert operation.status == OperationStatus.RUNNING
                assert operation.step == OperationStep.WAIT_FOR_SNUBA
                with freeze_time(cutoff + timedelta(hours=25)):
                    assert not advance_if_events_moved(operation)
                operation.refresh_from_db()
                assert operation.status == OperationStatus.NEEDS_ATTENTION
            query.assert_not_called()

    def test_sample_still_on_source_needs_attention_after_25_hours(self) -> None:
        sample = self.store_event(data={"message": "still on source"}, project_id=self.project.id)
        assert sample.group_id
        destination = self.create_group()
        cutoff = before_now()
        operation = self.create_issue_merge_operation(
            [sample.group_id],
            destination.id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=cutoff,
            sample_event_ids_by_source={
                str(sample.group_id): {
                    "event_id": sample.event_id,
                    "event_day": sample.datetime.date().isoformat(),
                }
            },
        )
        with freeze_time(cutoff + timedelta(hours=25, seconds=-1)):
            poll_issue_merge_operation("merge", operation.id, operation.project_id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.RUNNING
        with freeze_time(cutoff + timedelta(hours=25)):
            poll_issue_merge_operation("merge", operation.id, operation.project_id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        with patch("sentry.issues.merge_completion.raw_snql_query") as query:
            poll_issue_merge_operation("merge", operation.id, operation.project_id)
        query.assert_not_called()

    def test_merge_checks_samples_within_org_retention(self) -> None:
        source = self.create_group()
        moved = self.store_event(
            data={"message": "on destination", "timestamp": before_now(days=2).isoformat()},
            project_id=self.project.id,
        )
        assert moved.group_id
        operation = self.create_issue_merge_operation(
            [source.id],
            moved.group_id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=before_now(),
            sample_event_ids_by_source={
                str(source.id): {
                    "event_id": moved.event_id,
                    "event_day": moved.datetime.date().isoformat(),
                }
            },
        )
        with self.options({"system.event-retention-days": 1}):
            assert not advance_if_events_moved(operation)
        with self.options({"system.event-retention-days": 0}):
            assert advance_if_events_moved(operation)

    def test_waits_for_hash_ownership_and_last_matching_source_event(self) -> None:
        remaining = self.store_event(
            data={"message": "still on source"}, project_id=self.project.id
        )
        moved = self.store_event(
            data={"message": "already on destination"}, project_id=self.project.id
        )
        assert remaining.group_id and moved.group_id
        remaining_hash = GroupHash.objects.get(project=self.project, group_id=remaining.group_id)
        moved_hash = GroupHash.objects.get(project=self.project, group_id=moved.group_id)
        cutoff = before_now()
        operation = self.create_issue_unmerge_operation(
            remaining.group_id,
            [moved_hash.hash, remaining_hash.hash],
            destination_group_id=moved.group_id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=cutoff,
        )
        with patch("sentry.issues.merge_completion.raw_snql_query") as query:
            assert not advance_if_events_moved(operation)
        query.assert_not_called()

        remaining_hash.update(group_id=moved.group_id)
        assert not advance_if_events_moved(operation)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.RUNNING
        with freeze_time(cutoff + timedelta(hours=25)):
            poll_issue_merge_operation("unmerge", operation.id, operation.project_id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION

    def test_unmerge_uses_received_time_for_the_cutoff(self) -> None:
        with freeze_time(before_now(days=1)):
            source_event = self.store_event(
                data={"message": "unrelated"}, project_id=self.project.id
            )
            moved = self.store_event(data={"message": "selected"}, project_id=self.project.id)
        assert source_event.group_id and moved.group_id
        selected_hash = GroupHash.objects.get(project=self.project, group_id=moved.group_id)
        selected_hash.update(group_id=source_event.group_id)
        late = self.store_event(
            data={"message": "selected", "timestamp": before_now(days=1).isoformat()},
            project_id=self.project.id,
        )
        assert late.group_id == source_event.group_id
        selected_hash.update(group_id=moved.group_id)
        operation = self.create_issue_unmerge_operation(
            source_event.group_id,
            [selected_hash.hash],
            destination_group_id=moved.group_id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=before_now(hours=1),
        )
        with patch.object(refresh_unmerge_source_group_records, "delay") as refresh:
            assert advance_if_events_moved(operation)
            # A second poll that read the same waiting row must not queue another refresh.
            assert not advance_if_events_moved(operation)
        refresh.assert_called_once_with(operation.project_id, operation.id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.RUNNING
        assert operation.step == OperationStep.REFRESH_SOURCE

    def test_failed_query_preserves_waiting_row(self) -> None:
        source = self.create_group()
        operation = self.create_issue_merge_operation(
            [source.id],
            self.create_group().id,
            status=OperationStatus.RUNNING,
            step=OperationStep.WAIT_FOR_SNUBA,
            historical_cutoff=before_now(),
            sample_event_ids_by_source={
                str(source.id): {
                    "event_id": uuid4().hex,
                    "event_day": before_now().date().isoformat(),
                }
            },
        )
        with (
            patch("sentry.issues.merge_completion.raw_snql_query", side_effect=SnubaError),
            pytest.raises(SnubaError),
        ):
            advance_if_events_moved(operation)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.RUNNING
        assert operation.step == OperationStep.WAIT_FOR_SNUBA
        assert operation.retries_without_progress == 0
