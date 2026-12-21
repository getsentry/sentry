from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from sentry.exceptions import InvalidSearchQuery
from sentry.search.events.types import SnubaParams
from sentry.telemetry_classifiers.datasets.traces import TraceDataset
from sentry.telemetry_classifiers.types import TelemetryInput
from sentry.testutils.cases import SnubaTestCase, SpanTestCase, TestCase

DATASET = TraceDataset()
TRACE = "a" * 32
OTHER_TRACE = "b" * 32


# What all datasets share, such as paging and copied attributes, is tested in test_conversations.py.
class TraceDatasetTest(TestCase, SnubaTestCase, SpanTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.end = timezone.now().replace(second=0, microsecond=0)
        self.quiet = self.end - timedelta(minutes=7)
        self.in_cooldown = self.end - timedelta(minutes=2)

    def store_trace_span(self, trace_id: str, timestamp: datetime, op: str = "http.client") -> None:
        span = {
            "trace_id": trace_id,
            "description": f"{op} span",
            "sentry_tags": {"op": op, "status": "ok"},
        }
        self.store_spans([self.create_span(span, start_ts=timestamp, duration=100)])

    def select(self, filter_query: str = "") -> list[str]:
        start = self.end - timedelta(minutes=15)
        return DATASET.select(self.project, filter_query, start, self.end, 100, 0)

    def test_selects_traces_after_their_last_span_cools_down(self) -> None:
        self.store_trace_span(TRACE, self.quiet)
        self.store_trace_span(OTHER_TRACE, self.quiet)
        self.store_trace_span(OTHER_TRACE, self.in_cooldown)

        assert self.select() == [TRACE]

    def test_cooldown_counts_only_spans_that_match_the_filter(self) -> None:
        self.store_trace_span(TRACE, self.quiet, op="db")
        self.store_trace_span(TRACE, self.in_cooldown)
        self.store_trace_span(OTHER_TRACE, self.quiet)

        assert self.select("span.op:db") == [TRACE]

    def test_or_filter_keeps_the_cooldown(self) -> None:
        self.store_trace_span(TRACE, self.quiet, op="cache")
        self.store_trace_span(OTHER_TRACE, self.in_cooldown, op="db")

        assert self.select("span.op:db OR span.op:cache") == [TRACE]

    def test_rejects_invalid_filters(self) -> None:
        params = SnubaParams(projects=[self.project], organization=self.organization)

        with pytest.raises(InvalidSearchQuery):
            DATASET.compile_filter("(span.op:db", params)

    def test_loads_all_spans_of_the_trace(self) -> None:
        self.store_trace_span(TRACE, self.quiet, op="http.server")
        self.store_trace_span(TRACE, self.in_cooldown, op="db")
        self.store_trace_span(OTHER_TRACE, self.in_cooldown)

        assert DATASET.load(self.project, TRACE) == TelemetryInput(
            events=[
                {
                    "span.op": op,
                    "span.description": f"{op} span",
                    "span.status": "ok",
                    "span.duration": 100.0,
                }
                for op in ("http.server", "db")
            ],
            truncated=False,
            trace_id=TRACE,
            timestamp=self.in_cooldown,
            client_sample_rate=1.0,
            conversation_id=None,
            copied_attributes={},
        )
