"""Combine the progress of a stage's sources into one watermark."""

from __future__ import annotations

from pydantic import BaseModel, Field

from sentry.anomaly_detection.streaming.observation import Progress


class Sources(BaseModel):
    """How far each of the previous stage's input partitions has been consumed."""

    # The previous stage's input topics. Every partition of each has to report progress.
    topics: list[str]
    # In epoch ms, by `topic/partition`.
    through_ms: dict[str, int] = Field(default_factory=dict)
    # Partition count of each topic, from its progress messages.
    partitions: dict[str, int] = Field(default_factory=dict)

    def apply(self, progress: Progress) -> None:
        topic = progress.source.topic
        key = f"{topic}/{progress.source.partition}"
        # A restarted source can report less than it did before, so never move back.
        self.through_ms[key] = max(self.through_ms.get(key, 0), progress.through_ms)
        self.partitions[topic] = progress.source_partitions

    def _reported_ms(self) -> list[int] | None:
        reported: list[int] = []
        for topic in self.topics:
            for partition in range(self.partitions.get(topic, 1)):
                through_ms = self.through_ms.get(f"{topic}/{partition}")
                if through_ms is None:
                    return None
                reported.append(through_ms)
        return reported or None

    def watermark_ms(self) -> int | None:
        """The slowest source's progress; None until every source has reported."""
        reported = self._reported_ms()
        return min(reported) if reported is not None else None

    def furthest_ms(self) -> int | None:
        """The fastest source's progress; None until every source has reported."""
        reported = self._reported_ms()
        return max(reported) if reported is not None else None
