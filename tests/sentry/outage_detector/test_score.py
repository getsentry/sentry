import math

import pytest

from sentry.outage_detector.score import binomial_tail_score, score_window
from sentry.outage_detector.settings import ClassSettings

SETTINGS = ClassSettings()


def brute_force_score(k: int, n: int, p: float) -> float:
    tail = sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1))
    return -math.log10(tail)


@pytest.mark.parametrize(
    "k,n,p,score",
    [
        # 200 active orgs at a 1% baseline.
        (10, 200, 0.01, 4.4),
        (20, 200, 0.01, 13.5),
        (60, 200, 0.01, 68.8),
        # At or below the expected count.
        (2, 200, 0.01, 0.0),
        (0, 200, 0.01, 0.0),
        (0, 0, 0.01, 0.0),
        (200, 200, 0.01, 400.0),
        # A share outside (0, 1) gets clamped instead of crashing.
        (1, 200, 0.0, 6.7),
        (1, 1, 1.0, 0.0),
    ],
)
def test_binomial_tail_score(k: int, n: int, p: float, score: float) -> None:
    assert binomial_tail_score(k, n, p) == pytest.approx(score, abs=0.05)


@pytest.mark.parametrize("k,n,p", [(7, 10, 0.5), (15, 120, 0.05), (40, 300, 0.02)])
def test_binomial_tail_score_matches_brute_force(k: int, n: int, p: float) -> None:
    assert binomial_tail_score(k, n, p) == pytest.approx(brute_force_score(k, n, p), rel=1e-9)


@pytest.mark.parametrize(
    "failing,active,baseline,recent,abnormal,suspect,fast_confirm",
    [
        (0, 200, 0.01, 200.0, False, False, False),
        # Scores 4.4 at a 5% share: abnormal, not suspect.
        (10, 200, 0.01, 200.0, True, False, False),
        (20, 200, 0.01, 200.0, True, True, False),
        (60, 200, 0.01, 200.0, True, True, True),
        # A high baseline raises the share suspect needs to 3 × 10%.
        (50, 200, 0.10, 200.0, True, False, False),
        # Exactly 3 × 10%, though 3 * 0.1 is a hair over 0.3.
        (60, 200, 0.10, 200.0, True, True, False),
        # Too few failing orgs, however unlikely.
        (9, 20, 0.01, 100.0, True, False, False),
        # Suspect needs enough active orgs usually, whatever this window has.
        (20, 200, 0.01, None, True, False, False),
        (20, 200, 0.01, 20.0, True, False, False),
        (12, 20, 0.01, 100.0, True, True, False),
        # A 3% share on a big dependency scores high, but it's under suspect's 5% minimum.
        (120, 4000, 0.01, 4000.0, True, False, False),
        # A baseline of 0 is floored, so failures don't score as impossible.
        (1, 200, 0.0, 200.0, False, False, False),
        # 2 of 20 at the floored baseline scores 3.7, but abnormal needs 3 failing orgs.
        (2, 20, 0.0, 20.0, False, False, False),
        (3, 30, 0.0, 30.0, True, False, False),
        # A flaky dependency clears fast confirm's 25% but not suspect's 3 × 9%.
        (260, 1000, 0.09, 1000.0, True, False, False),
    ],
)
def test_score_window(
    failing: int,
    active: int,
    baseline: float,
    recent: float | None,
    abnormal: bool,
    suspect: bool,
    fast_confirm: bool,
) -> None:
    result = score_window(failing, active, baseline, recent, SETTINGS)
    assert (result.abnormal, result.suspect, result.fast_confirm) == (
        abnormal,
        suspect,
        fast_confirm,
    )


def test_score_window_uses_class_thresholds() -> None:
    strict = ClassSettings(suspect_score=100.0)
    assert score_window(20, 200, 0.01, 200.0, SETTINGS).suspect
    assert not score_window(20, 200, 0.01, 200.0, strict).suspect


def test_score_window_suspect_is_abnormal_with_a_higher_abnormal_minimum() -> None:
    settings = ClassSettings(abnormal_min_failing_orgs=15)
    result = score_window(12, 20, 0.01, 100.0, settings)
    assert (result.abnormal, result.suspect) == (True, True)


def test_score_window_burst_of_active_orgs_on_a_small_dependency() -> None:
    settings = ClassSettings(min_failing_orgs=6, min_active_orgs=15)
    burst = score_window(6, 15, 0.005, 2.5, settings)
    assert burst.score >= settings.suspect_score
    assert not burst.suspect
    assert score_window(6, 15, 0.005, 15.0, settings).suspect
