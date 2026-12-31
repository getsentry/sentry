from sentry.seer.anomaly_context.event_breakdown import BreakdownRow, compare_values
from sentry.seer.anomaly_context.snuba_measurements import FieldValue
from tests.sentry.seer.anomaly_context.test_helpers import WINDOWS, readings

_TOTALS: dict[int, float] = {-600: 100, -1: 120, 0: 50}


def test_shares_include_events_outside_the_top_values() -> None:
    new, unset = _rows({"v2": {0: 30}, None: {-600: 25, -1: 60, 0: 10}})

    assert (new["incident_share"], new["baseline_share"], new["preceding_24h_share"]) == (0.6, 0, 0)
    assert (unset["incident_share"], unset["baseline_share"]) == (0.2, 0.5)
    assert unset["preceding_24h_share"] == 85 / 220


def test_an_earlier_burst_of_the_same_value_is_reported() -> None:
    repeated, new = _rows({"nightly": {-600: 40, 0: 45}, "v2": {0: 5}})

    assert repeated["earlier_bursts"] is not None
    assert repeated["earlier_bursts"]["count"] == 1
    assert repeated["preceding_24h_peak"] == 40
    assert new["earlier_bursts"] is not None
    assert new["earlier_bursts"]["count"] == 0


def test_late_events_cannot_produce_shares_above_one() -> None:
    [row] = _rows({"v2": {0: 51}})
    assert row["incident_share"] == 1


def _rows(values: dict[FieldValue, dict[int, float]]) -> list[BreakdownRow]:
    # The queries return every minute, with zeros for the ones without events.
    quiet = dict.fromkeys(_TOTALS, 0.0)
    return compare_values(
        {value: readings(quiet | counts) for value, counts in values.items()},
        readings(_TOTALS),
        WINDOWS,
    )
