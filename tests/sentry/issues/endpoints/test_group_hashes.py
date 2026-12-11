from unittest.mock import patch
from urllib.parse import urlencode

from django.test import RequestFactory, override_settings
from rest_framework.request import Request

from sentry.api.serializers.models.event import FULL_PAYLOAD_MAX_PER_PAGE
from sentry.eventstream.snuba import SnubaEventStream
from sentry.issues.endpoints.group_hashes import GroupHashesEndpoint
from sentry.issues.models.issuemergeoperation import (
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.models.grouphash import GroupHash
from sentry.tasks.run_unmerge_operation import run_unmerge_operation
from sentry.tasks.unmerge import start_unmerge
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context


class GroupHashesTest(APITestCase, SnubaTestCase):
    @with_feature("organizations:resumable-issue-unmerge")
    def test_dispatches_resumable_unmerge(self) -> None:
        self.login_as(user=self.user)
        event = self.store_event(data={"message": "selected"}, project_id=self.project.id)
        group = event.group
        assert group is not None
        group_hash = GroupHash.objects.get(project=self.project, group_id=group.id)
        url = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/hashes/?id={group_hash.hash}"
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            response = self.client.put(url)
        assert response.status_code == 202
        operation = IssueUnmergeOperation.objects.get(project=group.project)
        assert operation.group_hashes == [group_hash.hash]
        assert operation.batch_cursor == {}
        dispatch.assert_called_once_with(group.project_id, operation.id)

    @with_feature(
        [
            "organizations:resumable-issue-unmerge",
            "projects:similarity-indexing",
        ]
    )
    def test_only_legacy_similarity_needs_the_full_source_scan(self) -> None:
        self.login_as(user=self.user)
        event = self.store_event(data={"message": "selected"}, project_id=self.project.id)
        group = event.group
        assert group is not None
        group_hash = GroupHash.objects.get(project=self.project, group_id=group.id)
        url = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/hashes/?id={group_hash.hash}"
        with (
            self.options({"similarity.seer_grouping.all_projects": False}),
            patch.object(start_unmerge, "delay") as legacy,
            patch.object(run_unmerge_operation, "delay") as resumable,
        ):
            assert self.client.put(url).status_code == 202
            assert not IssueUnmergeOperation.objects.filter(project=self.project).exists()
            legacy.assert_called_once()
            assert "operation_id" not in legacy.call_args.kwargs
            resumable.assert_not_called()

            self.project.update_option("sentry:similarity_backfill_completed", True)
            assert self.client.put(url).status_code == 202
            operation = IssueUnmergeOperation.objects.get(project=self.project)
            resumable.assert_called_once_with(self.project.id, operation.id)
            legacy.assert_called_once()

    def test_only_return_latest_event(self) -> None:
        self.login_as(user=self.user)

        min_ago = before_now(minutes=1).isoformat()
        two_min_ago = before_now(minutes=2).isoformat()
        new_event_id = "b" * 32

        old_event = self.store_event(
            data={
                "event_id": "a" * 32,
                "message": "message",
                "timestamp": two_min_ago,
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )

        new_event = self.store_event(
            data={
                "event_id": new_event_id,
                "message": "message",
                "timestamp": min_ago,
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )

        assert new_event.group_id == old_event.group_id

        url = f"/api/0/organizations/{self.organization.slug}/issues/{new_event.group_id}/hashes/"
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 1
        assert response.data[0]["latestEvent"]["eventID"] == new_event_id

    def test_return_multiple_hashes(self) -> None:
        self.login_as(user=self.user)

        min_ago = before_now(minutes=1).isoformat()
        two_min_ago = before_now(minutes=2).isoformat()

        event1 = self.store_event(
            data={
                "event_id": "a" * 32,
                "message": "message",
                "timestamp": two_min_ago,
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )

        event2 = self.store_event(
            data={
                "event_id": "b" * 32,
                "message": "message2",
                "timestamp": min_ago,
                "fingerprint": ["group-2"],
            },
            project_id=self.project.id,
        )

        # Merge the events
        eventstream = SnubaEventStream()
        target_group_id = event1.group_id
        assert target_group_id is not None
        merged_group_id = event2.group_id
        assert merged_group_id is not None
        state = eventstream.start_merge(self.project.id, [merged_group_id], target_group_id)
        assert state is not None

        eventstream.end_merge(state)

        url = f"/api/0/organizations/{self.organization.slug}/issues/{event1.group_id}/hashes/"
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 2

        primary_hashes = [hash["id"] for hash in response.data]
        assert primary_hashes == [event2.get_primary_hash(), event1.get_primary_hash()]

    def test_return_multiple_hashes_with_seer_match(self) -> None:
        self.login_as(user=self.user)

        min_ago = before_now(minutes=1).isoformat()
        two_min_ago = before_now(minutes=2).isoformat()

        event1 = self.store_event(
            data={
                "event_id": "a" * 32,
                "message": "message",
                "timestamp": two_min_ago,
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )

        event2 = self.store_event(
            data={
                "event_id": "b" * 32,
                "message": "message2",
                "timestamp": min_ago,
                "fingerprint": ["group-2"],
            },
            project_id=self.project.id,
        )

        # Merge the events
        eventstream = SnubaEventStream()
        target_group_id = event1.group_id
        assert target_group_id is not None
        merged_group_id = event2.group_id
        assert merged_group_id is not None
        state = eventstream.start_merge(self.project.id, [merged_group_id], target_group_id)
        assert state is not None

        eventstream.end_merge(state)

        # Get the grouphashes for both events
        hash1 = event1.get_primary_hash()
        hash2 = event2.get_primary_hash()
        grouphash1 = GroupHash.objects.get(project=self.project, hash=hash1)
        grouphash2 = GroupHash.objects.get(project=self.project, hash=hash2)
        assert grouphash2.metadata

        # Manually update grouphash2 to point to the merged group (event1.group_id) and its metadata
        # to reflect the Seer match
        grouphash2.group = event1.group
        grouphash2.metadata.seer_matched_grouphash = grouphash1
        grouphash2.metadata.seer_match_distance = 0.01
        grouphash2.save()
        grouphash2.metadata.save()

        url = f"/api/0/organizations/{self.organization.slug}/issues/{event1.group_id}/hashes/"
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert len(response.data) == 2

        # Find the hash data for each hash
        hash1_data = next(h for h in response.data if h["id"] == hash1)
        hash2_data = next(h for h in response.data if h["id"] == hash2)

        # hash1 should not be matched by seer (it's the parent)
        assert hash1_data["mergedBySeer"] is False
        assert hash1_data["seerMatchDistance"] is None

        # hash2 should be matched by seer (it points to hash1)
        assert hash2_data["mergedBySeer"] is True
        assert hash2_data["seerMatchDistance"] == 0.01

    def test_full_param(self) -> None:
        self.login_as(user=self.user)

        event = self.store_event(
            data={
                "event_id": "a" * 32,
                "message": "message",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )

        url = f"/api/0/organizations/{self.organization.slug}/issues/{event.group_id}/hashes/"

        response = self.client.get(f"{url}?full=true", format="json")
        assert response.status_code == 200, response.content
        assert "entries" in response.data[0]["latestEvent"]

        response = self.client.get(f"{url}?full=false", format="json")
        assert response.status_code == 200, response.content
        assert "entries" not in response.data[0]["latestEvent"]

    def test_per_page_clamped_when_full(self) -> None:
        endpoint = GroupHashesEndpoint()

        def req(path: str) -> Request:
            return Request(RequestFactory().get(path))

        # full defaults to true on this endpoint, so an unqualified request clamps
        assert endpoint.get_per_page(req("/")) == FULL_PAYLOAD_MAX_PER_PAGE
        assert endpoint.get_per_page(req("/?per_page=100")) == FULL_PAYLOAD_MAX_PER_PAGE
        # a smaller explicit page is honored
        assert endpoint.get_per_page(req("/?per_page=5")) == 5
        # opting out of full removes the clamp
        assert endpoint.get_per_page(req("/?full=false&per_page=100")) == 100

    @with_feature("organizations:issue-merge-operation-tracking")
    def test_unmerge(self) -> None:
        self.login_as(user=self.user)

        group = self.create_group(
            platform="javascript",
            metadata={"sdk": {"name_normalized": "sentry.javascript.nextjs"}},
        )

        hashes = [
            GroupHash.objects.create(project=group.project, group=group, hash=hash)
            for hash in ["a" * 32, "b" * 32]
        ]

        url = "?".join(
            [
                f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/hashes/",
                urlencode({"id": [h.hash for h in hashes]}, True),
            ]
        )

        with (
            patch("sentry.issues.endpoints.group_hashes.metrics.incr") as mock_metrics_incr,
            patch.object(start_unmerge, "delay") as legacy,
        ):
            response = self.client.put(url, format="json")

            assert response.status_code == 202, response.content
            legacy.assert_called_once()
            assert not IssueUnmergeOperation.objects.filter(project=group.project).exists()
            mock_metrics_incr.assert_any_call(
                "grouping.unmerge_issues",
                sample_rate=1.0,
                tags={"platform": "javascript", "sdk": "sentry.javascript.nextjs"},
            )

    def test_unmerge_put_member(self) -> None:
        member_user = self.create_user(is_superuser=False)
        member = self.create_member(organization=self.organization, user=member_user, role="member")
        self.login_as(user=member)

        group = self.create_group(
            platform="javascript",
            metadata={"sdk": {"name_normalized": "sentry.javascript.nextjs"}},
        )

        hashes = [
            GroupHash.objects.create(project=group.project, group=group, hash=hash)
            for hash in ["a" * 32, "b" * 32]
        ]

        url = "?".join(
            [
                f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/hashes/",
                urlencode({"id": [h.hash for h in hashes]}, True),
            ]
        )

        with patch("sentry.issues.endpoints.group_hashes.metrics.incr") as mock_metrics_incr:
            response = self.client.put(url, format="json")

            assert response.status_code == 202, response.content
            mock_metrics_incr.assert_any_call(
                "grouping.unmerge_issues",
                sample_rate=1.0,
                tags={"platform": "javascript", "sdk": "sentry.javascript.nextjs"},
            )

    @with_feature("organizations:resumable-issue-unmerge")
    def test_tracks_unmerge_through_end_message(self) -> None:
        self.login_as(user=self.user)
        event = self.store_event(
            data={"message": "selected", "timestamp": before_now(minutes=5).isoformat()},
            project_id=self.project.id,
        )
        assert event.group_id is not None
        group_hash = GroupHash.objects.get(project=self.project, group_id=event.group_id)
        GroupHash.objects.create(project=self.project, group_id=event.group_id, hash="f" * 32)
        url = f"/api/0/organizations/{self.organization.slug}/issues/{event.group_id}/hashes/?id={group_hash.hash}"
        with patch.object(run_unmerge_operation, "delay") as dispatch:
            response = self.client.put(url)
        assert response.status_code == 202
        operation = IssueUnmergeOperation.objects.get(project=self.project)
        assert operation.status == OperationStatus.QUEUED
        assert operation.destination_group_id is None
        dispatch.assert_called_once_with(self.project.id, operation.id)

        with self.tasks():
            run_unmerge_operation(*dispatch.call_args.args)
        operation.refresh_from_db()
        group_hash.refresh_from_db()
        assert operation.actor_id == self.user.id
        assert operation.service_account_id is None
        assert operation.group_hashes == [group_hash.hash]
        assert operation.source_group_id == event.group_id
        assert operation.destination_group_id == group_hash.group_id != event.group_id
        assert operation.status == OperationStatus.WAITING_FOR_SNUBA
        assert operation.batch_cursor["eventstream_state"]["hashes"] == [group_hash.hash]
        assert operation.historical_cutoff is not None

    @override_settings(SEER_API_SHARED_SECRET="service-account-secret")
    @with_feature(["organizations:service-accounts", "organizations:resumable-issue-unmerge"])
    def test_unmerge_service_account(self) -> None:
        group = self.create_group(platform="javascript")
        GroupHash.objects.create(project=group.project, group=group, hash="a" * 32)
        service_account = self.create_service_account(
            organization=self.organization,
            scope_list=["event:write"],
            project_ids=[group.project.id],
        )
        viewer_context = encode_viewer_context(
            ViewerContext(
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account.id),
                organization_id=self.organization.id,
            ),
            key="service-account-secret",
        )
        url = "?".join(
            [
                f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/hashes/",
                urlencode({"id": ["a" * 32]}, True),
            ]
        )

        response = self.client.put(url, format="json", HTTP_X_VIEWER_CONTEXT=viewer_context)
        assert response.status_code == 202, response.content
        operation = IssueUnmergeOperation.objects.get(
            project=group.project, source_group_id=group.id
        )
        assert operation.actor_id is None
        assert operation.service_account_id == service_account.id

    def test_unmerge_conflict(self) -> None:
        self.login_as(user=self.user)

        group = self.create_group(platform="javascript")

        hashes = [
            GroupHash.objects.create(project=group.project, group=group, hash=hash)
            for hash in ["a" * 32, "b" * 32]
        ]

        url = "?".join(
            [
                f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/hashes/",
                urlencode({"id": [h.hash for h in hashes]}, True),
            ]
        )
        hashes[0].update(state=GroupHash.State.LOCKED_IN_MIGRATION)
        hashes[1].update(state=GroupHash.State.LOCKED_IN_MIGRATION)

        response = self.client.put(url, format="json")

        assert response.status_code == 409
        assert response.data["detail"] == "Already being unmerged"
