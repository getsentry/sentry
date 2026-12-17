from collections.abc import Generator
from datetime import timedelta
from unittest import mock

import pytest

from sentry.ingest_health import span_storage
from sentry.ingest_health.span_storage import get_stored_through, record_result
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.options import override_options

NOW = before_now(days=1).replace(second=0, microsecond=0)
ENABLED = {"ingest_health.span_storage.enabled": True}


@pytest.fixture(autouse=True)
def new_process() -> Generator[None]:
    """Start each test like a process that hasn't recorded anything yet."""
    with mock.patch.object(span_storage, "_last_recorded_minute", 0):
        yield


@override_options(ENABLED)
def test_storage_is_past_the_newest_result_plus_the_delay() -> None:
    record_result(NOW + timedelta(seconds=30))
    record_result(NOW + timedelta(minutes=2, seconds=10))

    assert get_stored_through() == NOW + timedelta(minutes=3)


@override_options(ENABLED)
def test_older_result_from_another_process_does_not_move_it_back() -> None:
    record_result(NOW + timedelta(minutes=5))
    with mock.patch.object(span_storage, "_last_recorded_minute", 0):
        record_result(NOW + timedelta(minutes=2))

    assert get_stored_through() == NOW + timedelta(minutes=6)


def test_nothing_is_recorded_or_held_while_off() -> None:
    with override_options(ENABLED):
        record_result(NOW)
    record_result(NOW + timedelta(minutes=5))

    assert get_stored_through() is None
    with override_options(ENABLED):
        assert get_stored_through() == NOW + timedelta(minutes=1)
