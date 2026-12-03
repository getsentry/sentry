from datetime import timedelta

from sentry.constants import ObjectStatus
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.link_header import parse_link_header


@with_feature("organizations:universal-inbox")
class OrganizationInboxItemEventsTest(APITestCase):
    endpoint = "sentry-api-0-organization-inbox-item-events"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_list_events(self) -> None:
        item = self.create_inbox_item(
            subject_id=str(self.group.id), last_read_at=before_now(minutes=2)
        )
        older = self.create_inbox_item_event(
            inbox_item=item, data={"assignment_source": None, "activity_id": 1}
        )
        older.update(date_added=before_now(minutes=5))
        newer = self.create_inbox_item_event(
            inbox_item=item, data={"assignment_source": None, "activity_id": 1}
        )

        response = self.get_success_response(self.organization.slug, item.id)

        assert [event["id"] for event in response.data] == [str(newer.id), str(older.id)]
        assert [event["isUnread"] for event in response.data] == [True, False]

    def test_another_users_item(self) -> None:
        item = self.create_inbox_item(subject_id=str(self.group.id), user=self.create_user())
        self.get_error_response(self.organization.slug, item.id, status_code=404)

    def test_pagination_preserves_timestamp_precision_and_ties(self) -> None:
        item = self.create_inbox_item(subject_id=str(self.group.id))
        timestamp = before_now(minutes=1).replace(microsecond=123456)
        newest = self.create_inbox_item_event(
            inbox_item=item,
            data={"assignment_source": None, "activity_id": 1},
        )
        newest.update(date_added=timestamp + timedelta(microseconds=1))
        first_tie = self.create_inbox_item_event(
            inbox_item=item,
            data={"assignment_source": None, "activity_id": 1},
        )
        first_tie.update(date_added=timestamp)
        second_tie = self.create_inbox_item_event(
            inbox_item=item,
            data={"assignment_source": None, "activity_id": 1},
        )
        second_tie.update(date_added=timestamp)
        oldest = self.create_inbox_item_event(
            inbox_item=item,
            data={"assignment_source": None, "activity_id": 1},
        )
        oldest.update(date_added=timestamp - timedelta(microseconds=1))

        first = self.get_success_response(self.organization.slug, item.id, per_page=2)
        assert [event["id"] for event in first.data] == [str(newest.id), str(second_tie.id)]
        next_url = next(
            url for url, attrs in parse_link_header(first["Link"]).items() if attrs["rel"] == "next"
        )
        second = self.client.get(next_url)
        assert second.status_code == 200, second.data
        assert [event["id"] for event in second.data] == [str(first_tie.id), str(oldest.id)]
        previous_url = next(
            url
            for url, attrs in parse_link_header(second["Link"]).items()
            if attrs["rel"] == "previous"
        )
        back = self.client.get(previous_url)
        assert back.status_code == 200, back.data
        assert [event["id"] for event in back.data] == [str(newest.id), str(second_tie.id)]

    def test_other_organization(self) -> None:
        item = self.create_inbox_item(
            subject_id=str(self.group.id), organization=self.create_organization()
        )
        self.get_error_response(self.organization.slug, item.id, status_code=404)

    def test_removed_item(self) -> None:
        item = self.create_inbox_item(
            subject_id=str(self.group.id), status=ObjectStatus.PENDING_DELETION
        )
        self.get_error_response(self.organization.slug, item.id, status_code=404)

    def test_archived_item(self) -> None:
        item = self.create_inbox_item(subject_id=str(self.group.id), is_archived=True)
        event = self.create_inbox_item_event(
            item, data={"assignment_source": None, "activity_id": 1}
        )
        response = self.get_success_response(self.organization.slug, item.id)
        assert [entry["id"] for entry in response.data] == [str(event.id)]

    @with_feature("organizations:investigations")
    def test_investigation_items_require_investigation_access(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save(update_fields=["flags"])
        notebook = self.create_notebook(organization=self.organization)
        item = self.create_inbox_item(subject_type="notebook", subject_id=str(notebook.id))
        self.create_inbox_item_event(
            inbox_item=item, type="notebook.completed", data={"seer_run_id": 1, "generation": 1}
        )
        self.get_success_response(self.organization.slug, item.id)

        with self.feature({"organizations:investigations": False}):
            self.get_error_response(self.organization.slug, item.id, status_code=404)
