import logging
from collections.abc import Mapping
from typing import Annotated

import msgspec

from sentry import options
from sentry.outage_detector.outcomes import Outcome

logger = logging.getLogger(__name__)


class ClassSettings(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Detector thresholds for a client class. Its thresholds option can override any by name."""

    # An org needs this many estimated calls in a window to vote.
    org_min_calls: Annotated[int, msgspec.Meta(ge=0)] = 3
    # To count as failing, an org needs this many real failed spans or errors, and this share of
    # its calls must have failed.
    org_min_real_failures: Annotated[int, msgspec.Meta(ge=0)] = 2
    org_min_failed_share: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.25
    # An org's recent call rate is a decayed average of its weighted calls per window, with this
    # weight on the newest window.
    recent_call_rate_weight: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.1
    # An org with errors and no spans, or with just one span, needs this recent call rate to vote.
    org_min_recent_call_rate: Annotated[float, msgspec.Meta(ge=0)] = 3.0

    # VolumeGated waits at least ready_min_wait after a window ends, until its volume reaches
    # ready_volume_share of the median of the last few windows. After ready_max_wait, it's scored on
    # spans alone.
    ready_min_wait: Annotated[int, msgspec.Meta(ge=1)] = 5
    ready_max_wait: Annotated[int, msgspec.Meta(ge=1)] = 180
    ready_volume_share: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.8
    # FixedDelay: a window is ready this long after it ends.
    ready_fixed_delay: Annotated[int, msgspec.Meta(ge=1)] = 90


DEFAULT_SETTINGS = ClassSettings()


def parse_settings(overrides: Mapping[str, object]) -> ClassSettings:
    """Apply an option's overrides to the defaults. Any bad override rejects them all."""
    try:
        return msgspec.convert(overrides, ClassSettings)
    except msgspec.ValidationError as e:
        logger.error("outage_detector.bad_settings", extra={"error": str(e)})
        return DEFAULT_SETTINGS


def load_settings(thresholds_option: str) -> ClassSettings:
    return parse_settings(options.get(thresholds_option))


def load_failure_outcomes() -> frozenset[Outcome]:
    values = options.get("outage_detector.failure_outcomes")
    return frozenset(Outcome(value) for value in values if value in Outcome)
