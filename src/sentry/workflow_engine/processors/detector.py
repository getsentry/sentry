from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sentry_sdk import traces

from sentry import features, options
from sentry.grouping.grouptype import ErrorGroupType
from sentry.incidents.grouptype import MetricIssue
from sentry.issues.status_change_message import StatusChangeMessage
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.options.rollout import in_rollout_group
from sentry.services.eventstore.models import GroupEvent
from sentry.utils import metrics
from sentry.utils.cache import cache

# TODO - remove this import once getsentry can be updated
from sentry.workflow_engine.defaults.detectors import (
    ensure_default_detectors as ensure_default_detectors,
)
from sentry.workflow_engine.models import DataPacket, Detector
from sentry.workflow_engine.models.detector_group import DetectorGroup
from sentry.workflow_engine.processors import DetectorEvaluation, ProcessDetectorsResult
from sentry.workflow_engine.processors.evaluations.tracking import emit_evaluations
from sentry.workflow_engine.types import (
    DetectorGroupKey,
    DetectorId,
    WorkflowEventData,
)
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType

logger = logging.getLogger(__name__)


_DETECTOR_SENTINEL = object()


def _get_all_projects_detector_cache_key(organization_id: int) -> str:
    return f"detector:all_projects:{organization_id}"


def query_all_projects_detector(organization_id: int) -> Detector | None:
    try:
        return Detector.objects.get_or_none(
            type=IssueStreamGroupType.slug,
            project__isnull=True,
            config__organization_id=organization_id,
        )
    except Detector.MultipleObjectsReturned:
        logger.warning(
            "get_all_projects_detector.many_exist", extra={"organization_id": organization_id}
        )
        return (
            Detector.objects.filter(
                type=IssueStreamGroupType.slug,
                project__isnull=True,
                config__organization_id=organization_id,
            )
            .order_by("date_added")
            .first()
        )


def get_all_projects_detector(organization_id: int) -> Detector | None:
    with metrics.timer("workflow_engine.cache.all_projects_detector") as metrics_tags:
        cache_key = _get_all_projects_detector_cache_key(organization_id)
        cached = cache.get(cache_key, default=_DETECTOR_SENTINEL)
        if cached is not _DETECTOR_SENTINEL:
            metrics_tags["cache_hit"] = "true"
            metrics_tags["detector_found"] = "true" if cached is not None else "false"
            return cached
        result = query_all_projects_detector(organization_id=organization_id)
        metrics_tags["cache_hit"] = "false"
        metrics_tags["detector_found"] = "true" if result is not None else "false"
        cache.set(cache_key, result, Detector.CACHE_TTL)

    return result


def invalidate_all_projects_detector_cache(instance: Detector) -> None:
    if instance.project_id is None:
        organization_id = instance.config.get("organization_id")
        if organization_id is not None:
            cache_key = _get_all_projects_detector_cache_key(organization_id)
            cache.delete(cache_key)


@dataclass(frozen=True)
class EventDetectors:
    issue_stream_detectors: list[Detector] = field(default_factory=list)
    """
    Assumed to be in priority order, since this is leveraged by preferred_detector.
    """
    event_detector: Detector | None = None

    def __post_init__(self) -> None:
        if not self.has_detectors:
            raise ValueError("At least one detector must be provided")

    @property
    def has_detectors(self) -> bool:
        """
        Returns True if at least one detector exists.
        """
        return bool(self.issue_stream_detectors) or self.event_detector is not None

    @property
    def preferred_detector(self) -> Detector:
        """
        The preferred detector is the one that should be used for the event,
        if we need to use a singular detector (for example, in logging).
        The class will not initialize if no detectors are found.
        """
        detector = self.event_detector or next(iter(self.issue_stream_detectors), None)
        assert detector is not None, "At least one detector must exist"
        return detector

    @property
    def detectors(self) -> set[Detector]:
        result = set(self.issue_stream_detectors)
        if self.event_detector is not None:
            result.add(self.event_detector)
        return result


# TODO - Delete this once the issue stream is fully rolled out.
def _is_issue_stream_detector_enabled(event_data: WorkflowEventData) -> bool:
    """
    Check if the issue stream detector should be enabled for this event's group type.
    """
    group_type_id = event_data.require_group().type
    disabled_type_ids = options.get("workflow_engine.group.type_id.disable_issue_stream_detector")
    if group_type_id not in disabled_type_ids:
        return True

    # Metric isssues are a special case currently.
    # In order to give users time to adjust to the new behavior, we allow them to disable the
    # issue stream detector for metric issues via a feature flag.
    if group_type_id != MetricIssue.type_id:
        return False

    organization = event_data.get_organization()

    disable_issue_stream_detector_for_metric_issues = features.has(
        "organizations:workflow-engine-metric-issue-disable-issue-detector-notifications",
        organization,
    )
    return not disable_issue_stream_detector_for_metric_issues


def get_detectors_for_event_data(
    event_data: WorkflowEventData,
    detector: Detector | None = None,
) -> EventDetectors | None:
    """
    Returns a list of detectors for the event to process workflows for.

    We always return at least the issue stream detector, unless excluded via option or feature flag.
    If the event has an associated detector, we return it too.
    If an org-scoped all-project detector exists, we include it for workflow lookup.

    We expect a detector to be passed in for Activity updates.
    """
    if event_data.group is None:
        return None

    # NOTE: Order determines priority: project-scoped first, then fall back to all-projects
    issue_stream_detectors: list[Detector] = []

    try:
        if _is_issue_stream_detector_enabled(event_data):
            issue_stream_detectors.append(
                Detector.get_issue_stream_detector_for_project(event_data.group.project_id)
            )
    except Detector.DoesNotExist:
        metrics.incr("workflow_engine.detectors.error", tags={"detector_type": "issue_stream"})
        logger.exception(
            "Issue stream detector not found for event",
            extra={"project_id": event_data.group.project_id, "group_id": event_data.group_id},
        )

    organization_id = event_data.get_organization().id
    if in_rollout_group("workflow_engine.all_projects_detectors.rollout-rate", organization_id):
        all_projects_detector = get_all_projects_detector(organization_id)
        if all_projects_detector:
            issue_stream_detectors.append(all_projects_detector)

    if detector is None and isinstance(event_data.event, GroupEvent):
        detector = _get_detector_for_event(event_data.event)
    try:
        return EventDetectors(
            issue_stream_detectors=issue_stream_detectors,
            event_detector=detector,
        )
    except ValueError:
        return None


def _get_detector_for_event(event: GroupEvent) -> Detector | None:
    """
    Returns the detector from the GroupEvent in event_data, or None if no detector is found.
    """
    issue_occurrence = event.occurrence
    try:
        if issue_occurrence is not None:
            detector_id = issue_occurrence.evidence_data.get("detector_id")
            if detector_id is None:
                return None
            return Detector.objects.get(id=detector_id)
        else:
            return Detector.get_error_detector_for_project(event.group.project_id)
    except Detector.DoesNotExist:
        return None


def _get_detector_for_group(group: Group) -> Detector:
    """
    Returns Detector associated with this group, either based on DetectorGroup,
    (project, type), or if those fail, returns the Issue Stream detector.
    """
    try:
        detector = DetectorGroup.objects.get(group=group).detector
        if detector is not None:
            return detector
    except DetectorGroup.DoesNotExist:
        pass

    try:
        return Detector.objects.get(project_id=group.project_id, type=group.issue_type.slug)
    except (Detector.DoesNotExist, Detector.MultipleObjectsReturned):
        # return issue stream detector
        return Detector.objects.get(project_id=group.project_id, type=IssueStreamGroupType.slug)


def get_preferred_detector(event_data: WorkflowEventData) -> Detector:
    """
    Attempts to fetch the specific detector based on the GroupEvent or Activity in event_data
    """
    try:
        if isinstance(event_data.event, GroupEvent):
            event_detectors = get_detectors_for_event_data(event_data)
            if event_detectors is None:
                raise Detector.DoesNotExist("No detectors found for event")
            return event_detectors.preferred_detector
        elif isinstance(event_data.event, Activity):
            return _get_detector_for_group(event_data.require_group())
        else:
            raise TypeError(f"Cannot determine the detector from {type(event_data.event)}.")
    except Detector.DoesNotExist:
        logger.exception(
            "Detector not found for event data",
            extra={
                "type": type(event_data.event),
                "id": event_data.event_id,
                "group_id": event_data.group_id,
            },
        )
        raise


def _get_detector_organization(detector: Detector) -> Organization | None:
    """
    Lookup the detector's organization through the organization cache.

    First this checks to see if we have the org id through the detector cache,
    then check to see if it's an issue-stream detector.

    If no org is found, return none.
    """
    org = None
    organization_id = getattr(detector, "project_organization_id", None)

    if organization_id is None:
        organization_id = detector.config.get("organization_id")

    if organization_id is not None:
        try:
            org = Organization.objects.get_from_cache(id=organization_id)
        except Organization.DoesNotExist:
            pass

    return org


def _emit_detector_evaluations(
    detector: Detector,
    result: ProcessDetectorsResult,
) -> None:
    organization = _get_detector_organization(detector)

    if organization is not None:
        emit_evaluations(
            organization=organization,
            result=result,
        )
    else:
        metrics.incr(
            "workflow_engine.process_detector.error",
            tags={
                "error": "organization_missing",
            },
        )


@traces.trace
def process_detectors[T](
    data_packet: DataPacket[T],
    detectors: list[Detector],
) -> list[tuple[Detector, dict[DetectorGroupKey, DetectorEvaluation]]]:
    """
    This is a core method in workflow_engine. It evaluates the detectors
    associated with each data packet, using the each individual detector_handler.

    Once the evaluation is complete, each is stored in EAP for 7d (21d for metric detectors).

    Finally, triggered detectors create issues via Issue Platform unless publication is disabled.
    """
    results: list[tuple[Detector, dict[DetectorGroupKey, DetectorEvaluation]]] = []

    for detector in detectors:
        handler = detector.detector_handler

        if not handler:
            continue

        metrics.incr(
            "workflow_engine.process_detector",
            tags={"detector_type": detector.type},
        )

        with metrics.timer(
            "workflow_engine.process_detectors.evaluate", tags={"detector_type": detector.type}
        ):
            detector_results = handler._evaluate(data_packet)

        _emit_detector_evaluations(
            detector=detector,
            result=ProcessDetectorsResult(
                detector_id=detector.id,
                detector_type=detector.type,
                project_id=detector.project_id,
                evaluations=detector_results,
            ),
        )

        for result in detector_results.values():
            if result.result is not None:
                metric_label = (
                    "resolved" if isinstance(result.result, StatusChangeMessage) else "triggered"
                )
                metrics.incr(
                    f"workflow_engine.process_detector.{metric_label}",
                    tags={"detector_type": detector.type},
                )

            with metrics.timer(
                "workflow_engine.process_detectors.on_complete",
                tags={"detector_type": detector.type},
            ):
                handler.on_complete(detector, result)

        if detector_results:
            results.append((detector, detector_results))

    return results


# TODO - move to another file / location
def associate_new_group_with_detector(group: Group, detector_id: DetectorId | None = None) -> bool:
    """
    Associate a new Group with it's Detector in the database.
    If the Group is an error, it can be associated without a detector ID.

    Return whether the group was associated.
    """
    if detector_id is None:
        # For error Groups, we expect there to be a Detector that we can find by project.
        # The detector may be missing due to concurrent project deletion.
        if group.type == ErrorGroupType.type_id:
            if not options.get("workflow_engine.associate_error_detectors", False):
                return False
            try:
                detector_id = Detector.get_error_detector_for_project(group.project.id).id
            except Detector.DoesNotExist:
                # If the project is mid-deletion, the detector will be missing, so infrequently
                # hitting this case is fine, but we add a metric to make sure it stays infrequent.
                metrics.incr(
                    "workflow_engine.associate_new_group_with_detector",
                    tags={"group_type": group.type, "result": "error_detector_not_found"},
                )
                logger.info(
                    "associate_new_group_with_detector_error_detector_not_found",
                    extra={
                        "group_id": group.id,
                        "group_type": group.type,
                        "project_id": group.project.id,
                    },
                )
                return False
        else:
            metrics.incr(
                "workflow_engine.associate_new_group_with_detector",
                tags={"group_type": group.type, "result": "failure"},
            )
            logger.warning(
                "associate_new_group_with_detector_failed",
                extra={
                    "group_id": group.id,
                    "group_type": group.type,
                },
            )
            return False

    # Check if the detector exists. If not, create DetectorGroup with null detector_id
    # to make it clear that we were associated with a detector that no longer exists.
    if not Detector.objects.filter(id=detector_id).exists():
        metrics.incr(
            "workflow_engine.associate_new_group_with_detector",
            tags={"group_type": group.type, "result": "detector_missing"},
        )
        logger.warning(
            "associate_new_group_with_detector_detector_missing",
            extra={
                "group_id": group.id,
                "group_type": group.type,
                "detector_id": detector_id,
            },
        )
        DetectorGroup.objects.get_or_create(
            detector_id=None,
            group_id=group.id,
        )
        return True

    DetectorGroup.objects.get_or_create(
        detector_id=detector_id,
        group_id=group.id,
    )
    metrics.incr(
        "workflow_engine.associate_new_group_with_detector",
        tags={"group_type": group.type, "result": "success"},
    )
    return True


# TODO - move to another file / location
def ensure_association_with_detector(group: Group, detector_id: DetectorId | None = None) -> bool:
    """
    Ensure a Group has a DetectorGroup association, creating it if missing.
    Backdates date_added to group.first_seen for gradual backfill of existing groups.
    Returns False without a lookup when no association can be created.
    """
    if not options.get("workflow_engine.ensure_detector_association"):
        return False

    # Only error Groups can resolve a Detector without a detector_id
    if detector_id is None and group.type != ErrorGroupType.type_id:
        return False

    # Common case: it exists, we verify and move on.
    try:
        DetectorGroup.objects.get_from_cache(group=group)
        return True
    except DetectorGroup.DoesNotExist:
        pass

    # Association is missing, determine the detector_id if not provided
    if detector_id is None:
        # For error Groups, we know there is a Detector and we can find it by project.
        try:
            detector_id = Detector.get_error_detector_for_project(group.project.id).id
        except Detector.DoesNotExist:
            logger.warning(
                "ensure_association_with_detector_detector_not_found",
                extra={
                    "group_id": group.id,
                    "group_type": group.type,
                    "project_id": group.project.id,
                },
            )
            return False
    else:
        # Check if the explicitly provided detector exists. If not, create DetectorGroup
        # with null detector_id to make it clear that we were associated with a detector
        # that no longer exists.
        if not Detector.objects.filter(id=detector_id).exists():
            detector_group, created = DetectorGroup.objects.get_or_create(
                group_id=group.id,
                defaults={"detector_id": None},
            )
            if created:
                # Backdate the date_added to match the group's first_seen
                DetectorGroup.objects.filter(id=detector_group.id).update(
                    date_added=group.first_seen
                )
                metrics.incr(
                    "workflow_engine.ensure_association_with_detector.created",
                    tags={"group_type": group.type},
                )
            return True

    detector_group, created = DetectorGroup.objects.get_or_create(
        group_id=group.id,
        defaults={"detector_id": detector_id},
    )

    if created:
        # Backdate the date_added to match the group's first_seen
        DetectorGroup.objects.filter(id=detector_group.id).update(date_added=group.first_seen)
        metrics.incr(
            "workflow_engine.ensure_association_with_detector.created",
            tags={"group_type": group.type},
        )

    return True


def resolve_open_detector_issues(detector: Detector) -> None:
    """
    Resolve the issues a stateful detector currently has open and reset its state to OK.

    Only the detector's own evaluations resolve its issues, so a detector that is
    disabled or deleted while triggered would otherwise leave them open forever.
    The resolve is sent without a detector_id: the detector is going away or switched
    off, so its workflows should not act on it.
    """
    from sentry.issues.producer import PayloadType, produce_occurrence_to_kafka
    from sentry.models.group import GroupStatus
    from sentry.workflow_engine.handlers.detector.stateful import StatefulDetectorHandler
    from sentry.workflow_engine.models import DetectorState
    from sentry.workflow_engine.types import DetectorPriorityLevel

    triggered_states = list(DetectorState.objects.filter(detector=detector, is_triggered=True))
    if not triggered_states:
        return

    handler = detector.detector_handler
    if not isinstance(handler, StatefulDetectorHandler):
        return

    for state in triggered_states:
        fingerprint = handler.build_occurrence_fingerprint(
            state.detector_group_key, state.activation_id
        )
        produce_occurrence_to_kafka(
            payload_type=PayloadType.STATUS_CHANGE,
            status_change=StatusChangeMessage(
                fingerprint=fingerprint,
                project_id=detector.project_id,
                new_status=GroupStatus.RESOLVED,
                new_substatus=None,
            ),
        )

    # Start from a clean state if the detector is enabled again. activation_id is kept,
    # as a normal resolve keeps it, so regression handling is unchanged.
    DetectorState.objects.filter(id__in=[state.id for state in triggered_states]).update(
        is_triggered=False, state=DetectorPriorityLevel.OK
    )
