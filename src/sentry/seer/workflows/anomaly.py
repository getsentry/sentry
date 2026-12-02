"""The anomaly investigation automation: ADv2 anomalies, investigated by Seer's fast-step workflow.

ADv2 opens anomalies without creating issues, so no workflow fires for them. The detector
calls `start_anomaly_investigation` (in `anomaly_investigation`), which admits a run here
directly, the way Cadence firings admit scheduled runs.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from sentry.seer.models.workflow import SeerWorkflowStrategy
from sentry.seer.workflows.base import AutomationDefinition, NoSettings, ProjectScopedDefinition


class AnomalyInputs(BaseModel):
    """One ADv2 anomaly, recorded in its run's snapshot."""

    detector_id: int
    occurrence_id: str
    project_id: int
    environment: str | None = None
    detected_at: datetime
    title: str
    evidence: dict[str, Any]


class AnomalyInvestigationDefinition(ProjectScopedDefinition, AutomationDefinition[AnomalyInputs]):
    """Runs for each anomaly ADv2 opens in the config's projects and environments."""

    strategy = SeerWorkflowStrategy.ANOMALY_INVESTIGATION
    inputs_type = AnomalyInputs
    settings_type = NoSettings
    scoped_by: Literal["projects", "monitors"] = "projects"


def trigger_key_for(detector_id: int, occurrence_id: str) -> str:
    """Identifies an anomaly's run, so a retried or redelivered anomaly reuses it."""
    return f"anomaly:{detector_id}:{occurrence_id}"
