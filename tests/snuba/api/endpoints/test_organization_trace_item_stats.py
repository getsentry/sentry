import threading
from datetime import timedelta
from typing import Any
from unittest import mock

from django.urls import reverse
from rest_framework.response import Response
from sentry_protos.snuba.v1.trace_item_pb2 import TraceItem

from sentry.snuba.spans_rpc import Spans
from sentry.testutils.cases import (
    APITransactionTestCase,
    OccurrenceTestCase,
    SnubaTestCase,
    SpanTestCase,
)
from sentry.testutils.helpers import parse_link_header
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options


class OrganizationTraceItemStatsEndpointTest(
    APITransactionTestCase,
    SnubaTestCase,
    SpanTestCase,
    OccurrenceTestCase,
):
    view = "sentry-api-0-organization-trace-item-stats"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.ten_mins_ago = before_now(minutes=10)
        self.ten_mins_ago_iso = self.ten_mins_ago.replace(microsecond=0).isoformat()

    def do_request(
        self,
        query: dict[str, Any] | None = None,
        features: dict[str, bool] | None = None,
    ) -> Response:
        if query:
            query.setdefault("sampling", "HIGHEST_ACCURACY")

        response: Response[Any] = self.client.get(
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
        sentry_tags: dict[str, str] | None = None,
        tags: dict[str, str] | None = None,
        duration: int | None = None,
    ) -> None:
        if sentry_tags is None:
            sentry_tags = {"foo": "bar"}

        data = {"description": description or "foo", "sentry_tags": sentry_tags}
        if tags is not None:
            data["tags"] = tags

        self.store_span(
            self.create_span(
                data,
                start_ts=self.ten_mins_ago,
                duration=duration or 1000,
            ),
        )

    def _store_occurrence(
        self,
        level: str = "error",
        title: str = "test error",
        attributes: dict[str, object] | None = None,
    ) -> TraceItem:
        group = self.create_group(project=self.project)
        occ = self.create_eap_occurrence(
            group_id=group.id,
            level=level,
            title=title,
            timestamp=self.ten_mins_ago,
            attributes=attributes,
        )
        self.store_eap_items([occ])
        return occ

    def _parse_links(self, response: Response) -> dict[str | None, dict[str, str | None]]:
        links = {}
        for url, attrs in parse_link_header(response["Link"]).items():
            attrs["href"] = url
            links[attrs["rel"]] = attrs
        return links

    def test_no_project(self) -> None:
        response = self.do_request()
        assert response.status_code == 200, response.data
        assert response.data == {"data": []}

    def test_missing_stats_type(self) -> None:
        self._store_span()
        response = self.do_request(query={})
        assert response.status_code == 400, response.data
        assert "statsType" in response.data

    def test_invalid_stats_type(self) -> None:
        self._store_span()
        response = self.do_request(query={"statsType": ["invalid_type"]})
        assert response.status_code == 400, response.data

    def test_invalid_item_type(self) -> None:
        self._store_span()
        response = self.do_request(
            query={
                "statsType": ["attributeDistributions"],
                "itemType": "invalid",
            }
        )
        assert response.status_code == 400, response.data

    def test_distribution_values(self) -> None:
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
            self._store_span(sentry_tags=tag, duration=duration)

        response = self.do_request(
            query={
                "query": "span.duration:<=100",
                "statsType": ["attributeDistributions"],
                "itemType": "spans",
            }
        )
        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        device_data = attribute_distribution["sentry.device"]
        assert {"label": "mobile", "value": 3.0} in device_data
        assert {"label": "desktop", "value": 1.0} in device_data

        assert response.data

    def test_substring_match_filters_attributes(self) -> None:
        tags = [
            ({"browser.name": "chrome", "browser.version": "120", "device": "desktop"}, 100),
            ({"browser.name": "firefox", "device": "mobile"}, 100),
        ]

        for tag, duration in tags:
            self._store_span(sentry_tags=tag, duration=duration)

        response = self.do_request(
            query={
                "statsType": ["attributeDistributions"],
                "substringMatch": "browser",
            }
        )
        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]

        assert "browser.name" in attribute_distribution
        assert "device" not in attribute_distribution

    def test_hidden_api_attributes_filtered(self) -> None:
        for tag in [
            {"browser": "chrome", "device": "desktop"},
            {"browser": "firefox", "device": "mobile"},
        ]:
            self._store_span(sentry_tags=tag)

        def can_expose_attribute_to_api(
            attribute: str,
            item_type: int,
            include_internal: bool = False,
            include_internal_convention_attributes: bool = False,
        ) -> bool:
            return attribute not in {"device", "sentry.device"}

        with mock.patch(
            "sentry.api.endpoints.organization_trace_item_stats.can_expose_attribute_to_api",
            can_expose_attribute_to_api,
        ):
            response = self.do_request(
                query={
                    "statsType": ["attributeDistributions"],
                    "itemType": "spans",
                }
            )

        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]

        assert "browser" in attribute_distribution
        assert "device" not in attribute_distribution
        assert "sentry.device" not in attribute_distribution

    def test_high_cardinality_attributes_excluded(self) -> None:
        for i in range(2):
            self._store_span(
                tags={
                    "gen_ai.request.model": "gpt-4o",
                    "gen_ai.input.messages": f"message {i}",
                    "gen_ai.response.id": f"response-{i}",
                    "gen_ai.prompt": f"prompt {i}",
                }
            )

        response = self.do_request(
            query={
                "statsType": ["attributeDistributions"],
                "itemType": "spans",
            }
        )

        assert response.status_code == 200, response.data
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        assert "gen_ai.request.model" in attribute_distribution
        assert "gen_ai.input.messages" not in attribute_distribution
        assert "gen_ai.response.id" not in attribute_distribution
        assert "gen_ai.prompt" not in attribute_distribution

    def test_internal_convention_attributes_without_elevated_mode(self) -> None:
        self._store_span(
            sentry_tags={"dsc.environment": "production"},
            tags={"normal_attr": "visible", "__sentry_internal_test": "internal"},
        )
        user = self.create_user()
        self.create_member(user=user, organization=self.organization, teams=[self.team])
        self.login_as(user=user)

        response = self.do_request(
            query={"statsType": ["attributeDistributions"], "itemType": "spans"}
        )
        assert response.status_code == 200, response.data
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        assert "normal_attr" in attribute_distribution
        assert "sentry.dsc.environment" not in attribute_distribution

        for flags in ({"is_staff": True}, {"is_superuser": True}):
            privileged_user = self.create_user(**flags)
            self.create_member(
                user=privileged_user, organization=self.organization, teams=[self.team]
            )
            self.login_as(user=privileged_user)

            response = self.do_request(
                query={"statsType": ["attributeDistributions"], "itemType": "spans"}
            )
            assert response.status_code == 200, response.data
            attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
            assert attribute_distribution["sentry.dsc.environment"] == [
                {"label": "production", "value": 1.0}
            ]
            assert "__sentry_internal_test" not in attribute_distribution

    def test_substring_match_returns_known_public_aliases(self) -> None:
        # Store spans with known sentry attributes (op, description)
        self.store_span(
            self.create_span(
                {
                    "sentry_tags": {"custom_attr": "value1", "op": "http.client"},
                },
                start_ts=self.ten_mins_ago,
                duration=100,
            ),
        )
        self.store_span(
            self.create_span(
                {
                    "sentry_tags": {"other_attr": "value2", "op": "db.query"},
                },
                start_ts=self.ten_mins_ago,
                duration=200,
            ),
        )

        response = self.do_request(
            query={
                "statsType": ["attributeDistributions"],
                "substringMatch": "span.",
            }
        )
        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]

        assert "span.op" in attribute_distribution
        description_labels = [item["label"] for item in attribute_distribution["span.op"]]
        assert "http.client" in description_labels
        assert "db.query" in description_labels

        assert "custom_attr" not in attribute_distribution
        assert "other_attr" not in attribute_distribution

    def test_query_filters_spans_before_stats(self) -> None:
        tags = [
            ({"browser": "chrome", "device": "desktop"}, 100),
            ({"browser": "firefox", "device": "mobile"}, 100),
            ({"browser": "safari", "device": "tablet"}, 500),
        ]

        for tag, duration in tags:
            self._store_span(sentry_tags=tag, duration=duration)

        response = self.do_request(
            query={
                "query": "browser:chrome",
                "statsType": ["attributeDistributions"],
            }
        )
        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]

        device_data = attribute_distribution.get("sentry.device", [])
        assert any(item["label"] == "desktop" for item in device_data)
        assert not any(
            item["label"] == "mobile" or item["label"] == "tablet" for item in device_data
        )

    def test_aggregate_filter_returns_400(self) -> None:
        self._store_span()

        for query, names in [
            ("count(span.duration):466", "count(span.duration)"),
            ("browser:chrome count():>1", "count()"),
            ("browser:chrome OR (device:desktop count():>1)", "count()"),
            ("count():>1 OR (browser:chrome cuont():>2)", "count(), cuont()"),
        ]:
            response = self.do_request(
                query={
                    "query": query,
                    "statsType": ["attributeDistributions"],
                }
            )
            assert response.status_code == 400, response.data
            assert (
                response.data["detail"]
                == f"Aggregate filters are not supported for trace item stats: {names}"
            )

    def test_pagination_traverses_all_pages(self) -> None:
        # Four custom attributes sharing a prefix so substringMatch yields a
        # deterministic total, independent of the default span attributes.
        stored_names = ["pageattra", "pageattrb", "pageattrc", "pageattrd"]
        for name in stored_names:
            self._store_span(sentry_tags={name: "value"})

        # First page: 2 of the 4 attributes, so a next page must be reported.
        response = self.do_request(
            query={
                "statsType": ["attributeDistributions"],
                "substringMatch": "pageattr",
                "limit": 2,
            }
        )
        assert response.status_code == 200, response.data
        first_page = response.data["data"][0]["attributeDistributions"]["data"]
        assert len(first_page) == 2

        links = self._parse_links(response)
        assert links["previous"]["results"] == "false"
        assert links["next"]["results"] == "true"

        # Second page: the remaining 2 attributes, with no further pages.
        next_href = links["next"]["href"]
        assert next_href is not None
        next_response = self.client.get(next_href, format="json")
        assert next_response.status_code == 200, next_response.content
        second_page = next_response.data["data"][0]["attributeDistributions"]["data"]
        assert len(second_page) == 2

        next_links = self._parse_links(next_response)
        assert next_links["previous"]["results"] == "true"
        assert next_links["next"]["results"] == "false"

        # Together the two pages cover every attribute exactly once. Custom span
        # tags are exposed under the "sentry." namespace.
        expected_attributes = {f"sentry.{name}" for name in stored_names}
        assert set(first_page).isdisjoint(second_page)
        assert set(first_page) | set(second_page) == expected_attributes

    @override_options({"explore.trace-items.keys.max": 2})
    def test_custom_limit_parameter(self) -> None:
        tags = [
            {"custom1": "value1"},
            {"custom2": "value2"},
            {"custom3": "value3"},
        ]

        for tag in tags:
            self._store_span(sentry_tags=tag)

        response = self.do_request(
            query={
                "statsType": ["attributeDistributions"],
                "limit": 1,
            }
        )
        assert response.status_code == 200, response.data

        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        assert len(attribute_distribution) == 1

        if "Link" in response:
            links = {}
            for url, attrs in parse_link_header(response["Link"]).items():
                links[attrs["rel"]] = attrs

            assert links["previous"]["results"] == "false"

    def test_occurrence_distribution_values(self) -> None:
        for level in ["error", "error", "warning"]:
            self._store_occurrence(level=level)

        response = self.do_request(
            query={"statsType": ["attributeDistributions"], "itemType": "occurrences"}
        )
        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        assert "level" in attribute_distribution
        level_buckets = attribute_distribution["level"]
        labels = {bucket["label"] for bucket in level_buckets}
        assert "error" in labels
        assert "warning" in labels

    def test_occurrence_excluded_attributes(self) -> None:
        self._store_occurrence()

        response = self.do_request(
            query={"statsType": ["attributeDistributions"], "itemType": "occurrences"}
        )
        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        for excluded in ["id", "trace", "group_id", "issue_occurrence_id", "primary_hash"]:
            assert excluded not in attribute_distribution

    def test_occurrence_query_filter(self) -> None:
        self._store_occurrence(level="error")
        self._store_occurrence(level="warning")

        response = self.do_request(
            query={
                "query": "level:error",
                "statsType": ["attributeDistributions"],
                "itemType": "occurrences",
            }
        )
        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        assert "level" in attribute_distribution
        labels = {bucket["label"] for bucket in attribute_distribution["level"]}
        assert "error" in labels
        assert "warning" not in labels

    def test_duplicate_tags(self) -> None:
        tags = [
            ({"user.geo.subregion": "hello", "user.geo.city": "world"}, 500),
            ({"user.geo.subregion": "hello", "user.geo.city": "foobar"}, 100),
            ({"user.geo.subregion": "hello", "user.geo.city": "foobar"}, 100),
            ({"user.geo.subregion": "hello", "user.geo.city": "world"}, 100),
            ({"user.geo.subregion": "woop", "user.geo.city": "foobar"}, 100),
            ({"user.geo.subregion": "hello", "user.geo.city": "world"}, 500),
            ({"user.geo.subregion": "oop", "user.geo.city": "world"}, 500),
        ]

        for tag, duration in tags:
            self._store_span(sentry_tags=tag, tags=tag, duration=duration)

        response = self.do_request(
            query={
                "query": "",
                "statsType": ["attributeDistributions"],
                "substringMatch": "user.geo",
                "itemType": "spans",
            }
        )
        assert response.status_code == 200, response.data
        assert len(response.data["data"]) == 1
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        city_data = attribute_distribution["tags[user.geo.city,string]"]
        assert {"label": "world", "value": 4.0} in city_data
        assert {"label": "foobar", "value": 3.0} in city_data

        region_data = attribute_distribution["tags[user.geo.subregion,string]"]
        assert {"label": "hello", "value": 5.0} in region_data
        assert {"label": "woop", "value": 1.0} in region_data
        assert {"label": "oop", "value": 1.0} in region_data

        assert "user.geo.subregion" not in attribute_distribution
        assert "user.geo.city" not in attribute_distribution

    def _mock_clock(self, *readings: float) -> None:
        patcher = mock.patch("sentry.api.endpoints.organization_trace_item_stats.time")
        mock_time = patcher.start()
        self.addCleanup(patcher.stop)
        mock_time.monotonic.side_effect = list(readings)

    @override_options({"explore.trace-items.stats.deadline-seconds": 15.0})
    def test_deadline_exceeded_before_preflight(self) -> None:
        self._store_span(sentry_tags={"browser": "chrome"})
        # Request start, then the check before the preflight query.
        self._mock_clock(0.0, 15.0)

        with mock.patch.object(Spans, "run_stats_query") as mock_stats:
            response = self.do_request(query={"statsType": ["attributeDistributions"]})

        assert response.status_code == 504, response.data
        assert "Query timeout" in response.data["detail"]
        mock_stats.assert_not_called()

    @override_options({"explore.trace-items.stats.deadline-seconds": 15.0})
    def test_deadline_exceeded_before_stats(self) -> None:
        self._store_span(sentry_tags={"browser": "chrome"})
        # Request start, the preflight check, then the check before the stats queries.
        self._mock_clock(0.0, 1.0, 16.0)
        real_run_stats_query = Spans.run_stats_query

        with mock.patch.object(
            Spans, "run_stats_query", side_effect=real_run_stats_query
        ) as mock_stats:
            response = self.do_request(query={"statsType": ["attributeDistributions"]})

        assert response.status_code == 504, response.data
        # Only the preflight query ran; the per-attribute stats queries never started.
        assert mock_stats.call_count == 1
        assert "attributes" not in mock_stats.call_args.kwargs

    @override_options({"explore.trace-items.stats.deadline-seconds": 15.0})
    def test_deadline_exceeded_during_stats(self) -> None:
        self._store_span(sentry_tags={"browser": "chrome"})
        # Leave 10ms of budget for the stats queries, which then never finish in time.
        self._mock_clock(0.0, 1.0, 14.99)
        real_run_stats_query = Spans.run_stats_query
        release = threading.Event()
        finished = threading.Event()
        self.addCleanup(release.set)

        def run_stats_query(*args: Any, **kwargs: Any) -> Any:
            if "attributes" in kwargs:
                release.wait(timeout=10)
                finished.set()
                return []
            return real_run_stats_query(*args, **kwargs)

        with mock.patch.object(Spans, "run_stats_query", side_effect=run_stats_query):
            response = self.do_request(query={"statsType": ["attributeDistributions"]})

        assert response.status_code == 504, response.data
        assert "Query timeout" in response.data["detail"]
        # The response did not wait for the stats queries still in flight.
        assert not finished.is_set()

    @override_options({"explore.trace-items.stats.deadline-seconds": 15.0})
    def test_within_deadline_returns_stats(self) -> None:
        self._store_span(sentry_tags={"device": "mobile"})
        self._mock_clock(0.0, 5.0, 10.0)

        response = self.do_request(query={"statsType": ["attributeDistributions"]})

        assert response.status_code == 200, response.data
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        assert {"label": "mobile", "value": 1.0} in attribute_distribution["sentry.device"]

    def test_preflight_narrows_time_range_to_sampled_items(self) -> None:
        oldest = before_now(hours=3).replace(microsecond=750_000)
        newest = before_now(minutes=10).replace(microsecond=750_000)
        for start_ts, tag in [(oldest, "edge_oldest"), (newest, "edge_newest")]:
            self.store_span(
                self.create_span({"tags": {tag: "value"}}, start_ts=start_ts, duration=100)
            )

        with mock.patch.object(
            Spans, "run_stats_query", wraps=Spans.run_stats_query
        ) as run_stats_query:
            response = self.do_request(
                query={
                    "statsType": ["attributeDistributions"],
                    "substringMatch": "edge_",
                    "statsPeriod": "1d",
                }
            )

        assert response.status_code == 200, response.data
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        assert set(attribute_distribution) == {"edge_oldest", "edge_newest"}

        (preflight_call,) = [
            call for call in run_stats_query.call_args_list if call.kwargs.get("max_buckets") == 1
        ]
        preflight_params = preflight_call.kwargs["params"]
        assert preflight_params.start == oldest.replace(microsecond=0)
        assert preflight_params.end == newest.replace(microsecond=0) + timedelta(seconds=1)

        stats_calls = [
            call for call in run_stats_query.call_args_list if call.kwargs.get("max_buckets") != 1
        ]
        assert stats_calls
        for call in stats_calls:
            assert call.kwargs["params"].start < oldest - timedelta(hours=1)
            assert call.kwargs["params"].end > newest

    def test_many_attributes(self) -> None:
        self._store_span(tags={f"attr_{i}": "value" for i in range(2500)})

        response = self.do_request(query={"statsType": ["attributeDistributions"], "limit": 2500})
        assert response.status_code == 200, response.data
        attribute_distribution = response.data["data"][0]["attributeDistributions"]["data"]
        assert "attr_0" in attribute_distribution
        assert "attr_2499" in attribute_distribution
