from collections import Counter
from itertools import product

import pytest

from sentry.outage_detector.dependencies import all_dependencies
from sentry.outage_detector.keys import bucket_key, count_field
from sentry.outage_detector.outcomes import Outcome
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client
from sentry.outage_detector.windows import (
    ORG_RATES_PERIOD_SECONDS,
    OrgCounts,
    VoteKind,
    WindowCounts,
    is_active,
    is_failing,
    org_rates_key,
    read_recent_call_rates,
    read_windows,
    record_recent_call_rates,
    rollup_parents,
    vote_kind,
    votes,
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


@pytest.mark.parametrize(
    "rows,recent_call_rate,verdict",
    [
        # Errors without spans vote against the org's recent call rate, but only when it's failing.
        ([(ERROR, 1, 3)], 100.0, "inactive"),
        ([(ERROR, 1, 3)], 4.0, "failing"),
        ([(ERROR, 1, 3)], None, "inactive"),
        # An org that calls about once an hour, retrying a failed call.
        ([(ERROR, 1, 3)], 0.1, "inactive"),
        ([(SERVER_ERROR, 1, 1), (ERROR, 1, 3)], 0.1, "inactive"),
        # One sampled span only votes for an org that usually calls.
        ([(OK, 100, 1)], None, "inactive"),
        ([(SERVER_ERROR, 100, 1)], None, "inactive"),
        ([(OK, 20, 1), (ERROR, 1, 2)], 20.0, "healthy"),
        ([(OK, 1, 1), (SERVER_ERROR, 1, 2)], None, "failing"),
    ],
)
def test_org_votes_with_recent_call_rate(
    rows: list[tuple[Outcome, int, int]], recent_call_rate: float | None, verdict: str
) -> None:
    counts = org(*rows)
    counts.recent_call_rate = recent_call_rate
    if is_failing(counts, SETTINGS):
        assert verdict == "failing"
    elif votes(counts, SETTINGS):
        assert verdict == "healthy"
    else:
        assert verdict == "inactive"


def test_an_org_with_only_errors_votes_only_when_failing() -> None:
    window = window_from_fields(
        "stripe",
        BUCKET,
        fields((1, 1, OK, 1, 10), (2, 1, ERROR, 1, 3), (3, 1, ERROR, 1, 3)),
        FAILURES,
    )
    window.orgs[2].recent_call_rate = 100.0
    window.orgs[3].recent_call_rate = 4.0
    assert window.active_orgs(SETTINGS) == 2
    assert window.failing_orgs(SETTINGS) == 1


@pytest.mark.parametrize(
    "rows,recent_call_rate,kind",
    [
        ([(OK, 1, 10)], None, VoteKind.SPANS),
        ([(OK, 20, 1)], 20.0, VoteKind.ONE_SPAN),
        ([(ERROR, 1, 3)], 4.0, VoteKind.ERRORS_FAILING),
        ([(ERROR, 1, 3)], 100.0, VoteKind.ERRORS_QUIET),
        ([(ERROR, 1, 3)], None, VoteKind.NO_RATE),
        ([(ERROR, 1, 3)], 0.1, VoteKind.NO_RATE),
        ([(OK, 100, 1)], None, VoteKind.NO_RATE),
        ([(OK, 1, 2)], 20.0, VoteKind.TOO_FEW_CALLS),
        ([(OK, 1, 1)], 20.0, VoteKind.TOO_FEW_CALLS),
    ],
)
def test_vote_kind(
    rows: list[tuple[Outcome, int, int]], recent_call_rate: float | None, kind: VoteKind
) -> None:
    counts = org(*rows)
    counts.recent_call_rate = recent_call_rate
    assert vote_kind(counts, SETTINGS) is kind


def test_vote_kinds_agree_with_votes() -> None:
    voting = {VoteKind.SPANS, VoteKind.ONE_SPAN, VoteKind.ERRORS_FAILING}
    inactive = {VoteKind.NO_RATE, VoteKind.TOO_FEW_CALLS}
    orgs: dict[int, OrgCounts] = {}
    for spans, failed, errors, weight, rate in product(
        (0, 1, 2, 5), (0, 1, 3), (0, 1, 3), (1, 50), (None, 0.1, 3.0, 4.0, 100.0)
    ):
        if spans or failed or errors:
            counts = org((OK, weight, spans), (SERVER_ERROR, weight, failed), (ERROR, 1, errors))
            counts.recent_call_rate = rate
            orgs[len(orgs)] = counts
    window = WindowCounts("stripe", BUCKET, orgs)

    for counts in orgs.values():
        kind = vote_kind(counts, SETTINGS)
        assert (kind in voting) is votes(counts, SETTINGS), counts
        assert (kind in inactive) is not is_active(counts, SETTINGS), counts
    kinds = window.vote_kinds(SETTINGS)
    assert set(kinds) == set(VoteKind)
    assert kinds.total() == len(orgs)
    assert sum(kinds[kind] for kind in voting) == window.active_orgs(SETTINGS)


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


def test_recent_call_rates(client: Client) -> None:
    def window(bucket: int, *rows: tuple[int, int, Outcome, int, int]) -> dict[str, WindowCounts]:
        leaves = {"stripe": window_from_fields("stripe", bucket, fields(*rows), FAILURES)}
        read_recent_call_rates(client, 30, "backend", leaves, 0.5)
        return leaves

    # Org 1 sends 10 calls a window. Org 2 only sends errors, so it has no history.
    for bucket in (BUCKET, BUCKET + 30):
        leaves = window(bucket, (1, 1, OK, 1, 10), (2, 1, ERROR, 1, 5))
        record_recent_call_rates(client, 30, "backend", leaves, 0.5)
    key = org_rates_key(30, "backend", "stripe", BUCKET)
    assert client.hgetall(key) == {"1": f"{BUCKET + 30}:7.500:5.000"}
    assert ORG_RATES_PERIOD_SECONDS < client.ttl(key) <= 2 * ORG_RATES_PERIOD_SECONDS

    # Two windows with no spans count as no calls. A window with only errors keeps them.
    leaves = window(BUCKET + 120, (1, 1, ERROR, 1, 3), (2, 1, ERROR, 1, 5))
    assert leaves["stripe"].orgs[1].recent_call_rate == 7.5 / 4
    assert leaves["stripe"].orgs[2].recent_call_rate is None
    record_recent_call_rates(client, 30, "backend", leaves, 0.5)
    assert client.hgetall(key) == {"1": f"{BUCKET + 120}:1.875:1.875"}

    # Once it decays to almost nothing, the org has no rate, and none is saved for it.
    leaves = window(BUCKET + 300, (1, 1, ERROR, 1, 3))
    assert leaves["stripe"].orgs[1].recent_call_rate is None
    record_recent_call_rates(client, 30, "backend", leaves, 0.5)
    assert client.hgetall(key) == {"1": f"{BUCKET + 120}:1.875:1.875"}


def test_a_retry_doesnt_add_the_window_to_recent_call_rates_twice(client: Client) -> None:
    def scored(bucket: int) -> dict[str, WindowCounts]:
        leaves = {
            "stripe": window_from_fields("stripe", bucket, fields((1, 1, OK, 1, 10)), FAILURES)
        }
        read_recent_call_rates(client, 30, "backend", leaves, 0.5)
        record_recent_call_rates(client, 30, "backend", leaves, 0.5)
        return leaves

    scored(BUCKET)
    scored(BUCKET + 30)
    once = client.hgetall(org_rates_key(30, "backend", "stripe", BUCKET))
    retry = scored(BUCKET + 30)
    assert client.hgetall(org_rates_key(30, "backend", "stripe", BUCKET)) == once
    # It votes against the recent call rate from before the window, like the first try did.
    assert retry["stripe"].orgs[1].recent_call_rate == 5.0


def test_a_retry_votes_the_same_when_the_rate_rounds_up(client: Client) -> None:
    # Two missed windows decay this to 2.99975, just under org_min_recent_call_rate.
    client.hset(org_rates_key(30, "backend", "stripe", BUCKET), "1", f"{BUCKET}:11.999:")

    def scored() -> OrgCounts:
        leaves = {
            "stripe": window_from_fields(
                "stripe", BUCKET + 90, fields((1, 1, ERROR, 1, 3)), FAILURES
            )
        }
        read_recent_call_rates(client, 30, "backend", leaves, 0.5)
        record_recent_call_rates(client, 30, "backend", leaves, 0.5)
        return leaves["stripe"].orgs[1]

    first = scored()
    retry = scored()
    assert first.recent_call_rate == retry.recent_call_rate == 3.0
    assert vote_kind(first, SETTINGS) == vote_kind(retry, SETTINGS) == VoteKind.ERRORS_FAILING


# The first window of a period.
PERIOD_START = BUCKET - BUCKET % ORG_RATES_PERIOD_SECONDS + ORG_RATES_PERIOD_SECONDS


def score(client: Client, bucket: int) -> OrgCounts:
    """Read and record a window where org 1 made 10 calls."""
    leaves = {"stripe": window_from_fields("stripe", bucket, fields((1, 1, OK, 1, 10)), FAILURES)}
    read_recent_call_rates(client, 30, "backend", leaves, 0.5)
    record_recent_call_rates(client, 30, "backend", leaves, 0.5)
    return leaves["stripe"].orgs[1]


def test_a_new_period_reads_the_rate_from_the_period_before(client: Client) -> None:
    score(client, PERIOD_START - 30)
    before = org_rates_key(30, "backend", "stripe", PERIOD_START - 30)
    after = org_rates_key(30, "backend", "stripe", PERIOD_START)
    assert before != after
    assert client.hgetall(before) == {"1": f"{PERIOD_START - 30}:5.000:"}

    assert score(client, PERIOD_START).recent_call_rate == 5.0
    assert client.hgetall(before) == {"1": f"{PERIOD_START - 30}:5.000:"}
    assert client.hgetall(after) == {"1": f"{PERIOD_START}:7.500:5.000"}

    # A retry reads the new hash, and gets the same rate as the first try.
    assert score(client, PERIOD_START).recent_call_rate == 5.0
    assert client.hgetall(after) == {"1": f"{PERIOD_START}:7.500:5.000"}
    assert score(client, PERIOD_START + 30).recent_call_rate == 7.5


def test_an_org_that_stays_silent_for_two_periods_has_no_rate(client: Client) -> None:
    score(client, PERIOD_START - 30)

    # A window only reads its own period's hash and the one before it.
    silent = score(client, PERIOD_START + 2 * ORG_RATES_PERIOD_SECONDS)
    assert client.exists(org_rates_key(30, "backend", "stripe", PERIOD_START - 30))
    assert silent.recent_call_rate is None
