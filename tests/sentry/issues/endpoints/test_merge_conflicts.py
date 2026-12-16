from functools import partial
from unittest.mock import patch

from rest_framework.response import Response

from sentry import eventstream
from sentry.issues.merge_completion import SnubaCompletion
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationFailureReason,
    OperationStatus,
)
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.grouphash import GroupHash
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import (
    maintain_issue_merge_and_unmerge_operations,
    poll_issue_merge_operation,
)
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.types.activity import ActivityType

WORKER_FLAG = "organizations:resumable-issue-operations"
FLAGS = [WORKER_FLAG, "organizations:issue-merge-conflict-checks"]


def _fetch_hash_page(
    rows: list[dict[str, str]], *, offset: int, limit: int, **kwargs: object
) -> dict[str, list[dict[str, str]]]:
    return {"data": rows[offset : offset + limit]}


class MergeConflictChecksTest(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.issues = f"/api/0/organizations/{self.organization.slug}/issues/"
        self.source = self.create_group(project=self.project)
        self.hashes = [
            GroupHash.objects.create(project=self.project, group=self.source, hash=f"{i:032x}").hash
            for i in range(6)
        ]
        self.url = f"{self.issues}{self.source.id}/hashes/"

    def test_disjoint_unmerges_dispatch_immediately_and_leave_one_fingerprint(self) -> None:
        with self.feature(FLAGS), patch.object(run_unmerge_operation, "delay") as dispatch:
            for fingerprint in self.hashes[:-1]:
                with self.assertLogs("sentry.issues.merge_logging") as logs:
                    response = self.client.put(f"{self.url}?id={fingerprint}")
                assert response.status_code == 202, response.data
                assert response.content == b""
                operation = IssueUnmergeOperation.objects.get(
                    source_group_id=self.source.id, group_hashes=[fingerprint]
                )
                assert operation.status == OperationStatus.QUEUED
                [created] = logs.records
                assert created.msg == "issue_unmerge.operation_created"
                assert vars(created)["operation_id"] == operation.id
                dispatch.assert_called_once_with(self.project.id, operation.id)
                dispatch.reset_mock()

            # All hashes are still on the source because the dispatched workers haven't run.
            response = self.client.put(f"{self.url}?id={self.hashes[-1]}")
            assert response.status_code == 409
            assert (
                response.data["detail"] == "At least one fingerprint must stay on the source issue."
            )
            overlap = self.client.put(f"{self.url}?id={self.hashes[0]}&id={self.hashes[-1]}")
            assert overlap.status_code == 409
            assert (
                overlap.data["detail"]
                == "Some selected fingerprints are no longer available to unmerge."
            )
            dispatch.assert_not_called()
            assert (
                IssueUnmergeOperation.objects.filter(source_group_id=self.source.id).count()
                == len(self.hashes) - 1
            )

    def test_enabling_conflict_checks_includes_operations_created_while_off(self) -> None:
        url = f"{self.url}?id={self.hashes[0]}"
        with self.feature(WORKER_FLAG), patch.object(run_unmerge_operation, "delay") as run:
            response = self.client.put(url)
            assert response.status_code == 202
            run.assert_called_once()

        with self.feature(FLAGS), patch.object(run_unmerge_operation, "delay") as run:
            assert self.client.put(url).status_code == 409
            run.assert_not_called()

        with self.feature(WORKER_FLAG), patch.object(run_unmerge_operation, "delay") as run:
            assert self.client.put(url).status_code == 202
            run.assert_called_once()

    def test_merge_survivor_can_receive_another_merge_but_cannot_be_merged_away(self) -> None:
        survivor = self.create_group(first_seen=before_now(days=2))
        older = self.create_group(first_seen=before_now(days=3))
        incoming = self.create_group()
        with self.feature(FLAGS), patch("sentry.issues.merge.run_merge_operation.delay") as run:

            def merge(a: Group, b: Group) -> Response:
                return self.client.put(
                    f"{self.issues}?id={a.id}&id={b.id}", {"merge": True}, format="json"
                )

            for source in (self.source, incoming):
                with self.assertLogs("sentry.issues.merge_logging") as logs:
                    response = merge(source, survivor)
                [created] = logs.records
                assert created.msg == "issue_merge.operation_created"
                assert response.status_code == 200, response.data
                receipt = response.data["merge"]["operation"]
                assert receipt["kind"] == "merge"
                assert (
                    IssueMergeOperation.objects.get(id=receipt["id"]).destination_group_id
                    == survivor.id
                )
            assert merge(survivor, older).status_code == 409
            assert merge(self.source, older).status_code == 409
            assert (
                self.client.put(
                    f"{self.issues}{survivor.id}/hashes/?id={self.hashes[0]}"
                ).status_code
                == 409
            )
            assert run.call_count == 2

    def test_unmerge_blocks_conflicting_requests_until_it_finishes(self) -> None:
        destination = self.create_group()
        op = self.create_issue_unmerge_operation(
            self.source.id,
            [self.hashes[0]],
            destination_group_id=destination.id,
            status=OperationStatus.NEEDS_ATTENTION,
        )
        with self.feature(FLAGS):
            assert self.client.put(f"{self.url}?id={self.hashes[0]}").status_code == 409
            assert (
                self.client.put(
                    f"{self.issues}{destination.id}/hashes/?id={self.hashes[0]}"
                ).status_code
                == 409
            )
            op.update(status=OperationStatus.COMPLETE)
            with patch.object(run_unmerge_operation, "delay"):
                response = self.client.put(f"{self.url}?id={self.hashes[0]}")
            assert response.status_code == 202
            assert IssueUnmergeOperation.objects.filter(
                source_group_id=self.source.id, status=OperationStatus.QUEUED
            ).exists()

    def test_recovery_dispatches_an_accepted_merge_after_enqueue_failure(self) -> None:
        destination = self.create_group(first_seen=before_now(days=2))
        with (
            self.feature(FLAGS),
            patch(
                "sentry.issues.merge.run_merge_operation.delay",
                side_effect=RuntimeError("enqueue failed"),
            ),
            self.assertLogs("sentry.issues.merge", level="ERROR") as logs,
        ):
            response = self.client.put(
                f"{self.issues}?id={self.source.id}&id={destination.id}",
                {"merge": True},
                format="json",
            )
        assert response.status_code == 200
        operation = IssueMergeOperation.objects.get(id=response.data["merge"]["operation"]["id"])
        assert operation.status == OperationStatus.QUEUED
        assert Activity.objects.filter(group=destination, type=ActivityType.MERGE.value).exists()
        [failure] = logs.records
        assert failure.msg == "issue_merge.dispatch_failed"
        assert vars(failure)["operation_id"] == operation.id

        operation.update(date_updated=before_now(minutes=11))
        with (
            self.options({"issues.merge-recovery.batch-size": 5}),
            patch("sentry.issues.merge.run_merge_operation.delay") as dispatch,
        ):
            maintain_issue_merge_and_unmerge_operations()
        dispatch.assert_called_once_with(self.project.id, operation.id)

    def test_recovery_dispatches_an_accepted_unmerge_after_enqueue_failure(self) -> None:
        with (
            self.feature(FLAGS),
            self.options({"issues.merge-recovery.batch-size": 0}),
            patch.object(
                run_unmerge_operation, "delay", side_effect=RuntimeError("enqueue failed")
            ),
            self.assertLogs("sentry.issues.endpoints.group_hashes", level="ERROR") as logs,
        ):
            response = self.client.put(f"{self.url}?id={self.hashes[0]}")
        assert response.status_code == 202
        operation = IssueUnmergeOperation.objects.get(source_group_id=self.source.id)
        assert operation.status == OperationStatus.QUEUED
        [failure] = logs.records
        assert failure.msg == "issue_unmerge.dispatch_failed"
        assert vars(failure)["operation_id"] == operation.id

        operation.update(date_updated=before_now(minutes=11))
        with (
            self.options({"issues.merge-recovery.batch-size": 5}),
            patch.object(run_unmerge_operation, "delay") as dispatch,
        ):
            maintain_issue_merge_and_unmerge_operations()
        dispatch.assert_called_once_with(self.project.id, operation.id)

    def test_merge_only_marks_fingerprints_with_events_on_the_destination(self) -> None:
        event = self.store_event(data={"message": "has event"}, project_id=self.project.id)
        group = event.group
        assert group is not None
        existing = GroupHash.objects.get(project=self.project, group=group).hash
        missing = "0" * 32
        op = self.create_issue_merge_operation(
            [self.source.id],
            group.id,
            source_hashes_at_acceptance=[missing, existing],
        )
        url = f"{self.issues}{group.id}/hashes/?full=0&per_page=1"
        with self.feature(FLAGS):
            first = self.client.get(url)
            second = self.client.get(url + "&cursor=0:1:0")
            assert first.status_code == second.status_code == 200
            [row] = first.data
            assert row["id"] == existing
            assert row["latestEvent"]["id"] == event.event_id
            assert row["pendingOperation"] == {"id": str(op.id), "kind": "merge"}
            assert second.data == []
            op.update(status=OperationStatus.COMPLETE)
            rows = self.client.get(url).data
            assert [r["id"] for r in rows] == [existing]
            assert "pendingOperation" not in rows[0]

    def test_merge_destination_has_no_rows_before_any_events_arrive(self) -> None:
        destination = self.create_group(project=self.project)
        hashes = ["a" * 32, "b" * 32]
        self.create_issue_merge_operation(
            [self.source.id], destination.id, source_hashes_at_acceptance=hashes
        )
        with self.feature(FLAGS):
            response = self.client.get(f"{self.issues}{destination.id}/hashes/?full=0")
        assert response.status_code == 200
        assert response.data == []

    def test_unmerge_marks_the_source_fingerprint_while_snuba_still_returns_it(self) -> None:
        event = self.store_event(data={"message": "selected"}, project_id=self.project.id)
        source = event.group
        assert source is not None
        selected = GroupHash.objects.get(project=self.project, group=source)
        GroupHash.objects.create(project=self.project, group=source, hash="f" * 32)
        url = f"{self.issues}{source.id}/hashes/"
        with (
            self.feature(FLAGS),
            patch.object(run_unmerge_operation, "delay"),
        ):
            response = self.client.put(f"{url}?id={selected.hash}")
            assert response.status_code == 202
            op = IssueUnmergeOperation.objects.get(source_group_id=source.id)
            [row] = self.client.get(f"{url}?full=0").data
            assert row["id"] == selected.hash
            assert row["latestEvent"]["id"] == event.event_id
            assert row["pendingOperation"] == {"id": str(op.id), "kind": "unmerge"}

        with (
            self.feature(WORKER_FLAG),
            self.tasks(),
            patch.object(eventstream.backend, "end_unmerge"),
        ):
            run_unmerge_operation(self.project.id, op.id)
            op.refresh_from_db()
            selected.refresh_from_db()
            assert selected.group_id == op.destination_group_id != source.id
            assert op.status == OperationStatus.WAITING_FOR_SNUBA
            [row] = self.client.get(f"{url}?full=0").data
            assert row["pendingOperation"] == {"id": str(op.id), "kind": "unmerge"}
            with patch.object(
                IssueUnmergeOperation,
                "check_for_snuba_completion",
                return_value=SnubaCompletion(complete=True),
            ):
                poll_issue_merge_operation("unmerge", op.id, self.project.id)
            op.refresh_from_db()
            assert op.status == OperationStatus.COMPLETE
            assert self.client.get(f"{url}?full=0").data == []

        # The legacy endpoint still sees the original Snuba row.
        [row] = self.client.get(f"{url}?full=0").data
        assert row["id"] == selected.hash

    def test_pagination_skips_stale_hashes_in_both_directions(self) -> None:
        event = self.store_event(data={"message": "source"}, project_id=self.project.id)
        hashes = self.hashes
        GroupHash.objects.filter(project=self.project, hash__in=hashes[::2]).update(
            group=self.create_group()
        )
        rows = [{"primary_hash": h, "event_id": event.event_id} for h in hashes]

        with (
            self.feature(WORKER_FLAG),
            patch(
                "sentry.issues.endpoints.group_hashes.raw_query",
                side_effect=partial(_fetch_hash_page, rows),
            ),
        ):
            url = f"{self.url}?full=0&per_page=2"
            first = self.client.get(url)
            assert [row["id"] for row in first.data] == [hashes[1], hashes[3]]
            assert 'rel="next"; results="true"' in first["Link"]
            second = self.client.get(f"{url}&cursor={self.get_cursor_headers(first)[1]}")
            assert [row["id"] for row in second.data] == [hashes[5]]
            assert 'rel="next"; results="false"' in second["Link"]
            previous = self.client.get(f"{url}&cursor={self.get_cursor_headers(second)[0]}")
            assert previous.data == first.data
            assert 'rel="previous"; results="false"' in previous["Link"]

    def test_pagination_stops_after_five_queries_and_resumes_at_the_first_unread_hash(self) -> None:
        event = self.store_event(data={"message": "source"}, project_id=self.project.id)
        # With per_page=2 we scan three rows, then four batches of 100 stale hashes.
        stale = [f"{i:032x}" for i in range(1000, 1403)]
        hashes = [*stale, self.hashes[0]]
        rows = [{"primary_hash": h, "event_id": event.event_id} for h in hashes]
        with (
            self.feature(WORKER_FLAG),
            patch(
                "sentry.issues.endpoints.group_hashes.raw_query",
                side_effect=partial(_fetch_hash_page, rows),
            ) as query,
        ):
            url = f"{self.url}?full=0&per_page=2"
            first = self.client.get(url)
            assert query.call_count == 5
            assert first.data == []
            assert 'rel="next"; results="true"' in first["Link"]

            second = self.client.get(f"{url}&cursor={self.get_cursor_headers(first)[1]}")
            assert [row["id"] for row in second.data] == [self.hashes[0]]
            assert 'rel="next"; results="false"' in second["Link"]

            query.reset_mock()
            previous = self.client.get(f"{url}&cursor={self.get_cursor_headers(second)[0]}")
            assert query.call_count == 5
            assert previous.data == []
            assert 'rel="previous"; results="false"' in previous["Link"]

    def test_worker_does_not_move_the_last_hash_if_ownership_changes_after_dispatch(self) -> None:
        event = self.store_event(
            data={"message": "only retained event"}, project_id=self.project.id
        )
        source = event.group
        assert source is not None
        selected = GroupHash.objects.get(project=self.project, group=source)
        other = GroupHash.objects.create(project=self.project, group=source, hash="f" * 32)
        with self.feature(FLAGS), patch.object(run_unmerge_operation, "delay"):
            response = self.client.put(f"{self.issues}{source.id}/hashes/?id={selected.hash}")
            assert response.status_code == 202
            op = IssueUnmergeOperation.objects.get(source_group_id=source.id)
            other.update(group=self.source)
            with self.assertLogs("sentry.issues.merge_logging", level="WARNING") as logs:
                run_unmerge_operation(self.project.id, op.id)
        [failure] = logs.records
        assert failure.msg == "issue_unmerge.needs_attention"
        assert vars(failure)["operation_id"] == op.id
        assert vars(failure)["reason"] == "no_unlocked_fingerprint_would_remain"
        op.refresh_from_db()
        selected.refresh_from_db()
        assert op.status == OperationStatus.NEEDS_ATTENTION
        assert op.failure_reason == OperationFailureReason.NO_UNLOCKED_FINGERPRINT_WOULD_REMAIN
        assert op.destination_group_id is None
        assert selected.group_id == source.id
        assert selected.state == GroupHash.State.UNLOCKED
        with self.feature(FLAGS), patch.object(run_unmerge_operation, "delay"):
            url = f"{self.issues}{source.id}/hashes/"
            assert "pendingOperation" not in self.client.get(url + "?full=0").data[0]
            assert self.client.put(f"{url}?id={selected.hash}").status_code == 409
            other.update(group=source)
            retry = self.client.put(f"{url}?id={selected.hash}")
            assert retry.status_code == 202
            assert (
                IssueUnmergeOperation.objects.filter(
                    source_group_id=source.id, status=OperationStatus.QUEUED
                )
                .exclude(id=op.id)
                .exists()
            )
