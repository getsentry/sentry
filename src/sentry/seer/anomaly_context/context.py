"""Build the anomaly context Sentry sends to Seer when a detector fires."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, TypedDict

from sentry.auth.access import ServiceAccountAccess
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.anomaly_context.context_queries import ContextQueries, EventSet
from sentry.seer.anomaly_context.event_breakdown import (
    Breakdown,
    FailedBreakdown,
    read_event_breakdown,
    top_sources,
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
    project: Project,
    access: ServiceAccountAccess,
    environment: str,
    evidence: AnomalyEvidence,
) -> AnomalyContext | None:
    """Return None on failure, so the investigation still starts without the context."""
    log_extra = {"organization_id": organization.id, "project_id": project.id}
    try:
        with metrics.timer("seer.anomaly_context.duration"):
            windows = IncidentWindows.from_start(evidence["started_at"], now=datetime.now(UTC))
            if not windows.can_measure(organization):
                logger.warning("seer.anomaly_context.history_unavailable", extra=log_extra)
                metrics.incr("seer.anomaly_context.history_unavailable", sample_rate=1)
                return None
            scope = InvestigationScope(
                project=project,
                environment=environment,
                access=access,
                windows=windows,
            )
            queries = ContextQueries.from_evidence(evidence)
            measurements = SnubaMeasurements(scope, queries.aggregates_by_event_set())
            series = [compare_series(measurements, series) for series in queries.series]
            breakdowns = [
                read_event_breakdown(measurements, field, query)
                for field, query in queries.breakdowns.items()
            ]
            # One transaction or user can cause a whole spike. Show what is left without it.
            firing = queries.series[0]
            # Without its denominator, so a rate is counted as the events that remain.
            numerator = EventSet.from_series(firing).series(firing["aggregate"])
            series.extend(
                compare_series(measurements, numerator, source)
                for source in top_sources(breakdowns, firing)
            )
            return AnomalyContext(
                organization_id_or_slug=str(organization.id),
                incident_start=windows.incident.start,
                incident_end=windows.incident.end,
                baseline_start=windows.hour_before.start,
                series=series,
                breakdowns=breakdowns,
                nearby_changes=NearbyChanges(scope).read_all(),
            )
    except Exception:
        logger.exception("seer.anomaly_context.failed", extra=log_extra)
        return None
