"""The single configuration for an organization's anomaly evaluation."""

from dataclasses import dataclass

from sentry.anomaly_detection.correlation.correlator import CorrelatorConfig
from sentry.anomaly_detection.correlation.shared_dependencies import SharedDependencyConfig
from sentry.anomaly_detection.evaluation.baseline import BaselineConfig
from sentry.anomaly_detection.evaluation.deviations import DeviationTrackerConfig
from sentry.anomaly_detection.evaluation.novelty import NoveltyConfig
from sentry.anomaly_detection.evaluation.rate_shifts import RateShiftTrackerConfig


@dataclass(frozen=True)
class AnomalyDetectionConfig:
    """Every tuning setting and optional stage for an organization's evaluation."""

    # Optional stages.
    rate_shifts_enabled: bool = True
    novelty_admission_enabled: bool = True
    shared_dependencies_enabled: bool = True
    # Per-component tuning.
    baseline: BaselineConfig = BaselineConfig()
    deviations: DeviationTrackerConfig = DeviationTrackerConfig()
    rate_shifts: RateShiftTrackerConfig = RateShiftTrackerConfig()
    novelty: NoveltyConfig = NoveltyConfig()
    correlation: CorrelatorConfig = CorrelatorConfig()
    shared_dependencies: SharedDependencyConfig = SharedDependencyConfig()
