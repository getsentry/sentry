from datetime import timedelta
from unittest import mock

from django.utils import timezone
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import TimeSeriesRequest, TimeSeriesResponse

from sentry.incidents.utils.process_update_helpers import (
    get_aggregation_value,
    get_eap_aggregation_value,
)
from sentry.incidents.utils.types import QuerySubscriptionUpdate, QuerySubscriptionUpdateValues
from sentry.search.exceptions import InvalidIssueSearchQuery
from sentry.snuba.dataset import Dataset
from sentry.snuba.entity_subscription import get_entity_subscription_from_snuba_query
from sentry.snuba.models import SnubaQuery, SnubaQueryEventType
from sentry.snuba.subscriptions import create_snuba_query
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time


class InvalidIssueSearchQueryTest(TestCase):
    def test_exception_stores_and_renders_invalid_ids(self) -> None:
        invalid_ids = ["PROJECT-123", "PROJECT-456"]
        exc = InvalidIssueSearchQuery(invalid_ids)

        assert exc.invalid_ids == invalid_ids
        assert "PROJECT-123" in str(exc)
        assert "PROJECT-456" in str(exc)
        assert "do not exist" in str(exc)


class GetAggregationValueTest(TestCase):
    def test_missing_issue_ids_returns_none_gracefully(self) -> None:
        now = timezone.now()
        start = now - timedelta(minutes=5)
        end = now

        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            query="issue:NONEXISTENT-123",
            aggregate="count()",
            time_window=timedelta(minutes=1),
            resolution=timedelta(minutes=1),
            environment=None,
            event_types=[
                SnubaQueryEventType.EventType.ERROR,
                SnubaQueryEventType.EventType.DEFAULT,
            ],
        )

        entity_subscription = get_entity_subscription_from_snuba_query(
            snuba_query, self.organization.id
        )

        subscription_update: QuerySubscriptionUpdate = {
            "entity": "events",
            "subscription_id": "test-sub-id",
            "timestamp": end,
            "values": {"data": [{"count": 0}]},
        }

        with mock.patch("sentry.incidents.utils.process_update_helpers.logger") as mock_logger:
            result = get_aggregation_value(
                entity_subscription=entity_subscription,
                subscription_update=subscription_update,
                snuba_query=snuba_query,
                project_ids=[self.project.id],
                organization_id=self.organization.id,
                start=start,
                end=end,
                alert_rule_id=None,
            )

            assert result is None
            mock_logger.info.assert_called_once()
            call_args = mock_logger.info.call_args
            assert "non-existent issue IDs" in call_args[0][0]


@freeze_time()
class GetEapAggregationValueTest(TestCase):
    def _comparison_request(self, values: QuerySubscriptionUpdateValues) -> TimeSeriesRequest:
        now = timezone.now()
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.PERFORMANCE,
            dataset=Dataset.EventsAnalyticsPlatform,
            query="",
            aggregate="count(span.duration)",
            time_window=timedelta(minutes=1),
            resolution=timedelta(minutes=1),
            environment=None,
            event_types=[SnubaQueryEventType.EventType.TRACE_ITEM_SPAN],
        )
        entity_subscription = get_entity_subscription_from_snuba_query(
            snuba_query, self.organization.id
        )
        subscription_update: QuerySubscriptionUpdate = {
            "entity": "eap_items",
            "subscription_id": "test-sub-id",
            "timestamp": now,
            "values": values,
        }

        with mock.patch(
            "sentry.incidents.utils.process_update_helpers.snuba_rpc.timeseries_rpc",
            return_value=[TimeSeriesResponse()],
        ) as mock_timeseries_rpc:
            get_eap_aggregation_value(
                entity_subscription=entity_subscription,
                subscription_update=subscription_update,
                snuba_query=snuba_query,
                project_ids=[self.project.id],
                organization_id=self.organization.id,
                start=now - timedelta(minutes=1),
                end=now,
            )

        mock_timeseries_rpc.assert_called_once()
        [request] = mock_timeseries_rpc.call_args.args[0]
        return request

    def test_comparison_request_carries_routing_hint(self) -> None:
        request = self._comparison_request({"data": [{"count": 1}], "routing_hint": "opaque-hint"})
        assert request.routing_hint == "opaque-hint"

    def test_comparison_request_without_routing_hint(self) -> None:
        request = self._comparison_request({"data": [{"count": 1}]})
        assert request.routing_hint == ""


class GetAggregationValueHelperTest(TestCase):
    def _update(self, value: object) -> QuerySubscriptionUpdate:
        from sentry.incidents.utils.types import QuerySubscriptionUpdate

        update: QuerySubscriptionUpdate = {
            "entity": "events",
            "subscription_id": "test-sub-id",
            "timestamp": timezone.now(),
            "values": {"data": [{"max_transaction_duration": value}]},
        }
        return update

    def test_none_defaults_to_zero(self) -> None:
        from sentry.incidents.utils.process_update_helpers import get_aggregation_value_helper

        assert get_aggregation_value_helper(self._update(None)) == 0.0

    def test_numeric_values(self) -> None:
        from sentry.incidents.utils.process_update_helpers import get_aggregation_value_helper

        assert get_aggregation_value_helper(self._update(12.5)) == 12.5
        assert get_aggregation_value_helper(self._update(3)) == 3.0

    def test_empty_string_returns_none(self) -> None:
        from sentry.incidents.utils.process_update_helpers import get_aggregation_value_helper

        assert get_aggregation_value_helper(self._update("")) is None
        assert get_aggregation_value_helper(self._update("   ")) is None

    def test_numeric_string(self) -> None:
        from sentry.incidents.utils.process_update_helpers import get_aggregation_value_helper

        assert get_aggregation_value_helper(self._update("42.5")) == 42.5

    def test_non_numeric_string_returns_none(self) -> None:
        from sentry.incidents.utils.process_update_helpers import get_aggregation_value_helper

        assert get_aggregation_value_helper(self._update("not-a-number")) is None

    def test_bool_values(self) -> None:
        from sentry.incidents.utils.process_update_helpers import get_aggregation_value_helper

        assert get_aggregation_value_helper(self._update(True)) == 1.0
        assert get_aggregation_value_helper(self._update(False)) == 0.0
