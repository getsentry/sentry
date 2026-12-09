from datetime import timedelta
from unittest.mock import patch

import pytest
from rest_framework.response import Response

from sentry.api.utils import ServiceUnavailable
from sentry.issues.endpoints.group_hashes import dispatch_new_unmerge
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.models.group import Group, GroupStatus
from sentry.models.grouphash import GroupHash
from sentry.models.grouptombstone import GroupTombstone
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import (
    maintain_issue_merge_and_unmerge_operations,
    poll_issue_merge_operation,
)
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now

WORKER_FLAGS = [
    "organizations:resumable-issue-merge",
    "organizations:resumable-issue-unmerge",
]
FLAGS = [*WORKER_FLAGS, "organizations:issue-merge-conflict-checks", "projects:discard-groups"]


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
                with (
                    self.assertLogs("sentry.issues.merge_logging") as logs,
                    self.captureOnCommitCallbacks(execute=True),
                ):
                    response = self.client.put(f"{self.url}?id={fingerprint}")
                assert response.status_code == 202, response.data
                receipt = response.data["operation"]
                assert receipt["kind"] == "unmerge"
                operation = IssueUnmergeOperation.objects.get(id=receipt["id"])
                assert operation.status == OperationStatus.QUEUED
                [created] = logs.records
                assert created.msg == "issue_unmerge.operation_created"
                assert vars(created)["operation_id"] == operation.id
                dispatch.assert_called_once_with(self.project.id, operation.id)
                dispatch.reset_mock()

            # All hashes are still on the source because the dispatched workers haven't run.
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.put(f"{self.url}?id={self.hashes[-1]}")
                assert response.status_code == 409
                assert (
                    response.data["detail"]
                    == "At least one fingerprint must stay on the source issue."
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
        with self.feature(WORKER_FLAGS), patch.object(run_unmerge_operation, "delay") as run:
            response = self.client.put(url)
            assert response.status_code == 202
            run.assert_called_once()

        with self.feature(FLAGS), patch.object(run_unmerge_operation, "delay") as run:
            assert self.client.put(url).status_code == 409
            run.assert_not_called()

        with self.feature(WORKER_FLAGS), patch.object(run_unmerge_operation, "delay") as run:
            assert self.client.put(url).status_code == 202
            run.assert_called_once()

    def test_merge_survivor_can_receive_another_merge_but_cannot_be_removed(self) -> None:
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
            assert self.client.delete(f"{self.issues}{survivor.id}/").status_code == 409
            assert (
                self.client.post(
                    f"{self.issues}{survivor.id}/reprocessing/", {"remainingEvents": "keep"}
                ).status_code
                == 409
            )
            assert run.call_count == 2

    def test_protect_both_sides_of_unmerge_until_it_finishes(self) -> None:
        destination = self.create_group()
        op = self.create_issue_unmerge_operation(
            self.source.id,
            [self.hashes[0]],
            destination_group_id=destination.id,
            status=OperationStatus.NEEDS_ATTENTION,
        )
        with self.feature(FLAGS):
            for g in (self.source, destination):
                assert self.client.delete(f"{self.issues}{g.id}/").status_code == 409
                assert (
                    self.client.put(
                        f"{self.issues}?id={g.id}", {"discard": True}, format="json"
                    ).status_code
                    == 409
                )
                assert not GroupTombstone.objects.filter(previous_group_id=g.id).exists()
            assert (
                self.client.put(
                    f"{self.issues}{destination.id}/hashes/?id={self.hashes[0]}"
                ).status_code
                == 409
            )
            op.update(status=OperationStatus.COMPLETE)
            with (
                patch.object(run_unmerge_operation, "delay"),
                self.captureOnCommitCallbacks(execute=True),
            ):
                response = self.client.put(f"{self.url}?id={self.hashes[0]}")
            assert response.status_code == 202
            assert (
                IssueUnmergeOperation.objects.get(id=response.data["operation"]["id"]).status
                == OperationStatus.QUEUED
            )

    def test_delete_source_during_refresh(self) -> None:
        destination = self.create_group()
        self.create_issue_unmerge_operation(
            self.source.id, [self.hashes[1]], status=OperationStatus.NEEDS_ATTENTION
        )
        operation = self.create_issue_unmerge_operation(
            self.source.id,
            [self.hashes[0]],
            destination_group_id=destination.id,
            status=OperationStatus.REFRESHING_SOURCE,
        )
        self.source.update(times_seen=9)

        def delete_while_reading_snuba(**kwargs: object) -> dict[str, list[object]]:
            assert self.client.delete(f"{self.issues}{self.source.id}/").status_code == 202
            return {"data": []}

        with (
            self.feature(FLAGS),
            patch(
                "sentry.tasks.refresh_unmerge_source.raw_query",
                side_effect=delete_while_reading_snuba,
            ) as query,
        ):
            assert self.client.delete(f"{self.issues}{destination.id}/").status_code == 409
            refresh_unmerge_source_group_records(self.project.id, operation.id)
            query.assert_called_once()
        self.source.refresh_from_db()
        operation.refresh_from_db()
        assert self.source.status == GroupStatus.PENDING_DELETION
        assert self.source.times_seen == 9
        assert operation.status == OperationStatus.COMPLETE
        assert operation.worker_token is None
        assert operation.lease_expires_at is None

    def test_delete_with_another_unmerge_still_waiting_preserves_refresh(self) -> None:
        refreshing = self.create_issue_unmerge_operation(
            self.source.id,
            [self.hashes[0]],
            destination_group_id=self.create_group().id,
            status=OperationStatus.REFRESHING_SOURCE,
        )
        self.create_issue_unmerge_operation(
            self.source.id,
            [self.hashes[1]],
            destination_group_id=self.create_group().id,
            status=OperationStatus.WAITING_FOR_SNUBA,
        )
        with self.feature(FLAGS):
            assert self.client.delete(f"{self.issues}{self.source.id}/").status_code == 409
        self.source.refresh_from_db()
        refreshing.refresh_from_db()
        assert self.source.status == GroupStatus.UNRESOLVED
        assert refreshing.status == OperationStatus.REFRESHING_SOURCE

    def test_bulk_delete_across_projects_accepts_source_refresh(self) -> None:
        project = self.create_project(organization=self.organization, teams=[self.team])
        other = self.create_group(project=project)
        refreshing = self.create_issue_unmerge_operation(
            self.source.id,
            [self.hashes[0]],
            destination_group_id=self.create_group().id,
            status=OperationStatus.REFRESHING_SOURCE,
        )

        def assert_both_pending(project_id: int, group_ids: list[int], transaction_id: str) -> None:
            assert (
                Group.objects.filter(
                    id__in=[self.source.id, other.id], status=GroupStatus.PENDING_DELETION
                ).count()
                == 2
            )

        with (
            self.feature(FLAGS),
            patch(
                "sentry.api.helpers.group_index.delete.schedule_group_deletion_tasks",
                side_effect=assert_both_pending,
            ) as schedule,
        ):
            response = self.client.delete(
                f"{self.issues}?project={self.project.id}&project={project.id}&id={self.source.id}&id={other.id}"
            )
        assert response.status_code == 204, response.data
        assert schedule.call_count == 2
        other.refresh_from_db()
        self.source.refresh_from_db()
        refreshing.refresh_from_db()
        assert self.source.status == other.status == GroupStatus.PENDING_DELETION
        assert refreshing.status == OperationStatus.COMPLETE

    def test_conflict_on_bulk_delete_preserves_every_issue(self) -> None:
        project = self.create_project(organization=self.organization, teams=[self.team])
        other = self.create_group(project=project)
        refresh = self.create_issue_unmerge_operation(
            self.source.id,
            [self.hashes[0]],
            status=OperationStatus.REFRESHING_SOURCE,
            destination_group_id=self.create_group().id,
        )
        self.create_issue_unmerge_operation(other.id, ["a" * 32], project=project)
        project_issues = f"/api/0/projects/{self.organization.slug}/{project.slug}/issues/"
        with (
            self.feature(FLAGS),
            patch(
                "sentry.api.helpers.group_index.delete.schedule_group_deletion_tasks"
            ) as schedule,
        ):
            assert (
                self.client.delete(f"{self.issues}?id={self.source.id}&id={other.id}").status_code
                == 409
            )
            assert self.client.delete(f"{project_issues}?id={other.id}").status_code == 409
            schedule.assert_not_called()
        refresh.refresh_from_db()
        self.source.refresh_from_db()
        other.refresh_from_db()
        assert refresh.status == OperationStatus.REFRESHING_SOURCE
        assert self.source.status == other.status == GroupStatus.UNRESOLVED

    def test_reprocessing_replacement_is_protected_until_original_is_gone(self) -> None:
        original = self.create_group(status=GroupStatus.REPROCESSING)
        self.source.update(data={"_reprocessing_old_group_id": original.id})
        with self.feature(FLAGS):
            assert self.client.put(f"{self.url}?id={self.hashes[0]}").status_code == 409
            assert self.client.delete(f"{self.issues}{self.source.id}/").status_code == 409
            other = self.create_group(first_seen=before_now(days=5))
            response = self.client.put(
                f"{self.issues}?id={self.source.id}&id={other.id}", {"merge": True}, format="json"
            )
            assert response.status_code == 409
            original.delete()
            assert self.client.delete(f"{self.issues}{self.source.id}/").status_code == 202

    def test_recovery_dispatches_an_accepted_unmerge_after_enqueue_failure(self) -> None:
        with self.feature(FLAGS), self.options({"issues.merge-recovery.batch-size": 5}):
            with (
                patch.object(
                    run_unmerge_operation, "delay", side_effect=RuntimeError("enqueue failed")
                ),
                self.captureOnCommitCallbacks(execute=True),
            ):
                response = self.client.put(f"{self.url}?id={self.hashes[0]}")
            assert response.status_code == 202
            operation = IssueUnmergeOperation.objects.get(id=response.data["operation"]["id"])
            assert operation.status == OperationStatus.QUEUED
            operation.update(date_updated=before_now(minutes=11))
            with patch.object(run_unmerge_operation, "delay") as dispatch:
                maintain_issue_merge_and_unmerge_operations()
                dispatch.assert_called_once_with(self.project.id, operation.id)

    def test_enqueue_failure_without_recovery_allows_a_fresh_request(self) -> None:
        operation = self.create_issue_unmerge_operation(self.source.id, [self.hashes[0]])
        with (
            self.options({"issues.merge-recovery.batch-size": 0}),
            patch.object(
                run_unmerge_operation, "delay", side_effect=RuntimeError("enqueue failed")
            ),
            pytest.raises(ServiceUnavailable),
        ):
            dispatch_new_unmerge(operation)
        run_unmerge_operation(self.project.id, operation.id)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.NEEDS_ATTENTION
        assert operation.destination_group_id is None
        with self.feature(FLAGS), patch.object(run_unmerge_operation, "delay"):
            assert self.client.put(f"{self.url}?id={self.hashes[0]}").status_code == 202

    def test_enqueue_error_after_worker_claim_preserves_running_operation(self) -> None:
        operation = self.create_issue_unmerge_operation(self.source.id, [self.hashes[0]])

        def deliver_then_fail(project_id: int, operation_id: int) -> None:
            assert operation.claim(lease_duration=timedelta(minutes=10)) is not None
            raise RuntimeError("delivery acknowledgement lost")

        with (
            self.options({"issues.merge-recovery.batch-size": 0}),
            patch.object(run_unmerge_operation, "delay", side_effect=deliver_then_fail),
        ):
            dispatch_new_unmerge(operation)
        operation.refresh_from_db()
        assert operation.status == OperationStatus.MOVING
        assert operation.worker_token is not None

    def test_pending_hashes_paginate_once_with_and_without_event(self) -> None:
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
            assert first.data[0]["id"] == existing
            assert first.data[0]["latestEvent"]["id"] == event.event_id
            assert second.data[0]["id"] == missing
            assert second.data[0]["latestEvent"] is None
            for response in (first, second):
                assert response.data[0]["pendingOperation"] == {"id": str(op.id), "kind": "merge"}
            assert self.client.get(url + "&cursor=0:2:0").data == []
            op.update(status=OperationStatus.COMPLETE)
            rows = self.client.get(url).data
            assert [r["id"] for r in rows] == [existing]
            assert "pendingOperation" not in rows[0]

    def test_pending_hashes_paginate_before_any_events_arrive(self) -> None:
        destination = self.create_group(project=self.project)
        hashes = ["a" * 32, "b" * 32]
        self.create_issue_merge_operation(
            [self.source.id], destination.id, source_hashes_at_acceptance=hashes
        )
        url = f"{self.issues}{destination.id}/hashes/?full=0&per_page=1"
        with self.feature(FLAGS):
            for offset, fingerprint in enumerate(hashes):
                [row] = self.client.get(f"{url}&cursor=0:{offset}:0").data
                assert row["id"] == fingerprint
                assert row["latestEvent"] is None
            assert self.client.get(f"{url}&cursor=0:2:0").data == []

    def test_pending_unmerge_stays_visible_after_hash_moves(self) -> None:
        event = self.store_event(data={"message": "selected"}, project_id=self.project.id)
        source = event.group
        assert source is not None
        selected = GroupHash.objects.get(project=self.project, group=source)
        GroupHash.objects.create(project=self.project, group=source, hash="f" * 32)
        url = f"{self.issues}{source.id}/hashes/"
        with (
            self.feature(FLAGS),
            patch.object(run_unmerge_operation, "delay"),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.client.put(f"{url}?id={selected.hash}")
            assert response.status_code == 202
        op = IssueUnmergeOperation.objects.get(id=response.data["operation"]["id"])
        with self.feature(WORKER_FLAGS), self.tasks():
            run_unmerge_operation(self.project.id, op.id)
            op.refresh_from_db()
            selected.refresh_from_db()
            assert selected.group_id == op.destination_group_id != source.id
            assert op.status == OperationStatus.WAITING_FOR_SNUBA
            rows = self.client.get(f"{url}?full=0").data
            assert [(r["id"], r.get("pendingOperation")) for r in rows] == [
                (selected.hash, response.data["operation"])
            ]
            with patch.object(
                IssueUnmergeOperation, "check_for_snuba_completion", return_value=True
            ):
                poll_issue_merge_operation("unmerge", op.id, self.project.id)
            op.refresh_from_db()
            assert op.status == OperationStatus.COMPLETE
            assert all(
                "pendingOperation" not in row for row in self.client.get(f"{url}?full=0").data
            )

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
            op = IssueUnmergeOperation.objects.get(id=response.data["operation"]["id"])
            other.update(group=self.source)
            run_unmerge_operation(self.project.id, op.id)
        op.refresh_from_db()
        selected.refresh_from_db()
        assert op.status == OperationStatus.NEEDS_ATTENTION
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
            assert retry.data["operation"]["id"] != str(op.id)
