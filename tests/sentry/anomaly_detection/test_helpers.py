from datetime import datetime

from sentry.anomaly_detection.contracts import Episode


class NoFootprints:
    """A footprint source for evaluations that need no trace evidence."""

    def footprint(self, episode: Episode, observation_end: datetime, /) -> None:
        return None
