import logging
from collections.abc import Mapping
from typing import Annotated

import msgspec

from sentry import options
from sentry.dependency_health.outcomes import Outcome

logger = logging.getLogger(__name__)


class ClassSettings(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Detector thresholds for a client class. Its thresholds option can override any by name."""

    # An org needs this many estimated calls in a window to vote.
    org_min_calls: Annotated[int, msgspec.Meta(ge=0)] = 3
    # To count as failing, an org needs this many real failed spans or errors, and this share of
    # its calls must have failed.
    org_min_real_failures: Annotated[int, msgspec.Meta(ge=0)] = 2
    org_min_failed_share: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.25
    # An org with errors and no spans in a window still votes if it sent a span this recently.
    recent_span_seconds: Annotated[int, msgspec.Meta(ge=1)] = 300


DEFAULT_SETTINGS = ClassSettings()


def parse_settings(overrides: Mapping[str, object]) -> ClassSettings:
    """Apply an option's overrides to the defaults. Any bad override rejects them all."""
    try:
        return msgspec.convert(overrides, ClassSettings)
    except msgspec.ValidationError as e:
        logger.error("dependency_health.bad_settings", extra={"error": str(e)})
        return DEFAULT_SETTINGS


def load_settings(thresholds_option: str) -> ClassSettings:
    return parse_settings(options.get(thresholds_option))


def load_failure_outcomes() -> frozenset[Outcome]:
    values = options.get("dependency_health.failure_outcomes")
    return frozenset(Outcome(value) for value in values if value in Outcome)
