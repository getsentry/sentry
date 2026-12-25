from datetime import datetime, timedelta
from math import inf, nan

import pytest

from sentry.anomaly_detection.contracts import (
    Hour,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Signal,
    utc_minute,
)
from sentry.anomaly_detection.frame import HOURLY, MINUTELY, Frame, Interval, frames_from_rows

START = utc_minute(2024, 1, 8, 12)
MINUTE = timedelta(minutes=1)
PROJECT = 42
REQUESTS = SeriesKey(PROJECT, "prod", Signal.REQUESTS, Metric.COUNT)
LATENCY = SeriesKey(PROJECT, "prod", Signal.ENDPOINTS, Metric.P95_DURATION, "/checkout")


@pytest.mark.parametrize(
    ("interval", "bucket"),
    [
        (MINUTELY, Minute(START + timedelta(seconds=30))),
        (HOURLY, Hour(START + 30 * MINUTE)),
        (MINUTELY, Minute(START.replace(tzinfo=None))),
    ],
    ids=("inside-a-minute", "inside-an-hour", "no-timezone"),
)
def test_rejects_a_bucket_that_is_not_the_start_of_its_interval(
    interval: Interval[datetime], bucket: datetime
) -> None:
    with pytest.raises(ValueError):
        Frame(interval, bucket, PROJECT, {})


def test_rejects_another_projects_measurement() -> None:
    with pytest.raises(ValueError):
        Frame(MINUTELY, START, PROJECT, {REQUESTS: 1.0, REQUESTS._replace(project_id=43): 1.0})


@pytest.mark.parametrize("value", [nan, inf])
def test_rejects_a_number_detection_cannot_judge(value: float) -> None:
    with pytest.raises(ValueError):
        Frame(MINUTELY, START, PROJECT, {REQUESTS: value})


def test_groups_rows_into_a_frame_per_bucket() -> None:
    frames = frames_from_rows(
        MINUTELY,
        PROJECT,
        [START, START + MINUTE, START + 2 * MINUTE],
        [
            SeriesRow(START, REQUESTS, 0.0),
            SeriesRow(START + 2 * MINUTE, REQUESTS, 5.0),
            SeriesRow(START, LATENCY, None),
        ],
    )

    # The bucket without rows still closed, and zero, unknown and absent stay distinct.
    assert frames == [
        Frame(MINUTELY, START, PROJECT, {REQUESTS: 0.0, LATENCY: None}),
        Frame(MINUTELY, START + MINUTE, PROJECT, {}),
        Frame(MINUTELY, START + 2 * MINUTE, PROJECT, {REQUESTS: 5.0}),
    ]
    # Checkpoints store series in this order, which comparing Frames doesn't check.
    assert list(frames[0].measurements) == [REQUESTS, LATENCY]
