from dataclasses import dataclass
from enum import StrEnum

from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.snuba.dataset import Dataset


class MetricDetectorFloorType(StrEnum):
    ERROR_COUNT = "error_count"
    # Note: A "times triggered in a row" floor would be handled by the detector handler (using the
    # stateful handler's threshold counters) rather than through a floor comparison value, and
    # should not be added here.


@dataclass(frozen=True)
class MetricDetectorFloorSettings:
    # Query function used to get the value for the floor comparison
    aggregate: str
    # The datasets and metric detector types for which the given floor type is enabled
    compatible_datasets: frozenset[Dataset]
    compatible_detection_types: frozenset[AlertRuleDetectionType]


METRIC_DETECTOR_FLOOR_REGISTRY: dict[MetricDetectorFloorType, MetricDetectorFloorSettings] = {
    MetricDetectorFloorType.ERROR_COUNT: MetricDetectorFloorSettings(
        aggregate="count()",
        compatible_datasets=frozenset({Dataset.Events}),
        compatible_detection_types=frozenset({AlertRuleDetectionType.PERCENT}),
    ),
}


def floor_type_is_valid_for_detector(
    floor_type: str, detection_type: str, dataset: Dataset | str
) -> bool:
    """
    Check whether the given floor type is supported for detectors with the given detection type and
    dataset. Unrecognized values of any of the three are treated as unsupported.
    """
    try:
        floor_type_enum = MetricDetectorFloorType(floor_type)
        detection_type_enum = AlertRuleDetectionType(detection_type)
        # Accepts either a `Dataset` or its value
        dataset_enum = Dataset(dataset)
    except ValueError:  # At least one passed value was unrecognized
        return False

    floor_settings = METRIC_DETECTOR_FLOOR_REGISTRY.get(floor_type_enum)
    if floor_settings is None:
        return False

    return (
        detection_type_enum in floor_settings.compatible_detection_types
        and dataset_enum in floor_settings.compatible_datasets
    )
