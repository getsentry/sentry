from unittest.mock import call, patch

from rest_framework.response import Response

from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.models.group import Group
from sentry.models.grouphash import GroupHash
from sentry.models.grouptombstone import GroupTombstone
from sentry.tasks.maintain_issue_merge_and_unmerge_operations import poll_issue_merge_operation
from sentry.tasks.refresh_unmerge_source import refresh_unmerge_source_group_records
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now

FLAGS = [
    "organizations:issue-merge-admission",
    "organizations:resumable-issue-merge",
    "organizations:resumable-issue-unmerge",
    "projects:discard-groups",
]


class MergeAdmissionTest(APITestCase, SnubaTestCase):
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

    def test_queue_and_release_without_waiting_for_refresh(self) -> None:
        with self.feature(FLAGS), patch.object(run_unmerge_operation, "delay") as run:
            ops = []
            for h in self.hashes[:5]:
                with self.captureOnCommitCallbacks(execute=True):
                    response = self.client.put(f"{self.url}?id={h}")
                assert response.status_code == 202, response.data
                receipt = response.data["operation"]
                assert receipt["kind"] == "unmerge"
                ops.append(IssueUnmergeOperation.objects.get(id=receipt["id"]))
            first, second, invalid, next_up, last = ops
            assert run.call_args_list == [
                call(self.project.id, first.id),
                call(self.project.id, second.id),
            ]
            assert all(op.status == OperationStatus.WAITING_FOR_SLOT for op in ops[2:])
            # All previously accepted selections still count, including ones without a worker.
            assert self.client.put(f"{self.url}?id={self.hashes[-1]}").status_code == 409
            assert self.client.put(f"{self.url}?id={self.hashes[2]}").status_code == 409
            GroupHash.objects.filter(project=self.project, hash=self.hashes[2]).update(
                group=self.create_group()
            )
            first.update(status=OperationStatus.WAITING_FOR_SNUBA, historical_cutoff=before_now())
            with (
                patch.object(
                    IssueUnmergeOperation, "check_for_snuba_completion", return_value=True
                ),
                patch.object(
                    refresh_unmerge_source_group_records,
                    "delay",
                    autospec=True,
                    side_effect=RuntimeError("queue unavailable"),
                ) as refresh,
                self.captureOnCommitCallbacks(execute=True),
            ):
                poll_issue_merge_operation("unmerge", first.id, self.project.id)
                poll_issue_merge_operation("unmerge", first.id, self.project.id)
            refresh.assert_called_once_with(self.project.id, first.id)
            for op in ops:
                op.refresh_from_db()
            assert first.status == OperationStatus.COMPLETE
            assert invalid.status == OperationStatus.UNABLE_TO_START
            assert next_up.status == OperationStatus.QUEUED
            assert last.status == OperationStatus.WAITING_FOR_SLOT
            assert run.call_args_list[-1] == call(self.project.id, next_up.id)
            assert run.call_count == 3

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
                response = merge(source, survivor)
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

    def test_protect_both_sides_of_unmerge_and_ignore_tracking_only_rows(self) -> None:
        destination = self.create_group()
        op = self.create_issue_unmerge_operation(
            self.source.id,
            [self.hashes[0]],
            destination_group_id=destination.id,
            admitted=True,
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
            op.update(admitted=False)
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
            admitted=True,
        )
        url = f"{self.issues}{group.id}/hashes/?full=0&per_page=1"
        with self.feature(FLAGS):
            first = self.client.get(url)
            second = self.client.get(url + "&cursor=0:1:0")
            assert first.status_code == second.status_code == 200
            assert first.data[0]["id"] == missing
            assert first.data[0]["latestEvent"] is None
            assert second.data[0]["id"] == existing
            assert second.data[0]["latestEvent"]["id"] == event.event_id
            for response in (first, second):
                assert response.data[0]["pendingOperation"] == {"id": str(op.id), "kind": "merge"}
            assert self.client.get(url + "&cursor=0:2:0").data == []
            op.update(status=OperationStatus.COMPLETE)
            rows = self.client.get(url).data
            assert [r["id"] for r in rows] == [existing]
            assert "pendingOperation" not in rows[0]

    def test_pending_unmerge_stays_visible_after_hash_moves(self) -> None:
        event = self.store_event(data={"message": "selected"}, project_id=self.project.id)
        source = event.group
        assert source is not None
        selected = GroupHash.objects.get(project=self.project, group=source)
        GroupHash.objects.create(project=self.project, group=source, hash="f" * 32)
        url = f"{self.issues}{source.id}/hashes/"
        with self.feature(FLAGS), self.tasks():
            response = self.client.put(f"{url}?id={selected.hash}")
            assert response.status_code == 202
            op = IssueUnmergeOperation.objects.get(id=response.data["operation"]["id"])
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
        assert op.status == OperationStatus.UNABLE_TO_START
        assert op.destination_group_id is None
        assert selected.group_id == source.id
        assert selected.state == GroupHash.State.UNLOCKED
