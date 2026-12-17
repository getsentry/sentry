from __future__ import annotations

from unittest import mock

import pytest
from django.utils import timezone

from sentry.db.models.fields.bounded import I64_MAX
from sentry.investigations.services.breached_metrics import (
    BreachedMetricSource,
    code_mode_dataset,
    resolve_investigation_source,
)
from sentry.investigations.services.orchestration import (
    get_orchestration_projection,
)
from sentry.notebooks.services.notebooks import (
    NotebookSourceNotFound,
)
from sentry.seer.models.run import SeerRunType
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQueryEventType
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature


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


@with_feature("organizations:investigations")
class OrchestrationControlServiceTest(TestCase):
    def test_projection_serialization_overlays_authoritative_run_fields(self) -> None:
        investigation, run = self.create_legacy_investigation(self.organization, self.user)
        heartbeat = timezone.now()
        run.update(
            seer_run=self.create_seer_run(
                organization=self.organization,
                type=SeerRunType.INVESTIGATION,
                seer_run_state_id=42,
            ),
            workflow_version=3,
            generation=2,
            phase="investigating",
            status="processing",
            notebook_revision=4,
            heartbeat_at=heartbeat,
            projection={
                "investigationId": "stale",
                "workflowVersion": 1,
                "phase": "intake",
                "status": "pending",
                "heartbeatAt": "stale",
                "updatedAt": "stale",
                "report": {"notebookRevision": 0},
            },
        )
        run.refresh_from_db()

        result = get_orchestration_projection(investigation)

        assert result["runId"] == "42"
        assert result["investigationId"] == str(investigation.id)
        assert result["workflowVersion"] == 3
        assert result["generation"] == 2
        assert result["phase"] == "investigating"
        assert result["status"] == "processing"
        assert result["notebookRevision"] == 4
        assert result["heartbeatAt"] == heartbeat
        assert result["updatedAt"] == run.date_updated
        assert result["report"]["notebookRevision"] == 4
