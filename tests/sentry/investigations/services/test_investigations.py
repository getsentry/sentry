from __future__ import annotations

from unittest import mock

import pytest

from sentry.db.models.fields.bounded import I64_MAX
from sentry.investigations.services.breached_metrics import (
    BreachedMetricSource,
    code_mode_dataset,
    resolve_investigation_source,
)
from sentry.notebooks.services.notebooks import (
    NotebookSourceNotFound,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQueryEventType
from sentry.testutils.cases import TestCase


@pytest.mark.parametrize(
    ("dataset", "event_types", "expected"),
    [
        (Dataset.EventsAnalyticsPlatform, [SnubaQueryEventType.EventType.TRANSACTION], "spans"),
        (Dataset.EventsAnalyticsPlatform, [SnubaQueryEventType.EventType.TRACE_ITEM_LOG], "logs"),
        (Dataset.Metrics, [], None),
    ],
)
def test_code_mode_dataset(
    dataset: Dataset, event_types: list[SnubaQueryEventType.EventType], expected: str | None
) -> None:
    assert code_mode_dataset(dataset, event_types) == expected


class BreachedMetricSourceRefTest(TestCase):
    def test_accepts_serialized_source_fields_and_uses_the_resolved_source(self) -> None:
        source_ref = {"groupId": "1", "openPeriodId": "2"}
        resolved = BreachedMetricSource(
            project_id=self.project.id,
            dataset="errors",
            source={
                "type": "metric_open_period",
                "ref": source_ref,
                "snapshot": {"monitor": {"name": "Resolved monitor"}},
            },
        )

        with mock.patch(
            "sentry.investigations.services.breached_metrics.resolve_breached_metric_sources",
            return_value={(1, 2): resolved},
        ):
            result = resolve_investigation_source(
                organization=self.organization,
                source={
                    "type": "metric_open_period",
                    "ref": source_ref,
                    "revision": 3,
                    "snapshot": {"monitor": {"name": "Caller-supplied monitor"}},
                },
                accessible_project_ids={self.project.id},
            )

        assert result == resolved

    def test_out_of_range_ids_are_treated_as_a_missing_source(self) -> None:
        with pytest.raises(NotebookSourceNotFound):
            resolve_investigation_source(
                organization=self.organization,
                source={
                    "type": "metric_open_period",
                    "ref": {"groupId": str(I64_MAX + 1), "openPeriodId": "1"},
                },
                accessible_project_ids={self.project.id},
            )

    def test_non_positive_ids_are_treated_as_a_missing_source(self) -> None:
        with pytest.raises(NotebookSourceNotFound):
            resolve_investigation_source(
                organization=self.organization,
                source={
                    "type": "metric_open_period",
                    "ref": {"groupId": "0", "openPeriodId": "1"},
                },
                accessible_project_ids={self.project.id},
            )
