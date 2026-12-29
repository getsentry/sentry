"""Build the anomaly context Sentry sends to Seer when a detector fires.

`get_anomaly_context` turns detector evidence into a `MeasurementPlan`.
`SnubaMeasurements` supplies the readings for series comparisons and event
breakdowns. `NearbyChanges` adds the records around the incident start.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sentry.auth.access import ServiceAccountAccess
from sentry.constants import MAX_ROLLUP_POINTS
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.anomaly_context.event_breakdown import read_event_breakdown
from sentry.seer.anomaly_context.incident_windows import ONE_MINUTE, IncidentWindows, iso
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope
from sentry.seer.anomaly_context.measurement_plan import MeasurementPlan
from sentry.seer.anomaly_context.nearby_changes import NearbyChanges
from sentry.seer.anomaly_context.seer_payload import AnomalyContext
from sentry.seer.anomaly_context.series_comparison import compare_series
from sentry.seer.anomaly_context.snuba_measurements import SnubaMeasurements
from sentry.utils import metrics
from sentry.utils.dates import outside_retention_with_modified_start

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

logger = logging.getLogger(__name__)


def get_anomaly_context(
    *,
    organization: Organization,
    access: ServiceAccountAccess,
    project_ids: list[int],
    environment: str,
    evidence: AnomalyEvidence,
) -> AnomalyContext | None:
    """Return None when there's no context to send, so the investigation starts without it."""
    if len(project_ids) != 1:  # Each ADv2 decision belongs to one project.
        return None
    try:
        with metrics.timer("seer.anomaly_context.duration"):
            windows = IncidentWindows.from_start(evidence["started_at"], now=datetime.now(UTC))
            period = windows.timeseries
            if period.end - period.start > MAX_ROLLUP_POINTS * ONE_MINUTE:
                return None
            # Don't interpret a truncated baseline as measured zero traffic.
            _, retained_start = outside_retention_with_modified_start(
                period.start, period.end, organization
            )
            if retained_start > period.start:
                return None
            scope = InvestigationScope(
                organization=organization,
                project=Project.objects.get_from_cache(id=project_ids[0]),
                environment=environment,
                access=access,
                windows=windows,
            )
            return _assemble_context(scope, MeasurementPlan.from_evidence(evidence))
    except Exception:
        logger.exception("seer.anomaly_context.failed")
        return None


def _assemble_context(scope: InvestigationScope, plan: MeasurementPlan) -> AnomalyContext:
    windows = scope.windows
    measurements = SnubaMeasurements(scope, plan.aggregates_by_event_set())
    return AnomalyContext(
        organization_id_or_slug=str(scope.organization.id),
        incident_start=iso(windows.incident.start),
        incident_end=iso(windows.incident.end),
        baseline_start=iso(windows.hour_before.start),
        series=[compare_series(measurements, series) for series in plan.series],
        breakdowns=[
            read_event_breakdown(measurements, field, query)
            for field, query in plan.breakdowns.items()
        ],
        lookups=NearbyChanges(scope).lookups(),
    )
