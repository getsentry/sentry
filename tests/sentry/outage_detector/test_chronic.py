import pytest

from sentry.outage_detector.chronic import (
    FAILURE_RATES_PERIOD_SECONDS,
    FailureRate,
    add_vote,
    add_votes,
    chronic_orgs,
    is_chronic,
    read_failure_rates,
    record_failure_rates,
)
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client
from sentry.outage_detector.windows import OrgCounts, WindowCounts
from sentry.utils import redis

SETTINGS = ClassSettings()
BUCKET = 1700000010
HOUR = 3600
HEALTHY = OrgCounts(ok_calls=10, real_spans=10)
FAILING = OrgCounts(ok_calls=5, failures=5, real_spans=10, real_failures=5)
QUIET = OrgCounts(ok_calls=1, real_spans=1)


@pytest.fixture(params=["default", "cluster"])
def client(request: pytest.FixtureRequest) -> Client:
    return redis.redis_clusters.get(request.param)


def test_a_vote_counts_half_as_much_after_each_half_life() -> None:
    rate = add_vote(None, BUCKET, True, SETTINGS)
    assert rate == FailureRate(BUCKET, 1.0, 1.0, BUCKET)

    later = BUCKET + SETTINGS.chronic_half_life_hours * HOUR
    rate = add_vote(rate, later, False, SETTINGS)

    assert rate == FailureRate(later, 1.5, 0.5, BUCKET)
    assert rate.rate == pytest.approx(1 / 3)


@pytest.mark.parametrize(
    "history_hours,failure_rate,chronic",
    [(23, 1.0, False), (24, 1.0, True), (24, 0.8, True), (24, 0.79, False)],
)
def test_an_org_is_chronic_after_a_day_of_history_with_a_high_rate(
    history_hours: int, failure_rate: float, chronic: bool
) -> None:
    rate = FailureRate(BUCKET, 100.0, 100 * failure_rate, BUCKET - history_hours * HOUR)
    assert is_chronic(rate, BUCKET, SETTINGS) is chronic


def test_an_old_org_that_rarely_votes_isnt_chronic() -> None:
    # It failed every time it voted, once an hour for two days.
    rate = add_vote(None, BUCKET - 48 * HOUR, True, SETTINGS)
    for hours_ago in range(47, -1, -1):
        rate = add_vote(rate, BUCKET - hours_ago * HOUR, True, SETTINGS)
    assert rate.rate == 1.0
    assert not is_chronic(rate, BUCKET, SETTINGS)

    for window in range(1, 5):
        rate = add_vote(rate, BUCKET + window * 30, True, SETTINGS)
    assert is_chronic(rate, BUCKET + 120, SETTINGS)


def test_an_org_that_stops_voting_isnt_chronic_once_its_windows_decay() -> None:
    last_vote = BUCKET - 24 * HOUR
    rate = FailureRate(last_vote, 21.0, 21.0, last_vote - 24 * HOUR)
    assert is_chronic(rate, last_vote, SETTINGS)
    # Two half-lives later its 21 windows count about 5.
    assert not is_chronic(rate, BUCKET, SETTINGS)


def test_a_new_org_isnt_chronic() -> None:
    assert not is_chronic(None, BUCKET, SETTINGS)


def test_a_recovering_org_stops_being_chronic() -> None:
    # It failed in every 30-second window for days, then stopped failing.
    rate = FailureRate(BUCKET, 2077.0, 2077.0, BUCKET - 72 * HOUR)
    chronic_after = {}
    for window in range(1, 9 * 60 + 1):
        bucket = BUCKET + window * 30
        rate = add_vote(rate, bucket, False, SETTINGS)
        chronic_after[window / 120] = is_chronic(rate, bucket, SETTINGS)

    assert chronic_after[3.5]
    assert not chronic_after[4.5]


def test_only_voting_orgs_are_chronic_or_get_a_vote() -> None:
    old = BUCKET - 48 * HOUR
    rates = {org_id: FailureRate(BUCKET - 30, 25.0, 25.0, old) for org_id in (1, 2, 3)}
    window = WindowCounts("stripe", BUCKET, {1: FAILING, 2: HEALTHY, 3: QUIET, 4: FAILING})

    assert chronic_orgs(window, rates, SETTINGS) == {1, 2}
    votes = add_votes(window, rates, SETTINGS)
    assert sorted(votes) == [1, 2, 4]
    assert votes[2].failures == pytest.approx(25.0, rel=1e-3)
    assert votes[2].weight == pytest.approx(26.0, rel=1e-3)
    assert votes[4] == FailureRate(BUCKET, 1.0, 1.0, BUCKET)


@pytest.mark.parametrize("periods_later,kept", [(0, True), (1, True), (2, False)])
def test_failure_rates_are_read_from_this_period_and_the_last(
    client: Client, periods_later: int, kept: bool
) -> None:
    rate = FailureRate(BUCKET, 12.5, 10.25, BUCKET - HOUR)
    record_failure_rates(client, 30, "backend", BUCKET, {"stripe": {1: rate}})

    later = BUCKET + periods_later * FAILURE_RATES_PERIOD_SECONDS
    window = WindowCounts("stripe", later, {1: HEALTHY, 2: HEALTHY})
    rates = read_failure_rates(client, 30, "backend", later, {"stripe": window})

    assert rates == {"stripe": {1: rate} if kept else {}}
