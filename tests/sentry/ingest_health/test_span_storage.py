from datetime import datetime, timedelta

from sentry.ingest_health.span_storage import MAX_LAG, get_span_storage_lag
from sentry.testutils.cases import SnubaTestCase, SpanTestCase, TestCase, span_to_trace_item
from sentry.testutils.helpers.datetime import before_now


class SpanStorageLagTest(TestCase, SnubaTestCase, SpanTestCase):
    def _store_span(self, *, started: datetime, received: datetime) -> None:
        item = span_to_trace_item(self.create_span(start_ts=started))
        # The fixture sets this to the span's start.
        item.received.FromDatetime(received)
        self.store_eap_items([item])

    def test_lag_is_the_age_of_the_newest_received_span(self) -> None:
        now = before_now(minutes=0).replace(microsecond=0)
        # The newest by received time, though it started first.
        self._store_span(started=now - timedelta(minutes=30), received=now - timedelta(minutes=8))
        self._store_span(started=now - timedelta(minutes=20), received=now - timedelta(minutes=19))

        assert get_span_storage_lag(self.organization.id, now) == timedelta(minutes=8)

    def test_no_recent_spans_is_the_longest_lag(self) -> None:
        self.project
        now = before_now(minutes=0).replace(microsecond=0)

        assert get_span_storage_lag(self.organization.id, now) == MAX_LAG

    def test_nothing_to_measure_where_the_organization_has_no_projects(self) -> None:
        assert get_span_storage_lag(self.organization.id, before_now(minutes=0)) is None
