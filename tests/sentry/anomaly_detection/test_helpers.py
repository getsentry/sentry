from datetime import datetime

from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Episode,
    Metric,
    Signal,
    Urgency,
)
from sentry.anomaly_detection.evaluation.organization import AnomalyDecision, AnomalyEvidence


class NoFootprints:
    """A footprint source for evaluations that need no trace evidence."""

    def footprint(self, episode: Episode, observation_end: datetime, /) -> None:
        return None


def anomaly_decision(
    project_id: int,
    timestamp: datetime,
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
