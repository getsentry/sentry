from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from rest_framework.response import Response

from sentry.anomaly_detection.contracts import ChangeType, Metric, Signal
from sentry.investigations.services.anomaly import (
    AnomalyInput,
    WorkflowAnomaly,
    anomaly_investigation_title,
    start_detector_investigation_workflow,
)
from sentry.notebooks.models import NotebookSourceType
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test
from sentry.viewer_context import Actor, ActorType, ViewerContext


def _anomaly(evidence: dict[str, Any], environment: str) -> WorkflowAnomaly:
    return WorkflowAnomaly.parse_obj(
        {
            "type": "anomaly",
            "detector_id": 1,
            "project_ids": [1],
            "environment": environment,
            "evidence": evidence,
        }
    )


@pytest.mark.parametrize(
    ("evidence", "environment", "title"),
    [
        (
            {
                "signal": Signal.OUTBOUND_DB,
                "change_type": ChangeType.SLOWDOWN,
                "started_at": "2025-01-01T11:57:00",
                "metric": Metric.P95_DURATION,
                "dimension_value": "SELECT * FROM sentry_organization WHERE id = %s",
                "actual": 2140.0,
                "expected": 38.0,
                "series": {"dataset": "spans", "aggregate": "p95(span.duration)", "query": ""},
            },
            "production",
            "Investigating p95 slowdown on SELECT * FROM sentry_organization WHERE id = %s "
            "(production)",
        ),
        (
            {
                "signal": Signal.ENDPOINTS,
                "change_type": ChangeType.SPIKE,
                "started_at": "2025-01-01T11:57:00",
                "metric": Metric.FAILURE_RATE,
                "dimension_value": "/api/" + "x" * 100,
                "actual": 0.042,
                "expected": 0.008,
                "series": {"dataset": "spans", "aggregate": "failure_rate()", "query": ""},
            },
            "",
            f"Investigating failure rate spike on /api/{'x' * 74}…",
        ),
        (
            {
                "signal": Signal.REQUESTS,
                "change_type": ChangeType.SILENCE,
                "started_at": "2025-01-01T11:57:00",
                "metric": Metric.COUNT,
                "series": {"dataset": "spans", "aggregate": "count()", "query": ""},
            },
            "production",
            "Investigating requests went silent (production)",
        ),
        (
            {
                "signal": Signal.NEW_ISSUE,
                "change_type": ChangeType.NEW_FAILURE_MODE,
                "started_at": "2025-01-01T11:57:00",
                "metric": Metric.COUNT,
                "dimension_value": "12345",
                "series": {
                    "dataset": "errors",
                    "aggregate": "count()",
                    "query": "",
                    "group_by": "issue.id",
                },
            },
            "production",
            "Investigating errors new failure on issue 12345 (production)",
        ),
    ],
)
def test_anomaly_title_names_what_moved(
    evidence: dict[str, Any], environment: str, title: str
) -> None:
    assert anomaly_investigation_title(_anomaly(evidence, environment)) == title


@cell_silo_test
class TestStartDetectorInvestigationWorkflow(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.request_id = str(uuid4())
        self.input: AnomalyInput = {
            "type": "anomaly",
            "detectorId": 1,
            "projectIds": [self.project.id],
            "environment": "production",
            "groupKey": "group",
            "urgency": "medium",
            "detectedAt": "2025-01-01T12:00:00+00:00",
            "evidence": {
                "signal": Signal.ERRORS,
                "change_type": ChangeType.SPIKE,
                "started_at": "2025-01-01T11:57:00+00:00",
                "metric": Metric.COUNT,
                "series": {"dataset": "errors", "aggregate": "count()", "query": ""},
            },
        }
        services = "sentry.investigations.services.anomaly"
        self.enterContext(
            patch(
                f"{services}.resolve_investigation_service_account",
                return_value=ViewerContext(
                    organization_id=self.organization.id,
                    actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=5),
                ),
            )
        )
        self.collect = self.enterContext(patch(f"{services}.collect_anomaly_context"))
        self.start_run = self.enterContext(
            patch(f"{services}.start_workflow_run", return_value=Response(status=200))
        )

    def start(self) -> bool:
        return start_detector_investigation_workflow(
            organization=self.organization,
            service_account_id=5,
            project_ids=[self.project.id],
            workflow="anomaly_verification",
            input=self.input,
            request_id=self.request_id,
        )

    def test_an_anomaly_is_investigated_without_its_context(self) -> None:
        self.collect.return_value = None

        assert self.start()
        [run] = self.start_run.call_args.args
        assert run["input"] == {**self.input, "anomalyContext": None}

    def test_a_run_an_earlier_attempt_started_is_not_rejected(self) -> None:
        self.start_run.return_value = Response(status=409)
        assert not self.start()

        self.create_notebook(
            organization=self.organization,
            source_type=NotebookSourceType.DETECTOR,
            source_key=UUID(self.request_id).hex,
            source_revision=1,
        )
        assert self.start()
