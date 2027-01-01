from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from django.utils import timezone
from snuba_sdk import Column, Condition, Op

from sentry.issues.grouptype import (
    FeedbackGroup,
    PerformanceNPlusOneGroupType,
    ProfileFileIOGroupType,
)
from sentry.models.group import Group, _normalize_replay_id, bulk_get_latest_event_ids
from sentry.services.eventstore.models import GroupEvent
from sentry.testutils.cases import PerformanceIssueTestCase, SnubaTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.utils.samples import load_data
from sentry.utils.snuba import SnubaError, bulk_snuba_queries
from tests.sentry.issues.test_utils import OccurrenceTestMixin, SearchIssueTestMixin


def _get_recommended_non_null(g: Group) -> GroupEvent:
    ret = g.get_recommended_event_for_environments()
    assert ret is not None
    return ret


def _get_latest_non_null(g: Group, environments: Sequence[str] = ()) -> GroupEvent:
    ret = g.get_latest_event_for_environments(environments)
    assert ret is not None
    return ret


def _get_oldest_non_null(g: Group, conditions: Sequence[Condition] = ()) -> GroupEvent:
    ret = g.get_oldest_event(conditions=conditions)
    assert ret is not None
    return ret


class GroupTestSnuba(TestCase, SnubaTestCase, PerformanceIssueTestCase, SearchIssueTestMixin):
    def test_bulk_get_latest_event_ids(self) -> None:
        project = self.create_project()
        error_timestamp = before_now(minutes=1)
        self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": error_timestamp.isoformat(),
                "fingerprint": ["error-group"],
            },
            project_id=project.id,
        )
        latest_error_event = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": error_timestamp.isoformat(),
                "fingerprint": ["error-group"],
            },
            project_id=project.id,
        )

        feedback_event, _, feedback_group_info = self.store_search_issue(
            project_id=project.id,
            user_id=self.user.id,
            fingerprints=["feedback-group"],
            insert_time=before_now(seconds=30),
            override_occurrence_data={"type": FeedbackGroup.type_id},
        )
        assert latest_error_event.group is not None
        assert feedback_group_info is not None

        with patch("sentry.utils.snuba.bulk_snuba_queries", wraps=bulk_snuba_queries) as bulk_query:
            result = bulk_get_latest_event_ids(
                [latest_error_event.group, feedback_group_info.group]
            )

        assert bulk_query.call_count == 1
        assert result == {
            latest_error_event.group.id: (project.id, latest_error_event.event_id),
            feedback_group_info.group.id: (project.id, feedback_event.event_id),
        }

    def test_bulk_get_latest_event_ids_with_stale_last_seen(self) -> None:
        project = self.create_project()
        initial_event = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": before_now(minutes=10).isoformat(),
                "fingerprint": ["stale-group"],
            },
            project_id=project.id,
        )
        assert initial_event.group is not None
        stale_group = Group.objects.get(id=initial_event.group.id)

        latest_event = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["stale-group"],
            },
            project_id=project.id,
        )

        assert bulk_get_latest_event_ids([stale_group]) == {
            stale_group.id: (project.id, latest_event.event_id)
        }

    def test_bulk_get_latest_event_ids_includes_accepted_future_event(self) -> None:
        project = self.create_project()
        initial_event = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["future-group"],
            },
            project_id=project.id,
        )
        latest_event = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": (timezone.now() + timedelta(seconds=30)).isoformat(),
                "fingerprint": ["future-group"],
            },
            project_id=project.id,
        )
        assert initial_event.group is not None

        assert bulk_get_latest_event_ids([initial_event.group]) == {
            initial_event.group.id: (project.id, latest_event.event_id)
        }

    @patch("sentry.utils.snuba.bulk_snuba_queries")
    def test_bulk_get_latest_event_ids_casts_group_id(self, bulk_snuba_queries: MagicMock) -> None:
        group = self.create_group()
        event_id = "a" * 32
        bulk_snuba_queries.return_value = [
            {"data": [{"group_id": str(group.id), "event_id": event_id}]}
        ]

        assert bulk_get_latest_event_ids([group]) == {group.id: (group.project_id, event_id)}

    def test_get_oldest_latest_for_environments(self) -> None:
        project = self.create_project()
        self.store_event(
            data={
                "event_id": "a" * 32,
                "environment": "production",
                "timestamp": before_now(minutes=3).isoformat(),
                "fingerprint": ["group-1"],
            },
            project_id=project.id,
        )
        self.store_event(
            data={
                "event_id": "b" * 32,
                "environment": "production",
                "timestamp": before_now(minutes=2).isoformat(),
                "fingerprint": ["group-1"],
            },
            project_id=project.id,
        )
        self.store_event(
            data={
                "event_id": "c" * 32,
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-1"],
            },
            project_id=project.id,
        )

        group = Group.objects.get()

        assert _get_latest_non_null(group).event_id == "c" * 32
        assert group.get_latest_event_for_environments(["staging"]) is None
        assert _get_latest_non_null(group, ["production"]).event_id == "b" * 32
        assert _get_oldest_non_null(group).event_id == "a" * 32
        conditions = [Condition(Column("environment"), Op.IN, ["staging", "production"])]
        assert _get_oldest_non_null(group, conditions).event_id == "a" * 32
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert group.get_oldest_event(conditions=conditions) is None

    def test_error_issue_get_helpful_for_environments(self) -> None:
        project = self.create_project()
        replay_id = uuid.uuid4().hex

        event_all_helpful_params = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": before_now(minutes=3).isoformat(),
                "fingerprint": ["group-1"],
                "contexts": {
                    "replay": {"replay_id": replay_id},
                    "trace": {
                        "sampled": True,
                        "span_id": "babaae0d4b7512d9",
                        "trace_id": "a7d67cf796774551a95be6543cacd459",
                    },
                },
                "errors": [],
            },
            project_id=project.id,
            assert_no_errors=False,
        )
        self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": before_now(minutes=2).isoformat(),
                "fingerprint": ["group-1"],
                "contexts": {
                    "replay": {"replay_id": replay_id},
                },
                "errors": [{"type": "one"}, {"type": "two"}],
            },
            project_id=project.id,
            assert_no_errors=False,
        )
        event_none_helpful_params = self.store_event(
            data={
                "event_id": "c" * 32,
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-1"],
            },
            project_id=project.id,
        )

        group = Group.objects.get()
        assert _get_recommended_non_null(group).event_id == event_all_helpful_params.event_id
        assert _get_latest_non_null(group).event_id == event_none_helpful_params.event_id
        assert _get_oldest_non_null(group).event_id == event_all_helpful_params.event_id

    @patch("sentry.quotas.backend.get_event_retention")
    def test_get_recommended_event_for_environments_retention_limit(
        self, mock_get_event_retention: MagicMock
    ) -> None:
        """
        If last_seen is outside of the retention limit, falls back to the latest event behavior.
        """
        mock_get_event_retention.return_value = 90
        project = self.create_project()
        outside_retention_date = before_now(days=91)

        event = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": outside_retention_date.isoformat(),
                "fingerprint": ["group-1"],
                "contexts": {},
                "errors": [],
            },
            project_id=project.id,
            assert_no_errors=False,
        )

        group = Group.objects.get()
        group.last_seen = before_now(days=91)
        assert _get_recommended_non_null(group).event_id == event.event_id


def _get_recommended(
    g: Group,
    conditions: Sequence[Condition] | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    verify_replay_exists: bool = False,
) -> GroupEvent:
    ret = g.get_recommended_event(
        conditions=conditions,
        start=start,
        end=end,
        verify_replay_exists=verify_replay_exists,
    )
    assert ret is not None
    return ret


def _get_latest(
    g: Group,
    conditions: Sequence[Condition] | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> GroupEvent:
    ret = g.get_latest_event(conditions=conditions, start=start, end=end)
    assert ret is not None
    return ret


def _get_oldest(
    g: Group,
    conditions: Sequence[Condition] | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> GroupEvent:
    ret = g.get_oldest_event(conditions=conditions, start=start, end=end)
    assert ret is not None
    return ret


@freeze_time()
class GroupTestSnubaErrorIssue(TestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project()
        self.event_a = self.store_event(
            data={
                "event_id": "a" * 32,
                "timestamp": before_now(minutes=1).isoformat(),
                "environment": "staging",
                "fingerprint": ["group-1"],
                "message": "Error: Division by zero",
            },
            project_id=self.project.id,
        )
        self.event_b = self.store_event(
            data={
                "event_id": "b" * 32,
                "timestamp": before_now(minutes=2).isoformat(),
                "fingerprint": ["group-1"],
                "environment": "production",
                "contexts": {
                    "replay": {"replay_id": uuid.uuid4().hex},
                    "trace": {
                        "sampled": True,
                        "span_id": "babaae0d4b7512d9",
                        "trace_id": "a7d67cf796774551a95be6543cacd459",
                    },
                },
                "message": "Error: Division by zero",
            },
            project_id=self.project.id,
        )
        self.event_c = self.store_event(
            data={
                "event_id": "c" * 32,
                "timestamp": before_now(minutes=3).isoformat(),
                "fingerprint": ["group-1"],
                "tags": {"organization.slug": "sentry"},
                "environment": "staging",
                "contexts": {
                    "trace": {
                        "sampled": True,
                        "span_id": "babaae0d4b7512d9",
                        "trace_id": "a7d67cf796774551a95be6543cacd459",
                    },
                },
                "message": "Error: Division by zero",
            },
            project_id=self.project.id,
        )

        self.group: Group = Group.objects.get()
        assert isinstance(self.group, Group)

    def test_recommended_event(self) -> None:
        # No filter
        assert _get_recommended(self.group).event_id == self.event_b.event_id

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert _get_recommended(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert _get_recommended(self.group, conditions=conditions).event_id == self.event_b.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_recommended_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert _get_recommended(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("trace_id"), Op.EQ, Column("event_id"))]
        assert _get_recommended(self.group, conditions=conditions).event_id == self.event_a.event_id

        # Filter by date range
        assert (
            _get_recommended(
                self.group, start=before_now(seconds=120), end=before_now(seconds=30)
            ).event_id
            == self.event_b.event_id
        )
        assert (
            _get_recommended(
                self.group, start=before_now(hours=1), end=before_now(seconds=90)
            ).event_id
            == self.event_b.event_id
        )

    VERIFY_REPLAY_FILTER = "sentry.replays.usecases.replay_existence.filter_existing_replay_ids"

    @patch(VERIFY_REPLAY_FILTER)
    def test_recommended_event_verify_replay_missing_falls_back(
        self, mock_filter: MagicMock
    ) -> None:
        # No replay exists -> fall back to the top-ranked event (current behavior).
        mock_filter.return_value = set()
        assert (
            _get_recommended(self.group, verify_replay_exists=True).event_id
            == self.event_b.event_id
        )

    @patch(VERIFY_REPLAY_FILTER)
    def test_recommended_event_verify_replay_prefers_existing(self, mock_filter: MagicMock) -> None:
        # A lower-ranked event (replay + processing errors) whose replay exists is
        # preferred over the top-ranked event whose replay is missing.
        lower_replay_id = uuid.uuid4().hex
        lower_event = self.store_event(
            data={
                "event_id": "d" * 32,
                "timestamp": before_now(minutes=4).isoformat(),
                "fingerprint": ["group-1"],
                "environment": "production",
                "contexts": {"replay": {"replay_id": lower_replay_id}},
                "errors": [{"type": "one"}, {"type": "two"}],
                "message": "Error: Division by zero",
            },
            project_id=self.project.id,
            assert_no_errors=False,
        )
        mock_filter.return_value = {lower_replay_id}
        assert (
            _get_recommended(self.group, verify_replay_exists=True).event_id == lower_event.event_id
        )

    @patch(VERIFY_REPLAY_FILTER)
    def test_recommended_event_verify_replay_query_error_falls_back(
        self, mock_filter: MagicMock
    ) -> None:
        mock_filter.side_effect = SnubaError("boom")
        assert (
            _get_recommended(self.group, verify_replay_exists=True).event_id
            == self.event_b.event_id
        )

    @patch("sentry.models.group.eventstore.backend.get_events_snql")
    def test_recommended_event_inner_limit_with_and_without_replay_verification_feature_flag(
        self, mock_get_events_snql: MagicMock
    ) -> None:
        mock_get_events_snql.return_value = []

        def _helpful_inner_limit() -> int:
            (helpful_call,) = [
                call
                for call in mock_get_events_snql.call_args_list
                if call.kwargs["referrer"] == "Group.get_helpful"
            ]
            return helpful_call.kwargs["inner_limit"]

        self.group.get_recommended_event(verify_replay_exists=True)
        assert _helpful_inner_limit() == 10000

        mock_get_events_snql.reset_mock()

        self.group.get_recommended_event(verify_replay_exists=False)
        assert _helpful_inner_limit() == 1000

    def test_normalize_replay_id_handles_dashed_and_dashless(self) -> None:
        assert (
            _normalize_replay_id("550e8400-e29b-41d4-a716-446655440000")
            == "550e8400e29b41d4a716446655440000"
        )
        assert (
            _normalize_replay_id("550e8400e29b41d4a716446655440000")
            == "550e8400e29b41d4a716446655440000"
        )
        assert _normalize_replay_id(None) is None
        assert _normalize_replay_id("not-a-uuid") is None

    def test_latest_event(self) -> None:
        # No filter
        assert _get_latest(self.group).event_id == self.event_a.event_id

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert _get_latest(self.group, conditions=conditions).event_id == self.event_a.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert _get_latest(self.group, conditions=conditions).event_id == self.event_b.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_latest_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert _get_latest(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("trace_id"), Op.EQ, Column("event_id"))]
        assert _get_latest(self.group, conditions=conditions).event_id == self.event_a.event_id

        # Filter by date range
        assert (
            _get_latest(
                self.group, start=before_now(seconds=120), end=before_now(seconds=30)
            ).event_id
            == self.event_a.event_id
        )
        assert (
            _get_latest(self.group, start=before_now(hours=1), end=before_now(seconds=90)).event_id
            == self.event_b.event_id
        )

    def test_oldest_event(self) -> None:
        # No filter
        assert _get_oldest(self.group).event_id == self.event_c.event_id

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.event_b.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_oldest_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("trace_id"), Op.EQ, Column("event_id"))]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.event_a.event_id

        # Filter by date range
        assert (
            _get_oldest(
                self.group, start=before_now(seconds=150), end=before_now(seconds=30)
            ).event_id
            == self.event_b.event_id
        )
        assert (
            _get_oldest(self.group, start=before_now(hours=1), end=before_now(seconds=90)).event_id
            == self.event_c.event_id
        )


@freeze_time()
class GroupTestSnubaPerformanceIssue(TestCase, SnubaTestCase, PerformanceIssueTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project()
        group_fingerprint = f"{PerformanceNPlusOneGroupType.type_id}-group1"

        event_data_a = load_data(
            "transaction-n-plus-one",
            fingerprint=[group_fingerprint],
            timestamp=before_now(minutes=1),
            start_timestamp=before_now(minutes=1, seconds=1),
            event_id="a" * 32,
        )
        event_data_a["environment"] = "staging"

        event_data_b = load_data(
            "transaction-n-plus-one",
            fingerprint=[group_fingerprint],
            timestamp=before_now(minutes=2),
            start_timestamp=before_now(minutes=2, seconds=1),
            event_id="b" * 32,
        )
        event_data_b["environment"] = "production"
        event_data_b["contexts"].update(
            {
                "replay": {"replay_id": uuid.uuid4().hex},
                "profile": {"profile_id": uuid.uuid4().hex},
            }
        )

        event_data_c = load_data(
            "transaction-n-plus-one",
            fingerprint=[group_fingerprint],
            timestamp=before_now(minutes=3),
            start_timestamp=before_now(minutes=3, seconds=1),
            event_id="c" * 32,
        )
        event_data_c["environment"] = "staging"
        event_data_c["contexts"].update({"profile": {"profile_id": uuid.uuid4().hex}})
        event_data_c["tags"] = {"organization.slug": "sentry"}

        self.event_a = self.create_performance_issue(
            event_data=event_data_a, fingerprint=group_fingerprint
        )
        self.event_b = self.create_performance_issue(
            event_data=event_data_b, fingerprint=group_fingerprint
        )
        self.event_c = self.create_performance_issue(
            event_data=event_data_c, fingerprint=group_fingerprint
        )

        self.group: Group = Group.objects.get()
        assert isinstance(self.group, Group)

    def test_recommended_event(self) -> None:
        # No filter
        assert _get_recommended(self.group).event_id == self.event_b.event_id

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert _get_recommended(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert _get_recommended(self.group, conditions=conditions).event_id == self.event_b.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_recommended_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert _get_recommended(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("profile_id"), Op.IS_NULL)]
        assert _get_recommended(self.group, conditions=conditions).event_id == self.event_a.event_id

        # Filter by date range
        assert (
            _get_recommended(
                self.group, start=before_now(seconds=120), end=before_now(seconds=30)
            ).event_id
            == self.event_b.event_id
        )
        assert (
            _get_recommended(
                self.group, start=before_now(hours=1), end=before_now(seconds=90)
            ).event_id
            == self.event_b.event_id
        )

    def test_filter_by_event_id(self) -> None:
        groups = Group.objects.filter_by_event_id(
            [self.project.id],
            self.event_a.event_id,
            tenant_ids={"organization_id": self.project.organization_id},
        )
        assert list(groups) == [self.group]

        missing = Group.objects.filter_by_event_id(
            [self.project.id],
            "f" * 32,
            tenant_ids={"organization_id": self.project.organization_id},
        )
        assert list(missing) == []

    def test_latest_event(self) -> None:
        # No filter
        assert _get_latest(self.group).event_id == self.event_a.event_id

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert _get_latest(self.group, conditions=conditions).event_id == self.event_a.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert _get_latest(self.group, conditions=conditions).event_id == self.event_b.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_latest_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert _get_latest(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("profile_id"), Op.IS_NULL)]
        assert _get_latest(self.group, conditions=conditions).event_id == self.event_a.event_id

        # Filter by date range
        assert (
            _get_latest(
                self.group, start=before_now(seconds=120), end=before_now(seconds=30)
            ).event_id
            == self.event_a.event_id
        )
        assert (
            _get_latest(self.group, start=before_now(hours=1), end=before_now(seconds=90)).event_id
            == self.event_b.event_id
        )

    def test_oldest_event(self) -> None:
        # No filter
        assert _get_oldest(self.group).event_id == self.event_c.event_id

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.event_b.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_oldest_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.event_c.event_id
        conditions = [Condition(Column("profile_id"), Op.IS_NULL)]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.event_a.event_id

        # Filter by date range
        assert (
            _get_oldest(
                self.group, start=before_now(seconds=150), end=before_now(seconds=30)
            ).event_id
            == self.event_b.event_id
        )
        assert (
            _get_oldest(self.group, start=before_now(hours=1), end=before_now(seconds=90)).event_id
            == self.event_c.event_id
        )


@freeze_time()
class GroupTestSnubaOccurrenceIssue(TestCase, SnubaTestCase, OccurrenceTestMixin):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project()

        self.issue_occ_a, _ = self.process_occurrence(
            project_id=self.project.id,
            event_id="a" * 32,
            event_data={
                "timestamp": before_now(minutes=1).isoformat(),
                "fingerprint": ["group-1"],
                "environment": "staging",
                "contexts": {
                    "profile": {"profile_id": uuid.uuid4().hex},
                },
            },
        )

        self.issue_occ_b, _ = self.process_occurrence(
            project_id=self.project.id,
            event_id="b" * 32,
            event_data={
                "timestamp": before_now(minutes=2).isoformat(),
                "fingerprint": ["group-1"],
                "environment": "production",
                "contexts": {
                    "profile": {"profile_id": uuid.uuid4().hex},
                    "replay": {"replay_id": uuid.uuid4().hex},
                    "trace": {
                        "sampled": True,
                        "span_id": "babaae0d4b7512d9",
                        "trace_id": "a7d67cf796774551a95be6543cacd459",
                    },
                },
            },
        )

        self.issue_occ_c, _ = self.process_occurrence(
            project_id=self.project.id,
            event_id="c" * 32,
            event_data={
                "timestamp": before_now(minutes=3).isoformat(),
                "fingerprint": ["group-1"],
                "environment": "staging",
                "tags": {"organization.slug": "sentry"},
                "contexts": {
                    "profile": {"profile_id": uuid.uuid4().hex},
                    "replay": {"replay_id": uuid.uuid4().hex},
                },
            },
        )

        self.group: Group = Group.objects.get()
        self.group.update(type=ProfileFileIOGroupType.type_id)
        assert isinstance(self.group, Group)
        assert self.group.type == ProfileFileIOGroupType.type_id

    def test_recommended_event(self) -> None:
        # No filter
        self.assert_occurrences_identical(_get_recommended(self.group).occurrence, self.issue_occ_b)

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert (
            _get_recommended(self.group, conditions=conditions).event_id
            == self.issue_occ_c.event_id
        )
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert (
            _get_recommended(self.group, conditions=conditions).event_id
            == self.issue_occ_b.event_id
        )
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_recommended_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert (
            _get_recommended(self.group, conditions=conditions).event_id
            == self.issue_occ_c.event_id
        )
        conditions = [Condition(Column("replay_id"), Op.IS_NULL)]
        assert (
            _get_recommended(self.group, conditions=conditions).event_id
            == self.issue_occ_a.event_id
        )

        # Filter by date range
        assert (
            _get_recommended(
                self.group, start=before_now(seconds=150), end=before_now(seconds=30)
            ).event_id
            == self.issue_occ_b.event_id
        )
        assert (
            _get_recommended(
                self.group, start=before_now(hours=1), end=before_now(seconds=90)
            ).event_id
            == self.issue_occ_b.event_id
        )

    def test_latest_event(self) -> None:
        # No filter
        self.assert_occurrences_identical(_get_latest(self.group).occurrence, self.issue_occ_a)

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert _get_latest(self.group, conditions=conditions).event_id == self.issue_occ_a.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert _get_latest(self.group, conditions=conditions).event_id == self.issue_occ_b.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_latest_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert _get_latest(self.group, conditions=conditions).event_id == self.issue_occ_c.event_id
        conditions = [Condition(Column("replay_id"), Op.IS_NULL)]
        assert _get_latest(self.group, conditions=conditions).event_id == self.issue_occ_a.event_id

        # Filter by date range
        assert (
            _get_latest(
                self.group, start=before_now(seconds=120), end=before_now(seconds=30)
            ).event_id
            == self.issue_occ_a.event_id
        )
        assert (
            _get_latest(self.group, start=before_now(hours=1), end=before_now(seconds=90)).event_id
            == self.issue_occ_b.event_id
        )

    def test_oldest_event(self) -> None:
        # No filter
        self.assert_occurrences_identical(_get_oldest(self.group).occurrence, self.issue_occ_c)

        # Filter by environment
        conditions = [Condition(Column("environment"), Op.IN, ["staging"])]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.issue_occ_c.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["production"])]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.issue_occ_b.event_id
        conditions = [Condition(Column("environment"), Op.IN, ["development"])]
        assert self.group.get_oldest_event(conditions=conditions) is None

        # Filter by query
        conditions = [Condition(Column("tags[organization.slug]"), Op.EQ, "sentry")]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.issue_occ_c.event_id
        conditions = [Condition(Column("replay_id"), Op.IS_NULL)]
        assert _get_oldest(self.group, conditions=conditions).event_id == self.issue_occ_a.event_id

        # Filter by date range
        assert (
            _get_oldest(
                self.group, start=before_now(seconds=150), end=before_now(seconds=30)
            ).event_id
            == self.issue_occ_b.event_id
        )
        assert (
            _get_oldest(self.group, start=before_now(hours=1), end=before_now(seconds=90)).event_id
            == self.issue_occ_c.event_id
        )
