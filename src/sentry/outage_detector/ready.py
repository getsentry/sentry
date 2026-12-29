from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from sentry.outage_detector.settings import ClassSettings


class Readiness(StrEnum):
    WAIT = "wait"
    READY = "ready"
    # Most of the window's calls never showed up. It's scored on spans alone and can't resolve an
    # outage.
    TIMED_OUT = "timed_out"


@dataclass(frozen=True)
class ReadyInput:
    seconds_since_end: float
    # Real spans in the window, across all of the class's dependencies.
    volume: int
    # The median final volume of recent windows, or None before there are any.
    recent_volume: float | None


class ReadyRule(Protocol):
    @property
    def name(self) -> str: ...

    def __call__(self, window: ReadyInput, settings: ClassSettings) -> Readiness: ...


@dataclass(frozen=True)
class VolumeGated:
    """Ready once most of the recent volume is in.

    Otherwise a lagging span consumer would make the errors we already have look like a high
    failure share.
    """

    name: str = "volume_gated"

    def __call__(self, window: ReadyInput, settings: ClassSettings) -> Readiness:
        if window.seconds_since_end < settings.ready_min_wait:
            return Readiness.WAIT
        if not window.recent_volume:
            # With no recent volume and no spans, the span consumer may be stalled.
            if window.volume > 0:
                return Readiness.READY
        elif window.volume >= settings.ready_volume_share * window.recent_volume:
            return Readiness.READY
        if window.seconds_since_end >= settings.ready_max_wait:
            return Readiness.TIMED_OUT
        return Readiness.WAIT


@dataclass(frozen=True)
class FixedDelay:
    """Ready a fixed time after the window ends.

    It's for classes whose volume swings too much to gate on.
    """

    name: str = "fixed_delay"

    def __call__(self, window: ReadyInput, settings: ClassSettings) -> Readiness:
        if window.seconds_since_end < settings.ready_fixed_delay:
            return Readiness.WAIT
        return Readiness.READY
