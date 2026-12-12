import pytest

from sentry.outage_detector.ready import FixedDelay, Readiness, ReadyInput, VolumeGated
from sentry.outage_detector.settings import ClassSettings

SETTINGS = ClassSettings(
    ready_min_wait=5, ready_max_wait=180, ready_volume_share=0.8, ready_fixed_delay=90
)
WAIT = Readiness.WAIT
READY = Readiness.READY
TIMED_OUT = Readiness.TIMED_OUT


@pytest.mark.parametrize(
    "seconds_since_end,volume,recent_volume,readiness",
    [
        (0, 1000, 1000, WAIT),
        (4.9, 1000, 1000, WAIT),
        (5, 800, 1000, READY),
        (5, 799, 1000, WAIT),
        (179, 10, 1000, WAIT),
        (180, 10, 1000, TIMED_OUT),
        (180, 800, 1000, READY),
        # No history yet.
        (5, 1, None, READY),
        (5, 0, None, WAIT),
        (180, 0, None, TIMED_OUT),
        # A recent volume of zero is treated like no history.
        (5, 1, 0, READY),
        (5, 0, 0, WAIT),
        (179, 0, 0, WAIT),
        (180, 0, 0, TIMED_OUT),
    ],
)
def test_volume_gated(
    seconds_since_end: float, volume: int, recent_volume: float | None, readiness: Readiness
) -> None:
    window = ReadyInput(seconds_since_end, volume, recent_volume)
    assert VolumeGated()(window, SETTINGS) is readiness


@pytest.mark.parametrize(
    "seconds_since_end,readiness", [(0, WAIT), (89, WAIT), (90, READY), (1000, READY)]
)
def test_fixed_delay(seconds_since_end: float, readiness: Readiness) -> None:
    # Volume doesn't matter.
    window = ReadyInput(seconds_since_end, volume=0, recent_volume=1000)
    assert FixedDelay()(window, SETTINGS) is readiness
