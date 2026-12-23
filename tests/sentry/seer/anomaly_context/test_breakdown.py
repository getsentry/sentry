from __future__ import annotations

from sentry.seer.anomaly_context.breakdown import (
    BASELINE_ROWS,
    ValueCount,
    break_down,
)
from sentry.seer.anomaly_context.types import Breakdown
from tests.sentry.seer.anomaly_context.test_helpers import WINDOWS, readings


def _break_down(baseline: list[ValueCount]) -> Breakdown:
    return break_down(
        "release",
        "count()",
        incident=[ValueCount("2.0", 30), ValueCount(None, 10)],
        baseline=baseline,
        readings=readings([20, 20], hour_before=2),
        windows=WINDOWS,
    )


def test_rows_are_shares_of_every_event() -> None:
    new, unset = _break_down([ValueCount(None, 60)])["rows"]

    assert (new["incidentShare"], new["baseline"], new["baselineShare"]) == (0.75, 0, 0)
    assert (unset["incidentShare"], unset["baseline"], unset["baselineShare"]) == (0.25, 60, 0.5)


def test_a_value_below_a_full_page_is_unknown_and_not_zero() -> None:
    compared = _break_down([ValueCount(str(i), 1) for i in range(BASELINE_ROWS)])

    assert compared["rows"][0]["baseline"] is None
    assert "2.0: 30 (75%) vs baseline unknown" in compared["summary"]
