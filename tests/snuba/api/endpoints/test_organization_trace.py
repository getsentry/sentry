import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any, TypedDict, Unpack
from unittest import mock
from unittest.mock import MagicMock
from uuid import uuid4

from django.conf import settings
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from sentry_protos.snuba.v1.trace_item_pb2 import AnyValue, TraceItem

from sentry.conf.types.uptime import UptimeRegionConfig
from sentry.issues.grouptype import (
    PerformanceFileIOMainThreadGroupType,
    PerformanceSlowDBQueryGroupType,
)
from sentry.issues.ingest import save_issue_occurrence
from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.services.eventstore.models import Event
from sentry.snuba.spans_rpc import Spans
from sentry.snuba.trace import _run_errors_query_eap
from sentry.testutils.cases import OccurrenceTestCase, SnubaTestCase, UptimeResultEAPTestCase
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options
from sentry.uptime.grouptype import UptimeDomainCheckFailure
from sentry.utils.samples import load_data
from tests.snuba.api.endpoints.test_organization_events_trace import (
    OrganizationEventsTraceEndpointBase,
)

logger = logging.getLogger(__name__)


class UptimeResultKwargs(TypedDict, total=False):
    organization: Organization | None
    project: Project | None
    trace_id: str | None
    guid: str | None
    subscription_id: str | None
    check_id: str | None
    check_status: str
    http_status_code: int
    request_sequence: int
    request_url: str
    scheduled_check_time: datetime | None
    check_duration_us: int | None
    request_body_size_bytes: int | None
    response_body_size_bytes: int | None


from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeValue as ProtoAttributeValue,
)

from sentry.snuba.trace import _serialize_columnar_uptime_item
from sentry.testutils.cases import TestCase

# Test regions for uptime item serialization tests
TEST_UPTIME_REGIONS = [
    UptimeRegionConfig(
        slug="us-east-1",
        name="US East (N. Virginia)",
        config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
        config_redis_key_prefix="us1",
    ),
    UptimeRegionConfig(
        slug="eu-west-1",
        name="Europe (Ireland)",
        config_redis_cluster=settings.SENTRY_UPTIME_DETECTOR_CLUSTER,
        config_redis_key_prefix="eu1",
    ),
]


class TestSerializeColumnarUptimeItem(TestCase):
    """Test serialization of columnar uptime data to span format."""

    def setUp(self) -> None:
        super().setUp()
        self.project_slugs = {1: "test-project", 2: "another-project"}
        self.snuba_params = mock.MagicMock(spec=SnubaParams)
        self.snuba_params.project_ids = [1]

    def test_basic_uptime_item_serialization(self) -> None:
        """Test basic serialization with all required fields."""
        row_dict = {
            "sentry.item_id": ProtoAttributeValue(val_str="check-123"),
            "sentry.project_id": ProtoAttributeValue(val_int=1),
            "guid": ProtoAttributeValue(val_str="check-123"),
            "sentry.trace_id": ProtoAttributeValue(val_str="a" * 32),
            "check_status": ProtoAttributeValue(val_str="success"),
            "http_status_code": ProtoAttributeValue(val_int=200),
            "request_url": ProtoAttributeValue(val_str="https://example.com"),
            "original_url": ProtoAttributeValue(val_str="https://example.com"),
            "actual_check_time_us": ProtoAttributeValue(val_int=1700000000000000),
            "check_duration_us": ProtoAttributeValue(val_int=500000),
            "subscription_id": ProtoAttributeValue(val_str="sub-456"),
            "region": ProtoAttributeValue(val_str="us-east-1"),
            "request_sequence": ProtoAttributeValue(val_int=0),
        }

        with override_settings(UPTIME_REGIONS=TEST_UPTIME_REGIONS):
            result = _serialize_columnar_uptime_item(row_dict, self.project_slugs)

        assert result["event_id"] == "check-123"
        assert result["project_id"] == 1
        assert result["project_slug"] == "test-project"
        assert result["transaction_id"] == "a" * 32
        assert result["transaction"] == "uptime.check"
        assert result["event_type"] == "uptime_check"
        assert result["op"] == "uptime.request"
        assert result["duration"] == 500.0
        assert result["name"] == "https://example.com"
        assert result["description"] == "Uptime Check Request [success]"
        assert result["region_name"] == "US East (N. Virginia)"
        assert result["start_timestamp"] == 1700000000
        assert result["end_timestamp"] == 1700000000.5
        attrs = result["additional_attributes"]
        assert attrs["guid"] == "check-123"
        assert attrs["check_status"] == "success"
        assert attrs["http_status_code"] == 200
        assert attrs["request_url"] == "https://example.com"
        assert attrs["original_url"] == "https://example.com"
        assert attrs["subscription_id"] == "sub-456"
        assert attrs["region"] == "us-east-1"
        assert attrs["request_sequence"] == 0
        assert "project_id" not in attrs
        assert "organization.id" not in attrs
        assert "timestamp" not in attrs

    def test_redirect_chain_serialization(self) -> None:
        """Test serialization of redirect chain with different URLs."""
        row_dict = {
            "sentry.item_id": ProtoAttributeValue(val_str="check-789"),
            "sentry.project_id": ProtoAttributeValue(val_int=1),
            "guid": ProtoAttributeValue(val_str="check-789"),
            "sentry.trace_id": ProtoAttributeValue(val_str="b" * 32),
            "check_status": ProtoAttributeValue(val_str="success"),
            "http_status_code": ProtoAttributeValue(val_int=301),
            "request_url": ProtoAttributeValue(val_str="https://www.example.com"),
            "original_url": ProtoAttributeValue(val_str="https://example.com"),
            "actual_check_time_us": ProtoAttributeValue(val_int=1700000000000000),
            "check_duration_us": ProtoAttributeValue(val_int=300000),
            "region": ProtoAttributeValue(val_str="eu-west-1"),
            "request_sequence": ProtoAttributeValue(val_int=1),
        }

        result = _serialize_columnar_uptime_item(row_dict, self.project_slugs)

        assert result["description"] == "Uptime Check Request [success]"
        assert result["name"] == "https://www.example.com"
        assert result["additional_attributes"]["request_url"] == "https://www.example.com"
        assert result["additional_attributes"]["original_url"] == "https://example.com"
        assert result["additional_attributes"]["request_sequence"] == 1

    def test_null_and_missing_fields(self) -> None:
        """Test handling of null and missing optional fields."""
        row_dict = {
            "sentry.item_id": ProtoAttributeValue(val_str="check-null"),
            "sentry.project_id": ProtoAttributeValue(val_int=1),
            "guid": ProtoAttributeValue(val_str="check-null"),
            "sentry.trace_id": ProtoAttributeValue(val_str="c" * 32),
            "check_status": ProtoAttributeValue(val_str="failure"),
            "http_status_code": ProtoAttributeValue(is_null=True),
            "request_url": ProtoAttributeValue(val_str="https://test.com"),
            "actual_check_time_us": ProtoAttributeValue(val_int=1700000000000000),
            "dns_lookup_duration_us": ProtoAttributeValue(val_int=50000),
            "tcp_connection_duration_us": ProtoAttributeValue(is_null=True),
            "region": ProtoAttributeValue(val_str="us-east-1"),
        }

        result = _serialize_columnar_uptime_item(row_dict, self.project_slugs)

        assert result["duration"] == 0.0
        assert result["name"] == "https://test.com"
        assert result["description"] == "Uptime Check Request [failure]"
        attrs = result["additional_attributes"]
        assert "http_status_code" not in attrs
        assert "original_url" not in attrs
        assert attrs["dns_lookup_duration_us"] == 50000
        assert "tcp_connection_duration_us" not in attrs

    def test_region_name_mapping(self) -> None:
        """Test that region codes are properly mapped to region names."""
        test_cases = [
            ("us-east-1", "US East (N. Virginia)"),
            ("eu-west-1", "Europe (Ireland)"),
            ("nonexistent-region", "Unknown"),
        ]

        for region_code, expected_name in test_cases:
            row_dict = {
                "sentry.item_id": ProtoAttributeValue(val_str=f"check-{region_code}"),
                "sentry.project_id": ProtoAttributeValue(val_int=1),
                "guid": ProtoAttributeValue(val_str=f"check-{region_code}"),
                "sentry.trace_id": ProtoAttributeValue(val_str="a" * 32),
                "check_status": ProtoAttributeValue(val_str="success"),
                "request_url": ProtoAttributeValue(val_str="https://example.com"),
                "actual_check_time_us": ProtoAttributeValue(val_int=1700000000000000),
                "check_duration_us": ProtoAttributeValue(val_int=500000),
                "region": ProtoAttributeValue(val_str=region_code),
            }

            with override_settings(UPTIME_REGIONS=TEST_UPTIME_REGIONS):
                result = _serialize_columnar_uptime_item(row_dict, self.project_slugs)

            assert result["region_name"] == expected_name


class OrganizationEventsTraceEndpointTest(
    OrganizationEventsTraceEndpointBase, UptimeResultEAPTestCase
):
    url_name = "sentry-api-0-organization-trace"

    def assert_event(self, result: dict[str, Any], event_data: Event, message: str) -> None:
        assert result["transaction"] == event_data.transaction, message
        assert result["event_id"] == event_data.data["contexts"]["trace"]["span_id"], message
        assert result["start_timestamp"] == event_data.data["start_timestamp"], message
        assert result["project_slug"] == event_data.project.slug, message
        assert result["sdk_name"] == event_data.data["sdk"]["name"], message
        assert result["transaction_id"] == event_data.event_id, message

    def get_transaction_children(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        """Assumes that the test setup only gives each event 1 txn child"""
        children = []
        for child in event["children"]:
            if child["is_transaction"]:
                children.append(child)
            elif child["event_type"] == "span":
                children.extend(child["children"])
        return sorted(children, key=lambda event: event["description"])

    def assert_trace_data(self, root: dict[str, Any], gen2_no_children: bool = True) -> None:
        """see the setUp docstring for an idea of what the response structure looks like"""
        self.assert_event(root, self.root_event, "root")
        assert root["parent_span_id"] is None
        assert root["duration"] == 3000
        # 3 transactions, 2 child spans
        assert len(root["children"]) == 5
        transaction_children = self.get_transaction_children(root)
        assert len(transaction_children) == 3
        assert (
            root["measurements"]["measurements.lcp"]
            == self.root_event.data["measurements"]["lcp"]["value"]
        )
        assert (
            root["measurements"]["measurements.fcp"]
            == self.root_event.data["measurements"]["fcp"]["value"]
        )
        self.assert_performance_issues(root)

        for i, gen1 in enumerate(transaction_children):
            self.assert_event(gen1, self.gen1_events[i], f"gen1_{i}")
            assert gen1["parent_span_id"] == self.root_span_ids[i]
            assert gen1["duration"] == 2000
            assert len(gen1["children"]) == 1

            gen2 = self.get_transaction_children(gen1)[0]
            self.assert_event(gen2, self.gen2_events[i], f"gen2_{i}")
            assert gen2["parent_span_id"] == self.gen1_span_ids[i]
            assert gen2["duration"] == 1000

            # Only the first gen2 descendent has a child
            if i == 0:
                assert len(gen2["children"]) == 4
                gen3 = self.get_transaction_children(gen2)[0]
                self.assert_event(gen3, self.gen3_event, f"gen3_{i}")
                assert gen3["parent_span_id"] == self.gen2_span_id
                assert gen3["duration"] == 500
                assert len(gen3["children"]) == 0
            elif gen2_no_children:
                assert len(gen2["children"]) == 0

    def assert_performance_issues(self, root: dict[str, Any]) -> None:
        """Broken in the non-spans endpoint, but we're not maintaining that anymore"""

    def test_no_projects(self) -> None:
        user = self.create_user()
        org = self.create_organization(owner=user)
        self.login_as(user=user)

        url = reverse(
            self.url_name,
            kwargs={"organization_id_or_slug": org.slug, "trace_id": uuid4().hex},
        )

        response = self.client_get(url=url)

        assert response.status_code == 404, response.content

    def test_simple(self) -> None:
        self.load_trace()
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        self.assert_trace_data(data[0])

    @override_options(
        {
            "performance.traces.pagination.max-iterations": 30,
            "performance.traces.pagination.max-timeout": 15,
            "performance.traces.pagination.query-limit": 1,
        }
    )
    def test_pagination(self) -> None:
        """Test is identical to test_simple, but with the limit override, we'll need to make multiple requests to get
        all of the trace"""
        self.load_trace()
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        self.assert_trace_data(data[0])

    def test_ignore_project_param(self) -> None:
        self.load_trace()
        with self.feature(self.FEATURES):
            # The trace endpoint should ignore the project param
            response = self.client_get(
                data={"project": self.project.id, "timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        self.assert_trace_data(data[0])

    def test_with_browser_web_vitals(self) -> None:
        self.load_trace()
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content

        root = response.data[0]
        span = next(child for child in root["children"] if child["description"] == "GET gen1-0")
        assert span["browser_web_vital"] == {
            "browser.web_vital.lcp.value": 2807.335,
            "browser.web_vital.cls.value": 0.0382,
            "browser.web_vital.inp.value": 120.0,
            "browser.web_vital.ttfb.value": 450.0,
            "browser.web_vital.fcp.value": 2258.06,
        }
        assert "browser.web_vital.lcp.value" not in span["measurements"]

    def test_with_mobile_app_vitals(self) -> None:
        self.load_trace()
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content

        root = response.data[0]
        span = next(child for child in root["children"] if child["description"] == "GET gen1-0")
        assert span["mobile_app_vital"] == {
            "app.vitals.start.cold.value": 1600.0,
            "app.vitals.start.warm.value": 400.0,
            "app.vitals.ttid.value": 1200.0,
            "app.vitals.ttfd.value": 2400.0,
        }
        # TODO(mjq): This works around a chicken-and-egg problem where a Snuba
        # fix causes this value to change, but we can't merge it because
        # Sentry's assertion here would fail. Temporarily allow either value.
        # Current buggy value: 0.0
        # Fixed value after Snuba PR is merged: 1600.0
        # Once https://github.com/getsentry/snuba/pull/8217 is merged, this can
        # be updated to assert `== 1600.0` alone.
        assert span["measurements"]["measurements.app_start_cold"] in (0.0, 1600.0)

    def test_with_mobile_frames_rate_vitals(self) -> None:
        self.load_trace()
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content

        root = response.data[0]
        span = next(child for child in root["children"] if child["description"] == "GET gen1-0")
        assert span["measurements"]["measurements.frames_slow_rate"] == 0.0
        assert span["measurements"]["measurements.frames_frozen_rate"] == 0.0

    def test_with_errors_data(self) -> None:
        self.load_trace()
        _, start = self.get_start_end_from_day_ago(123)
        error_data = load_data(
            "javascript",
            timestamp=start,
        )
        error_data["contexts"]["trace"] = {
            "type": "trace",
            "trace_id": self.trace_id,
            "span_id": self.root_event.data["contexts"]["trace"]["span_id"],
        }
        error_data["tags"] = [["transaction", "/transaction/gen1-0"]]
        error = self.store_event(error_data, project_id=self.gen1_project.id)

        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        self.assert_trace_data(data[0])
        assert len(data[0]["errors"]) == 1
        error_event = data[0]["errors"][0]
        assert error_event is not None
        assert error_event["event_id"] == error.data["event_id"]
        assert error_event["project_slug"] == self.gen1_project.slug
        assert error_event["level"] == "error"
        assert error_event["issue_id"] == error.group_id
        assert error_event["start_timestamp"] == error_data["timestamp"]

    def test_with_missing_group(self) -> None:
        self.load_trace()
        _, start = self.get_start_end_from_day_ago(123)
        error_data = load_data(
            "javascript",
            timestamp=start,
        )
        error_data["contexts"]["trace"] = {
            "type": "trace",
            "trace_id": self.trace_id,
            "span_id": self.root_event.data["contexts"]["trace"]["span_id"],
        }
        error_data["tags"] = [["transaction", "/transaction/gen1-0"]]
        self.store_event(error_data, project_id=self.gen1_project.id)

        with self.feature(self.FEATURES):
            with mock.patch("sentry.snuba.trace.Group.objects.get", side_effect=Group.DoesNotExist):
                response = self.client_get(
                    data={"timestamp": self.day_ago},
                )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        self.assert_trace_data(data[0])
        assert len(data[0]["errors"]) == 0

    def test_with_errors_data_with_overlapping_span_id(self) -> None:
        self.load_trace()
        _, start = self.get_start_end_from_day_ago(123)
        error_data = load_data(
            "javascript",
            timestamp=start,
        )
        error_data["contexts"]["trace"] = {
            "type": "trace",
            "trace_id": self.trace_id,
            "span_id": self.root_event.data["contexts"]["trace"]["span_id"],
        }
        error_data["tags"] = [["transaction", "/transaction/gen1-0"]]
        error = self.store_event(error_data, project_id=self.gen1_project.id)
        error_2 = self.store_event(error_data, project_id=self.gen1_project.id)

        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        self.assert_trace_data(data[0])
        assert len(data[0]["errors"]) == 2
        error_event_1 = data[0]["errors"][0]
        error_event_2 = data[0]["errors"][1]
        assert error_event_1["event_id"] in [error.event_id, error_2.event_id]
        assert error_event_2["event_id"] in [error.event_id, error_2.event_id]
        assert error_event_1["event_id"] != error_event_2["event_id"]

    @mock.patch.object(Spans, "run_trace_query", return_value=[])
    def test_referrer_kept_when_client_supplies_valid_referrer(
        self, mock_run_trace_query: MagicMock
    ) -> None:
        with self.feature(self.FEATURES):
            response = self.client_get(data={"referrer": "api.trace-view.span-detail"})

        assert response.status_code == 200, response.content
        assert mock_run_trace_query.call_args.kwargs["referrer"] == "api.trace-view.span-detail"

    @mock.patch.object(Spans, "run_trace_query", return_value=[])
    def test_referrer_defaulted_when_client_supplies_server_only_referrer(
        self, mock_run_trace_query: MagicMock
    ) -> None:
        with self.feature(self.FEATURES):
            response = self.client_get(data={"referrer": "subscriptions_executor"})

        assert response.status_code == 200, response.content
        assert mock_run_trace_query.call_args.kwargs["referrer"] == "api.trace-view.get-events"

    @mock.patch("sentry.snuba.trace.metrics")
    def test_emits_metric_for_error_on_ok_span(self, mock_metrics: MagicMock) -> None:
        self.load_trace()
        _, start = self.get_start_end_from_day_ago(123)
        root_span_id = self.root_event.data["contexts"]["trace"]["span_id"]
        error_data = load_data(
            "javascript",
            timestamp=start,
        )
        error_data["contexts"]["trace"] = {
            "type": "trace",
            "trace_id": self.trace_id,
            "span_id": root_span_id,
        }
        error_data["tags"] = [["transaction", "/transaction/gen1-0"]]
        self.store_event(error_data, project_id=self.gen1_project.id)

        original_run_trace_query = Spans.run_trace_query

        def patched_run_trace_query(
            *,
            trace_id: str,
            params: SnubaParams,
            referrer: str,
            config: SearchResolverConfig,
            additional_attributes: list[str] | None = None,
        ) -> list[dict[str, Any]]:
            spans = original_run_trace_query(
                trace_id=trace_id,
                params=params,
                referrer=referrer,
                config=config,
                additional_attributes=additional_attributes,
            )
            for span in spans:
                if span["id"] == root_span_id:
                    span["span.status"] = "ok"
            return spans

        with (
            self.feature(self.FEATURES),
            mock.patch.object(Spans, "run_trace_query", side_effect=patched_run_trace_query),
        ):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content

        tags = [
            call.kwargs["tags"]
            for call in mock_metrics.incr.call_args_list
            if call.args[0] == "performance.trace.span_with_errors_ok_status"
        ]
        assert tags, "expected the span.status inconsistency metric to be emitted"
        # Project identifiers are unbounded and would explode the stored series count.
        for tag in tags:
            assert set(tag) == {"sdk_name", "sdk_version", "origin"}

    def test_with_performance_issues(self) -> None:
        self.load_trace()
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        self.assert_trace_data(data[0])
        for child in data[0]["children"]:
            if child["event_id"] == "0012001200120012":
                break
        assert len(child["occurrences"]) == 1
        error_event = child["occurrences"][0]
        assert error_event is not None
        assert error_event["event_id"] == self.root_event.event_id
        assert error_event["description"] == "File IO on Main Thread"
        assert error_event["project_slug"] == self.project.slug
        assert error_event["level"] == "info"

    def test_with_only_errors(self) -> None:
        start, _ = self.get_start_end_from_day_ago(1000)
        error_data = load_data(
            "javascript",
            timestamp=start,
        )
        error_data["contexts"]["trace"] = {
            "type": "trace",
            "trace_id": self.trace_id,
            "span_id": "a" * 16,
        }
        error_data["tags"] = [["transaction", "/transaction/gen1-0"]]
        error = self.store_event(error_data, project_id=self.project.id)

        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        assert data[0]["event_id"] == error.event_id

    def _store_linked_trace(self, links: str) -> tuple[dict[str, Any], dict[str, Any]]:
        start, _ = self.get_start_end_from_day_ago(1000)
        root = self.create_span(
            {
                "trace_id": self.trace_id,
                "is_segment": True,
                "description": "pageload /pricing",
                "sentry_tags": {"links": links},
            },
            start_ts=start,
        )
        child = self.create_span(
            {
                "trace_id": self.trace_id,
                "parent_span_id": root["span_id"],
                "segment_id": root["segment_id"],
                "is_segment": False,
            },
            start_ts=start,
        )
        self.store_spans([root, child])
        return root, child

    def _spans_by_id(self, items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        spans: dict[str, dict[str, Any]] = {}
        stack = list(items)
        while stack:
            item = stack.pop()
            if item.get("event_type") == "span":
                spans[item["event_id"]] = item
            stack.extend(item.get("children", []))
        return spans

    def test_with_links(self) -> None:
        root, child = self._store_linked_trace(
            '[{"trace_id":"d099bf9ad5a143cf8f83a98081d0ed3b","span_id":"8873a98879faf06d",'
            '"sampled":true,"attributes":{"sentry.link.type":"cache_origin"}}]'
        )
        with self.feature(self.FEATURES):
            response = self.client_get(data={"timestamp": self.day_ago, "include_links": "1"})
        assert response.status_code == 200, response.content

        spans = self._spans_by_id(response.data)
        assert spans[root["span_id"]]["links"] == [
            {
                "traceId": "d099bf9ad5a143cf8f83a98081d0ed3b",
                "itemId": "8873a98879faf06d",
                "sampled": True,
                "attributes": [
                    {"name": "sentry.link.type", "value": "cache_origin", "type": "str"}
                ],
            }
        ]
        assert "links" not in spans[child["span_id"]]
        assert "sentry.links" not in spans[root["span_id"]]["additional_attributes"]

    def test_links_are_opt_in(self) -> None:
        root, _ = self._store_linked_trace(
            '[{"trace_id":"d099bf9ad5a143cf8f83a98081d0ed3b","span_id":"8873a98879faf06d"}]'
        )
        with self.feature(self.FEATURES):
            response = self.client_get(data={"timestamp": self.day_ago})
        assert response.status_code == 200, response.content

        assert "links" not in self._spans_by_id(response.data)[root["span_id"]]

    def test_with_links_skips_malformed_links(self) -> None:
        root, _ = self._store_linked_trace(
            '[{"trace_id":"d099bf9ad5a143cf8f83a98081d0ed3b"},'
            '{"trace_id":null,"span_id":null},"not-a-link",'
            '{"trace_id":"d099bf9ad5a143cf8f83a98081d0ed3b","span_id":"8873a98879faf06d"}]'
        )
        with self.feature(self.FEATURES):
            response = self.client_get(data={"timestamp": self.day_ago, "include_links": "1"})
        assert response.status_code == 200, response.content

        assert self._spans_by_id(response.data)[root["span_id"]]["links"] == [
            {"traceId": "d099bf9ad5a143cf8f83a98081d0ed3b", "itemId": "8873a98879faf06d"}
        ]

    def test_links_attribute_stays_private(self) -> None:
        self._store_linked_trace("[]")
        for include_links in ("0", "1"):
            with self.feature(self.FEATURES):
                response = self.client_get(
                    data={
                        "timestamp": self.day_ago,
                        "include_links": include_links,
                        "additional_attributes": ["sentry.links"],
                    }
                )
            assert response.status_code == 400, response.content

    def test_with_additional_attributes(self) -> None:
        self.load_trace()
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={
                    "timestamp": self.day_ago,
                    "additional_attributes": [
                        "gen_ai.request.model",
                        "gen_ai.usage.total_tokens",
                    ],
                },
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1

        # The root span doesn't have any of the additional attributes, so
        # they stay absent instead of returning protobuf defaults ("" / 0)
        # that cannot be told apart from real zero values.
        assert "gen_ai.request.model" not in data[0]["additional_attributes"]
        assert "gen_ai.usage.total_tokens" not in data[0]["additional_attributes"]

        assert data[0]["children"][0]["additional_attributes"]["gen_ai.request.model"] == "gpt-4o"
        assert data[0]["children"][0]["additional_attributes"]["gen_ai.usage.total_tokens"] == 100

    def test_with_span_description_in_additional_attrs(self) -> None:
        self.load_trace()
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={
                    "timestamp": self.day_ago,
                    "additional_attributes": [
                        "span.description",
                    ],
                },
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1

        assert data[0]["additional_attributes"]["span.description"] == "root"

        assert data[0]["children"][0]["additional_attributes"]["span.description"] == "GET gen1-0"

    def test_with_target_error(self) -> None:
        start, _ = self.get_start_end_from_day_ago(1000)
        error_data = load_data(
            "javascript",
            timestamp=start,
        )
        error_data["contexts"]["trace"] = {
            "type": "trace",
            "trace_id": self.trace_id,
            "span_id": "a" * 16,
        }
        error_data["tags"] = [["transaction", "/transaction/gen1-0"]]
        error = self.store_event(error_data, project_id=self.project.id)
        for _ in range(5):
            self.store_event(error_data, project_id=self.project.id)

        with mock.patch("sentry.snuba.trace.ERROR_LIMIT", 1):
            with self.feature(self.FEATURES):
                response = self.client_get(
                    data={"timestamp": self.day_ago, "errorId": error.event_id},
                )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        assert data[0]["event_id"] == error.event_id

    def test_with_invalid_error_id(self) -> None:
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago, "errorId": ",blah blah,"},
            )

        assert response.status_code == 400, response.content

    def test_with_date_outside_retention(self) -> None:
        with self.options({"system.event-retention-days": 10}):
            with self.feature(self.FEATURES):
                response = self.client_get(
                    data={"timestamp": before_now(days=120)},
                )

        assert response.status_code == 400, response.content

    def test_orphan_trace(self) -> None:
        self.load_trace()
        orphan_event = self.create_event(
            trace_id=self.trace_id,
            transaction="/transaction/orphan",
            spans=[],
            project_id=self.project.id,
            # Random span id so there's no parent
            parent_span_id=uuid4().hex[:16],
            milliseconds=500,
        )
        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )
        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 2
        if len(data[0]["children"]) == 0:
            orphan = data[0]
        else:
            orphan = data[1]
        self.assert_event(orphan, orphan_event, "orphan")

    def _find_uptime_checks(self, data: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Helper to find all uptime checks in the response data"""
        uptime_checks = []
        for item in data:
            if item.get("event_type") == "uptime_check":
                uptime_checks.append(item)
        return uptime_checks

    def _create_uptime_result_with_original_url(
        self, original_url: str | None = None, **kwargs: Unpack[UptimeResultKwargs]
    ) -> TraceItem:
        """Helper to create uptime result with original_url attribute"""
        if original_url is None:
            request_url = kwargs.get("request_url", "https://example.com")
            assert isinstance(request_url, str)
            original_url = request_url
        kwargs.setdefault("request_body_size_bytes", None)
        kwargs.setdefault("response_body_size_bytes", None)
        return self.create_eap_uptime_result(original_url=original_url, **kwargs)

    def assert_expected_results(
        self,
        response_data: list[dict[str, Any]],
        input_trace_items: Sequence[TraceItem],
        expected_children_ids: list[str] | None = None,
    ) -> None:
        """Assert that API response matches expected results from input trace items."""
        uptime_checks = [item for item in response_data if item.get("event_type") == "uptime_check"]

        def sort_key(item: dict[str, Any] | TraceItem) -> tuple[str, int]:
            if isinstance(item, TraceItem):
                guid = item.attributes.get("guid", AnyValue(string_value=""))
                assert isinstance(guid, AnyValue)
                seq = item.attributes.get("request_sequence", AnyValue(int_value=0))
                assert isinstance(seq, AnyValue)
                return guid.string_value, seq.int_value
            return (
                item.get("additional_attributes", {}).get("guid", ""),
                item.get("additional_attributes", {}).get("request_sequence", 0),
            )

        sorted_items = sorted(input_trace_items, key=sort_key)
        uptime_checks.sort(key=lambda s: sort_key(s))

        for i, (actual, expected_item) in enumerate(zip(uptime_checks, sorted_items)):
            expected = self._trace_item_to_api_span(expected_item)
            actual_without_children = {k: v for k, v in actual.items() if k != "children"}
            expected_without_children = {k: v for k, v in expected.items() if k != "children"}
            assert actual_without_children == expected_without_children, (
                f"Span {i} differs (excluding children)"
            )

        if expected_children_ids:
            final_span = max(
                uptime_checks,
                key=lambda s: s.get("additional_attributes", {}).get("request_sequence", -1),
            )
            actual_children = final_span.get("children", [])
            assert len(actual_children) == len(expected_children_ids), (
                f"Expected {len(expected_children_ids)} children, got {len(actual_children)}"
            )

            actual_child_txns = {child.get("transaction") for child in actual_children}
            for expected_id in expected_children_ids:
                assert expected_id in actual_child_txns, (
                    f"Expected '{expected_id}' transaction in children"
                )

    def _trace_item_to_api_span(
        self, trace_item: TraceItem, children: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Convert a TraceItem to the exact format returned by the API."""
        attrs = trace_item.attributes
        row_dict = {}
        for attr_name, attr_value in attrs.items():
            if attr_value.HasField("string_value"):
                row_dict[attr_name] = ProtoAttributeValue(val_str=attr_value.string_value)
            elif attr_value.HasField("int_value"):
                row_dict[attr_name] = ProtoAttributeValue(val_int=attr_value.int_value)
            elif attr_value.HasField("double_value"):
                row_dict[attr_name] = ProtoAttributeValue(val_double=attr_value.double_value)
            elif attr_value.HasField("bool_value"):
                row_dict[attr_name] = ProtoAttributeValue(val_bool=attr_value.bool_value)

        row_dict["sentry.item_id"] = ProtoAttributeValue(val_str=trace_item.item_id.hex())
        row_dict["sentry.project_id"] = ProtoAttributeValue(val_int=trace_item.project_id)
        row_dict["sentry.organization_id"] = ProtoAttributeValue(val_int=trace_item.organization_id)
        row_dict["sentry.trace_id"] = ProtoAttributeValue(val_str=trace_item.trace_id)
        row_dict["sentry.timestamp"] = ProtoAttributeValue(
            val_double=trace_item.timestamp.ToSeconds()
        )
        row_dict["sentry.item_type"] = ProtoAttributeValue(val_int=trace_item.item_type)
        project_slugs = {trace_item.project_id: self.project.slug}
        span = _serialize_columnar_uptime_item(row_dict, project_slugs)

        if children:
            span["children"] = children

        return span

    def test_with_uptime_results(self) -> None:
        """Test that uptime results are included when include_uptime=1"""
        self.load_trace()

        features = self.FEATURES
        redirect_result = self._create_uptime_result_with_original_url(
            organization=self.organization,
            project=self.project,
            trace_id=self.trace_id,
            guid="check-123",
            subscription_id="sub-456",
            check_status="success",
            http_status_code=301,
            request_sequence=0,
            request_url="https://example.com",
            scheduled_check_time=self.day_ago,
            check_duration_us=300000,
        )
        final_result = self._create_uptime_result_with_original_url(
            organization=self.organization,
            project=self.project,
            trace_id=self.trace_id,
            guid="check-123",
            subscription_id="sub-456",
            check_status="success",
            http_status_code=200,
            request_sequence=1,
            request_url="https://www.example.com",
            original_url="https://example.com",
            scheduled_check_time=self.day_ago,
            check_duration_us=500000,
        )

        self.store_eap_items([redirect_result, final_result])

        with self.feature(features):
            response = self.client_get(
                data={"timestamp": self.day_ago, "include_uptime": "1"},
            )

        assert response.status_code == 200, response.content
        data = response.data

        self.assert_expected_results(
            data, [redirect_result, final_result], expected_children_ids=["root"]
        )

    def test_without_uptime_results(self) -> None:
        """Test that uptime results are not queried when include_uptime is not set"""
        self.load_trace()
        uptime_result = self._create_uptime_result_with_original_url(
            organization=self.organization,
            project=self.project,
            trace_id=self.trace_id,
            guid="check-456",
            subscription_id="sub-789",
            check_status="success",
            http_status_code=200,
            request_sequence=0,
            request_url="https://test.com",
            scheduled_check_time=self.day_ago,
        )

        self.store_eap_items([uptime_result])

        with self.feature(self.FEATURES):
            response = self.client_get(
                data={"timestamp": self.day_ago},
            )

        assert response.status_code == 200, response.content
        data = response.data
        assert len(data) == 1
        self.assert_trace_data(data[0])

        uptime_checks = self._find_uptime_checks(data)
        assert len(uptime_checks) == 0

    def test_uptime_root_tree_with_orphaned_spans(self) -> None:
        """Test that orphaned spans are parented to the final uptime request"""
        self.load_trace()

        self.create_event(
            trace_id=self.trace_id,
            transaction="/transaction/orphan",
            spans=[],
            project_id=self.project.id,
            parent_span_id=uuid4().hex[:16],
            milliseconds=500,
        )
        redirect_result = self._create_uptime_result_with_original_url(
            organization=self.organization,
            project=self.project,
            trace_id=self.trace_id,
            guid="check-123",
            check_status="success",
            http_status_code=301,
            request_sequence=0,
            request_url="https://example.com",
            scheduled_check_time=self.day_ago,
            check_duration_us=300000,
        )

        final_result = self._create_uptime_result_with_original_url(
            organization=self.organization,
            project=self.project,
            trace_id=self.trace_id,
            guid="check-123",
            check_status="success",
            http_status_code=200,
            request_sequence=1,
            request_url="https://www.example.com",
            scheduled_check_time=self.day_ago,
        )

        features = self.FEATURES

        self.store_eap_items([redirect_result, final_result])

        with self.feature(features):
            response = self.client_get(
                data={"timestamp": self.day_ago, "include_uptime": "1"},
            )

        assert response.status_code == 200, response.content
        data = response.data

        self.assert_expected_results(
            data,
            [redirect_result, final_result],
            expected_children_ids=["root", "/transaction/orphan"],
        )

    def test_uptime_root_tree_without_orphans(self) -> None:
        """Test uptime results when there are no orphaned spans"""
        self.load_trace()

        uptime_result = self._create_uptime_result_with_original_url(
            organization=self.organization,
            project=self.project,
            trace_id=self.trace_id,
            guid="check-456",
            check_status="success",
            http_status_code=200,
            request_sequence=0,
            request_url="https://test.com",
            scheduled_check_time=self.day_ago,
            check_duration_us=200000,
        )

        features = self.FEATURES

        self.store_eap_items([uptime_result])

        with self.feature(features):
            response = self.client_get(
                data={"timestamp": self.day_ago, "include_uptime": "1"},
            )

        assert response.status_code == 200, response.content
        data = response.data

        self.assert_expected_results(data, [uptime_result], expected_children_ids=["root"])

    def test_uptime_occurrences(self) -> None:
        """Test that uptime occurrences are included in the response"""
        self.load_trace()

        check_id = "check-occur-1"
        uptime_result = self._create_uptime_result_with_original_url(
            organization=self.organization,
            project=self.project,
            trace_id=self.trace_id,
            guid=check_id,
            check_id=check_id,
            subscription_id="sub-occur-1",
            check_status="failure",
            http_status_code=500,
            request_sequence=0,
            request_url="https://test.com",
            scheduled_check_time=self.day_ago,
            check_duration_us=200000,
        )
        self.store_eap_items([uptime_result])

        occurrence = IssueOccurrence(
            id=uuid4().hex,
            resource_id=None,
            project_id=self.project.id,
            event_id=self.root_event.event_id,
            fingerprint=[uuid4().hex],
            type=UptimeDomainCheckFailure,
            issue_title="Downtime detected for https://test.com",
            subtitle="Your monitored domain is down",
            evidence_display=[],
            evidence_data={"check_id": check_id},
            culprit="",
            detection_time=timezone.now(),
            level="error",
        )
        _, group_info = save_issue_occurrence(occurrence.to_dict(), self.root_event)
        assert group_info is not None

        with self.feature(self.FEATURES):
            response = self.client_get(data={"timestamp": self.day_ago, "include_uptime": "1"})

        assert response.status_code == 200, response.content
        data = response.data

        uptime_checks = self._find_uptime_checks(data)
        assert len(uptime_checks) == 1

        occurrences = uptime_checks[0]["occurrences"]
        assert len(occurrences) == 1
        occurrence = occurrences[0]
        assert occurrence["transaction"] == "uptime.check"
        assert occurrence["level"] == "error"

    def _count_occurrences_by_type(self, data: list[dict[str, Any]]) -> tuple[int, dict[int, int]]:
        """Count occurrences from trace children, grouped by issue type."""
        counts: dict[int, int] = {}
        for child in data[0].get("children", []):
            for o in child.get("occurrences", []):
                issue_type = o.get("issue_type")
                counts[issue_type] = counts.get(issue_type, 0) + 1
        return sum(counts.values()), counts

    def test_trace_filters_unreleased_issue_types(self) -> None:
        """Test that unreleased issue types are filtered from trace results"""
        self.load_trace()  # load_trace() creates both FileIO and SlowDB issues

        file_io_visible_flag = PerformanceFileIOMainThreadGroupType.build_visible_feature_name()[0]
        file_io_type = PerformanceFileIOMainThreadGroupType.type_id
        slow_db_type = PerformanceSlowDBQueryGroupType.type_id

        # Mock FileIO as unreleased
        with mock.patch.object(PerformanceFileIOMainThreadGroupType, "released", False):
            # Without feature flag - FileIO should be filtered out
            with self.feature({**{f: True for f in self.FEATURES}, file_io_visible_flag: False}):
                response = self.client_get(data={"timestamp": self.day_ago})

            assert response.status_code == 200, response.content
            assert len(response.data) == 1
            total, counts = self._count_occurrences_by_type(response.data)
            assert total == 1
            assert counts.get(file_io_type, 0) == 0
            assert counts.get(slow_db_type, 0) == 1

            # With feature flag - FileIO should appear
            with self.feature({**{f: True for f in self.FEATURES}, file_io_visible_flag: True}):
                response = self.client_get(data={"timestamp": self.day_ago})

            assert response.status_code == 200, response.content
            assert len(response.data) == 1
            total, counts = self._count_occurrences_by_type(response.data)
            assert total == 2
            assert counts.get(file_io_type, 0) == 1
            assert counts.get(slow_db_type, 0) == 1


class TestTracingErrorsQueryEAP(TestCase, SnubaTestCase, OccurrenceTestCase):
    def setUp(self) -> None:
        super().setUp()
        now = datetime.now()
        self.start = now - timedelta(hours=1)
        self.end = now + timedelta(hours=1)
        self.trace_id = uuid4().hex

    def test_transforms_eap_results_to_legacy_format(self) -> None:
        group = self.create_group(project=self.project)
        event_id = uuid4().hex

        self.store_eap_items(
            [
                self.create_eap_occurrence(
                    group_id=group.id,
                    trace_id=self.trace_id,
                    event_id=event_id,
                    title="test error",
                    level="error",
                    transaction="/api/test",
                ),
            ]
        )

        snuba_params = SnubaParams(
            start=self.start,
            end=self.end,
            organization=self.organization,
            projects=[self.project],
        )

        results = _run_errors_query_eap(
            snuba_params=snuba_params,
            trace_id=self.trace_id,
            referrer="test.trace.errors_eap",
        )

        assert len(results) == 1
        row = results[0]
        # Verify legacy field names are present
        assert row["id"] == event_id
        assert row["project.id"] is not None
        assert row["project.name"] is not None
        assert row["timestamp"] is not None
        assert row["timestamp_ms"] is not None
        assert "trace.span" in row
        assert row["transaction"] == "/api/test"
        assert row["issue"] == group.id
        assert row["issue.id"] == group.id
        assert row["title"] == "test error"
        assert "message" in row
        assert row["tags[level]"] == "error"
        assert row["event_type"] == "error"

    def test_excludes_issue_platform_occurrences(self) -> None:
        group_error = self.create_group(project=self.project)
        group_perf = self.create_group(project=self.project)

        self.store_eap_items(
            [
                self.create_eap_occurrence(
                    group_id=group_error.id,
                    trace_id=self.trace_id,
                ),
                self.create_eap_occurrence(
                    group_id=group_error.id,
                    trace_id=self.trace_id,
                ),
                self.create_eap_occurrence(
                    group_id=group_error.id,
                    trace_id=uuid4().hex,
                ),
                self.create_eap_occurrence(
                    group_id=group_perf.id,
                    trace_id=self.trace_id,
                    issue_occurrence_id=uuid4().hex,
                ),
            ]
        )

        snuba_params = SnubaParams(
            start=self.start,
            end=self.end,
            organization=self.organization,
            projects=[self.project],
        )

        results = _run_errors_query_eap(
            snuba_params=snuba_params,
            trace_id=self.trace_id,
            referrer="test.trace.errors_eap",
        )

        assert len(results) == 2
        assert results[0]["issue"] == group_error.id

    def test_error_id_bias(self) -> None:
        group = self.create_group(project=self.project)
        event_id_1 = uuid4().hex
        event_id_2 = uuid4().hex
        event_id_3 = uuid4().hex

        self.store_eap_items(
            [
                self.create_eap_occurrence(
                    group_id=group.id,
                    trace_id=self.trace_id,
                    event_id=event_id_1,
                ),
                self.create_eap_occurrence(
                    group_id=group.id,
                    trace_id=self.trace_id,
                    event_id=event_id_2,
                ),
                self.create_eap_occurrence(
                    group_id=group.id,
                    trace_id=self.trace_id,
                    event_id=event_id_3,
                ),
            ]
        )

        snuba_params = SnubaParams(
            start=self.start,
            end=self.end,
            organization=self.organization,
            projects=[self.project],
        )

        results = _run_errors_query_eap(
            snuba_params=snuba_params,
            trace_id=self.trace_id,
            referrer="test.trace.errors_eap",
            error_id=event_id_3,
        )

        assert len(results) == 3
        assert results[0]["id"] == event_id_3
