"""Build the optional anomalyContext sent with a detector investigation."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from django.core.cache import cache

from sentry.auth.access import ServiceAccountAccess
from sentry.constants import MAX_ROLLUP_POINTS
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.anomaly_context.changes import NearbyChanges
from sentry.seer.anomaly_context.comparison import compare_series
from sentry.seer.anomaly_context.event_breakdown import read_event_breakdown
from sentry.seer.anomaly_context.measurements import Measurements
from sentry.seer.anomaly_context.queries import AnomalyQueries
from sentry.seer.anomaly_context.scope import InvestigationScope
from sentry.seer.anomaly_context.types import AnomalyContext
from sentry.seer.anomaly_context.windows import ONE_MINUTE, AnomalyWindows, iso
from sentry.utils import metrics
from sentry.utils.dates import outside_retention_with_modified_start
from sentry.utils.hashlib import hash_values
from sentry.viewer_context import ActorType, get_viewer_context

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
    request_id: str,
) -> AnomalyContext | None:
    """Reuse the first result, including failures, while the account has the same access."""
    viewer = get_viewer_context()
    if (
        viewer is None
        or viewer.actor.type != ActorType.SERVICE_ACCOUNT
        or viewer.organization_id != organization.id
        or access.organization_id != organization.id
        or len(project_ids) != 1  # Each ADv2 decision belongs to one project.
        or project_ids[0] not in access.accessible_project_ids
    ):
        return None

    def build() -> AnomalyContext | None:
        try:
            with metrics.timer("seer.anomaly_context.duration"):
                windows = AnomalyWindows.of(evidence["started_at"], now=datetime.now(UTC))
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
                return _context(scope, AnomalyQueries.from_evidence(evidence))
        except Exception:
            logger.exception("seer.anomaly_context.failed")
            return None

    # The workflow revalidates the project before every retry. A narrower grant must
    # also prevent reuse of a result that included, for example, issue details.
    key = hash_values(
        [
            organization.id,
            viewer.actor.actor_id,
            project_ids,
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


def _context(scope: InvestigationScope, queries: AnomalyQueries) -> AnomalyContext:
    windows = scope.windows
    measurements = Measurements(scope, queries.timeseries())
    return AnomalyContext(
        organization_id_or_slug=str(scope.organization.id),
        incident_start=iso(windows.incident.start),
        incident_end=iso(windows.incident.end),
        baseline_start=iso(windows.hour_before.start),
        series=[compare_series(measurements, series) for series in queries.series],
        breakdowns=[
            read_event_breakdown(measurements, field, query)
            for field, query in queries.breakdowns.items()
        ],
        lookups=NearbyChanges(scope).lookups(),
    )
