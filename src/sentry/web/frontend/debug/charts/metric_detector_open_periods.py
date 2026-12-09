import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TypedDict

from sentry.workflow_engine.types import DetectorPriorityLevel

ACTIVITY_VALUES: dict[DetectorPriorityLevel, str | None] = {
    DetectorPriorityLevel.OK: None,
    DetectorPriorityLevel.MEDIUM: "medium",
    DetectorPriorityLevel.HIGH: "high",
}


class OpenPeriodActivity(TypedDict):
    id: str
    type: str
    value: str | None
    dateCreated: str
    eventId: None


class OpenPeriod(TypedDict):
    id: str
    groupId: str
    shortId: str
    start: str
    end: str | None
    isOpen: bool
    activities: list[OpenPeriodActivity]


@dataclass(frozen=True)
class OpenPeriodIdentity:
    first_open_period_id: int
    group_id: str
    short_id: str


@dataclass(frozen=True)
class EvaluatedBucket:
    start_ms: int
    end_ms: int
    priority: DetectorPriorityLevel


@dataclass(frozen=True)
class AlertingRun:
    alerting_buckets: Sequence[EvaluatedBucket]
    resolving_bucket: EvaluatedBucket | None


def format_timestamp(timestamp_ms: int) -> str:
    return datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_evaluated_buckets(
    priorities: Sequence[DetectorPriorityLevel],
    bucket_starts_ms: Sequence[int],
    interval_seconds: int,
) -> list[EvaluatedBucket]:
    interval_ms = interval_seconds * 1000

    return [
        EvaluatedBucket(start_ms=start_ms, end_ms=start_ms + interval_ms, priority=priority)
        for start_ms, priority in zip(bucket_starts_ms, priorities)
    ]


def is_alerting(bucket: EvaluatedBucket) -> bool:
    return bucket.priority > DetectorPriorityLevel.OK


def find_alerting_runs(evaluated_buckets: Sequence[EvaluatedBucket]) -> list[AlertingRun]:
    consecutive_runs = [
        list(run) for _, run in itertools.groupby(evaluated_buckets, key=is_alerting)
    ]

    return [
        AlertingRun(alerting_buckets=run, resolving_bucket=next_run[0] if next_run else None)
        for run, next_run in itertools.zip_longest(consecutive_runs, consecutive_runs[1:])
        if is_alerting(run[0])
    ]


def get_priority_changes(alerting_buckets: Sequence[EvaluatedBucket]) -> list[EvaluatedBucket]:
    later_changes = [
        bucket
        for previous_bucket, bucket in itertools.pairwise(alerting_buckets)
        if bucket.priority != previous_bucket.priority
    ]

    return [alerting_buckets[0], *later_changes]


def build_activity(
    activity_id: int, activity_type: str, bucket: EvaluatedBucket
) -> OpenPeriodActivity:
    return {
        "id": str(activity_id),
        "type": activity_type,
        "value": ACTIVITY_VALUES[bucket.priority],
        "dateCreated": format_timestamp(bucket.end_ms),
        "eventId": None,
    }


def build_activities(alerting_run: AlertingRun, first_activity_id: int) -> list[OpenPeriodActivity]:
    priority_changes = get_priority_changes(alerting_run.alerting_buckets)

    activities = [
        build_activity(
            activity_id=first_activity_id + position,
            activity_type="opened" if position == 0 else "status_change",
            bucket=bucket,
        )
        for position, bucket in enumerate(priority_changes)
    ]

    if alerting_run.resolving_bucket is None:
        return activities

    closed_activity = build_activity(
        activity_id=first_activity_id + len(activities),
        activity_type="closed",
        bucket=alerting_run.resolving_bucket,
    )

    return [*activities, closed_activity]


def build_open_period(
    alerting_run: AlertingRun, open_period_id: int, identity: OpenPeriodIdentity
) -> OpenPeriod:
    first_alerting_bucket = alerting_run.alerting_buckets[0]

    resolving_bucket = alerting_run.resolving_bucket

    return {
        "id": str(open_period_id),
        "groupId": identity.group_id,
        "shortId": identity.short_id,
        "start": format_timestamp(first_alerting_bucket.start_ms),
        "end": format_timestamp(resolving_bucket.start_ms) if resolving_bucket else None,
        "isOpen": resolving_bucket is None,
        "activities": build_activities(alerting_run, first_activity_id=open_period_id * 10),
    }


def build_open_periods(
    priorities: Sequence[DetectorPriorityLevel],
    bucket_starts_ms: Sequence[int],
    interval_seconds: int,
    identity: OpenPeriodIdentity,
) -> list[OpenPeriod]:
    evaluated_buckets = build_evaluated_buckets(priorities, bucket_starts_ms, interval_seconds)

    alerting_runs = find_alerting_runs(evaluated_buckets)

    return [
        build_open_period(alerting_run, identity.first_open_period_id + position, identity)
        for position, alerting_run in enumerate(alerting_runs)
    ]
