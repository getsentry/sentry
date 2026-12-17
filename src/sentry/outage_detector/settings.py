import logging
from collections.abc import Mapping
from typing import Annotated

import msgspec

from sentry import options
from sentry.outage_detector.keys import BUCKET_TTL_SECONDS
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
    ready_volume_windows: Annotated[int, msgspec.Meta(ge=1)] = 10
    # FixedDelay: a window is ready this long after it ends.
    ready_fixed_delay: Annotated[int, msgspec.Meta(ge=1)] = 90

    # Suspect needs this many active orgs, in this window or usually, and this many failing.
    min_active_orgs: Annotated[int, msgspec.Meta(ge=0)] = 30
    min_failing_orgs: Annotated[int, msgspec.Meta(ge=0)] = 10
    # Abnormal needs this many failing orgs. Most one-org failures are that org's own problem.
    abnormal_min_failing_orgs: Annotated[int, msgspec.Meta(ge=0)] = 3

    # Scores are -log10 of the chance that at least that many orgs fail at the baseline share.
    abnormal_score: Annotated[float, msgspec.Meta(gt=0)] = 3.0
    suspect_score: Annotated[float, msgspec.Meta(gt=0)] = 9.0
    fast_confirm_score: Annotated[float, msgspec.Meta(gt=0)] = 30.0
    # On a big dependency even a tiny failing share scores high, so each level also needs a
    # minimum share. Suspect needs max(multiple × baseline, suspect_min_share), abnormal needs
    # half that, and fast confirm needs fast_confirm_min_share.
    suspect_baseline_multiple: Annotated[float, msgspec.Meta(gt=0)] = 3.0
    suspect_min_share: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.05
    fast_confirm_min_share: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.25
    # A dependency that never fails would score any failure as impossible.
    min_baseline_share: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.001

    confirm_seconds: Annotated[int, msgspec.Meta(ge=1)] = 90
    fast_confirm_seconds: Annotated[int, msgspec.Meta(ge=1)] = 60
    resolve_seconds: Annotated[int, msgspec.Meta(ge=1)] = 300
    # A relapse this soon after an outage resolves is the same outage.
    reopen_seconds: Annotated[int, msgspec.Meta(ge=1)] = 900
    max_backdate_seconds: Annotated[int, msgspec.Meta(ge=1)] = 600
    # A suspected outage can have this many seconds of healthy windows in a row and still
    # confirm, so one that flaps isn't lost.
    suspect_healthy_pause_seconds: Annotated[int, msgspec.Meta(ge=0)] = 60
    # A suspected outage with no window passing the suspect rule for this long starts over.
    max_confirm_pause_seconds: Annotated[int, msgspec.Meta(ge=1)] = 15 * 60
    # A state with no scored window for this long expires.
    expire_seconds: Annotated[int, msgspec.Meta(ge=1)] = 900
    # After this long, an outage is the new normal: it ends and the baseline starts over. Outages
    # with at least fast_confirm_min_share of orgs failing get max_full_outage_seconds instead.
    max_outage_seconds: Annotated[int, msgspec.Meta(ge=1)] = 24 * 60 * 60
    max_full_outage_seconds: Annotated[int, msgspec.Meta(ge=1)] = 72 * 60 * 60
    # Log windows that aren't healthy, or that score this much with at least
    # abnormal_min_failing_orgs failing, so we can replay other thresholds from the logs.
    log_score: Annotated[float, msgspec.Meta(ge=0)] = 2.0
    # Also log this share of the other windows, marked as sampled.
    log_sample_rate: Annotated[float, msgspec.Meta(ge=0, le=1)] = 0.01

    # An org is chronic once its failure rate reaches chronic_min_rate, we first saw it vote at
    # least chronic_min_history_hours ago, and it voted in chronic_min_windows windows, so a few
    # failures from an org that rarely votes don't make it chronic. The rate and the window count
    # weigh each window by its age, with this half-life. With exclude_chronic_orgs, chronic orgs
    # are left out of the score and the baseline, but still count toward min_active_orgs. A window
    # with only chronic orgs can't resolve an outage.
    chronic_min_rate: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.8
    chronic_half_life_hours: Annotated[int, msgspec.Meta(ge=1)] = 12
    chronic_min_history_hours: Annotated[int, msgspec.Meta(ge=0)] = 24
    chronic_min_windows: Annotated[int, msgspec.Meta(ge=0)] = 20
    exclude_chronic_orgs: bool = False

    # A leaf needs this many failing orgs to count toward the 2 abnormal leaves that open a parent.
    rollup_leaf_min_failing_orgs: Annotated[int, msgspec.Meta(ge=0)] = 3

    # A dependency's recent active orgs is the median of this many recent windows.
    active_orgs_windows: Annotated[int, msgspec.Meta(ge=1)] = 10
    # A dependency can't open an outage until its first usable window is baseline_min_hours old
    # and it has baseline_min_windows usable windows. It keeps baseline_max_days of history.
    baseline_min_hours: Annotated[int, msgspec.Meta(ge=1)] = 24
    baseline_min_windows: Annotated[int, msgspec.Meta(ge=1)] = 60
    baseline_max_days: Annotated[int, msgspec.Meta(ge=1)] = 7
    # While a baseline warms up, it leaves out windows with more than this share of orgs
    # failing, so one that starts during an outage doesn't learn the outage as normal.
    warmup_max_share: Annotated[float, msgspec.Meta(gt=0, le=1)] = 0.25


DEFAULT_SETTINGS = ClassSettings()


def parse_settings(
    overrides: Mapping[str, object], defaults: ClassSettings = DEFAULT_SETTINGS
) -> ClassSettings:
    """Apply an option's overrides to the defaults. Any bad override rejects them all."""
    try:
        return msgspec.convert({**msgspec.structs.asdict(defaults), **overrides}, ClassSettings)
    except msgspec.ValidationError as e:
        logger.error("outage_detector.bad_settings", extra={"error": str(e)})
        return defaults


def fit_ready_waits(
    settings: ClassSettings, window_seconds: int, defaults: ClassSettings = DEFAULT_SETTINGS
) -> ClassSettings:
    """Fall back to the defaults if the ready waits would read windows past the buckets' TTL.

    Reading expired windows would wait forever or make every window look ready.
    """
    lookback = 2 * settings.ready_max_wait + settings.ready_volume_windows * window_seconds
    fixed = settings.ready_fixed_delay + 2 * window_seconds
    if max(lookback, fixed) <= BUCKET_TTL_SECONDS:
        return settings
    logger.error("outage_detector.bad_settings", extra={"error": "ready waits outlast buckets"})
    return defaults


def load_settings(
    thresholds_option: str, defaults: ClassSettings = DEFAULT_SETTINGS
) -> ClassSettings:
    return parse_settings(options.get(thresholds_option), defaults)


def load_failure_outcomes() -> frozenset[Outcome]:
    values = options.get("outage_detector.failure_outcomes")
    return frozenset(Outcome(value) for value in values if value in Outcome)
