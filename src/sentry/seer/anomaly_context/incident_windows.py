"""Set the time ranges for the incident, its baselines and nearby changes.

The previous hour and the full 24 hours of history both end at the start
of the first incident minute. That minute belongs to the incident.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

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
    """A UTC time range that includes its start and excludes its end."""

    start: datetime
    end: datetime

    def __contains__(self, at: datetime) -> bool:
        return self.start <= at < self.end


@dataclass(frozen=True)
class IncidentWindows:
    now: datetime  # Ingestion completeness is relative to now, even for historical queries.
    incident: Period
    recent: Period  # The incident's last 15 minutes.
    hour_before: Period
    preceding_day: Period  # The 24 hours up to the start.
    changes: Period
    deploys: Period
    new_issues: Period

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
        cls, started_at: datetime | str, now: datetime, *, ended_at: datetime | None = None
    ) -> IncidentWindows:
        start = utc(started_at).replace(second=0, microsecond=0)
        end = ended_at or max(now, start + ONE_MINUTE)
        return cls(
            now=now,
            incident=Period(start, end),
            recent=Period(max(start, end - _RECENT), end),
            hour_before=Period(start - _HOUR, start),
            preceding_day=Period(start - _DAY, start),
            changes=Period(start - _CHANGE_LOOKBACK, end),
            deploys=Period(start - _CHANGE_LOOKBACK, min(end, start + _DEPLOY_LOOKAHEAD)),
            new_issues=Period(start - _NEW_ISSUE_LOOKBACK, end),
        )


def iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
