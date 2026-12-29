import math
from dataclasses import dataclass

from sentry.outage_detector.settings import ClassSettings


def binomial_tail_score(k: int, n: int, p: float) -> float:
    """-log10 of the chance that k or more of n orgs fail, if each fails with probability p."""
    if k <= 0 or n <= 0 or k <= n * p:
        return 0.0
    p = min(max(p, 1e-9), 1 - 1e-9)
    log_first = (
        math.lgamma(n + 1)
        - math.lgamma(k + 1)
        - math.lgamma(n - k + 1)
        + k * math.log(p)
        + (n - k) * math.log1p(-p)
    )
    # Past the mean each term is smaller than the last, so the sum converges fast.
    total = term = 1.0
    for i in range(k, n):
        term *= (n - i) / (i + 1) * p / (1 - p)
        total += term
        if term < 1e-12 * total:
            break
    return max(0.0, -(log_first + math.log(total)) / math.log(10))


# Scores and shares that should land on a threshold can come out a hair off it, like
# 2.9999999999999996 for a score of 3, or 0.30000000000000004 for a share of 3 × 0.1.
TOLERANCE = 1e-9


@dataclass(frozen=True)
class WindowScore:
    failing: int
    active: int
    baseline: float
    score: float
    share: float
    abnormal: bool
    suspect: bool
    fast_confirm: bool


def score_window(
    failing: int,
    active: int,
    baseline_share: float,
    recent_active_orgs: float | None,
    settings: ClassSettings,
) -> WindowScore:
    baseline = max(baseline_share, settings.min_baseline_share)
    score = binomial_tail_score(failing, active, baseline)
    passes = score + TOLERANCE
    share = failing / active if active else 0.0
    share_passes = share + TOLERANCE
    suspect_share = max(settings.suspect_baseline_multiple * baseline, settings.suspect_min_share)
    # Use the dependency's usual active orgs, so a burst of orgs can't make a small dependency
    # eligible. Orgs whose calls hang drop out of an outage's windows, but the usual count leaves
    # those windows out.
    suspect = (
        failing >= settings.min_failing_orgs
        and (recent_active_orgs or 0) >= settings.min_active_orgs
        and passes >= settings.suspect_score
        and share_passes >= suspect_share
    )
    return WindowScore(
        failing=failing,
        active=active,
        baseline=baseline,
        score=score,
        share=share,
        abnormal=suspect
        or (
            failing >= settings.abnormal_min_failing_orgs
            and passes >= settings.abnormal_score
            and share_passes >= suspect_share / 2
        ),
        suspect=suspect,
        fast_confirm=(
            suspect
            and passes >= settings.fast_confirm_score
            and share_passes >= settings.fast_confirm_min_share
        ),
    )
