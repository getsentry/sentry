"""Set the time ranges for the incident, its baselines and nearby changes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sentry.anomaly_detection.contracts import INGEST_DELAY
from sentry.anomaly_detection.inputs.query import utc
from sentry.constants import MAX_ROLLUP_POINTS
from sentry.models.organization import Organization
from sentry.utils.dates import outside_retention_with_modified_start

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
    """A UTC time range that excludes its end."""

    start: datetime
    end: datetime

    def __contains__(self, at: datetime) -> bool:
        return self.start <= at < self.end


@dataclass(frozen=True)
class IncidentWindows:
    incident: Period
    recent: Period
    hour_before: Period
    preceding_day: Period
    changes: Period
    deploys: Period
    new_issues: Period
    complete_through: datetime  # The end of the last minute with all its events.

    @property
    def timeseries(self) -> Period:
        return Period(self.preceding_day.start, self.incident.end)

    def can_measure(self, organization: Organization) -> bool:
        """Avoid treating a truncated baseline as measured zero traffic."""
        period = self.timeseries
        if period.end - period.start > MAX_ROLLUP_POINTS * ONE_MINUTE:
            return False
        _, retained_start = outside_retention_with_modified_start(
            period.start, period.end, organization
        )
        return retained_start <= period.start

    @classmethod
    def from_start(
        cls, started_at: datetime | str, *, ended_at: datetime | None = None, now: datetime
    ) -> IncidentWindows:
        start = utc(started_at).replace(second=0, microsecond=0)
        end = ended_at or max(now, start + ONE_MINUTE)
        return cls(
            incident=Period(start, end),
            recent=Period(max(start, end - _RECENT), end),
            hour_before=Period(start - _HOUR, start),
            preceding_day=Period(start - _DAY, start),
            changes=Period(start - _CHANGE_LOOKBACK, end),
            deploys=Period(start - _CHANGE_LOOKBACK, min(end, start + _DEPLOY_LOOKAHEAD)),
            new_issues=Period(start - _NEW_ISSUE_LOOKBACK, end),
            complete_through=min(end, now - INGEST_DELAY).replace(second=0, microsecond=0),
        )
