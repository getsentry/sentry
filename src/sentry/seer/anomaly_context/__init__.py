"""Build the optional anomalyContext sent with a detector investigation."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from django.core.cache import cache

from sentry.constants import MAX_ROLLUP_POINTS
from sentry.models.organization import Organization
from sentry.seer.anomaly_context.breakdown import read_breakdown
from sentry.seer.anomaly_context.changes import NearbyChanges
from sentry.seer.anomaly_context.comparison import compare_series
from sentry.seer.anomaly_context.queries import AnomalyQueries
from sentry.seer.anomaly_context.reader import SentryReader
from sentry.seer.anomaly_context.types import AnomalyContext
from sentry.seer.anomaly_context.windows import ONE_MINUTE, AnomalyWindows, iso
from sentry.service_accounts.auth import authenticate_service_account
from sentry.utils import metrics
from sentry.viewer_context import ActorType, get_viewer_context

if TYPE_CHECKING:
    from sentry.anomaly_detection.evaluation.organization import AnomalyEvidence

logger = logging.getLogger(__name__)


def get_anomaly_context(
    *,
    organization: Organization,
    project_ids: list[int],
    environment: str,
    evidence: AnomalyEvidence,
    request_id: str,
) -> AnomalyContext | None:
    """Reuse the first result, including a failed attempt. Seer rejects changed input on retry."""
    viewer = get_viewer_context()
    if (
        viewer is None
        or viewer.actor.type != ActorType.SERVICE_ACCOUNT
        or viewer.organization_id != organization.id
        or not project_ids
    ):
        return None

    def build() -> AnomalyContext | None:
        try:
            windows = AnomalyWindows.of(evidence["started_at"], now=datetime.now(UTC))
            # Older replays exceed the endpoint's limit for one-minute buckets.
            if windows.timeseries.end - windows.timeseries.start > MAX_ROLLUP_POINTS * ONE_MINUTE:
                return None
            credential = authenticate_service_account(viewer)
            if credential is None:
                logger.warning("seer.anomaly_context.no_credential")
                return None
            principal, token = credential
            queries = AnomalyQueries.from_evidence(evidence)
            reader = SentryReader(
                organization_slug=organization.slug,
                principal=principal,
                token=token,
                project_ids=project_ids,
                environment=environment,
                windows=windows,
                aggregates=queries.timeseries(),
            )
            with metrics.timer("seer.anomaly_context.duration"):
                return _context(organization.id, reader, queries)
        except Exception:
            logger.exception("seer.anomaly_context.failed")
            return None

    projects = ",".join(map(str, sorted(project_ids)))
    key = f"seer:anomaly-context:{organization.id}:{viewer.actor.actor_id}:{projects}:{request_id}"
    try:
        return cache.get_or_set(key, build, timeout=3600)
    except Exception:
        # A cache outage must not prevent the investigation from starting.
        logger.exception("seer.anomaly_context.cache_failed")
        return None


def _context(organization_id: int, reader: SentryReader, queries: AnomalyQueries) -> AnomalyContext:
    windows = reader.windows
    return AnomalyContext(
        organization_id_or_slug=str(organization_id),
        incident_start=iso(windows.incident.start),
        incident_end=iso(windows.incident.end),
        baseline_start=iso(windows.hour_before.start),
        series=[compare_series(reader, series) for series in queries.series],
        breakdowns=[
            read_breakdown(reader, field, query) for field, query in queries.breakdowns.items()
        ],
        lookups=NearbyChanges(reader).lookups(),
    )
