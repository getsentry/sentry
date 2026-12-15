from typing import Any
from unittest import mock

from django.urls import reverse

from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.models.group import Group
from sentry.models.release import Release
from sentry.services.eventstore.models import Event
from sentry.services.eventstore.snuba.backend import SnubaEventStorage
from sentry.testutils.cases import APITestCase, PerformanceIssueTestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.utils.samples import load_data
from tests.sentry.issues.test_utils import OccurrenceTestMixin


class ProjectEventDetailsTest(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.setup_data()

    def setup_data(self) -> None:
        self.one_min_ago = before_now(minutes=1).isoformat()
        self.two_min_ago = before_now(minutes=2).isoformat()
        self.three_min_ago = before_now(minutes=3).isoformat()
        self.four_min_ago = before_now(minutes=4).isoformat()

        self.prev_event: Event | IssueOccurrence = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": self.four_min_ago,
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        self.cur_event: Event | IssueOccurrence = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": self.three_min_ago,
                "fingerprint": ["group-1"],
            },
            project_id=self.project.id,
        )
        next_event = self.store_event(
            data={
                "event_id": "c" * 32,
                "timestamp": self.two_min_ago,
                "fingerprint": ["group-1"],
                "environment": "production",
                "tags": {"environment": "production"},
            },
            project_id=self.project.id,
        )
        self.next_event: Event | IssueOccurrence = next_event
        assert next_event.group is not None
        self.cur_group: Group = next_event.group

        # Event in different group
        self.store_event(
            data={
                "event_id": "d" * 32,
                "timestamp": self.one_min_ago,
                "fingerprint": ["group-2"],
                "environment": "production",
                "tags": {"environment": "production"},
            },
            project_id=self.project.id,
        )

    def test_simple(self) -> None:
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.cur_event.event_id)
        assert response.data["nextEventID"] == str(self.next_event.event_id)
        assert response.data["previousEventID"] == str(self.prev_event.event_id)
        assert response.data["groupID"] == str(self.cur_group.id)

    def test_snuba_no_prev(self) -> None:
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.prev_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.prev_event.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] == self.cur_event.event_id
        assert response.data["groupID"] == str(self.cur_group.id)

    def test_snuba_filtered_prev(self) -> None:
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
            query={
                "start": self.three_min_ago,
                "end": before_now(minutes=0).isoformat(),
            },
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] == str(self.next_event.event_id)

    def test_snuba_filtered_next(self) -> None:
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
            query={
                "start": self.four_min_ago,
                "end": self.three_min_ago,
            },
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["previousEventID"] == str(self.prev_event.event_id)
        assert response.data["nextEventID"] is None

    def test_snuba_with_environment(self) -> None:
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
        )
        response = self.client.get(
            url, format="json", data={"environment": ["production", "staging"]}
        )

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.cur_event.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] == self.next_event.event_id
        assert response.data["groupID"] == str(self.cur_group.id)

    def test_ignores_different_group(self) -> None:
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.next_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.next_event.event_id)
        assert response.data["nextEventID"] is None

    def test_non_numeric_group_id(self) -> None:
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json", data={"group_id": "not-a-number"})

        assert response.status_code == 400, response.content
        assert "group_id" in response.data
        assert "not a valid integer id" in str(response.data["group_id"])

    def _cur_event_url(self) -> str:
        return reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
        )

    def test_collapse_adjacent_events(self) -> None:
        with (
            mock.patch.object(SnubaEventStorage, "get_adjacent_event_ids") as legacy,
            mock.patch.object(SnubaEventStorage, "get_adjacent_event_ids_snql") as snql,
        ):
            response = self.client.get(
                self._cur_event_url(), format="json", data={"collapse": ["adjacentEvents"]}
            )

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.cur_event.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None
        assert legacy.call_count == 0
        assert snql.call_count == 0

    def test_adjacent_events_computed_by_default(self) -> None:
        with mock.patch.object(
            SnubaEventStorage,
            "get_adjacent_event_ids",
            autospec=True,
            side_effect=SnubaEventStorage.get_adjacent_event_ids,
        ) as legacy:
            response = self.client.get(self._cur_event_url(), format="json")

        assert response.status_code == 200, response.content
        assert response.data["previousEventID"] == str(self.prev_event.event_id)
        assert response.data["nextEventID"] == str(self.next_event.event_id)
        assert legacy.call_count == 1

    def test_collapse_stacktrace_only(self) -> None:
        with mock.patch.object(SnubaEventStorage, "get_adjacent_event_ids") as legacy:
            response = self.client.get(
                self._cur_event_url(), format="json", data={"collapse": ["stacktraceOnly"]}
            )

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.cur_event.event_id)
        assert "previousEventID" not in response.data
        assert "nextEventID" not in response.data
        assert "release" not in response.data
        assert legacy.call_count == 0


class ProjectEventDetailsReleaseTest(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

    def test_collapse_full_release_matches_default(self) -> None:
        release = Release.objects.create(
            organization_id=self.project.organization_id, version="1.0"
        )
        release.add_project(self.project)
        event = self.store_event(
            data={
                "event_id": "e" * 32,
                "timestamp": before_now(minutes=1).isoformat(),
                "release": "1.0",
            },
            project_id=self.project.id,
        )
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
        )

        default = self.client.get(url, format="json")
        collapsed = self.client.get(url, format="json", data={"collapse": ["fullRelease"]})

        assert default.status_code == 200, default.content
        assert collapsed.status_code == 200, collapsed.content
        assert collapsed.data["release"] == default.data["release"]
        assert default.data["release"]["version"] == "1.0"
        assert "firstEvent" not in default.data["release"]


class ProjectEventDetailsGenericTest(OccurrenceTestMixin, ProjectEventDetailsTest):
    def setup_data(self) -> None:
        self.one_min_ago = before_now(minutes=1).isoformat()
        self.two_min_ago = before_now(minutes=2).isoformat()
        self.three_min_ago = before_now(minutes=3).isoformat()
        self.four_min_ago = before_now(minutes=4).isoformat()

        prev_event_id = "a" * 32
        self.prev_event, _ = self.process_occurrence(
            event_id=prev_event_id,
            project_id=self.project.id,
            fingerprint=["group-1"],
            event_data={
                "timestamp": self.four_min_ago,
                "message_timestamp": self.four_min_ago,
            },
        )

        cur_event_id = "b" * 32
        self.cur_event, cur_group_info = self.process_occurrence(
            event_id=cur_event_id,
            project_id=self.project.id,
            fingerprint=["group-1"],
            event_data={
                "timestamp": self.three_min_ago,
                "message_timestamp": self.three_min_ago,
            },
        )
        assert cur_group_info is not None
        self.cur_group = cur_group_info.group

        next_event_id = "c" * 32
        self.next_event, _ = self.process_occurrence(
            event_id=next_event_id,
            project_id=self.project.id,
            fingerprint=["group-1"],
            event_data={
                "timestamp": self.two_min_ago,
                "message_timestamp": self.two_min_ago,
                "tags": {"environment": "production"},
            },
        )

        unrelated_event_id = "d" * 32
        self.process_occurrence(
            event_id=unrelated_event_id,
            project_id=self.project.id,
            fingerprint=["group-2"],
            event_data={
                "timestamp": self.one_min_ago,
                "message_timestamp": self.one_min_ago,
                "tags": {"environment": "production"},
            },
        )

    def test_generic_event_with_occurrence(self) -> None:
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json", data={"group_id": self.cur_group.id})

        assert response.status_code == 200, response.content
        assert response.data["id"] == self.cur_event.event_id
        assert response.data["occurrence"] is not None
        assert isinstance(self.cur_event, IssueOccurrence)
        assert response.data["occurrence"]["id"] == self.cur_event.id


class ProjectEventDetailsTransactionTest(APITestCase, SnubaTestCase, PerformanceIssueTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        project = self.create_project()

        one_min_ago = before_now(minutes=1)
        two_min_ago = before_now(minutes=2)
        three_min_ago = before_now(minutes=3)
        four_min_ago = before_now(minutes=4)

        self.prev_transaction_event = self.create_performance_issue(
            event_data=load_data(
                event_id="a" * 32,
                platform="transaction-n-plus-one",
                timestamp=four_min_ago,
                start_timestamp=four_min_ago,
            ),
            project_id=project.id,
        )
        assert self.prev_transaction_event.group is not None
        self.group = self.prev_transaction_event.group

        self.cur_transaction_event = self.create_performance_issue(
            event_data=load_data(
                event_id="b" * 32,
                platform="transaction-n-plus-one",
                timestamp=three_min_ago,
                start_timestamp=three_min_ago,
            ),
            project_id=project.id,
        )

        self.next_transaction_event = self.create_performance_issue(
            event_data=load_data(
                event_id="c" * 32,
                platform="transaction-n-plus-one",
                timestamp=two_min_ago,
                start_timestamp=two_min_ago,
            ),
            project_id=project.id,
        )

        self.create_performance_issue(
            event_data=load_data(
                event_id="d" * 32,
                platform="transaction-n-plus-one",
                timestamp=one_min_ago,
                start_timestamp=one_min_ago,
            ),
            fingerprint="other_group",
            project_id=project.id,
        )

    def test_transaction_event(self) -> None:
        """Test that you can look up a transaction event w/ a prev and next event"""
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_transaction_event.event_id,
                "project_id_or_slug": self.cur_transaction_event.project.slug,
                "organization_id_or_slug": self.cur_transaction_event.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json", data={"group_id": self.group.id})

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.cur_transaction_event.event_id)
        assert response.data["nextEventID"] == str(self.next_transaction_event.event_id)
        assert response.data["previousEventID"] == str(self.prev_transaction_event.event_id)
        assert self.cur_transaction_event.group is not None
        assert response.data["groupID"] == str(self.cur_transaction_event.group.id)

    def test_no_previous_event(self) -> None:
        """Test the case in which there is no previous event"""
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.prev_transaction_event.event_id,
                "project_id_or_slug": self.prev_transaction_event.project.slug,
                "organization_id_or_slug": self.prev_transaction_event.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json", data={"group_id": self.group.id})

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.prev_transaction_event.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] == self.cur_transaction_event.event_id
        assert self.prev_transaction_event.group is not None
        assert response.data["groupID"] == str(self.prev_transaction_event.group.id)

    def test_ignores_different_group(self) -> None:
        """Test that a different group's events aren't attributed to the one that was passed"""
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.next_transaction_event.event_id,
                "project_id_or_slug": self.next_transaction_event.project.slug,
                "organization_id_or_slug": self.next_transaction_event.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json", data={"group_id": self.group.id})

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.next_transaction_event.event_id)
        assert response.data["nextEventID"] is None

    def test_no_group_id(self) -> None:
        """Test the case where a group_id was not passed"""
        url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.cur_transaction_event.event_id,
                "project_id_or_slug": self.cur_transaction_event.project.slug,
                "organization_id_or_slug": self.cur_transaction_event.project.organization.slug,
            },
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.cur_transaction_event.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None
        assert response.data["groupID"] is None


class ProjectEventJsonEndpointTest(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.event_id = "c" * 32
        self.fingerprint = ["group_2"]
        self.min_ago = before_now(minutes=1).replace(microsecond=0).isoformat()
        self.event = self.store_event(
            data={
                "event_id": self.event_id,
                "timestamp": self.min_ago,
                "fingerprint": self.fingerprint,
                "user": {"email": self.user.email},
            },
            project_id=self.project.id,
        )
        self.url = reverse(
            "sentry-api-0-event-json",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
                "event_id": self.event_id,
            },
        )

    def assert_event(self, data: dict[str, Any]) -> None:
        assert data["event_id"] == self.event_id
        assert data["user"]["email"] == self.user.email
        assert data["datetime"] == self.min_ago
        assert data["fingerprint"] == self.fingerprint

    def test_simple(self) -> None:
        response = self.client.get(self.url, format="json")
        assert response.status_code == 200, response.content
        self.assert_event(response.data)

    def test_event_does_not_exist(self) -> None:
        self.url = reverse(
            "sentry-api-0-event-json",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
                "event_id": "no" * 16,
            },
        )
        response = self.client.get(self.url, format="json")
        assert response.status_code == 404, response.content
        assert response.data == {"detail": "Event not found"}

    def test_user_unauthorized(self) -> None:
        user = self.create_user()
        self.login_as(user)

        response = self.client.get(self.url, format="json")
        assert response.status_code == 403, response.content
        assert response.data == {"detail": "You do not have permission to perform this action."}

    def test_project_not_associated_with_event(self) -> None:
        project2 = self.create_project(organization=self.organization)
        url = reverse(
            "sentry-api-0-event-json",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": project2.slug,
                "event_id": self.event_id,
            },
        )
        response = self.client.get(url, format="json")
        assert response.status_code == 404, response.content
        assert response.data == {"detail": "Event not found"}


class ProjectEventDetailsTransactionTestScrubbed(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        data = load_data("transaction")
        for span in data["spans"]:
            span["sentry_tags"]["user.ip"] = "127.0.0.1"
            span["sentry_tags"]["user"] = "ip:127.0.0.1"
        self.event = self.store_event(data=data, project_id=self.project.id)

    def url(self, event: Event) -> str:
        return reverse(
            "sentry-api-0-event-json",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "project_id_or_slug": self.project.slug,
                "event_id": event.event_id,
            },
        )

    def test_no_scrubbed(self) -> None:
        response = self.client.get(self.url(self.event), format="json")
        assert response.status_code == 200, response.content
        assert len(response.data["spans"]) > 0
        for span in response.data["spans"]:
            assert "user.ip" in span["sentry_tags"]
            assert span["sentry_tags"]["user"] == "ip:127.0.0.1"

    def test_scrubbed_project(self) -> None:
        self.project.update_option("sentry:scrub_ip_address", True)

        response = self.client.get(self.url(self.event), format="json")
        assert response.status_code == 200, response.content
        assert len(response.data["spans"]) > 0
        for span in response.data["spans"]:
            assert "user.ip" not in span["sentry_tags"]
            assert span["sentry_tags"]["user"] == "ip:[ip]"

    def test_scrubbed_organization(self) -> None:
        self.organization.update_option("sentry:require_scrub_ip_address", True)

        response = self.client.get(self.url(self.event), format="json")
        assert response.status_code == 200, response.content
        assert len(response.data["spans"]) > 0
        for span in response.data["spans"]:
            assert "user.ip" not in span["sentry_tags"]
            assert span["sentry_tags"]["user"] == "ip:[ip]"

    def test_scrubbed_organization_does_not_scrub_other_user_fields(self) -> None:
        self.organization.update_option("sentry:require_scrub_ip_address", True)

        data = load_data("transaction")
        for span in data["spans"]:
            span["sentry_tags"]["user.ip"] = "127.0.0.1"
            span["sentry_tags"]["user"] = "username:foo"
        event = self.store_event(data=data, project_id=self.project.id)

        response = self.client.get(self.url(event), format="json")
        assert response.status_code == 200, response.content
        assert len(response.data["spans"]) > 0
        for span in response.data["spans"]:
            assert "user.ip" not in span["sentry_tags"]
            assert span["sentry_tags"]["user"] == "username:foo"


class ProjectEventDetailsScopeTest(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.event = self.store_event(
            data={"timestamp": before_now(minutes=1).isoformat()}, project_id=self.project.id
        )
        self.url = reverse(
            "sentry-api-0-project-event-details",
            kwargs={
                "event_id": self.event.event_id,
                "project_id_or_slug": self.project.slug,
                "organization_id_or_slug": self.organization.slug,
            },
        )

    def get_with_token(self, scope: str) -> Any:
        token = self.create_user_auth_token(user=self.user, scope_list=[scope])
        return self.client.get(self.url, HTTP_AUTHORIZATION=f"Bearer {token.token}")

    def test_telemetry_read_token(self) -> None:
        response = self.get_with_token("telemetry:read")
        assert response.status_code == 200, response.content
        assert response.data["id"] == self.event.event_id

    def test_org_read_token(self) -> None:
        response = self.get_with_token("org:read")
        assert response.status_code == 200, response.content
        assert response.data["id"] == self.event.event_id

    def test_token_without_read_scope(self) -> None:
        assert self.get_with_token("event:read").status_code == 403
