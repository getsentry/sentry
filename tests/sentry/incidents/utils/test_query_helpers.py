from datetime import timedelta
from unittest import mock

from sentry.incidents.utils.query_helpers import (
    get_window_for_query,
    normalize_snuba_query_result,
    run_query_for_window,
)
from sentry.incidents.utils.types import QuerySubscriptionUpdate
from sentry.search.exceptions import InvalidIssueSearchQuery
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQuery, SnubaQueryEventType
from sentry.snuba.subscriptions import create_snuba_query
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.helpers.datetime import before_now


class InvalidIssueSearchQueryTest(TestCase):
    def test_exception_stores_and_renders_invalid_ids(self) -> None:
        invalid_ids = ["PROJECT-123", "PROJECT-456"]
        exc = InvalidIssueSearchQuery(invalid_ids)

        assert exc.invalid_ids == invalid_ids
        assert "PROJECT-123" in str(exc)
        assert "PROJECT-456" in str(exc)
        assert "do not exist" in str(exc)


class RunQueryForWindowTest(TestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            query="",
            aggregate="count()",
            time_window=timedelta(minutes=10),
            resolution=timedelta(minutes=1),
            environment=None,
            event_types=[
                SnubaQueryEventType.EventType.ERROR,
                SnubaQueryEventType.EventType.DEFAULT,
            ],
        )
        self.window_end = before_now(seconds=1)
        self.window_start = self.window_end - timedelta(minutes=10)

        # Three events from two users
        for minutes_ago, user_id in [(1, "1"), (2, "1"), (3, "2")]:
            self.store_event(
                data={
                    "timestamp": (self.window_end - timedelta(minutes=minutes_ago)).isoformat(),
                    "user": {"id": user_id},
                },
                project_id=self.project.id,
            )

    def run_query(self, aggregate: str | None = None) -> float | None:
        return run_query_for_window(
            snuba_query=self.snuba_query,
            subscription_id="test-sub-id",
            org_id=self.organization.id,
            project_ids=[self.project.id],
            window_start=self.window_start,
            window_end=self.window_end,
            referrer="test.referrer",
            aggregate=aggregate,
        )

    def test_returns_query_value(self) -> None:
        assert self.run_query() == 3

    def test_only_counts_events_in_window(self) -> None:
        self.store_event(
            data={"timestamp": (self.window_start - timedelta(minutes=1)).isoformat()},
            project_id=self.project.id,
        )

        assert self.run_query() == 3

    def test_applies_query_filter(self) -> None:
        self.snuba_query.query = "user.id:1"

        assert self.run_query() == 2

    def test_missing_issue_id_returns_none(self) -> None:
        self.snuba_query.query = "issue:NONEXISTENT-123"

        with mock.patch("sentry.incidents.utils.query_helpers.logger") as mock_logger:
            result = self.run_query()

        assert result is None
        mock_logger.info.assert_called_once()
        assert "invalid search query" in mock_logger.info.call_args[0][0]

    def test_query_failure_returns_none(self) -> None:
        with (
            mock.patch(
                "sentry.incidents.utils.query_helpers._run_snql_query",
                side_effect=Exception("Snuba is down"),
            ),
            mock.patch("sentry.incidents.utils.query_helpers.logger") as mock_logger,
        ):
            result = self.run_query()

        assert result is None
        mock_logger.exception.assert_called_once()

    def test_uses_passed_aggregate(self) -> None:
        assert self.run_query(aggregate="count_unique(user)") == 2

    def test_passed_aggregate_doesnt_change_stored_query(self) -> None:
        self.run_query(aggregate="count_unique(user)")

        assert self.snuba_query.aggregate == "count()"
        self.snuba_query.refresh_from_db()
        assert self.snuba_query.aggregate == "count()"


class GetWindowForQueryTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.snuba_query = SnubaQuery(time_window=int(timedelta(minutes=10).total_seconds()))
        self.timestamp = before_now(seconds=1)
        self.subscription_update = QuerySubscriptionUpdate(
            entity="events",
            subscription_id="test-sub-id",
            values={"data": [{"count": 1}]},
            timestamp=self.timestamp,
        )

    def test_current_window(self) -> None:
        assert get_window_for_query(self.snuba_query, self.subscription_update) == (
            self.timestamp - timedelta(minutes=10),
            self.timestamp,
        )

    def test_offset_window(self) -> None:
        offset_seconds = int(timedelta(hours=1).total_seconds())

        assert get_window_for_query(
            self.snuba_query, self.subscription_update, offset_seconds=offset_seconds
        ) == (
            self.timestamp - timedelta(hours=1, minutes=10),
            self.timestamp - timedelta(hours=1),
        )


class NormalizeSnubaQueryResultTest(TestCase):
    def test_numeric_values(self) -> None:
        assert normalize_snuba_query_result(12.5) == 12.5
        assert normalize_snuba_query_result(3) == 3.0

    def test_numeric_strings(self) -> None:
        assert normalize_snuba_query_result("42") == 42.0
        assert normalize_snuba_query_result("42.5") == 42.5

    def test_bool_values(self) -> None:
        assert normalize_snuba_query_result(True) == 1.0
        assert normalize_snuba_query_result(False) == 0.0

    def test_none(self) -> None:
        assert normalize_snuba_query_result(None) is None
        assert normalize_snuba_query_result(None, none_defaults_to_zero=True) == 0.0

    def test_empty_string_returns_none(self) -> None:
        assert normalize_snuba_query_result("") is None
        assert normalize_snuba_query_result("   ") is None

    def test_non_numeric_string_returns_none(self) -> None:
        assert normalize_snuba_query_result("not-a-number") is None

    def test_nan_returns_none(self) -> None:
        assert normalize_snuba_query_result(float("nan")) is None
        assert normalize_snuba_query_result("nan") is None
