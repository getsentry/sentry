from __future__ import annotations

import logging
from datetime import datetime

from django.utils import timezone

from sentry import features
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.project import Project
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import release_health_tasks
from sentry.utils.query import RangeQuerySetWrapper

logger = logging.getLogger(__name__)

SESSIONS_V2_FEATURE = "organizations:sessions-v2"


@instrumented_task(
    name="sentry.sessions_v2.tasks.schedule_session_regression_detectors",
    namespace=release_health_tasks,
    processing_deadline_duration=60 * 10,
    silo_mode=SiloMode.CELL,
)
def schedule_session_regression_detectors() -> None:
    """Nightly: run the session regression detector of every active project of every
    organization with sessions v2, over the day ending now."""
    window_end = timezone.now().isoformat()
    for organization in RangeQuerySetWrapper(
        Organization.objects.filter(status=OrganizationStatus.ACTIVE)
    ):
        if not features.has(SESSIONS_V2_FEATURE, organization):
            continue
        for project_id in Project.objects.filter(
            organization_id=organization.id, status=ObjectStatus.ACTIVE
        ).values_list("id", flat=True):
            run_session_regression_detector.delay(project_id=project_id, window_end=window_end)


@instrumented_task(
    name="sentry.sessions_v2.tasks.run_session_regression_detector",
    namespace=release_health_tasks,
    processing_deadline_duration=60 * 5,
    silo_mode=SiloMode.CELL,
)
def run_session_regression_detector(project_id: int, window_end: str) -> None:
    """One project's session regression detector, for the day ending at `window_end`."""
    from sentry.sessions_v2.detector import run_session_regression_detector as run

    project = Project.objects.filter(id=project_id, status=ObjectStatus.ACTIVE).get_or_none()
    if project is None:
        return
    if not features.has(SESSIONS_V2_FEATURE, project.organization):
        return
    run(project, datetime.fromisoformat(window_end))


@instrumented_task(
    name="sentry.sessions_v2.tasks.schedule_session_health_monitors",
    namespace=release_health_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def schedule_session_health_monitors() -> None:
    """Every 5 minutes: run each enabled session health monitor (marker alerts and SLOs) that
    is due, in organizations with sessions v2."""
    from sentry.sessions_v2.monitors import is_due
    from sentry.workflow_engine.models import Detector
    from sentry.workflow_engine.types import DetectorType

    now = timezone.now()
    allowed: dict[int, bool] = {}
    for detector in RangeQuerySetWrapper(
        Detector.objects.filter(
            type=DetectorType.SESSION_HEALTH,
            enabled=True,
            status=ObjectStatus.ACTIVE,
            project__status=ObjectStatus.ACTIVE,
        ).select_related("project__organization")
    ):
        if detector.project is None:
            continue
        organization = detector.project.organization
        if organization.id not in allowed:
            allowed[organization.id] = features.has(SESSIONS_V2_FEATURE, organization)
        if allowed[organization.id] and is_due(detector, now):
            run_session_health_monitor.delay(detector_id=detector.id, now=now.isoformat())


@instrumented_task(
    name="sentry.sessions_v2.tasks.run_session_health_monitor",
    namespace=release_health_tasks,
    processing_deadline_duration=60 * 2,
    silo_mode=SiloMode.CELL,
)
def run_session_health_monitor(detector_id: int, now: str) -> None:
    """One session health monitor, evaluated as of `now`."""
    from sentry.sessions_v2.monitors import run_session_health_monitor as run
    from sentry.workflow_engine.models import Detector
    from sentry.workflow_engine.types import DetectorType

    detector = (
        Detector.objects.filter(
            id=detector_id,
            type=DetectorType.SESSION_HEALTH,
            enabled=True,
            status=ObjectStatus.ACTIVE,
        )
        .select_related("project__organization")
        .get_or_none()
    )
    if detector is None or detector.project is None:
        return
    if not features.has(SESSIONS_V2_FEATURE, detector.project.organization):
        return
    run(detector, datetime.fromisoformat(now))


@instrumented_task(
    name="sentry.sessions_v2.tasks.schedule_flag_guardrails",
    namespace=release_health_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def schedule_flag_guardrails() -> None:
    """Every 5 minutes: run each enabled flag rollout guardrail that is due, in organizations
    with sessions v2."""
    from sentry.sessions_v2.flag_guardrail import is_due
    from sentry.workflow_engine.models import Detector
    from sentry.workflow_engine.types import DetectorType

    now = timezone.now()
    allowed: dict[int, bool] = {}
    for detector in RangeQuerySetWrapper(
        Detector.objects.filter(
            type=DetectorType.FLAG_ROLLOUT_GUARDRAIL,
            enabled=True,
            status=ObjectStatus.ACTIVE,
            project__status=ObjectStatus.ACTIVE,
        ).select_related("project__organization")
    ):
        if detector.project is None:
            continue
        organization = detector.project.organization
        if organization.id not in allowed:
            allowed[organization.id] = features.has(SESSIONS_V2_FEATURE, organization)
        if allowed[organization.id] and is_due(detector, now):
            run_flag_guardrail.delay(detector_id=detector.id, now=now.isoformat())


@instrumented_task(
    name="sentry.sessions_v2.tasks.run_flag_guardrail",
    namespace=release_health_tasks,
    processing_deadline_duration=60 * 2,
    silo_mode=SiloMode.CELL,
)
def run_flag_guardrail(detector_id: int, now: str) -> None:
    """One flag rollout guardrail, evaluated as of `now`."""
    from sentry.sessions_v2.flag_guardrail import run_flag_guardrail as run
    from sentry.workflow_engine.models import Detector
    from sentry.workflow_engine.types import DetectorType

    detector = (
        Detector.objects.filter(
            id=detector_id,
            type=DetectorType.FLAG_ROLLOUT_GUARDRAIL,
            enabled=True,
            status=ObjectStatus.ACTIVE,
        )
        .select_related("project__organization")
        .get_or_none()
    )
    if detector is None or detector.project is None:
        return
    if not features.has(SESSIONS_V2_FEATURE, detector.project.organization):
        return
    run(detector, datetime.fromisoformat(now))


@instrumented_task(
    name="sentry.sessions_v2.tasks.schedule_agent_session_summaries",
    namespace=release_health_tasks,
    processing_deadline_duration=60,
    silo_mode=SiloMode.CELL,
)
def schedule_agent_session_summaries() -> None:
    """Every 5 minutes: sum up the agent sessions that went quiet, in each project with the AI
    agent health pack on."""
    from sentry.sessions_v2.agent_pack import enabled_projects

    now = timezone.now().isoformat()
    for project_id in enabled_projects():
        summarize_agent_sessions.delay(project_id=project_id, now=now)


@instrumented_task(
    name="sentry.sessions_v2.tasks.summarize_agent_sessions",
    namespace=release_health_tasks,
    processing_deadline_duration=60 * 4,
    silo_mode=SiloMode.CELL,
)
def summarize_agent_sessions(project_id: int, now: str) -> None:
    """One project's agent sessions that went quiet, each summed up into a row of the session."""
    from sentry.sessions_v2.agent_pack import summarize_quiet_sessions

    project = (
        Project.objects.filter(status=ObjectStatus.ACTIVE)
        .select_related("organization")
        .get_or_none(id=project_id)
    )
    if project is None or not features.has(SESSIONS_V2_FEATURE, project.organization):
        return
    summarize_quiet_sessions(project, datetime.fromisoformat(now))
