import pytest

from sentry.outage_detector.keys import (
    CountField,
    bucket_key,
    bucket_start,
    count_field,
    parse_count_field,
    volume_key,
)
from sentry.outage_detector.outcomes import Outcome


@pytest.mark.parametrize(
    "end_timestamp,window_seconds,start",
    [
        (1700000000.0, 30, 1699999980),
        (1700000009.9, 30, 1699999980),
        (1700000010.0, 30, 1700000010),
        (1700000010.0, 10, 1700000010),
        (1700000019.5, 10, 1700000010),
    ],
)
def test_bucket_start(end_timestamp: float, window_seconds: int, start: int) -> None:
    assert bucket_start(end_timestamp, window_seconds) == start


def test_volume_key() -> None:
    assert volume_key(30, "backend", 1700000010) == "outage-detector:30:backend:_volume:1700000010"


def test_bucket_key() -> None:
    assert (
        bucket_key(30, "backend", "aws/s3/us-east-1", 1700000010)
        == "outage-detector:30:backend:aws/s3/us-east-1:1700000010"
    )


@pytest.mark.parametrize("outcome", list(Outcome))
@pytest.mark.parametrize("weight", [1, 20, 1000])
def test_count_field_round_trip(outcome: Outcome, weight: int) -> None:
    field = count_field(12, 345, outcome, weight)
    expected = CountField(org_id=12, project_id=345, outcome=outcome, weight=weight)
    assert parse_count_field(field) == expected
    assert parse_count_field(field.encode()) == expected


@pytest.mark.parametrize(
    "field",
    [
        "",
        "12:345:ok",
        "12:345:ok:1:extra",
        "x:345:ok:1",
        "12:-1:ok:1",
        "12:345:teapot:1",
        "12:345:ok:3",
        "12:345:ok:1.5",
        b"\xff:345:ok:1",
    ],
)
def test_parse_count_field_rejects(field: str | bytes) -> None:
    assert parse_count_field(field) is None
