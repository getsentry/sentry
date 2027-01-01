from collections import deque
from collections.abc import Sequence
from datetime import timedelta

from sentry.anomaly_detection.checkpoint import codec
from sentry.anomaly_detection.contracts import (
    AnomalyKey,
    ChangeType,
    Episode,
    Metric,
    Minute,
    SeriesKey,
    Signal,
    Urgency,
    utc_minute,
)
from sentry.anomaly_detection.evaluation.deviations import MinuteCheck, SeriesState
from sentry.anomaly_detection.evaluation.organization import (
    AnomalyDecision,
    AnomalyEvidence,
    Checkpoint,
    EvaluatorState,
)
from sentry.anomaly_detection.evaluation.series import samples_key
from sentry.anomaly_detection.state import set_state

SLOWDOWN_START = utc_minute(2025, 1, 1, 12)
# When detection has just evaluated a series stored with `store_slowdown`.
SLOWDOWN_CHECKED_AT = SLOWDOWN_START + timedelta(minutes=12)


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


def store_slowdown(
    organization_id: int,
    key: SeriesKey,
    latest: Sequence[float | None],
    *,
    samples: float = 100.0,
    is_open: bool = True,
    last_closed_at: Minute | None = None,
) -> None:
    """Store an evaluator checkpoint with a slowdown from 400 ms to 1,200 ms on `key`.

    `latest` holds the last evaluated minutes, which end 2 minutes before `SLOWDOWN_CHECKED_AT`.
    """
    next_minute = Minute(SLOWDOWN_CHECKED_AT - timedelta(minutes=2))
    first = next_minute - len(latest) * timedelta(minutes=1)
    checks = [
        MinuteCheck(
            Minute(first + offset * timedelta(minutes=1)),
            is_flagged=value is not None and value >= 600.0,
            actual=value,
        )
        for offset, value in enumerate(latest)
    ]
    episode = Episode(
        key,
        ChangeType.SLOWDOWN,
        SLOWDOWN_START,
        actual=1200.0,
        expected=400.0,
        confidence=0.9,
    )
    state = EvaluatorState()
    state.deviations.series_states[key] = SeriesState(
        recent_minutes=deque(checks, maxlen=5),
        active_episode=episode if is_open else None,
        last_closed_at=last_closed_at,
    )
    checkpoint = Checkpoint(
        {samples_key(key): {check.minute: samples for check in checks}}, {}, state
    )
    set_state(organization_id, next_minute=next_minute, checkpoint=codec.encode(checkpoint))
