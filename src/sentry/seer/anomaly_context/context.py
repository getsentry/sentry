"""Build the anomaly context for detector investigations and Seer's follow-up queries."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, TypedDict

from sentry.auth.access import ServiceAccountAccess
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.anomaly_context.context_queries import ContextQueries
from sentry.seer.anomaly_context.event_breakdown import (
    Breakdown,
    FailedBreakdown,
    read_event_breakdown,
)
from sentry.seer.anomaly_context.incident_windows import IncidentWindows
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope
from sentry.seer.anomaly_context.nearby_changes import (
    FailedChangeGroup,
    NearbyChangeGroup,
    NearbyChanges,
)
from sentry.seer.anomaly_context.series_comparison import (
    FailedComparison,
    SeriesComparison,
    compare_series,
)
from sentry.seer.anomaly_context.snuba_measurements import SnubaMeasurements
from sentry.utils import metrics

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

logger = logging.getLogger(__name__)


class AnomalyContext(TypedDict):
    organization_id_or_slug: str
    incident_start: datetime
    incident_end: datetime
    baseline_start: datetime
    series: list[SeriesComparison | FailedComparison]
    breakdowns: list[Breakdown | FailedBreakdown]
    nearby_changes: list[NearbyChangeGroup | FailedChangeGroup]


def get_anomaly_context(
    *,
    organization: Organization,
    project_ids: list[int],
    access: ServiceAccountAccess,
    environment: str,
    evidence: AnomalyEvidence,
) -> AnomalyContext | None:
    """Return None on failure, so the investigation still starts without the context."""
    log_extra = {"organization_id": organization.id, "project_ids": project_ids}
    try:
        with metrics.timer("seer.anomaly_context.duration"):
            if len(project_ids) != 1:
                raise ValueError("The anomaly context covers exactly one project")
            windows = IncidentWindows.from_start(evidence["started_at"], now=datetime.now(UTC))
            if not windows.can_measure(organization):
                logger.warning("seer.anomaly_context.history_unavailable", extra=log_extra)
                metrics.incr("seer.anomaly_context.history_unavailable", sample_rate=1)
                return None
            scope = InvestigationScope(
                project=Project.objects.get(id=project_ids[0], organization_id=organization.id),
                environment=environment,
                access=access,
                windows=windows,
            )
            return assemble_context(scope, ContextQueries.from_evidence(evidence))
    except Exception:
        logger.exception("seer.anomaly_context.failed", extra=log_extra)
        return None


def assemble_context(scope: InvestigationScope, queries: ContextQueries) -> AnomalyContext:
    windows = scope.windows
    measurements = SnubaMeasurements(scope, queries.aggregates_by_event_set())
    return AnomalyContext(
        organization_id_or_slug=str(scope.organization.id),
        incident_start=windows.incident.start,
        incident_end=windows.incident.end,
        baseline_start=windows.hour_before.start,
        series=[compare_series(measurements, series) for series in queries.series],
        breakdowns=[
            read_event_breakdown(measurements, field, query)
            for field, query in queries.breakdowns.items()
        ],
        nearby_changes=NearbyChanges(scope).read_all(),
    )
