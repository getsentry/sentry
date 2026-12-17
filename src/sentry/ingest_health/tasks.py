from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from sentry import options
from sentry.ingest_health.counts import SOURCES, Source
from sentry.ingest_health.scoring import Score, Verdict, score_minutes, store_verdicts
from sentry.ingest_health.span_storage import get_span_storage_lag
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import workflow_engine_tasks
from sentry.utils import metrics

logger = logging.getLogger(__name__)

# How long a minute is re-scored while late data arrives. No detector can wait longer than this.
SCORED_MINUTES = 30
# Minutes since a minute began: when anomaly detection first reads it, then the longest waits
# planned for short-window metric monitors and for anomaly detection.
REPORTED_AGES = (3, 10, SCORED_MINUTES)


@instrumented_task(
    name="sentry.ingest_health.tasks.score_ingest_health",
    namespace=workflow_engine_tasks,
    processing_deadline_duration=50,
    silo_mode=SiloMode.CELL,
)
def score_ingest_health() -> None:
    """Re-score the last minutes of every source, so late data can still complete them.

    If this stops running, new minutes get no verdict and nothing is held back.
    """
    if not options.get("ingest_health.scoring.enabled"):
        return
    now = timezone.now().replace(second=0, microsecond=0)
    for source in SOURCES:
        # A source that stopped counting would otherwise look like an outage.
        if not source.enabled:
            continue
        scores = score_minutes(source, now - timedelta(minutes=SCORED_MINUTES), now)
        store_verdicts(source, scores)
        _report(source, scores, now)


@instrumented_task(
    name="sentry.ingest_health.tasks.measure_span_storage_lag",
    namespace=workflow_engine_tasks,
    processing_deadline_duration=50,
    silo_mode=SiloMode.CELL,
)
def measure_span_storage_lag() -> None:
    """Report how far behind Snuba is at storing spans. Nothing acts on this yet."""
    organization_id = settings.SENTRY_INGEST_HEALTH_ORGANIZATION_ID
    if organization_id is None or not options.get("ingest_health.span_storage_lag.enabled"):
        return
    lag = get_span_storage_lag(organization_id, timezone.now())
    if lag is not None:
        metrics.distribution(
            "ingest_health.span_storage_lag", lag.total_seconds(), unit="second", sample_rate=1.0
        )


def _report(source: Source, scores: list[Score], now: datetime) -> None:
    for score in scores:
        age = (now - score.minute) // timedelta(minutes=1)
        if age not in REPORTED_AGES:
            continue
        tags = {"source": source.name, "age": str(age), "verdict": score.verdict.value}
        metrics.incr("ingest_health.minute", tags=tags, sample_rate=1.0)
        if score.expected:
            metrics.distribution(
                "ingest_health.fill",
                score.count / score.expected,
                tags={"source": source.name, "age": str(age)},
                sample_rate=1.0,
            )
        if score.verdict == Verdict.INCOMPLETE:
            logger.info(
                "ingest_health.incomplete_minute",
                extra={
                    "source": source.name,
                    "minute": score.minute.isoformat(),
                    "age_minutes": age,
                    "count": score.count,
                    "expected": score.expected,
                },
            )
