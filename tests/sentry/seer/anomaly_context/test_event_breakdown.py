from sentry.seer.anomaly_context.event_breakdown import compare_values
from sentry.seer.anomaly_context.seer_payload import BreakdownRow
from sentry.seer.anomaly_context.snuba_measurements import FieldValue
from tests.sentry.seer.anomaly_context.test_helpers import WINDOWS, readings

_TOTALS: dict[int, float] = {-600: 100, -1: 120, 0: 50}


def test_shares_include_events_outside_the_top_values() -> None:
    new, unset = _rows({"v2": {0: 30}, None: {-600: 25, -1: 60, 0: 10}})

    assert (new["incidentShare"], new["baselineShare"], new["preceding24hShare"]) == (0.6, 0, 0)
    assert (unset["incidentShare"], unset["baselineShare"]) == (0.2, 0.5)
    assert unset["preceding24hShare"] == 85 / 220


def test_an_earlier_burst_of_the_same_value_is_reported() -> None:
    repeated, new = _rows({"nightly": {-600: 40, 0: 45}, "v2": {0: 5}})

    assert repeated["earlierBursts"] is not None
    assert repeated["earlierBursts"]["count"] == 1
    assert repeated["preceding24hPeak"] == 40
    assert new["earlierBursts"] is not None
    assert new["earlierBursts"]["count"] == 0


def test_late_events_cannot_produce_shares_above_one() -> None:
    [row] = _rows({"v2": {0: 51}})
    assert row["incidentShare"] == 1


def _rows(values: dict[FieldValue, dict[int, float]]) -> list[BreakdownRow]:
    # The queries return every minute, with zeros for the ones without events.
    quiet = dict.fromkeys(_TOTALS, 0.0)
    return compare_values(
        "release",
        "count()",
        values={value: readings(quiet | counts) for value, counts in values.items()},
        totals=readings(_TOTALS),
        windows=WINDOWS,
    )["rows"]
