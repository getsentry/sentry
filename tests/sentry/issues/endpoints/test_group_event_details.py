import uuid
from datetime import timedelta
from typing import Any
from unittest import mock
from uuid import uuid4

from sentry.models.group import GroupStatus
from sentry.models.release import Release
from sentry.search.events.constants import SEMVER_ALIAS
from sentry.services import eventstore
from sentry.services.eventstore.snuba.backend import SnubaEventStorage
from sentry.snuba.dataset import Dataset
from sentry.testutils.cases import APITestCase, SnubaTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.utils.snuba import QueryOutsideRetentionError
from tests.sentry.issues.test_utils import OccurrenceTestMixin


class GroupEventDetailsEndpointTestBase(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()

        self.login_as(user=self.user)
        self.project_1 = self.create_project()

        self.release_version = uuid4().hex
        release = Release.objects.create(
            organization_id=self.project_1.organization_id, version=self.release_version
        )
        release.add_project(self.project_1)

        self.event_a = self.store_event(
            data={
                "event_id": "a" * 32,
                "environment": "development",
                "timestamp": before_now(days=1).isoformat(),
                "fingerprint": ["group-1"],
                "release": self.release_version,
            },
            project_id=self.project_1.id,
        )
        self.event_b = self.store_event(
            data={
                "event_id": "b" * 32,
                "environment": "production",
                "timestamp": before_now(minutes=5).isoformat(),
                "fingerprint": ["group-1"],
                "release": self.release_version,
            },
            project_id=self.project_1.id,
        )
        self.event_c = self.store_event(
            data={
                "event_id": "c" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-1"],
                "release": self.release_version,
            },
            project_id=self.project_1.id,
        )
        assert self.event_a.group is not None
        assert self.event_b.group is not None
        self.group_a = self.event_a.group
        self.group_b = self.event_b.group


class GroupEventDetailsEndpointTest(GroupEventDetailsEndpointTestBase, APITestCase, SnubaTestCase):
    def test_get_simple_latest(self) -> None:
        url = (
            f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/latest/"
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_c.event_id)
        assert response.data["previousEventID"] == str(self.event_b.event_id)
        assert response.data["nextEventID"] is None

    def test_get_simple_oldest(self) -> None:
        url = (
            f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/oldest/"
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_a.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] == str(self.event_b.event_id)

    def test_get_simple_event_id(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_b.id}/events/{self.event_b.event_id}/"
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_b.event_id)
        assert response.data["previousEventID"] == str(self.event_a.event_id)
        assert response.data["nextEventID"] == str(self.event_c.event_id)

    def test_get_with_environment_latest(self) -> None:
        url = (
            f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/latest/"
        )
        response = self.client.get(url, format="json", data={"environment": ["production"]})

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_b.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None

    def test_get_with_environment_oldest(self) -> None:
        url = (
            f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/oldest/"
        )
        response = self.client.get(url, format="json", data={"environment": ["production"]})

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_b.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None

    def test_collapse_stacktrace_only(self) -> None:
        url = (
            f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/latest/"
        )
        response = self.client.get(url, format="json", data={"collapse": ["stacktraceOnly"]})

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_c.event_id)
        assert "previousEventID" not in response.data
        assert "nextEventID" not in response.data

    def test_collapse_full_release(self) -> None:
        url = (
            f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/latest/"
        )
        response_no_collapse = self.client.get(
            url, format="json", data={"environment": ["production"]}
        )

        assert response_no_collapse.status_code == 200, response_no_collapse.content

        # Full release includes firstEvent, lastEvent, newGroups, etc
        assert {"id", "version", "firstEvent", "lastEvent", "newGroups"} <= set(
            response_no_collapse.data["release"]
        )

        response_with_collapse = self.client.get(
            url, format="json", data={"environment": ["production"], "collapse": ["fullRelease"]}
        )

        assert response_with_collapse.status_code == 200, response_with_collapse.content

        # Collapsed release includes id, version, but not others like firstEvent/lastEvent
        assert {"id", "version"} <= set(response_with_collapse.data["release"])
        assert not {"firstEvent", "lastEvent", "newGroups"} <= set(
            response_with_collapse.data["release"]
        )

    def test_collapse_adjacent_events(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_b.id}/events/{self.event_b.event_id}/"
        with (
            mock.patch.object(SnubaEventStorage, "get_adjacent_event_ids") as legacy,
            mock.patch.object(SnubaEventStorage, "get_adjacent_event_ids_snql") as snql,
        ):
            response = self.client.get(url, format="json", data={"collapse": ["adjacentEvents"]})

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_b.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None
        assert legacy.call_count == 0
        assert snql.call_count == 0

    def test_collapse_adjacent_events_with_full_release(self) -> None:
        url = (
            f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/latest/"
        )
        with mock.patch.object(SnubaEventStorage, "get_adjacent_event_ids") as legacy:
            response = self.client.get(
                url, format="json", data={"collapse": ["fullRelease", "adjacentEvents"]}
            )

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_c.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None
        assert not {"firstEvent", "lastEvent", "newGroups"} <= set(response.data["release"])
        assert legacy.call_count == 0

    def test_adjacent_events_computed_by_default(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_b.id}/events/{self.event_b.event_id}/"
        with mock.patch.object(
            SnubaEventStorage,
            "get_adjacent_event_ids",
            autospec=True,
            side_effect=SnubaEventStorage.get_adjacent_event_ids,
        ) as legacy:
            response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["previousEventID"] == str(self.event_a.event_id)
        assert response.data["nextEventID"] == str(self.event_c.event_id)
        assert legacy.call_count == 1

    def test_prev_filtered(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_b.id}/events/{self.event_b.event_id}/"
        response = self.client.get(
            url,
            {
                "start": self.event_b.datetime.isoformat(),
                "end": before_now(minutes=0).isoformat(),
            },
            format="json",
        )

        assert response.status_code == 200, response.content
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] == str(self.event_c.event_id)

    def test_next_filtered(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_b.id}/events/{self.event_b.event_id}/"
        response = self.client.get(
            url,
            {
                "start": self.event_a.datetime.isoformat(),
                "end": self.event_b.datetime.isoformat(),
            },
            format="json",
        )

        assert response.status_code == 200, response.content
        assert response.data["previousEventID"] == str(self.event_a.event_id)
        assert response.data["nextEventID"] is None

    def _event_url(self, event_id: str) -> str:
        return f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/{event_id}/"

    def test_date_range_outside_retention(self) -> None:
        now = before_now()
        params = {
            "start": (now - timedelta(days=30)).isoformat(),
            "end": (now - timedelta(days=20)).isoformat(),
        }
        with mock.patch("sentry.quotas.backend.get_event_retention", return_value=7):
            for event_id in ("latest", "oldest", "recommended"):
                response = self.client.get(self._event_url(event_id), params, format="json")

                assert response.status_code == 400, (event_id, response.content)
                assert response.data == {
                    "detail": "Invalid date range. Please try a more recent date range."
                }

    def test_retention_error_does_not_expose_exception_text(self) -> None:
        with mock.patch.object(
            SnubaEventStorage,
            "get_events_snql",
            side_effect=QueryOutsideRetentionError("internal query details"),
        ):
            for event_id in ("latest", "oldest", "recommended"):
                response = self.client.get(self._event_url(event_id), {"statsPeriod": "1d"})

                assert response.status_code == 400, (event_id, response.content)
                assert response.json() == {
                    "detail": "Invalid date range. Please try a more recent date range."
                }

    def test_expired_default_recommendation_falls_back_to_filtered_latest(self) -> None:
        # The default window can expire between the retention check and the lookup.
        with mock.patch.object(
            SnubaEventStorage,
            "get_events_snql",
            wraps=eventstore.backend.get_events_snql,
            side_effect=[QueryOutsideRetentionError, mock.DEFAULT],
        ) as lookup:
            response = self.client.get(
                self._event_url("recommended"), {"environment": "production"}
            )

        assert response.status_code == 200, response.content
        assert response.data["id"] == self.event_b.event_id
        assert lookup.call_args.kwargs["start"] is None
        assert lookup.call_args.kwargs["end"] is None

    def test_expired_default_recommendation_without_a_latest_event(self) -> None:
        with mock.patch.object(
            SnubaEventStorage, "get_events_snql", side_effect=[QueryOutsideRetentionError, []]
        ) as lookup:
            response = self.client.get(self._event_url("recommended"))

        assert response.status_code == 404, response.content
        assert lookup.call_count == 2

    def test_date_range_partially_outside_retention(self) -> None:
        now = before_now()
        params = {
            "start": (now - timedelta(days=30)).isoformat(),
            "end": now.isoformat(),
        }
        with mock.patch("sentry.quotas.backend.get_event_retention", return_value=7):
            for event_id, expected in (
                ("latest", self.event_c),
                ("oldest", self.event_a),
                ("recommended", self.event_c),
            ):
                response = self.client.get(self._event_url(event_id), params, format="json")

                assert response.status_code == 200, (event_id, response.content)
                assert response.data["id"] == str(expected.event_id)

    def test_date_range_inside_retention_without_events(self) -> None:
        now = before_now()
        params = {
            "start": (now - timedelta(days=5)).isoformat(),
            "end": (now - timedelta(days=3)).isoformat(),
        }
        with mock.patch("sentry.quotas.backend.get_event_retention", return_value=7):
            for event_id in ("latest", "oldest", "recommended"):
                response = self.client.get(self._event_url(event_id), params, format="json")

                assert response.status_code == 404, (event_id, response.content)
                assert response.data == {
                    "detail": "No matching event found. Try changing the environments, date range, or query."
                }

    def test_date_range_outside_retention_with_event_id(self) -> None:
        now = before_now()
        params = {
            "start": (now - timedelta(days=30)).isoformat(),
            "end": (now - timedelta(days=20)).isoformat(),
        }
        with mock.patch("sentry.quotas.backend.get_event_retention", return_value=7):
            response = self.client.get(
                self._event_url(self.event_b.event_id), params, format="json"
            )

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_b.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None

    def test_unapplicable_query_is_unchanged(self) -> None:
        with mock.patch.object(SnubaEventStorage, "get_events_snql", side_effect=ValueError):
            for event_id in ("latest", "oldest", "recommended"):
                response = self.client.get(self._event_url(event_id), format="json")

                assert response.status_code == 400, (event_id, response.content)
                assert response.data == {
                    "detail": "Unable to apply query. Change or remove it and try again."
                }

    def _build_interleaved_tag_group(self) -> tuple[Any, Any, Any, Any, Any]:
        m1 = self.store_event(
            data={
                "event_id": "1" * 32,
                "timestamp": before_now(minutes=10).isoformat(),
                "fingerprint": ["walk-group"],
                "tags": {"attachmentsAdded": "true"},
            },
            project_id=self.project_1.id,
        )
        n1 = self.store_event(
            data={
                "event_id": "2" * 32,
                "timestamp": before_now(minutes=8).isoformat(),
                "fingerprint": ["walk-group"],
            },
            project_id=self.project_1.id,
        )
        m2 = self.store_event(
            data={
                "event_id": "3" * 32,
                "timestamp": before_now(minutes=6).isoformat(),
                "fingerprint": ["walk-group"],
                "tags": {"attachmentsAdded": "true"},
            },
            project_id=self.project_1.id,
        )
        n2 = self.store_event(
            data={
                "event_id": "4" * 32,
                "timestamp": before_now(minutes=4).isoformat(),
                "fingerprint": ["walk-group"],
            },
            project_id=self.project_1.id,
        )
        m3 = self.store_event(
            data={
                "event_id": "5" * 32,
                "timestamp": before_now(minutes=2).isoformat(),
                "fingerprint": ["walk-group"],
                "tags": {"attachmentsAdded": "true"},
            },
            project_id=self.project_1.id,
        )
        return m1, n1, m2, n2, m3

    def test_walk_next_prev_respects_query_filter_for_allowlisted_org(self) -> None:
        m1, n1, m2, _n2, m3 = self._build_interleaved_tag_group()
        assert m1.group is not None
        group_id = m1.group.id
        query = "attachmentsAdded:true"

        def fetch(event_id: str) -> Any:
            url = f"/api/0/organizations/{self.organization.slug}/issues/{group_id}/events/{event_id}/"
            return self.client.get(url, {"query": query}, format="json")

        # Middle matching event: prev/next hop past the non-matching
        # neighbors on both sides.
        middle = fetch(m2.event_id)
        assert middle.status_code == 200, middle.content
        assert middle.data["previousEventID"] == str(m1.event_id)
        assert middle.data["nextEventID"] == str(m3.event_id)

        # Oldest matching event: boundary on the prev side.
        oldest = fetch(m1.event_id)
        assert oldest.status_code == 200, oldest.content
        assert oldest.data["previousEventID"] is None
        assert oldest.data["nextEventID"] == str(m2.event_id)

        # Newest matching event: boundary on the next side.
        newest = fetch(m3.event_id)
        assert newest.status_code == 200, newest.content
        assert newest.data["previousEventID"] == str(m2.event_id)
        assert newest.data["nextEventID"] is None

        # Landing on a non-matching event directly (e.g. via a stale
        # URL) still returns it, but its adjacent IDs are filtered
        # so the user can walk back into the matching set.
        between = fetch(n1.event_id)
        assert between.status_code == 200, between.content
        assert between.data["previousEventID"] == str(m1.event_id)
        assert between.data["nextEventID"] == str(m2.event_id)

    def test_next_prev_respects_or_query_filter_for_allowlisted_org(self) -> None:
        red = self.store_event(
            data={
                "event_id": "6" * 32,
                "timestamp": before_now(minutes=10).isoformat(),
                "fingerprint": ["or-group"],
                "tags": {"color": "red"},
            },
            project_id=self.project_1.id,
        )
        self.store_event(
            data={
                "event_id": "7" * 32,
                "timestamp": before_now(minutes=8).isoformat(),
                "fingerprint": ["or-group"],
                "tags": {"color": "green"},
            },
            project_id=self.project_1.id,
        )
        blue = self.store_event(
            data={
                "event_id": "8" * 32,
                "timestamp": before_now(minutes=6).isoformat(),
                "fingerprint": ["or-group"],
                "tags": {"color": "blue"},
            },
            project_id=self.project_1.id,
        )
        assert blue.group is not None

        url = f"/api/0/organizations/{self.organization.slug}/issues/{blue.group.id}/events/{blue.event_id}/"
        response = self.client.get(url, {"query": "color:[red, blue]"}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["previousEventID"] == str(red.event_id)
        assert response.data["nextEventID"] is None


class GroupEventDetailsHelpfulEndpointTest(
    GroupEventDetailsEndpointTestBase, APITestCase, SnubaTestCase, OccurrenceTestMixin
):
    def test_get_simple_helpful(self) -> None:
        self.event_d = self.store_event(
            data={
                "event_id": "d" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-1"],
                "contexts": {
                    "replay": {"replay_id": uuid.uuid4().hex},
                    "trace": {
                        "sampled": True,
                        "span_id": "babaae0d4b7512d9",
                        "trace_id": "a7d67cf796774551a95be6543cacd459",
                    },
                },
                "errors": [],
            },
            project_id=self.project_1.id,
        )
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/recommended/"
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_d.event_id)
        assert response.data["previousEventID"] == self.event_c.event_id
        assert response.data["nextEventID"] is None

    def test_get_helpful_event_id(self) -> None:
        """
        When everything else is equal, the event_id should be used to break ties.
        """
        timestamp = before_now(minutes=1).isoformat()

        self.event_d = self.store_event(
            data={
                "event_id": "d" * 32,
                "environment": "staging",
                "timestamp": timestamp,
                "fingerprint": ["group-1"],
                "contexts": {},
                "errors": [],
            },
            project_id=self.project_1.id,
        )
        self.event_e = self.store_event(
            data={
                "event_id": "e" * 32,
                "environment": "staging",
                "timestamp": timestamp,
                "fingerprint": ["group-1"],
                "contexts": {},
                "errors": [],
            },
            project_id=self.project_1.id,
        )
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/recommended/"
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_e.event_id)
        assert response.data["previousEventID"] == self.event_d.event_id
        assert response.data["nextEventID"] is None

    def test_get_helpful_replay_id_order(self) -> None:
        replay_id_1 = uuid.uuid4().hex
        replay_id_2 = uuid.uuid4().hex
        replay_id_1 = "b" + replay_id_1[1:]
        replay_id_2 = "a" + replay_id_2[1:]

        self.event_d = self.store_event(
            data={
                "event_id": "d" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=3).isoformat(),
                "fingerprint": ["group-order"],
                "contexts": {
                    "replay": {"replay_id": replay_id_1},
                },
            },
            project_id=self.project_1.id,
        )
        self.event_e = self.store_event(
            data={
                "event_id": "e" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=2).isoformat(),
                "fingerprint": ["group-order"],
                "contexts": {
                    "replay": {"replay_id": replay_id_2},
                },
            },
            project_id=self.project_1.id,
        )
        self.event_f = self.store_event(
            data={
                "event_id": "f" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-order"],
            },
            project_id=self.project_1.id,
        )

        group_d = self.event_d.group
        assert group_d is not None
        url = (
            f"/api/0/organizations/{self.organization.slug}/issues/{group_d.id}/events/recommended/"
        )
        response = self.client.get(url, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_e.event_id)
        assert response.data["previousEventID"] == str(self.event_d.event_id)
        assert response.data["nextEventID"] == str(self.event_f.event_id)

    def test_with_empty_query(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/recommended/"
        response = self.client.get(url, {"query": ""}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_c.event_id)
        assert response.data["previousEventID"] == str(self.event_b.event_id)
        assert response.data["nextEventID"] is None

    def test_issue_filter_query_ignored(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/recommended/"
        response = self.client.get(url, {"query": "is:unresolved"}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_c.event_id)
        assert response.data["previousEventID"] == str(self.event_b.event_id)
        assert response.data["nextEventID"] is None

    def test_event_release_query(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/recommended/"
        response = self.client.get(url, {"query": f"release:{self.release_version}"}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_c.event_id)
        assert response.data["previousEventID"] == str(self.event_b.event_id)
        assert response.data["nextEventID"] is None

    def test_event_release_semver_query(self) -> None:
        event_g = self.store_event(
            data={
                "event_id": "1" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-4"],
                "release": "test@1.2.3",
            },
            project_id=self.project_1.id,
        )
        assert event_g.group is not None

        release = Release.objects.filter(version="test@1.2.3").get()
        assert release.version == "test@1.2.3"
        assert release.is_semver_release

        url = f"/api/0/organizations/{self.organization.slug}/issues/{event_g.group.id}/events/recommended/"
        response = self.client.get(url, {"query": f"{SEMVER_ALIAS}:1.2.3"}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(event_g.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None

    def test_has_environment(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group_a.id}/events/recommended/"
        response = self.client.get(url, {"query": "has:environment"}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(self.event_c.event_id)
        assert response.data["previousEventID"] == str(self.event_b.event_id)
        assert response.data["nextEventID"] is None

    def test_skipped_snuba_fields_ignored(self) -> None:
        event_e = self.store_event(
            data={
                "event_id": "e" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-4"],
                "contexts": {
                    "replay": {"replay_id": uuid.uuid4().hex},
                    "trace": {
                        "sampled": True,
                        "span_id": "babaae0d4b7512d9",
                        "trace_id": "a7d67cf796774551a95be6543cacd459",
                    },
                },
                "errors": [],
            },
            project_id=self.project_1.id,
        )
        assert event_e.group is not None

        event_f = self.store_event(
            data={
                "event_id": "f" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-4"],
            },
            project_id=self.project_1.id,
        )

        group = event_e.group
        assert group is not None
        group.status = GroupStatus.RESOLVED
        group.substatus = None
        group.save(update_fields=["status", "substatus"])

        url = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/events/recommended/"
        response = self.client.get(url, {"query": "is:unresolved has:environment"}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(event_e.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] == str(event_f.event_id)

    def test_query_title(self) -> None:
        title = "four score and seven years ago"
        event_e = self.store_event(
            data={
                "event_id": "e" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-title"],
                "message": title,
            },
            project_id=self.project_1.id,
        )
        assert event_e.group is not None

        url = f"/api/0/organizations/{self.organization.slug}/issues/{event_e.group.id}/events/recommended/"
        response = self.client.get(url, {"query": f'title:"{title}"'}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(event_e.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None

    def test_query_title_not_in_with_wildcards(self) -> None:
        event_e = self.store_event(
            data={
                "event_id": "e" * 32,
                "environment": "staging",
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-title-wildcard"],
                "message": "some other title",
            },
            project_id=self.project_1.id,
        )
        assert event_e.group is not None

        url = f"/api/0/organizations/{self.organization.slug}/issues/{event_e.group.id}/events/recommended/"
        response = self.client.get(url, {"query": '!title:["*value1*", "*value2*"]'}, format="json")

        assert response.status_code == 200, response.content

    def test_query_issue_platform_title(self) -> None:
        issue_title = "king of england"
        occurrence, group_info = self.process_occurrence(
            project_id=self.project.id,
            issue_title=issue_title,
            event_data={"level": "info"},
        )
        assert group_info is not None
        assert group_info.group is not None
        url = f"/api/0/organizations/{self.organization.slug}/issues/{group_info.group.id}/events/recommended/"
        response = self.client.get(url, {"query": f'title:"{issue_title}"'}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == str(occurrence.event_id)
        assert response.data["previousEventID"] is None
        assert response.data["nextEventID"] is None

    def _store_platform_tag_collision_events(self) -> Any:
        events = []
        for i, ts in enumerate(
            [before_now(seconds=10), before_now(seconds=8), before_now(seconds=6)]
        ):
            event = self.store_event(
                data={
                    "event_id": f"{i + 1}" * 32,
                    "timestamp": ts.isoformat(),
                    "fingerprint": ["platform-collision-group"],
                    "tags": {"platform": "SJ1"},
                },
                project_id=self.project_1.id,
            )
            assert event.group is not None
            events.append(event)
        return event.group, events

    def test_platform_tag_collision_resolved_correctly(self) -> None:
        group, events = self._store_platform_tag_collision_events()
        url = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/events/recommended/"
        response = self.client.get(url, {"query": "platform:SJ1"}, format="json")
        assert response.status_code == 200, response.content
        assert response.data["id"] == events[-1].event_id

    def test_explicit_tag_query_works(self) -> None:
        group, events = self._store_platform_tag_collision_events()
        url = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/events/recommended/"
        response = self.client.get(url, {"query": "tags[platform]:SJ1"}, format="json")
        assert response.status_code == 200, response.content
        assert response.data["id"] == events[-1].event_id

    def test_trace_query_adjacent_events_with_mismatched_event_dataset(self) -> None:
        trace_id = "a" * 32
        events = []
        for i, ts in enumerate([before_now(seconds=10), before_now(seconds=6)]):
            event = self.store_event(
                data={
                    "event_id": f"{i + 1}" * 32,
                    "timestamp": ts.isoformat(),
                    "fingerprint": ["trace-query-group"],
                    "contexts": {"trace": {"trace_id": trace_id, "span_id": "b" * 16}},
                },
                project_id=self.project_1.id,
            )
            events.append(event)
        group = events[-1].group
        assert group is not None
        url = f"/api/0/organizations/{self.organization.slug}/issues/{group.id}/events/{events[-1].event_id}/"
        with mock.patch.object(
            SnubaEventStorage,
            "_get_dataset_for_event",
            return_value=Dataset.IssuePlatform,
        ):
            response = self.client.get(url, {"query": f"trace:{trace_id}"}, format="json")

        assert response.status_code == 200, response.content
        assert response.data["id"] == events[-1].event_id
