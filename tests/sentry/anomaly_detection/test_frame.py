from datetime import datetime, timedelta
from math import inf, nan

import pytest

from sentry.anomaly_detection.contracts import (
    Hour,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    utc_minute,
)
from sentry.anomaly_detection.frame import HOURLY, MINUTELY, Frame, Interval

START = utc_minute(2024, 1, 8, 12)
MINUTE = timedelta(minutes=1)
PROJECT = 42
REQUESTS = SeriesKey(PROJECT, "prod", Signal.REQUESTS, Metric.COUNT)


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
