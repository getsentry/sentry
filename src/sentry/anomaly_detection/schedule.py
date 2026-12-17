from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from django.db.models import F
from django.utils import timezone
from taskbroker_client.retry import Retry

from sentry import features, options
from sentry.anomaly_detection.checkpoint import codec
from sentry.anomaly_detection.checkpoint.replay import advance_org
from sentry.anomaly_detection.contracts import AnomalyKey, Minute, as_minute
from sentry.anomaly_detection.detector import MinuteDecisions
from sentry.anomaly_detection.evaluation.organization import (
    AnomalyDecision,
    Checkpoint,
    EvaluatorConfig,
)
from sentry.anomaly_detection.inputs.runs import collect_run_inputs
from sentry.anomaly_detection.inputs.shapes import BUILD_DEADLINE, build_shapes, day_of
from sentry.anomaly_detection.inputs.shapes import load as load_shapes
from sentry.anomaly_detection.inputs.trace_lookup import TraceLookup
from sentry.anomaly_detection.state import delete_state, get_state, set_state
from sentry.constants import ObjectStatus
from sentry.db.models.base import Model
from sentry.db.models.manager.base_query_set import BaseQuerySet
from sentry.ingest_health.counts import ERRORS_STORED, SPANS_HANDED_OFF
from sentry.ingest_health.readiness import Readiness, get_incomplete_minutes, get_readiness
from sentry.locks import locks
from sentry.models.organization import Organization, OrganizationStatus
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import workflow_engine_tasks
from sentry.types.cell import get_local_cell
from sentry.utils import metrics
from sentry.utils.cache import cache
from sentry.utils.locking import UnableToAcquireLock
from sentry.utils.query import bulk_delete_objects
from sentry.workflow_engine.models import DataPacket, Detector, DetectorState
from sentry.workflow_engine.processors.detector import process_detectors
from sentry.workflow_engine.types import DetectorType

logger = logging.getLogger(__name__)

FEATURE = "organizations:anomaly-detector"
_MINUTE = timedelta(minutes=1)
_INGEST_DELAY = timedelta(minutes=2)
_MINUTE_WARMUP = timedelta(hours=5)
# Error rates divide errors by requests counted from spans, so a minute needs both.
_INGEST_SOURCES = (ERRORS_STORED, SPANS_HANDED_OFF)
# When to give up on a minute. Holding starts right away. Keep this well under
# max_resume_lag_minutes, or a long delay restarts the evaluator cold.
_INGEST_MAX_WAIT = timedelta(minutes=30)
_RESOLVED_STATE_RETENTION = timedelta(days=30)
_CLEANUP_BATCH_SIZE = 1000
_CLEANUP_MAX_BATCHES = 50


def _enabled_detectors() -> BaseQuerySet[Detector]:
    return Detector.objects.filter(
        type=DetectorType.ANOMALY_DETECTION.value,
        status=ObjectStatus.ACTIVE,
        enabled=True,
        project__status=ObjectStatus.ACTIVE,
        project__organization__status=OrganizationStatus.ACTIVE,
    )


def _closed_end() -> Minute:
    return as_minute((timezone.now() - _INGEST_DELAY).replace(second=0, microsecond=0))


@instrumented_task(
    name="sentry.anomaly_detection.schedule.schedule_anomaly_detectors",
    namespace=workflow_engine_tasks,
    processing_deadline_duration=50,
    silo_mode=SiloMode.CELL,
)
def schedule_anomaly_detectors() -> None:
    # Nothing indexes Detector.type, so finding enabled organizations scans the table.
    # Cells that run no anomaly detection skip that scan.
    if not options.get("anomaly_detection.schedule.enabled"):
        return
    max_organizations = options.get("anomaly_detection.max_organizations_per_tick")
    cursor_key = f"anomaly-detection:fanout:v1:{get_local_cell().name}"
    after = cache.get(cursor_key, 0)
    candidates = (
        _enabled_detectors()
        .order_by("project__organization_id")
        .values_list("project__organization_id", flat=True)
        .distinct()
    )
    organization_ids = list(
        candidates.filter(project__organization_id__gt=after)[:max_organizations]
    )
    if len(organization_ids) < max_organizations and after:
        spare = max_organizations - len(organization_ids)
        organization_ids.extend(candidates.filter(project__organization_id__lte=after)[:spare])

    organizations = Organization.objects.in_bulk(organization_ids)
    end = _closed_end().isoformat()
    for organization_id in organization_ids:
        organization = organizations.get(organization_id)
        if organization is not None and features.has(FEATURE, organization):
            # Each organization's run starts its own trace and sampling decision.
            run_anomaly_detection.apply_async(
                args=(organization_id, end), headers={"sentry-propagate-traces": False}
            )
    # Losing this cursor only reorders the next pass; the worker checkpoint is durable.
    cache.set(cursor_key, organization_ids[-1] if organization_ids else 0, 3600)


@instrumented_task(
    name="sentry.anomaly_detection.schedule.cleanup_anomaly_detection_state",
    namespace=workflow_engine_tasks,
    processing_deadline_duration=120,
    silo_mode=SiloMode.CELL,
)
def cleanup_anomaly_detection_state() -> None:
    """Delete old resolved anomaly detector state in bounded batches.

    Evaluator checkpoints need no cleanup: they expire in Redis once they stop advancing.
    """
    if not options.get("anomaly_detection.schedule.enabled"):
        return
    now = timezone.now()
    # Every anomaly has its own group key, so resolved detector state only grows.
    _bulk_delete(
        DetectorState,
        detector__type=DetectorType.ANOMALY_DETECTION.value,
        is_triggered=False,
        date_updated__lt=now - _RESOLVED_STATE_RETENTION,
    )


def _bulk_delete(model: type[Model], **filters: Any) -> None:
    for _ in range(_CLEANUP_MAX_BATCHES):
        if not bulk_delete_objects(model, limit=_CLEANUP_BATCH_SIZE, **filters):
            return
    metrics.incr(
        "anomaly_detection.cleanup_incomplete", tags={"model": model.__name__}, sample_rate=1.0
    )


def _evaluator_config() -> EvaluatorConfig:
    return EvaluatorConfig(
        rate_shifts=options.get("anomaly_detection.rate_shifts.enabled"),
        novelty_admission=options.get("anomaly_detection.novelty_admission.enabled"),
        shared_dependencies=options.get("anomaly_detection.shared_dependencies.enabled"),
    )


def _publish(
    decisions: Sequence[AnomalyDecision],
    detectors: Mapping[int, Detector],
    open_anomalies: Mapping[int, frozenset[AnomalyKey]],
    last_minute: Minute,
) -> None:
    """Send decisions through Workflow Engine in minute order, then the open anomalies.

    Every project's packet for `last_minute` carries the anomalies the evaluator holds open,
    so its detector resolves any it no longer tracks. The handler skips minutes an anomaly
    already processed, so republishing after a failed checkpoint commit doesn't
    duplicate investigations.
    """
    decisions_by_minute: dict[tuple[Minute, int], dict[AnomalyKey, AnomalyDecision]] = defaultdict(
        dict
    )
    for decision in decisions:
        if decision.project_id in detectors:
            minute_decisions = decisions_by_minute[decision.timestamp, decision.project_id]
            minute_decisions[decision.group_key] = decision
    reconciled = {(last_minute, project_id) for project_id in detectors}
    for minute, project_id in sorted(decisions_by_minute.keys() | reconciled):
        detector = detectors[project_id]
        packet = DataPacket(
            source_id=str(detector.id),
            packet=MinuteDecisions(
                minute=minute,
                decisions=decisions_by_minute.get((minute, project_id), {}),
                open_anomalies=(
                    open_anomalies.get(project_id, frozenset())
                    if (minute, project_id) in reconciled
                    else None
                ),
            ),
        )
        process_detectors(packet, [detector])


def _run_organization(organization_id: int, target: Minute) -> bool:
    """Make one bounded unit of progress; return whether to enqueue a continuation."""
    organization = Organization.objects.get_or_none(
        id=organization_id, status=OrganizationStatus.ACTIVE
    )
    if organization is None or not features.has(FEATURE, organization):
        return False

    max_projects = options.get("anomaly_detection.max_projects_per_organization")
    detector_rows = _scoped_detectors(organization_id, max_projects)
    if not detector_rows:
        delete_state(organization_id)
        return False
    if len(detector_rows) > max_projects:
        metrics.incr("anomaly_detection.project_limit_exceeded", sample_rate=1.0)
        return False
    detectors = {detector.linked_project.id: detector for detector in detector_rows}
    projects = [detector.linked_project for detector in detector_rows]

    stored = get_state(organization_id)
    stored_minute: Minute | None = None
    checkpoint: Checkpoint | None = None
    if stored is not None:
        stored_minute = stored.next_minute
        checkpoint = codec.decode(stored.checkpoint)
        max_resume_lag = timedelta(minutes=options.get("anomaly_detection.max_resume_lag_minutes"))
        if checkpoint is None:
            metrics.incr("anomaly_detection.checkpoint_discarded", sample_rate=1.0)
        elif stored_minute < _closed_end() - max_resume_lag:
            # Replaying a long pause would publish anomalies long after they happened. Measure
            # from the latest closed minute: a task delayed in a backlog carries an old target.
            metrics.incr("anomaly_detection.checkpoint_expired", sample_rate=1.0)
            checkpoint = None
        if stored_minute >= target:
            # A cold start here would republish a minute the detectors already processed.
            return False
    resume_minute = stored_minute if checkpoint is not None else None

    end = target
    if resume_minute is None:
        # Collect warmup data, but only publish the active state at the boundary.
        publish_from = end - _MINUTE
        fetch_start = publish_from - _MINUTE_WARMUP
    else:
        fetch_start = publish_from = resume_minute
        max_catchup = timedelta(minutes=options.get("anomaly_detection.max_catchup_minutes"))
        end = min(end, publish_from + max_catchup)

    missing: set[datetime] = set()
    if options.get("anomaly_detection.ingest_health.pause_enabled"):
        readiness = get_readiness(_INGEST_SOURCES, fetch_start, end, _INGEST_MAX_WAIT)
        waiting = [
            minute
            for minute, state in readiness.items()
            if state == Readiness.WAIT and minute >= publish_from
        ]
        if waiting:
            # Stop before the first minute still filling in. A later scheduled run resumes there.
            metrics.incr("anomaly_detection.ingest_hold", sample_rate=1.0)
            target = end = as_minute(waiting[0])
            if end <= publish_from:
                return False
        # Minutes before publish_from only warm up the evaluator, so they're never waited for.
        missing = {minute for minute, state in readiness.items() if state != Readiness.READY}

    # The day's shapes cover it and the day before, so every evaluated minute and every
    # observation closing by `end`. Evaluating without them would misjudge seasonality.
    day = day_of(end)
    shapes = load_shapes(organization_id, day)
    if shapes is None or not shapes.projects >= detectors.keys():
        reason = "missing" if shapes is None else "scope"
        metrics.incr(
            "anomaly_detection.shapes_unavailable", tags={"reason": reason}, sample_rate=1.0
        )
        build_anomaly_detection_shapes.delay(organization_id, day.isoformat())
        return False

    # Check before reading the data, which may still be arriving.
    incomplete = _incomplete_minutes(publish_from, end)
    rows, new_issues = collect_run_inputs(organization, projects, fetch_start, end, shapes)
    # The evaluator reads a minute without rows as missing, not as zero.
    rows = [row for row in rows if row.ts not in missing]
    decisions, next_checkpoint = advance_org(
        rows=rows,
        shapes=shapes.series,
        start=publish_from,
        end=end,
        footprints=TraceLookup(organization, projects),
        new_issues=new_issues,
        checkpoint=checkpoint,
        projects=detectors.keys(),
        config=_evaluator_config(),
    )
    blob = codec.encode(next_checkpoint)
    metrics.distribution("anomaly_detection.checkpoint_bytes", len(blob), sample_rate=1.0)
    # Publish before committing: a crash in between replays the same minutes, which
    # the detectors' per-group dedupe ignores. Committing first could lose transitions.
    # The caller holds the organization's lease, so no other worker writes this state.
    _publish(decisions, detectors, next_checkpoint.open_anomalies(), end - _MINUTE)
    set_state(organization_id, next_minute=end, checkpoint=blob)
    # After the commit, so a replay of these minutes doesn't report them twice.
    _report_incomplete_minutes(organization_id, incomplete, decisions)
    return end < target


def _incomplete_minutes(start: Minute, end: Minute) -> set[datetime]:
    # Pausing already left these minutes out.
    if options.get("anomaly_detection.ingest_health.pause_enabled") or not options.get(
        "anomaly_detection.ingest_health.report_enabled"
    ):
        return set()
    return get_incomplete_minutes(_INGEST_SOURCES, start, end)


def _report_incomplete_minutes(
    organization_id: int, incomplete: Collection[datetime], decisions: Sequence[AnomalyDecision]
) -> None:
    """Log what pausing would have held back. The minutes were evaluated as usual."""
    if not incomplete:
        return
    held_back = [decision for decision in decisions if decision.timestamp in incomplete]
    metrics.incr("anomaly_detection.would_pause", amount=len(incomplete), sample_rate=1.0)
    logger.info(
        "anomaly_detection.would_pause",
        extra={
            "organization_id": organization_id,
            "minutes": [minute.isoformat() for minute in sorted(incomplete)],
            "open_anomalies": len({d.group_key for d in held_back if not d.is_resolved}),
            "resolved_anomalies": len({d.group_key for d in held_back if d.is_resolved}),
        },
    )


def _scoped_detectors(organization_id: int, max_projects: int) -> list[Detector]:
    """One enabled detector per project, up to one past the project limit."""
    return list(
        _enabled_detectors()
        .filter(project__organization_id=organization_id)
        .order_by("project_id", "id")
        .distinct("project_id")
        .select_related("project")
        # process_detectors reads this to log evaluations, as the detector cache provides it.
        .annotate(project_organization_id=F("project__organization_id"))[: max_projects + 1]
    )


@instrumented_task(
    name="sentry.anomaly_detection.schedule.build_anomaly_detection_shapes",
    namespace=workflow_engine_tasks,
    processing_deadline_duration=int(BUILD_DEADLINE.total_seconds()),
    retry=Retry(times=2, delay=30),
    silo_mode=SiloMode.CELL,
)
def build_anomaly_detection_shapes(organization_id: int, day: str) -> None:
    """Build an organization's shapes for a day from the hourly history before it.

    Each run that finds the day's shapes missing, or missing a newly enabled project,
    requests this. One build runs at a time, and requests after it find the shapes built.
    """
    midnight = datetime.fromisoformat(day)
    if midnight.utcoffset() != timedelta(0) or midnight != day_of(midnight):
        raise ValueError("Anomaly detection shapes are built for a UTC midnight")
    organization = Organization.objects.get_or_none(
        id=organization_id, status=OrganizationStatus.ACTIVE
    )
    if organization is None or not features.has(FEATURE, organization):
        return
    max_projects = options.get("anomaly_detection.max_projects_per_organization")
    detector_rows = _scoped_detectors(organization_id, max_projects)
    if not detector_rows or len(detector_rows) > max_projects:
        return
    build_shapes(organization, [detector.linked_project for detector in detector_rows], midnight)


@instrumented_task(
    name="sentry.anomaly_detection.schedule.run_anomaly_detection",
    namespace=workflow_engine_tasks,
    processing_deadline_duration=240,
    retry=Retry(times=2, delay=30),
    silo_mode=SiloMode.CELL,
)
def run_anomaly_detection(organization_id: int, end: str) -> None:
    target = as_minute(datetime.fromisoformat(end)).astimezone(UTC)
    closed_end = _closed_end()
    max_resume_lag = timedelta(minutes=options.get("anomaly_detection.max_resume_lag_minutes"))
    if target < closed_end - max_resume_lag:
        # A task that waited out a backlog evaluates the latest closed minute, not its own.
        metrics.incr("anomaly_detection.stale_target_advanced", sample_rate=1.0)
        target = closed_end
    target = min(target, closed_end)
    lease = locks.get(
        f"anomaly-detection:org:{get_local_cell().name}:{organization_id}",
        duration=300,
        name="anomaly_detection_org",
    )
    try:
        acquired = lease.acquire()
    except UnableToAcquireLock:
        if not lease.locked():
            raise
        metrics.incr("anomaly_detection.worker_already_running", sample_rate=1.0)
        return
    with acquired:
        should_continue = _run_organization(organization_id, target)
    if should_continue:
        run_anomaly_detection.delay(organization_id, target.isoformat())
