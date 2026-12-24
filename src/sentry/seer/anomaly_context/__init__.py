"""Cache detector context by occurrence and run Seer follow-up queries fresh."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from django.core.cache import cache

from sentry.auth.access import ServiceAccountAccess
from sentry.models.project import Project
from sentry.seer.anomaly_context.event_breakdown import read_event_breakdown
from sentry.seer.anomaly_context.incident_windows import IncidentWindows, iso
from sentry.seer.anomaly_context.investigation_scope import InvestigationScope
from sentry.seer.anomaly_context.measurement_plan import MeasurementPlan
from sentry.seer.anomaly_context.nearby_changes import NearbyChanges
from sentry.seer.anomaly_context.seer_payload import AnomalyContext
from sentry.seer.anomaly_context.series_comparison import compare_series
from sentry.seer.anomaly_context.snuba_measurements import SnubaMeasurements
from sentry.utils import metrics
from sentry.utils.hashlib import hash_values
from sentry.viewer_context import ActorType, get_viewer_context

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

logger = logging.getLogger(__name__)


def get_anomaly_context(
    *,
    project: Project,
    access: ServiceAccountAccess,
    environment: str,
    evidence: AnomalyEvidence,
    request_id: str,
) -> AnomalyContext | None:
    """Reuse the first result, including failures, while the account has the same access."""
    viewer = get_viewer_context()
    if (
        viewer is None
        or viewer.actor.type != ActorType.SERVICE_ACCOUNT
        or viewer.organization_id != project.organization_id
        or not access.has_project_access(project)
    ):
        return None

    def build() -> AnomalyContext | None:
        try:
            with metrics.timer("seer.anomaly_context.duration"):
                windows = IncidentWindows.from_start(evidence["started_at"], now=datetime.now(UTC))
                if not windows.can_measure(project.organization):
                    return None
                scope = InvestigationScope(
                    project=project,
                    environment=environment,
                    access=access,
                    windows=windows,
                    in_worker=True,
                )
                return assemble_context(scope, MeasurementPlan.from_evidence(evidence))
        except Exception:
            logger.exception("seer.anomaly_context.failed")
            return None

    # A retry with narrower scopes must not reuse previously readable data.
    key = hash_values(
        [
            project.organization_id,
            viewer.actor.actor_id,
            project.id,
            environment,
            sorted(access.scopes),
            request_id,
        ]
    )
    try:
        return cache.get_or_set(f"seer:anomaly-context:{key}", build, timeout=3600)
    except Exception:
        logger.exception("seer.anomaly_context.cache_failed")
        return None


def assemble_context(scope: InvestigationScope, plan: MeasurementPlan) -> AnomalyContext:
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
