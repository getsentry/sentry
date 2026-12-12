from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any
from unittest import mock

import pytest

from sentry.anomaly_detection.contracts import Episode, EpisodeAction


def _copying_step(
    step: Callable[..., list[EpisodeAction]],
) -> Callable[..., list[EpisodeAction]]:
    def copied(*args: Any, **kwargs: Any) -> list[EpisodeAction]:
        return [(kind, episode.replace()) for kind, episode in step(*args, **kwargs)]

    return copied


def _copying_expire(
    expire: Callable[..., Episode | None],
) -> Callable[..., Episode | None]:
    def copied(*args: Any, **kwargs: Any) -> Episode | None:
        episode = expire(*args, **kwargs)
        return None if episode is None else episode.replace()

    return copied


@pytest.fixture(params=[False, True], ids=["shared", "copied"])
def detector_snapshots(request: pytest.FixtureRequest) -> Iterator[None]:
    """Run with detectors sharing their episodes with the org logic, as they do today, and
    again with detectors handing over a copy with every action, as they will from another
    process. Decisions must not differ."""
    if not request.param:
        yield
        return
    # Imported here because the evaluation modules need Django settings, which aren't
    # configured yet when pytest loads this conftest.
    from sentry.anomaly_detection.evaluation.deviations import DeviationTracker
    from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftTracker

    with ExitStack() as patches:
        for tracker in (DeviationTracker, RateShiftTracker):
            patches.enter_context(mock.patch.object(tracker, "step", _copying_step(tracker.step)))
            patches.enter_context(
                mock.patch.object(tracker, "expire", _copying_expire(tracker.expire))
            )
        yield
