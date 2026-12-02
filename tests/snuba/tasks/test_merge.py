from sentry.api.helpers.creator import get_creator_reference
from sentry.issues.merge import handle_merge
from sentry.issues.models.issuemergeoperation import (
    IssueMergeOperation,
    OperationStatus,
    OperationStep,
)
from sentry.models.grouphash import GroupHash
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.requests import drf_request_from_request


class TrackedMergeTest(TestCase, SnubaTestCase):
    def test_track_merge_through_end_message(self) -> None:
        operation = self.merge_and_check_samples()
        assert not operation.is_resumable
        assert operation.batch_cursor == {"completed_source_id": operation.source_group_ids[-1]}

    def test_resumable_merge_through_end_message(self) -> None:
        with self.feature(
            {"organizations:resumable-issue-merge": True, "projects:similarity-indexing": False}
        ):
            operation = self.merge_and_check_samples()
        assert operation.is_resumable
        assert operation.batch_cursor == {}
        assert operation.worker_token is None
        assert operation.lease_expires_at is None

    def merge_and_check_samples(self) -> IssueMergeOperation:
        # The survivor already has an event. Only events from the original sources
        # can serve as evidence that their history later reached the survivor.
        original = self.store_event(
            data={"message": "survivor", "timestamp": before_now(days=3).isoformat()},
            project_id=self.project.id,
        )
        survivor = original.group
        assert survivor is not None
        midnight = before_now(days=1).replace(hour=0, minute=0, second=0, microsecond=0)
        self.store_event(
            data={"message": "first source", "timestamp": before_now(days=2).isoformat()},
            project_id=self.project.id,
        )
        first = self.store_event(
            data={"message": "first source", "timestamp": midnight.isoformat()},
            project_id=self.project.id,
        )
        second_time = before_now(seconds=1)
        second = self.store_event(
            data={"message": "second source", "timestamp": second_time.isoformat()},
            project_id=self.project.id,
        )
        assert first.group is not None and second.group is not None
        empty = self.create_group(project=self.project)
        sources = [first.group, second.group, empty]
        hashes = set(
            GroupHash.objects.filter(project=self.project, group__in=sources).values_list(
                "hash", flat=True
            )
        )
        with self.feature("organizations:issue-merge-operation-tracking"), self.tasks():
            request = drf_request_from_request(self.make_request(user=self.user))
            result = handle_merge(
                [survivor, *sources],
                {self.project.id: self.project},
                get_creator_reference(request),
            )

        operation = IssueMergeOperation.objects.get(project=self.project)
        assert result["parent"] == str(survivor.id)
        assert operation.destination_group_id == survivor.id
        assert operation.actor_id == self.user.id
        assert operation.service_account_id is None
        assert set(operation.source_group_ids) == {source.id for source in sources}
        assert set(operation.source_hashes_at_acceptance) == hashes
        assert operation.sample_event_ids_by_source == {
            str(first.group_id): {
                "event_id": first.event_id,
                "event_day": midnight.date().isoformat(),
            },
            str(second.group_id): {
                "event_id": second.event_id,
                "event_day": second_time.date().isoformat(),
            },
            str(empty.id): None,
        }
        assert operation.status == OperationStatus.RUNNING
        assert operation.step == OperationStep.WAIT_FOR_SNUBA
        assert operation.historical_cutoff is not None
        assert set(
            GroupHash.objects.filter(project=self.project, hash__in=hashes).values_list(
                "group_id", flat=True
            )
        ) == {survivor.id}
        return operation
