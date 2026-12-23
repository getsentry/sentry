"""The times an anomaly is compared over, and a series' readings in them."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sentry.anomaly_detection.contracts import Minute, as_minute
from sentry.anomaly_detection.evaluation.series import MinuteSeries

ONE_MINUTE = timedelta(minutes=1)
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)
_RECENT = timedelta(minutes=15)
_CHANGE_LOOKBACK = timedelta(hours=3)
# A rolling deploy can serve the new code before it is recorded as finished.
_DEPLOY_LOOKAHEAD = timedelta(minutes=15)
_NEW_ISSUE_LOOKBACK = timedelta(minutes=30)


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime

    def __contains__(self, at: datetime) -> bool:
        return self.start <= at < self.end


@dataclass(frozen=True)
class AnomalyWindows:
    incident: Period
    recent: Period  # The incident's last 15 minutes.
    hour_before: Period
    preceding_day: Period  # The 24 hours up to the start.
    day_before: Period  # The incident's own window, 24 hours earlier.
    changes: Period
    deploys: Period
    new_issues: Period

    @classmethod
    def of(cls, started_at: datetime, now: datetime) -> AnomalyWindows:
        # Readings are per minute, so the minute the anomaly started belongs to the incident.
        start = as_minute(started_at.astimezone(UTC).replace(second=0, microsecond=0))
        end = max(now, start + ONE_MINUTE)
        return cls(
            incident=Period(start, end),
            recent=Period(max(start, end - _RECENT), end),
            hour_before=Period(start - _HOUR, start),
            preceding_day=Period(start - _DAY, start),
            # Capped, so an incident over a day old isn't compared with itself.
            day_before=Period(start - _DAY, min(end - _DAY, start)),
            changes=Period(start - _CHANGE_LOOKBACK, end),
            deploys=Period(start - _CHANGE_LOOKBACK, min(end, start + _DEPLOY_LOOKAHEAD)),
            new_issues=Period(start - _NEW_ISSUE_LOOKBACK, end),
        )


@dataclass(frozen=True)
class MinuteReadings:
    """One aggregate per minute, and how many stored events each value was measured from."""

    values: MinuteSeries
    samples: MinuteSeries
    # Minutes whose events are still arriving, so they read low.
    incomplete: frozenset[Minute] = frozenset()

    def complete(self) -> MinuteReadings:
        return MinuteReadings(
            values={at: v for at, v in self.values.items() if at not in self.incomplete},
            samples={at: v for at, v in self.samples.items() if at not in self.incomplete},
        )

    def known(self, period: Period) -> list[float]:
        return [v for at, v in self.values.items() if at in period and v is not None]


def iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
