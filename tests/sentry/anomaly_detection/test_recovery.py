from datetime import timedelta

import pytest

from sentry.anomaly_detection.contracts import Metric, SeriesKey, Signal
from sentry.anomaly_detection.recovery import has_slowdown_recovered
from sentry.anomaly_detection.state import set_state
from sentry.testutils.helpers.datetime import freeze_time
from tests.sentry.anomaly_detection.test_helpers import (
    SLOWDOWN_CHECKED_AT,
    SLOWDOWN_START,
    store_slowdown,
)

ORG_ID = 1
KEY = SeriesKey(42, "production", Signal.ENDPOINTS, Metric.P95_DURATION, "/checkout")


@pytest.mark.parametrize(
    ("latest", "samples", "recovered"),
    [
        pytest.param([1200.0, 1200.0, 410.0, 420.0, 590.0], 100.0, True, id="back to normal"),
        pytest.param([1200.0, 1200.0, 1200.0, 410.0, 420.0], 100.0, False, id="too recent"),
        pytest.param([410.0, 420.0, 600.0], 100.0, False, id="slow again"),
        pytest.param([410.0, None, 420.0], 100.0, False, id="missing minute"),
        pytest.param([410.0, 420.0, 410.0], 19.0, False, id="too few samples"),
        pytest.param([410.0, 420.0], 100.0, False, id="too few minutes"),
    ],
)
def test_open_slowdown(latest: list[float | None], samples: float, recovered: bool) -> None:
    store_slowdown(ORG_ID, KEY, latest, samples=samples)

    with freeze_time(SLOWDOWN_CHECKED_AT):
        assert has_slowdown_recovered(ORG_ID, KEY) is recovered


@pytest.mark.parametrize(
    ("latest", "recovered"),
    [
        pytest.param([], True, id="just closed"),
        pytest.param([410.0], True, id="still normal"),
        pytest.param([1200.0], False, id="slow again"),
    ],
)
def test_closed_slowdown(latest: list[float | None], recovered: bool) -> None:
    store_slowdown(ORG_ID, KEY, latest, is_open=False, last_closed_at=SLOWDOWN_START)

    with freeze_time(SLOWDOWN_CHECKED_AT):
        assert has_slowdown_recovered(ORG_ID, KEY) is recovered


def test_slowdown_that_ended_without_a_recovery() -> None:
    store_slowdown(ORG_ID, KEY, [410.0, 420.0, 410.0], is_open=False)

    with freeze_time(SLOWDOWN_CHECKED_AT):
        assert not has_slowdown_recovered(ORG_ID, KEY)


def test_detection_is_behind() -> None:
    store_slowdown(ORG_ID, KEY, [410.0, 420.0, 410.0])

    with freeze_time(SLOWDOWN_CHECKED_AT + timedelta(minutes=4)):
        assert not has_slowdown_recovered(ORG_ID, KEY)


def test_series_is_not_watched() -> None:
    store_slowdown(ORG_ID, KEY, [410.0, 420.0, 410.0])

    with freeze_time(SLOWDOWN_CHECKED_AT):
        assert not has_slowdown_recovered(ORG_ID, KEY._replace(dim_value="/cart"))


def test_no_readable_state() -> None:
    with freeze_time(SLOWDOWN_CHECKED_AT):
        assert not has_slowdown_recovered(ORG_ID, KEY)
        set_state(ORG_ID, next_minute=SLOWDOWN_CHECKED_AT, checkpoint=b"unreadable")
        assert not has_slowdown_recovered(ORG_ID, KEY)
