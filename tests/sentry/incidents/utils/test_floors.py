import pytest

from sentry.incidents.utils.floors import floor_type_is_valid_for_detector
from sentry.snuba.dataset import Dataset


@pytest.mark.parametrize(
    "test_case",
    [
        # Each case is `(floor_type, detection_type, dataset, expected_result)`
        ("error_count", "percent", "events", True),
        ("error_count", "percent", Dataset.Events, True),
        # Unsupported detection type
        ("error_count", "static", "events", False),
        ("error_count", "dynamic", "events", False),
        # Unsupported dataset
        ("error_count", "percent", "events_analytics_platform", False),
        ("error_count", "percent", Dataset.Metrics, False),
        # Unrecognized values
        ("not_a_floor_type", "percent", "events", False),
        ("error_count", "not_a_detection_type", "events", False),
        ("error_count", "percent", "not_a_dataset", False),
    ],
    ids=lambda test_case: "-".join(repr(value) for value in test_case[:3]),
)
def test_floor_type_is_valid_for_detector(
    test_case: tuple[str, str, Dataset | str, bool],
) -> None:
    floor_type, detection_type, dataset, expected_result = test_case
    assert floor_type_is_valid_for_detector(floor_type, detection_type, dataset) is expected_result
