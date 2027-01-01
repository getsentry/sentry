"""Whether a slowdown is over, from the latest minutes the detector evaluated."""

from __future__ import annotations

from datetime import timedelta
from itertools import islice

from django.utils import timezone

from sentry.anomaly_detection.checkpoint.codec import decode
from sentry.anomaly_detection.contracts import SeriesKey
from sentry.anomaly_detection.evaluation.deviations import DeviationTrackerConfig
from sentry.anomaly_detection.evaluation.series import samples_key
from sentry.anomaly_detection.state import get_state

# As many minutes as it takes to open a slowdown.
_RECOVERED_MINUTES = 3
# Minutes are evaluated about 2 minutes after they end. Past this, detection is behind and its
# latest minutes don't describe the present.
_MAX_LAG = timedelta(minutes=5)


def has_slowdown_recovered(organization_id: int, key: SeriesKey) -> bool:
    """
    Whether the detector closed the slowdown on this series, or its latest minutes all count
    toward closing it. Closing takes at least 10 such minutes, so an open slowdown can already
    be over. False when the detector can't tell.
    """
    stored = get_state(organization_id)
    if stored is None or stored.next_minute < timezone.now() - _MAX_LAG:
        return False
    checkpoint = decode(stored.checkpoint)
    if checkpoint is None:
        return False
    state = checkpoint.state.deviations.series_states.get(key)
    if state is None:
        return False
    latest = list(islice(reversed(state.recent_minutes), _RECOVERED_MINUTES))
    episode = state.active_episode
    if episode is None:
        # Only an observed recovery sets last_closed_at. Other ways to end an episode reset it.
        return state.last_closed_at is not None and not any(check.is_flagged for check in latest)
    config = DeviationTrackerConfig()
    samples = checkpoint.series.get(samples_key(key), {})
    return len(latest) == _RECOVERED_MINUTES and all(
        check.actual is not None
        and check.actual < episode.expected * config.min_change_ratio
        and (samples.get(check.minute) or 0) >= config.min_samples_per_minute
        for check in latest
    )
