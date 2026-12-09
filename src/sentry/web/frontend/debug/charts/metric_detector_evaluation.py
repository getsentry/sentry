import itertools
import operator
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sentry.seer.anomaly_detection.types import AnomalyDetectionThresholdType
from sentry.workflow_engine.types import DetectorPriorityLevel

COMPARISON_OPERATORS: dict[str, Callable[[float, float], bool]] = {
    "gt": operator.gt,
    "gte": operator.ge,
    "lt": operator.lt,
    "lte": operator.le,
}


@dataclass(frozen=True)
class ThresholdCondition:
    type: str
    comparison: float
    priority: DetectorPriorityLevel


@dataclass(frozen=True)
class AnomalyBand:
    expected_values: Sequence[float]
    tolerance: float
    direction: AnomalyDetectionThresholdType


def is_condition_met(condition: ThresholdCondition, value: float) -> bool:
    compare = COMPARISON_OPERATORS[condition.type]

    return compare(value, condition.comparison)


def evaluate_threshold_priority(
    conditions: Sequence[ThresholdCondition], value: float, current_priority: DetectorPriorityLevel
) -> DetectorPriorityLevel:
    met_priorities = [
        condition.priority for condition in conditions if is_condition_met(condition, value)
    ]

    return max(met_priorities, default=current_priority)


def evaluate_threshold_priorities(
    conditions: Sequence[ThresholdCondition], values: Sequence[float]
) -> list[DetectorPriorityLevel]:
    priorities = itertools.accumulate(
        values,
        lambda priority, value: evaluate_threshold_priority(conditions, value, priority),
        initial=DetectorPriorityLevel.OK,
    )

    return list(priorities)[1:]


def get_percent_of_comparison(value: float, comparison_value: float) -> float:
    if comparison_value == 0:
        return 100 if value == 0 else float("inf")

    return value / comparison_value * 100


def evaluate_percent_priorities(
    conditions: Sequence[ThresholdCondition],
    values: Sequence[float],
    comparison_values: Sequence[float],
) -> list[DetectorPriorityLevel]:
    percents_of_comparison = [
        get_percent_of_comparison(value, comparison_value)
        for value, comparison_value in zip(values, comparison_values)
    ]

    return evaluate_threshold_priorities(conditions, percents_of_comparison)


def is_anomalous(value: float, expected_value: float, band: AnomalyBand) -> bool:
    is_above = value > expected_value + band.tolerance

    is_below = value < expected_value - band.tolerance

    if band.direction == AnomalyDetectionThresholdType.ABOVE:
        return is_above

    if band.direction == AnomalyDetectionThresholdType.BELOW:
        return is_below

    return is_above or is_below


def evaluate_anomaly_priorities(
    band: AnomalyBand, values: Sequence[float]
) -> list[DetectorPriorityLevel]:
    return [
        DetectorPriorityLevel.HIGH
        if is_anomalous(value, expected_value, band)
        else DetectorPriorityLevel.OK
        for value, expected_value in zip(values, band.expected_values)
    ]
