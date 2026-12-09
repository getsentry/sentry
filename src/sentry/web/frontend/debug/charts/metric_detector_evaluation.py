import itertools
import operator
from collections.abc import Callable, Sequence
from dataclasses import dataclass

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
