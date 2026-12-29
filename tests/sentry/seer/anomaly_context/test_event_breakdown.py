import pytest

from sentry.seer.anomaly_context.event_breakdown import BASELINE_ROWS, compare_event_shares
from sentry.seer.anomaly_context.investigation_scope import InconsistentReadsError
from sentry.seer.anomaly_context.seer_payload import Breakdown
from sentry.seer.anomaly_context.snuba_measurements import ValueCount
from tests.sentry.seer.anomaly_context.test_helpers import WINDOWS, readings


def test_shares_include_events_outside_the_top_rows() -> None:
    new, unset = _release_breakdown([ValueCount(None, 60)])["rows"]

    assert (new["incidentShare"], new["baselineShare"]) == (0.6, 0)
    assert (unset["incidentShare"], unset["baselineShare"]) == (0.2, 0.5)


def test_missing_release_on_a_full_page_has_unknown_baseline() -> None:
    compared = _release_breakdown([ValueCount(str(i), 1) for i in range(BASELINE_ROWS)])

    assert compared["rows"][0]["baseline"] is None
    assert compared["rows"][0]["baselineShare"] is None


def test_late_events_cannot_produce_shares_above_one() -> None:
    with pytest.raises(InconsistentReadsError):
        _release_breakdown([ValueCount("v2", 121)])


def _release_breakdown(baseline: list[ValueCount]) -> Breakdown:
    return compare_event_shares(
        "release",
        "count()",
        incident=[ValueCount("v2", 30), ValueCount(None, 10)],
        baseline=baseline,
        readings=readings({-1: 120, 0: 50}),
        windows=WINDOWS,
    )
