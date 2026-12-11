from collections import Counter

import pytest

from sentry.outage_detector.dependencies import all_dependencies
from sentry.outage_detector.keys import bucket_key, count_field
from sentry.outage_detector.outcomes import Outcome
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client
from sentry.outage_detector.windows import (
    OrgCounts,
    WindowCounts,
    is_active,
    is_failing,
    read_windows,
    rollup_parents,
    window_from_fields,
    with_rollups,
)
from sentry.utils import redis

SETTINGS = ClassSettings()
FAILURES = frozenset({Outcome.SERVER_ERROR, Outcome.NO_RESPONSE})
BUCKET = 1700000010

OK = Outcome.OK
CLIENT_ERROR = Outcome.CLIENT_ERROR
SERVER_ERROR = Outcome.SERVER_ERROR
NO_RESPONSE = Outcome.NO_RESPONSE
ERROR = Outcome.ERROR_EVENT


def fields(*rows: tuple[int, int, Outcome, int, int]) -> dict[str, str]:
    """Hash fields from (org, project, outcome, weight, count) rows, as Redis returns them."""
    return {
        count_field(org, project, outcome, weight): str(count)
        for org, project, outcome, weight, count in rows
    }


def org(*rows: tuple[Outcome, int, int]) -> OrgCounts:
    window = window_from_fields(
        "stripe", BUCKET, fields(*((1, 1, o, w, c) for o, w, c in rows)), FAILURES
    )
    return window.orgs[1]


@pytest.mark.parametrize(
    "rows,failures,calls,active,failing",
    [
        # Healthy, unsampled.
        ([(OK, 1, 10)], 0, 10, True, False),
        # A 4xx counts as a call that didn't fail.
        ([(OK, 1, 1), (CLIENT_ERROR, 1, 9)], 0, 10, True, False),
        ([(OK, 1, 6), (SERVER_ERROR, 1, 2), (NO_RESPONSE, 1, 2)], 4, 10, True, True),
        # Below 25% failed.
        ([(OK, 1, 7), (SERVER_ERROR, 1, 2)], 2, 9, True, False),
        # One real failure isn't enough, however heavily it's weighted.
        ([(OK, 1, 2), (SERVER_ERROR, 100, 1)], 100, 102, True, False),
        # A sampled span counts as many calls.
        ([(OK, 10, 1), (SERVER_ERROR, 10, 2)], 20, 30, True, True),
        # Fewer than 3 calls can't vote.
        ([(OK, 1, 1), (SERVER_ERROR, 1, 1)], 1, 2, False, False),
        # A failed span and its error only count once.
        ([(OK, 1, 4), (NO_RESPONSE, 1, 2), (ERROR, 1, 2)], 2, 6, True, True),
        # Errors fill in for failed spans the SDK dropped.
        ([(OK, 1, 4), (ERROR, 1, 3)], 3, 7, True, True),
        # Errors without spans can't vote.
        ([(ERROR, 1, 5)], 5, 5, False, False),
    ],
)
def test_org_votes(
    rows: list[tuple[Outcome, int, int]], failures: int, calls: int, active: bool, failing: bool
) -> None:
    counts = org(*rows)
    assert (counts.failures, counts.calls) == (failures, calls)
    assert is_active(counts, SETTINGS) is active
    assert is_failing(counts, SETTINGS) is failing


def test_failure_outcomes_are_configurable() -> None:
    window = window_from_fields(
        "stripe", BUCKET, fields((1, 1, CLIENT_ERROR, 1, 5)), frozenset({CLIENT_ERROR})
    )
    assert window.orgs[1].failures == 5


def test_window_adds_up_projects_per_org() -> None:
    window = window_from_fields(
        "stripe",
        BUCKET,
        fields(
            (1, 10, OK, 1, 2),
            (1, 11, SERVER_ERROR, 1, 2),
            (2, 20, OK, 5, 4),
            (3, 30, OK, 1, 1),
        ),
        FAILURES,
    )
    assert set(window.orgs) == {1, 2, 3}
    assert window.orgs[1] == OrgCounts(
        ok_calls=2,
        failures=2,
        real_spans=4,
        real_failures=2,
        span_failures=2,
        real_failed_spans=2,
    )
    assert window.active_orgs(SETTINGS) == 2
    assert window.failing_orgs(SETTINGS) == 1
    assert window.outcomes == {OK: 23, SERVER_ERROR: 2}


def test_failed_spans_and_errors_dedupe_per_project() -> None:
    window = window_from_fields(
        "stripe",
        BUCKET,
        fields(
            (1, 10, SERVER_ERROR, 1, 5),
            (1, 11, ERROR, 1, 5),
            (1, 12, SERVER_ERROR, 1, 3),
            (1, 12, ERROR, 1, 4),
        ),
        FAILURES,
    )
    assert window.orgs[1].failures == 5 + 5 + 4
    assert window.orgs[1].real_failures == 5 + 5 + 4


def test_spans_only_leaves_out_error_events() -> None:
    window = window_from_fields(
        "stripe",
        BUCKET,
        fields(
            (1, 1, OK, 1, 8),
            (1, 1, SERVER_ERROR, 1, 1),
            (1, 1, ERROR, 1, 4),
            # Errors and no spans.
            (2, 1, ERROR, 1, 5),
        ),
        FAILURES,
    )
    spans = window.spans_only()

    assert set(spans.orgs) == {1}
    assert (spans.orgs[1].failures, spans.orgs[1].calls, spans.orgs[1].real_failures) == (1, 9, 1)
    assert window.failing_orgs(SETTINGS) == 1
    assert spans.failing_orgs(SETTINGS) == 0


def test_window_skips_fields_it_cant_read() -> None:
    window = window_from_fields(
        "stripe", BUCKET, {"garbage": "1", count_field(1, 1, OK, 1): "x"}, FAILURES
    )
    assert window.orgs == {}


@pytest.mark.parametrize(
    "dependency,parents",
    [
        ("stripe", ()),
        ("aws/s3/us-east-1", ("aws/s3", "aws/*/us-east-1")),
        ("aws/s3/other", ("aws/s3",)),
    ],
)
def test_rollup_parents(dependency: str, parents: tuple[str, ...]) -> None:
    assert rollup_parents(dependency) == parents


def test_every_parent_has_two_leaves() -> None:
    # The detector only fires a parent when 2 of its leaves are abnormal.
    leaves = Counter(parent for dep in all_dependencies() for parent in rollup_parents(dep))
    assert min(leaves.values()) >= 2


def test_with_rollups_merges_orgs_across_leaves() -> None:
    def leaf(dependency: str, *rows: tuple[int, int, Outcome, int, int]) -> WindowCounts:
        return window_from_fields(dependency, BUCKET, fields(*rows), FAILURES)

    leaves = {
        "aws/s3/us-east-1": leaf("aws/s3/us-east-1", (1, 1, OK, 1, 1), (1, 1, NO_RESPONSE, 1, 1)),
        "aws/s3/us-west-2": leaf("aws/s3/us-west-2", (1, 1, NO_RESPONSE, 1, 1)),
        "aws/sqs/us-east-1": leaf("aws/sqs/us-east-1", (2, 1, OK, 1, 3)),
        "stripe": leaf("stripe", (3, 1, OK, 1, 3)),
    }
    windows = with_rollups(leaves)
    assert set(windows) == set(leaves) | {"aws/s3", "aws/sqs", "aws/*/us-east-1", "aws/*/us-west-2"}

    # Neither s3 leaf has an org that can vote, but the service does.
    assert windows["aws/s3"].orgs[1] == OrgCounts(
        ok_calls=1,
        failures=2,
        real_spans=3,
        real_failures=2,
        span_failures=2,
        real_failed_spans=2,
    )
    assert windows["aws/s3"].failing_orgs(SETTINGS) == 1
    assert set(windows["aws/*/us-east-1"].orgs) == {1, 2}
    assert windows["aws/*/us-east-1"].bucket == BUCKET


@pytest.fixture(params=["default", "cluster"])
def client(request: pytest.FixtureRequest) -> Client:
    return redis.redis_clusters.get(request.param)


def write_bucket(client: Client, key: str, bucket_fields: dict[str, str]) -> None:
    for field, count in bucket_fields.items():
        client.hset(key, field, count)


def test_read_windows(client: Client) -> None:
    write_bucket(
        client,
        bucket_key(30, "backend", "stripe", BUCKET),
        fields((1, 1, OK, 1, 3), (1, 1, SERVER_ERROR, 1, 2)),
    )
    write_bucket(client, bucket_key(30, "backend", "openai", BUCKET - 30), fields((1, 1, OK, 1, 3)))
    write_bucket(client, bucket_key(30, "mobile", "openai", BUCKET), fields((1, 1, OK, 1, 3)))

    windows = read_windows(client, 30, "backend", ["stripe", "openai"], BUCKET, FAILURES)

    assert list(windows) == ["stripe"]
    assert windows["stripe"].orgs[1] == OrgCounts(
        ok_calls=3,
        failures=2,
        real_spans=5,
        real_failures=2,
        span_failures=2,
        real_failed_spans=2,
    )


def test_read_windows_leaves_out_a_bucket_it_cant_read(client: Client) -> None:
    write_bucket(client, bucket_key(30, "backend", "stripe", BUCKET), {"garbage": "1"})

    assert read_windows(client, 30, "backend", ["stripe"], BUCKET, FAILURES) == {}
