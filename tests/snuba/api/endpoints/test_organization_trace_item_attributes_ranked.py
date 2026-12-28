from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.urls import reverse
from rest_framework.response import Response
from sentry_protos.snuba.v1.endpoint_trace_item_attributes_pb2 import (
    TraceItemAttributeNamesResponse,
)
from sentry_protos.snuba.v1.endpoint_trace_item_stats_pb2 import TraceItemStatsResponse
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey

from sentry.api.endpoints.organization_trace_item_attributes_ranked import (
    STATS_MAX_BUCKETS,
    get_attribute_names_window,
    get_rankable_public_alias,
)
from sentry.search.eap.constants import EAP_FULL_FIDELITY_QUERY_DAYS
from sentry.testutils.cases import APITransactionTestCase, SnubaTestCase, SpanTestCase
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.utils import snuba_rpc


class OrganizationTraceItemsAttributesRankedEndpointTest(
    APITransactionTestCase,
    SnubaTestCase,
    SpanTestCase,
):
    view = "sentry-api-0-organization-trace-item-attributes-ranked"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.ten_mins_ago = before_now(minutes=10)
        self.ten_mins_ago_iso = self.ten_mins_ago.replace(microsecond=0).isoformat()

    def do_request(
        self,
        query: dict[str, Any] | None = None,
        features: list[str] | None = None,
    ) -> Response:
        if features is None:
            features = []

        if query and "type" not in query.keys():
            query["type"] = "string"

        if query:
            query.setdefault("sampling", "HIGHEST_ACCURACY")

        with self.feature(features):
            response: Response = self.client.get(
                reverse(
                    self.view,
                    kwargs={"organization_id_or_slug": self.organization.slug},
                ),
                query,
                format="json",
            )

            return response

    def _store_span(
        self,
        description: str | None = None,
        tags: dict[str, str] | None = None,
        duration: int | None = None,
        status: str | None = None,
    ) -> None:
        if tags is None:
            tags = {"foo": "bar"}

        if status is not None:
            tags["status"] = status

        self.store_span(
            self.create_span(
                {
                    "description": description or "foo",
                    "sentry_tags": tags,
                    "measurements": {"client_sample_rate": {"value": 0.5}},
                },
                start_ts=self.ten_mins_ago,
                duration=duration or 1000,
            ),
        )

    def test_no_project(self) -> None:
        response = self.do_request()
        assert response.status_code == 200, response.data
        assert response.data == {"rankedAttributes": []}

    def test_invalid_query_returns_400(self) -> None:
        response = self.do_request(
            query={
                "query_1": "trace:nope",
                "query_2": "span.op:db",
                "project": self.project.id,
            }
        )
        assert response.status_code == 400, response.data

    def test_unmatched_parentheses_on_percentile_query_returns_400(self) -> None:
        response = self.do_request(
            query={
                "query_1": "((span.op:db",
                "query_2": "span.op:db",
                "function": "p95(span.duration)",
                "above": "1",
                "project": self.project.id,
            }
        )
        assert response.status_code == 400, response.data

    def test_invalid_function_returns_400(self) -> None:
        response = self.do_request(
            query={
                "query_1": "span.op:db",
                "query_2": "",
                "function": "not_a_function",
                "project": self.project.id,
            }
        )
        assert response.status_code == 400, response.data

    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_distribution_values(self, mock_compare_distributions: MagicMock) -> None:
        mock_compare_distributions.return_value = {
            "results": [
                ("sentry.device", 0.8),
                ("browser", 0.6),
            ]
        }

        tags = [
            ({"browser": "chrome", "device": "desktop"}, 500),
            ({"browser": "chrome", "device": "mobile"}, 100),
            ({"browser": "chrome", "device": "mobile"}, 100),
            ({"browser": "chrome", "device": "desktop"}, 100),
            ({"browser": "safari", "device": "mobile"}, 100),
            ({"browser": "chrome", "device": "desktop"}, 500),
            ({"browser": "edge", "device": "desktop"}, 500),
        ]

        for tag, duration in tags:
            self._store_span(tags=tag, duration=duration)

        response = self.do_request(query={"query_1": "span.duration:<=100"})
        assert response.status_code == 200, response.data
        assert response.data["cohort1Total"] == 4
        assert response.data["cohort2Total"] == 3

        # Verify filtering: no attributes should start with "tags[" or "sentry." (except sentry.normalized_description)
        for attr in response.data["rankedAttributes"]:
            assert not attr["attributeName"].startswith("tags[")
            assert not (
                attr["attributeName"].startswith("sentry.")
                and attr["attributeName"] != "sentry.normalized_description"
            )

        assert mock_compare_distributions.called
        call_args = mock_compare_distributions.call_args
        assert "baseline" in call_args.kwargs
        assert "outliers" in call_args.kwargs
        assert "total_outliers" in call_args.kwargs
        assert "total_baseline" in call_args.kwargs
        assert "config" in call_args.kwargs
        assert "meta" in call_args.kwargs

    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_function_with_multiple_arguments(self, mock_compare_distributions: MagicMock) -> None:
        """Test that functions with multiple arguments work but skip suspect cohort segmentation."""
        mock_compare_distributions.return_value = {
            "results": [
                ("sentry.device", 0.8),
                ("browser", 0.6),
            ]
        }

        tags = [
            ({"browser": "chrome", "device": "desktop"}, 500),
            ({"browser": "chrome", "device": "mobile"}, 100),
        ]

        for tag, duration in tags:
            self._store_span(tags=tag, duration=duration)

        # Use a function with multiple arguments (e.g., coalesce)
        response = self.do_request(
            query={
                "function": "coalesce(span.duration, span.self_time)",
                "query_1": "span.duration:<=100",
                "query_2": "span.duration:>100",
            }
        )

        # Should succeed (not return 400 error)
        assert response.status_code == 200, response.data

        assert "cohort1Total" in response.data
        assert "cohort2Total" in response.data

        # Should have ranking info but no function value since segmentation was skipped
        assert "rankingInfo" in response.data
        assert response.data["rankingInfo"]["function"] == "coalesce(span.duration, span.self_time)"
        assert response.data["rankingInfo"]["value"] == "N/A"  # No segmentation performed

        # Should still return ranked attributes based on the queries
        assert "rankedAttributes" in response.data

    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_baseline_distribution_includes_baseline_only_buckets(
        self, mock_compare_distributions: MagicMock
    ) -> None:
        """Test that buckets existing only in baseline (not in suspect) are included in scoring.

        This specifically tests the fix for the bug where attribute values that exist
        in all spans but NOT in the suspect cohort were missing from the baseline
        distribution passed to scoring algorithms.
        """
        # Capture what's passed to compare_distributions
        captured_baseline: list[tuple[str, str, float]] | None = None

        def capture_compare(*args: object, **kwargs: object) -> dict[str, list[tuple[str, float]]]:
            nonlocal captured_baseline
            baseline = kwargs.get("baseline")
            assert isinstance(baseline, list)
            captured_baseline = baseline
            return {"results": [("sentry.browser", 0.9), ("sentry.device", 0.7)]}

        mock_compare_distributions.side_effect = capture_compare

        tags = [
            # Suspect spans (duration <= 100): only chrome and safari
            ({"browser": "chrome", "device": "mobile"}, 100),
            ({"browser": "safari", "device": "mobile"}, 100),
            ({"browser": "chrome", "device": "desktop"}, 100),
            # Baseline spans (duration > 100): chrome, safari, AND edge
            ({"browser": "chrome", "device": "desktop"}, 500),
            ({"browser": "safari", "device": "desktop"}, 500),
            ({"browser": "edge", "device": "desktop"}, 500),  # Only in baseline!
            ({"browser": "edge", "device": "tablet"}, 600),  # Only in baseline!
        ]

        for tag, duration in tags:
            self._store_span(tags=tag, duration=duration)

        response = self.do_request(query={"query_1": "span.duration:<=100", "query_2": ""})

        assert response.status_code == 200, response.data

        # Convert baseline list to dict for easier verification
        baseline_dict: dict[str, dict[str, float]] = {}
        assert captured_baseline is not None
        for attr_name, label, value in captured_baseline:
            if attr_name not in baseline_dict:
                baseline_dict[attr_name] = {}
            baseline_dict[attr_name][label] = value

        # Verify that "edge" browser exists in the baseline distribution sent to scoring
        # This is the key test: edge exists in all spans but NOT in suspect spans
        # Note: Internal attribute name is "sentry.browser"
        assert "sentry.browser" in baseline_dict, (
            "sentry.browser attribute should be in baseline distribution"
        )
        assert "edge" in baseline_dict["sentry.browser"], (
            "edge browser should be in baseline (it exists in all spans but not in suspect)"
        )
        assert baseline_dict["sentry.browser"]["edge"] > 0, (
            "edge count should be positive in baseline"
        )

        # Also verify edge appears in the response (public name is "browser")
        browser_attr = next(
            (a for a in response.data["rankedAttributes"] if a["attributeName"] == "browser"),
            None,
        )
        assert browser_attr is not None, "browser attribute should be in response"
        edge_bucket = next((b for b in browser_attr["cohort2"] if b["label"] == "edge"), None)
        assert edge_bucket is not None, "edge browser should be in response cohort2 (baseline)"
        assert edge_bucket["value"] > 0, "edge count should be positive in response"

        # sentry.device has no public alias, so the response would never show it
        assert "sentry.device" not in baseline_dict

    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_filters_out_internal_and_private_attributes(
        self, mock_compare_distributions: MagicMock
    ) -> None:
        """Test that internal/private attributes and certain public aliases are filtered from the response.

        The endpoint filters:
        - Public aliases starting with "tags["
        - Public aliases starting with "sentry." (EXCEPT sentry.normalized_description)
        - Internal attributes (sentry._internal.*, __sentry_internal*)
        - Meta attributes (containing sentry._meta)
        - Private attributes (marked with private=True in definitions)
        """
        # Mock the scoring algorithm to return arbitrary scores
        # The actual attributes will come from real span data
        mock_compare_distributions.return_value = {"results": []}

        # Store spans with tags to generate attribute data
        self._store_span(tags={"custom_tag": "value1", "browser": "chrome"}, duration=100)
        self._store_span(tags={"custom_tag": "value2", "browser": "firefox"}, duration=200)

        response = self.do_request(query={"query_1": "span.duration:<=150", "query_2": ""})

        assert response.status_code == 200, response.data

        # Verify filtering: all returned attributes must NOT have these prefixes/patterns
        for attr in response.data["rankedAttributes"]:
            attr_name = attr["attributeName"]
            # Public alias filtering
            assert not attr_name.startswith("tags["), (
                f"Attribute '{attr_name}' should be filtered (starts with tags[)"
            )
            assert not (
                attr_name.startswith("sentry.") and attr_name != "sentry.normalized_description"
            ), (
                f"Attribute '{attr_name}' should be filtered (starts with sentry.* but is not sentry.normalized_description)"
            )

            # Internal/private attribute filtering
            assert not attr_name.startswith("sentry._internal."), (
                f"Attribute '{attr_name}' should be filtered (internal attribute with sentry._internal. prefix)"
            )
            assert not attr_name.startswith("__sentry_internal"), (
                f"Attribute '{attr_name}' should be filtered (internal attribute with __sentry_internal prefix)"
            )
            assert "sentry._meta" not in attr_name, (
                f"Attribute '{attr_name}' should be filtered (meta attribute)"
            )

    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    @patch(
        "sentry.api.endpoints.organization_trace_item_attributes_ranked.translate_internal_to_public_alias"
    )
    def test_includes_user_defined_attributes_when_translate_returns_none(
        self, mock_translate: MagicMock, mock_compare_distributions: MagicMock
    ) -> None:
        """Test that user-defined attributes are included when translate_internal_to_public_alias returns None.

        When translate_internal_to_public_alias returns (None, None, None), it indicates a user-defined
        attribute that should be kept as-is and included in the response (unless it starts with forbidden prefixes).
        """

        # Mock translate function to return None for user-defined attributes
        def mock_translate_func(attr: str, *_: object) -> tuple[str | None, str | None, str | None]:
            if attr == "custom_user_attr":
                return (None, None, None)  # User-defined attribute
            elif attr == "tags[filtered_tag]":
                return (None, None, None)  # Should be filtered due to tags[ prefix
            else:
                return (attr, None, None)  # Regular attributes

        mock_translate.side_effect = mock_translate_func

        # Mock compare_distributions to return our test attributes (now the primary scoring)
        mock_compare_distributions.return_value = {
            "results": [
                ("custom_user_attr", 0.9),
                ("tags[filtered_tag]", 0.8),
                ("regular_attr", 0.7),
            ]
        }

        # Store spans to generate some data
        self._store_span(tags={"browser": "chrome"}, duration=100)
        self._store_span(tags={"browser": "firefox"}, duration=200)

        response = self.do_request(query={"query_1": "span.duration:<=150", "query_2": ""})

        assert response.status_code == 200, response.data

        # Extract attribute names from response
        returned_attrs = [attr["attributeName"] for attr in response.data["rankedAttributes"]]

        # User-defined attribute should be included with original name
        assert "custom_user_attr" in returned_attrs, (
            "User-defined attributes should be included when translate returns None"
        )

        # Filtered attribute should NOT be included even if translate returns None
        assert "tags[filtered_tag]" not in returned_attrs, (
            "Attributes with forbidden prefixes should be filtered even when translate returns None"
        )

        # Regular attribute should be included
        assert "regular_attr" in returned_attrs, "Regular attributes should be included"

    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_empty_baseline_returns_empty_response(
        self, mock_compare_distributions: MagicMock
    ) -> None:
        """Test that when total_baseline <= 0, the endpoint returns empty rankedAttributes without calling Seer.

        This happens when the outlier cohort (query_1) matches all or more spans than the baseline (query_2),
        resulting in total_baseline = total_spans - total_outliers <= 0.
        """
        # Store spans where ALL spans match both queries
        tags = [
            ({"browser": "chrome"}, 100),
            ({"browser": "firefox"}, 50),
            ({"browser": "safari"}, 75),
        ]

        for tag, duration in tags:
            self._store_span(tags=tag, duration=duration)

        # query_1 and query_2 match the same spans, so total_baseline = 0
        response = self.do_request(
            query={
                "query_1": "span.duration:<=100",  # Matches all spans
                "query_2": "",  # Also matches all spans
            }
        )

        assert response.status_code == 200, response.data

        # Should return full response structure with empty rankedAttributes
        assert response.data["rankedAttributes"] == []
        assert "rankingInfo" in response.data
        assert response.data["rankingInfo"]["function"] == "count(span.duration)"
        assert response.data["cohort1Total"] == 3  # All spans are in cohort1
        assert response.data["cohort2Total"] == 0  # No baseline spans

        # compare_distributions should NOT be called when baseline is empty
        mock_compare_distributions.assert_not_called()

    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_empty_suspect_cohort_returns_empty_response(
        self, mock_compare_distributions: MagicMock
    ) -> None:
        self._store_span(tags={"browser": "chrome", "user": "user1"}, duration=50)
        self._store_span(tags={"browser": "firefox", "user": "user2"}, duration=200)

        # The aggregate filter drops the suspect total to 0 while its distribution buckets
        # are still populated.
        response = self.do_request(
            query={
                "query_1": "span.duration:<=100 count_unique(user):>1",
                "query_2": "count_unique(user):>1",
            }
        )

        assert response.status_code == 200, response.data
        assert response.data["rankedAttributes"] == []
        assert response.data["cohort1Total"] == 0
        assert response.data["cohort2Total"] == 2
        mock_compare_distributions.assert_not_called()

    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_failure_rate_filters_to_failed_spans_only(
        self, mock_compare_distributions: MagicMock
    ) -> None:
        """Test that failure_rate() and failure_count() filter the selected cohort to failed spans.

        When failure_rate() or failure_count() is selected, the endpoint should:
        - Filter the selected cohort (cohort1) to only include failed spans
        - Keep the baseline (cohort2) as all other spans for meaningful comparison
        Sentry treats spans with status other than "ok", "cancelled", and "unknown" as failures.
        """
        mock_compare_distributions.return_value = {
            "results": [
                ("sentry.browser", 0.8),
            ]
        }

        # Store spans with various statuses:
        # - "ok", "cancelled", "unknown" are NOT failures
        # - "internal_error", "invalid_argument" ARE failures
        spans_data = [
            # Failed spans (short duration - will be in selected region)
            ({"browser": "chrome"}, 100, "internal_error"),
            ({"browser": "chrome"}, 100, "invalid_argument"),
            ({"browser": "safari"}, 100, "internal_error"),
            # Non-failed spans (short duration - would be in selected region if not filtered)
            ({"browser": "firefox"}, 100, "ok"),
            ({"browser": "edge"}, 100, "cancelled"),
            ({"browser": "opera"}, 100, "unknown"),
            # Failed spans (long duration - baseline only)
            ({"browser": "chrome"}, 500, "internal_error"),
            ({"browser": "firefox"}, 500, "invalid_argument"),
            # Non-failed spans (long duration - should be excluded from baseline too)
            ({"browser": "edge"}, 500, "ok"),
        ]

        for tags, duration, status in spans_data:
            self._store_span(tags=tags, duration=duration, status=status)

        # Request with failure_rate() function
        response = self.do_request(
            query={
                "function": "failure_rate()",
                "query_1": "span.duration:<=100",
                "query_2": "",
            }
        )

        assert response.status_code == 200, response.data

        # With failure_rate filtering:
        # - cohort1 (selected): only failed spans with duration <= 100
        #   = 3 spans (chrome internal_error, chrome invalid_argument, safari internal_error)
        # - cohort2 (baseline): all other spans (not filtered to failures)
        #   = 9 total spans - 3 = 6 spans
        #
        # Without filtering (old behavior), cohort1 would be 6 spans (all short duration)
        # and cohort2 would be 3 spans (all long duration)

        # Verify that cohort1 contains only failed spans
        assert response.data["cohort1Total"] == 3, (
            f"Expected 3 failed spans in selected region, got {response.data['cohort1Total']}. "
            "failure_rate() should filter selected cohort to only failed spans."
        )
        # Baseline is all other spans (not filtered to failures)
        assert response.data["cohort2Total"] == 6, (
            f"Expected 6 spans in baseline (all other spans), got {response.data['cohort2Total']}. "
            "Baseline should include all spans not in the selected cohort."
        )

        # Also test with failure_count() - should behave the same way
        response_count = self.do_request(
            query={
                "function": "failure_count()",
                "query_1": "span.duration:<=100",
                "query_2": "",
            }
        )

        assert response_count.status_code == 200, response_count.data
        assert response_count.data["cohort1Total"] == 3, (
            f"Expected 3 failed spans for failure_count(), got {response_count.data['cohort1Total']}."
        )
        assert response_count.data["cohort2Total"] == 6, (
            f"Expected 6 spans in baseline for failure_count(), got {response_count.data['cohort2Total']}."
        )

    @override_options({"explore.trace-items.keys.max": 3000})
    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_many_attributes(self, mock_compare_distributions: MagicMock) -> None:
        mock_compare_distributions.return_value = {"results": []}
        tags = {f"attr_{i}": "value" for i in range(1200)}
        self._store_span(tags=tags, duration=100)
        self._store_span(tags=tags, duration=500)

        response = self.do_request(query={"query_1": "span.duration:<=100", "query_2": ""})
        assert response.status_code == 200, response.data
        assert response.data["cohort1Total"] == 1
        assert response.data["cohort2Total"] == 1

    @patch(
        "sentry.api.endpoints.organization_trace_item_attributes_ranked.trace_item_stats_rpc",
        wraps=snuba_rpc.trace_item_stats_rpc,
    )
    @patch("sentry.api.endpoints.organization_trace_item_attributes_ranked.compare_distributions")
    def test_only_queries_stats_for_rankable_attributes(
        self, mock_compare_distributions: MagicMock, mock_trace_item_stats_rpc: MagicMock
    ) -> None:
        mock_compare_distributions.return_value = {"results": []}
        fetched_names: set[str] = set()
        attribute_names_rpc = snuba_rpc.attribute_names_rpc

        def capture_attribute_names(request: Any) -> Any:
            response = attribute_names_rpc(request)
            fetched_names.update(attribute.name for attribute in response.attributes)
            return response

        self._store_span(tags={"browser": "chrome", "custom_tag": "value1"}, duration=100)
        self._store_span(tags={"browser": "firefox", "custom_tag": "value2"}, duration=500)

        with patch(
            "sentry.api.endpoints.organization_trace_item_attributes_ranked.snuba_rpc.attribute_names_rpc",
            side_effect=capture_attribute_names,
        ):
            response = self.do_request(query={"query_1": "span.duration:<=100", "query_2": ""})
        assert response.status_code == 200, response.data

        queried_names = {
            attribute.name
            for call in mock_trace_item_stats_rpc.call_args_list
            for stats_type in call.args[0].stats_types
            for attribute in stats_type.attribute_distributions.attributes
        }
        unrankable_names = {
            name for name in fetched_names if get_rankable_public_alias(name) is None
        }

        assert unrankable_names
        assert queried_names == fetched_names - unrankable_names
        assert "sentry.browser" in queried_names

    def _stats_requests_by_cohort(self, rankable_count: int) -> dict[bytes, list[list[str]]]:
        """
        Run the endpoint with 3,000 discovered names, of which only `rankable_count` can be
        shown, and return the attribute names of each stats request, grouped by cohort filter.
        """
        rankable_names = [f"attr_{i}" for i in range(rankable_count)]
        hidden_names = [f"sentry._internal.attr_{i}" for i in range(3000 - rankable_count)]
        names_response = TraceItemAttributeNamesResponse(
            attributes=[
                TraceItemAttributeNamesResponse.Attribute(name=name, type=AttributeKey.TYPE_STRING)
                for name in hidden_names + rankable_names
            ]
        )
        self._store_span(duration=100)

        with (
            override_options({"explore.trace-items.keys.max": 3000}),
            patch(
                "sentry.api.endpoints.organization_trace_item_attributes_ranked.snuba_rpc.attribute_names_rpc",
                return_value=names_response,
            ),
            patch(
                "sentry.api.endpoints.organization_trace_item_attributes_ranked.trace_item_stats_rpc",
                return_value=TraceItemStatsResponse(),
            ) as mock_trace_item_stats_rpc,
        ):
            response = self.do_request(query={"query_1": "span.duration:<=100", "query_2": ""})
        assert response.status_code == 200, response.data

        requests_by_cohort: dict[bytes, list[list[str]]] = {}
        for call in mock_trace_item_stats_rpc.call_args_list:
            request = call.args[0]
            (stats_type,) = request.stats_types
            assert stats_type.attribute_distributions.max_buckets == STATS_MAX_BUCKETS
            requests_by_cohort.setdefault(request.filter.SerializeToString(), []).append(
                [attribute.name for attribute in stats_type.attribute_distributions.attributes]
            )

        assert len(requests_by_cohort) == 2
        for requests in requests_by_cohort.values():
            sent_names: list[str] = []
            for names in requests:
                sent_names.extend(names)
            assert sorted(sent_names) == sorted(rankable_names)
        return requests_by_cohort

    def test_chunks_stats_requests_from_rankable_attribute_count(self) -> None:
        requests_by_cohort = self._stats_requests_by_cohort(rankable_count=220)

        for requests in requests_by_cohort.values():
            assert [len(names) for names in requests] == [110, 110]

    def test_caps_attributes_per_stats_request_by_response_rows(self) -> None:
        requests_by_cohort = self._stats_requests_by_cohort(rankable_count=267)

        for requests in requests_by_cohort.values():
            assert len(requests) == 3
            assert all(len(names) <= 133 for names in requests)

    @patch(
        "sentry.api.endpoints.organization_trace_item_attributes_ranked.snuba_rpc.attribute_names_rpc",
        wraps=snuba_rpc.attribute_names_rpc,
    )
    def test_looks_up_attribute_names_within_retention_when_window_is_older(
        self, mock_attribute_names_rpc: MagicMock
    ) -> None:
        start = before_now(days=45)

        response = self.do_request(
            query={
                "query_1": "span.duration:<=100",
                "query_2": "",
                "project": self.project.id,
                "start": start.isoformat(),
                "end": (start + timedelta(hours=1)).isoformat(),
            }
        )

        assert response.status_code == 200, response.data
        meta = mock_attribute_names_rpc.call_args.args[0].meta
        assert meta.start_timestamp.ToDatetime(tzinfo=UTC) >= before_now(
            days=EAP_FULL_FIDELITY_QUERY_DAYS + 2
        )
        assert meta.end_timestamp.ToDatetime(tzinfo=UTC) > datetime.now(UTC)


# Falls in the week of Monday 2024-02-26, whose names bucket expires on 2024-03-27
NAMES_BUCKET_BOUNDARY_START = datetime(2024, 2, 27, 10, tzinfo=UTC)


@freeze_time("2024-03-26T12:00:00")
def test_get_attribute_names_window_keeps_window_when_its_week_is_within_retention() -> None:
    start = NAMES_BUCKET_BOUNDARY_START

    window = get_attribute_names_window(start, start + timedelta(hours=1))

    assert window == (datetime(2024, 2, 27, tzinfo=UTC), datetime(2024, 2, 28, tzinfo=UTC))


@freeze_time("2024-03-27T12:00:00")
def test_get_attribute_names_window_uses_retention_window_when_its_week_has_expired() -> None:
    start = NAMES_BUCKET_BOUNDARY_START

    window = get_attribute_names_window(start, start + timedelta(hours=1))

    assert window == (datetime(2024, 2, 26, tzinfo=UTC), datetime(2024, 3, 28, tzinfo=UTC))


@pytest.mark.parametrize(
    ("attribute", "expected"),
    [
        ("sentry.browser", "browser"),
        ("sentry.normalized_description", "sentry.normalized_description"),
        ("custom_tag", "custom_tag"),
        # Listed in SPANS_STATS_EXCLUDED_ATTRIBUTES
        ("sentry.trace_id", None),
        # High-cardinality convention attributes, including deprecated names
        ("gen_ai.input.messages", None),
        ("gen_ai.prompt", None),
        ("exception.stacktrace", None),
        ("gen_ai.request.model", "gen_ai.request.model"),
        # Private
        ("sentry.organization_id", None),
        # Internal
        ("sentry._internal.foo", None),
        # Public alias stays under sentry.*
        ("sentry.unknown_attribute", None),
        # User attribute colliding with a public alias resolves to tags[...]
        ("span.op", None),
    ],
)
def test_get_rankable_public_alias(attribute: str, expected: str | None) -> None:
    assert get_rankable_public_alias(attribute) == expected
