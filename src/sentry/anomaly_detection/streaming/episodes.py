"""What series analysis emits: changes to episodes, and progress through its input."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from sentry.anomaly_detection.contracts import (
    ChangeType,
    Episode,
    EpisodeActionKind,
    Minute,
    SeriesKey,
)
from sentry.anomaly_detection.streaming.observation import Progress

# Dev-only topic, keyed by organization ID, since episodes are grouped across its projects. It isn't registered in sentry-kafka-schemas.
EPISODES_TOPIC = "ad2-episodes"


class EpisodeValues(BaseModel):
    """An episode as a detector left it: the fields detectors write."""

    series_key: SeriesKey
    change_type: ChangeType
    start: datetime
    actual: float
    expected: float
    confidence: float
    detected_at: datetime | None = None
    ended_at: datetime | None = None
    peak_ratio: float
    open_ratio: float
    # When each escalation started, and the ratio it reached.
    escalations: list[tuple[datetime, float]] = Field(default_factory=list)
    recent_ratio: float | None = None
    sustained_at: datetime | None = None

    @classmethod
    def from_episode(cls, episode: Episode) -> EpisodeValues:
        return cls(**{name: getattr(episode, name) for name in cls.__fields__})

    def to_episode(self) -> Episode:
        return Episode(**{name: getattr(self, name) for name in self.__fields__})


class EpisodeEvent(BaseModel):
    """A detector changed an episode.

    A replay can send one again, so consumers should apply each (series, change type,
    start, minute, action) once.
    """

    organization_id: int
    action: EpisodeActionKind
    # The minute that decided it, which can be well after the episode's start.
    minute: datetime
    episode: EpisodeValues

    @classmethod
    def from_action(
        cls, organization_id: int, action: EpisodeActionKind, minute: Minute, episode: Episode
    ) -> EpisodeEvent:
        return cls(
            organization_id=organization_id,
            action=action,
            minute=minute,
            episode=EpisodeValues.from_episode(episode),
        )


class EpisodeMessage(BaseModel):
    """A message on `ad2-episodes`: a change to an episode, or progress."""

    event: EpisodeEvent | None = None
    progress: Progress | None = None
