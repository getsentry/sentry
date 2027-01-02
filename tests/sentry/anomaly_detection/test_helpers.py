from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime

from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Episode,
    Hour,
    Metric,
    Minute,
    SeriesKey,
    SeriesRow,
    Signal,
    Urgency,
)
from sentry.anomaly_detection.evaluation.organization import AnomalyDecision, AnomalyEvidence
from sentry.anomaly_detection.frame import HOURLY, MINUTELY, Frame, Interval


def minute_frames(rows: Iterable[SeriesRow[Minute]]) -> list[Frame[Minute]]:
    """The Frames that hold `rows`, for any mix of projects and minutes."""
    return _frames(MINUTELY, rows)


def hour_frames(rows: Iterable[SeriesRow[Hour]]) -> list[Frame[Hour]]:
    """The Frames that hold `rows`, for any mix of projects and hours."""
    return _frames(HOURLY, rows)


def _frames[T: datetime](interval: Interval[T], rows: Iterable[SeriesRow[T]]) -> list[Frame[T]]:
    measurements: dict[tuple[T, int], dict[SeriesKey, float | None]] = defaultdict(dict)
    for row in rows:
        measurements[row.ts, row.key.project_id][row.key] = row.value
    return [
        Frame(interval, bucket, project_id, values)
        for (bucket, project_id), values in measurements.items()
    ]


class NoFootprints:
    """A footprint source for evaluations that need no trace evidence."""

    def footprint(self, episode: Episode, detected_at: Minute, observation_end: Minute, /) -> None:
        return None


def anomaly_decision(
    project_id: int,
    timestamp: Minute,
    *,
    group_key: str = "group",
    urgency: Urgency = Urgency.MEDIUM,
    is_resolved: bool = False,
    title: str = "Errors increased",
    evidence: AnomalyEvidence | None = None,
) -> AnomalyDecision:
    return AnomalyDecision(
        group_key=AnomalyKey(group_key),
        project_id=project_id,
        timestamp=timestamp,
        urgency=urgency,
        is_resolved=is_resolved,
        title=title,
        evidence=evidence
        or {
            "signal": Signal.ERRORS,
            "change_type": ChangeType.SPIKE,
            "started_at": timestamp.isoformat(),
            "metric": Metric.COUNT,
            "series": {"dataset": "errors", "aggregate": "count()", "query": ""},
        },
        env="production",
    )
