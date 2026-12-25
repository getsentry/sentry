import logging
from collections.abc import Sequence
from typing import Any, Literal

from django.db import router, transaction
from django.db.models import QuerySet
from django.forms import ValidationError
from jsonschema import ValidationError as JsonValidationError
from jsonschema import validate
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request

from sentry import audit_log
from sentry.api.permissions import enforce_scope
from sentry.auth.access import Access
from sentry.auth.principal import RequestPrincipal
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.types.actor import Actor
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.utils import metrics
from sentry.utils.audit import create_audit_entry
from sentry.workflow_engine.endpoints.utils.detector_filters import get_visible_detector_types
from sentry.workflow_engine.endpoints.utils.workflow_filters import get_excluded_workflow_types
from sentry.workflow_engine.models import Detector, DetectorWorkflow, Workflow
from sentry.workflow_engine.registry import detector_settings_registry
from sentry.workflow_engine.types import (
    DetectorId,
    DetectorType,
    WorkflowEngineAPIOperation,
    WorkflowId,
)

logger = logging.getLogger(__name__)

# Only those with organization write permissions can edit system-created detectors (e.g. error detectors).
SYSTEM_CREATED_DETECTOR_REQUIRED_SCOPES = {"org:write"}
USER_CREATED_DETECTOR_REQUIRED_SCOPES = {"org:write", "alerts:write"}
ORGANIZATION_WORKFLOW_WRITE_SCOPES = ("org:write", "org:admin", "alerts:write")


def is_system_created_detector(detector: Detector) -> bool:
    # Lazy imports to avoid circular imports: grouptype imports from validators/base
    # which imports from this module.
    from sentry.issue_detection.performance_detection import PERFORMANCE_WFE_DETECTOR_TYPES

    return (
        detector.type in (DetectorType.ERROR, DetectorType.ISSUE_STREAM)
        or detector.type in PERFORMANCE_WFE_DETECTOR_TYPES
    )


def can_edit_user_created_detectors(request: Request, project: Project) -> bool:
    return request.access.has_any_project_scope(project, USER_CREATED_DETECTOR_REQUIRED_SCOPES)


def can_edit_detectors(detectors: QuerySet[Detector], request: Request) -> bool:
    """
    Determine if the requesting user has access to edit the given detectors.
    System created detectors lock edit access to org:write, while user created detectors
    are more permissive.
    """
    required_scopes = (
        SYSTEM_CREATED_DETECTOR_REQUIRED_SCOPES
        if any(is_system_created_detector(detector) for detector in detectors)
        else USER_CREATED_DETECTOR_REQUIRED_SCOPES
    )

    projects = Project.objects.filter(
        id__in=detectors.values_list("project_id", flat=True).distinct()
    )

    return all(
        request.access.has_any_project_scope(project, required_scopes) for project in projects
    )


def enforce_user_created_detectors_scope(detectors: QuerySet[Detector], request: Request) -> None:
    """
    Call after a bulk edit or delete check fails. When the detectors are all user-created
    and adding `alerts:write` to the token would grant access on every project, raise
    InsufficientScope so an agent can ask the user to approve that scope.
    """
    if any(is_system_created_detector(detector) for detector in detectors):
        return

    projects = list(
        Project.objects.filter(id__in=detectors.values_list("project_id", flat=True).distinct())
    )
    enforce_scope(request, "alerts:write", projects=projects)


def can_edit_detector_with_access(detector: Detector, access: Access) -> bool:
    """Like can_edit_detector, for callers that have an Access instead of a request."""
    if is_system_created_detector(detector):
        # Check this first, because the all-projects issue stream detector has no project.
        if detector.type == DetectorType.ISSUE_STREAM:
            return False
        if not access.has_any_project_scope(
            detector.linked_project, SYSTEM_CREATED_DETECTOR_REQUIRED_SCOPES
        ):
            return False

    return access.has_any_project_scope(
        detector.linked_project, USER_CREATED_DETECTOR_REQUIRED_SCOPES
    )


def can_edit_detector(detector: Detector, request: Request) -> bool:
    """
    Determine if the requesting user has access to detector edit. If the request does not have the "alerts:write"
    permission, then we must verify that the user is a team admin with "alerts:write" access to the project(s)
    in their request.
    """
    return can_edit_detector_with_access(detector, request.access)


def can_delete_detectors(detectors: QuerySet[Detector], request: Request) -> bool:
    """
    Determine if the requesting user has access to delete the given detectors.
    Only user-created detectors can be deleted, and require "alerts:write" permission.
    """
    if any(is_system_created_detector(detector) for detector in detectors):
        return False

    projects = Project.objects.filter(
        id__in=detectors.values_list("project_id", flat=True).distinct()
    )
    return all(can_edit_user_created_detectors(request, project) for project in projects)


def can_delete_detector(detector: Detector, request: Request) -> bool:
    """
    Determine if the requesting user has access to delete the given detector.
    Only user-created detectors can be deleted, and require "alerts:write" permission.
    """
    if is_system_created_detector(detector):
        return False

    return can_edit_user_created_detectors(request, detector.linked_project)


def can_edit_detector_workflow_connections(detector: Detector, request: Request) -> bool:
    """
    Anyone with alert write access to the project can connect/disconnect detectors of any type,
    which is slightly different from full edit access which differs by detector type.
    The only exception is the all project detector, which requires system-created detector scopes.
    """
    if not detector.project:
        return can_edit_all_project_detector_workflow_connections(request)

    return request.access.has_any_project_scope(
        detector.linked_project, USER_CREATED_DETECTOR_REQUIRED_SCOPES
    )


def enforce_detector_workflow_connection_permissions(
    request: Request, detectors: Sequence[Detector]
) -> None:
    """
    Report the appropriate scopes for managing connections between detectors and workflows.
    - If the request CAN edit connections, return early
    - If any linked project is inaccessible, raise a 403
    - If any workflow is connected to the all project detector, require `org:write`
    - Otherwise, require `alerts:write`
    """
    denied_detectors = [
        detector
        for detector in detectors
        if not can_edit_detector_workflow_connections(detector, request)
    ]
    if not denied_detectors:
        return

    projects = [detector.linked_project for detector in denied_detectors if detector.project]
    if not all(request.access.has_project_access(project) for project in projects):
        raise PermissionDenied

    if any(detector.project is None for detector in denied_detectors):
        enforce_scope(request, "org:write")
        return

    enforce_scope(request, "alerts:write", projects=projects)


def validate_detectors_exist_and_have_permissions(
    detector_ids: list[DetectorId], organization: Organization, request: Request
) -> list[Detector]:
    detectors = list(
        Detector.objects.by_organization(organization.id)
        .filter(id__in=detector_ids)
        .select_related("project")
    )
    found_detector_ids = {detector.id for detector in detectors}
    missing_detector_ids = set(detector_ids) - found_detector_ids

    if missing_detector_ids:
        raise serializers.ValidationError(f"Some detectors do not exist: {missing_detector_ids}")

    enforce_detector_workflow_connection_permissions(request=request, detectors=detectors)

    return detectors


def validate_workflows_exist(
    workflow_ids: list[int], organization: Organization, *, actor: RequestPrincipal
) -> QuerySet[Workflow]:
    # Users should not be able to reference the ids of workflows they cannot list
    workflows = Workflow.objects.filter(organization=organization, id__in=workflow_ids).exclude(
        type__in=get_excluded_workflow_types(
            WorkflowEngineAPIOperation.LIST, organization, actor=actor
        )
    )
    found_workflow_ids = set(workflows.values_list("id", flat=True))
    missing_workflow_ids = set(workflow_ids) - found_workflow_ids

    if missing_workflow_ids:
        raise serializers.ValidationError(f"Some workflows do not exist: {missing_workflow_ids}")

    return workflows


def enforce_workflow_access(
    workflow: Workflow, organization: Organization, request: Request
) -> None:
    """Enforce workflow access using its existing detector connections."""
    if is_workflow_connected_to_all_projects_detector(workflow):
        if not should_include_all_projects_detector_workflows_or_raise(request, organization):
            raise PermissionDenied
        return

    connected_projects = Project.objects.filter(
        detector__detectorworkflow__workflow=workflow
    ).distinct()
    if connected_projects.exists() and not any(
        request.access.has_project_access(project) for project in connected_projects
    ):
        raise PermissionDenied


def can_edit_workflows(workflows: Sequence[Workflow], request: Request) -> bool:
    """
    Check write permissions after enforcing access to each workflow.

    Organization admins can edit any workflow. Organization alert writers can edit
    workflows whose connected projects they can all access. Otherwise, every workflow
    must have connections and the caller must be able to edit every connection.
    """
    workflow_ids = {workflow.id for workflow in workflows}
    if not workflow_ids:
        return False

    if request.access.has_scope("org:write") or request.access.has_scope("org:admin"):
        return True

    detector_workflows = list(
        DetectorWorkflow.objects.filter(workflow_id__in=workflow_ids).select_related(
            "detector", "detector__project"
        )
    )

    if request.access.has_scope("alerts:write"):
        return all(
            detector_workflow.detector.project is not None
            and request.access.has_project_access(detector_workflow.detector.project)
            for detector_workflow in detector_workflows
        )

    connected_workflow_ids = {
        detector_workflow.workflow_id for detector_workflow in detector_workflows
    }

    return workflow_ids == connected_workflow_ids and all(
        can_edit_detector_workflow_connections(detector_workflow.detector, request)
        for detector_workflow in detector_workflows
    )


def enforce_workflow_edit_permissions(request: Request, workflows: Sequence[Workflow]) -> None:
    """
    Report the appropriate scopes for a workflow edit request.
    - If the request CAN edit workflows, return early
    - If any linked project is inaccessible, raise a 403
    - If any workflow is connected to the all project detector, require `org:write`
    - If any workflow doesn't have a detector hooked up, require `alerts:write`
    - If all workflows have project detectors, require `alerts:write` for each project
    """
    if can_edit_workflows(workflows, request):
        return

    workflow_ids = {workflow.id for workflow in workflows}
    detector_workflows = list(
        DetectorWorkflow.objects.filter(workflow_id__in=workflow_ids).select_related(
            "detector", "detector__project"
        )
    )
    projects = [
        detector_workflow.detector.linked_project
        for detector_workflow in detector_workflows
        if detector_workflow.detector.project
    ]
    if not all(request.access.has_project_access(project) for project in projects):
        raise PermissionDenied

    if any(detector_workflow.detector.project is None for detector_workflow in detector_workflows):
        enforce_scope(request, "org:write")
        return

    connected_workflow_ids = {
        detector_workflow.workflow_id for detector_workflow in detector_workflows
    }
    if workflow_ids != connected_workflow_ids:
        enforce_scope(request, "alerts:write")
        return

    enforce_scope(request, "alerts:write", projects=projects)


def validate_workflow_connections(
    workflow_ids: list[int],
    organization: Organization,
    request: Request,
    detector_id: DetectorId | None = None,
) -> None:
    workflows = validate_workflows_exist(workflow_ids, organization, actor=request.user)

    if detector_id is not None:
        # Retaining or removing an existing connection only requires permission
        # on the detector. Check workflow permissions for new connections.
        workflows = workflows.exclude(detectorworkflow__detector_id=detector_id)

    new_workflows = list(workflows)
    for workflow in new_workflows:
        enforce_workflow_access(workflow, organization, request)

    if new_workflows:
        enforce_workflow_edit_permissions(request=request, workflows=new_workflows)


def connect_workflows_to_detectors(
    request: Request,
    organization: Organization,
    workflow_id: int,
    detector_ids: list[DetectorId] | None,
    update: bool = False,
) -> None:
    if detector_ids is not None:
        validate_detectors_exist_and_have_permissions(detector_ids, organization, request)

        def get_detector_workflows_to_add(
            workflow_id: WorkflowId, detector_ids: set[DetectorId]
        ) -> list[dict[Literal["detector_id", "workflow_id"], int]]:
            detector_workflows_to_add: list[dict[Literal["detector_id", "workflow_id"], int]] = [
                {"detector_id": detector_id, "workflow_id": workflow_id}
                for detector_id in detector_ids
            ]
            return detector_workflows_to_add

        if update:
            existing_detector_workflows = list(
                DetectorWorkflow.objects.filter(
                    workflow_id=workflow_id,
                    workflow__organization=organization,
                ).select_related("detector", "detector__project")
            )
            new_detector_ids = set(detector_ids) - {
                dw.detector_id for dw in existing_detector_workflows
            }

            detector_workflows_to_add = get_detector_workflows_to_add(workflow_id, new_detector_ids)
            detector_workflows_to_remove = [
                dw for dw in existing_detector_workflows if dw.detector_id not in detector_ids
            ]
            enforce_detector_workflow_connection_permissions(
                request=request,
                detectors=[
                    detector_workflow.detector for detector_workflow in detector_workflows_to_remove
                ],
            )
        else:
            detector_workflows_to_add = get_detector_workflows_to_add(
                workflow_id, set(detector_ids)
            )
            detector_workflows_to_remove = []

        perform_bulk_detector_workflow_operations(
            detector_workflows_to_add=detector_workflows_to_add,
            detector_workflows_to_remove=detector_workflows_to_remove,
            request=request,
            organization=organization,
        )


def connect_detectors_to_workflows(
    request: Request,
    organization: Organization,
    detector_id: DetectorId,
    workflow_ids: list[int] | None,
    update: bool = False,
) -> None:
    if workflow_ids is not None:
        validate_workflow_connections(
            workflow_ids, organization, request, detector_id if update else None
        )

        def get_detector_workflows_to_add(
            detector_id: DetectorId, workflow_ids: set[WorkflowId]
        ) -> list[dict[Literal["detector_id", "workflow_id"], int]]:
            detector_workflows_to_add: list[dict[Literal["detector_id", "workflow_id"], int]] = [
                {"detector_id": detector_id, "workflow_id": workflow_id}
                for workflow_id in workflow_ids
            ]
            return detector_workflows_to_add

        if update:
            # Since users do not receive the ids of workflows they cannot list,
            # these connections need to be left untouched
            existing_detector_workflows = list(
                DetectorWorkflow.objects.filter(
                    detector_id=detector_id,
                    detector__in=Detector.objects.by_organization(organization.id),
                ).exclude(
                    workflow__type__in=get_excluded_workflow_types(
                        WorkflowEngineAPIOperation.LIST, organization, actor=request.user
                    )
                )
            )

            new_workflow_ids = set(workflow_ids) - {
                dw.workflow_id for dw in existing_detector_workflows
            }

            detector_workflows_to_add = get_detector_workflows_to_add(detector_id, new_workflow_ids)
            detector_workflows_to_remove = [
                dw for dw in existing_detector_workflows if dw.workflow_id not in workflow_ids
            ]
        else:
            detector_workflows_to_add = get_detector_workflows_to_add(
                detector_id, set(workflow_ids)
            )
            detector_workflows_to_remove = []

        perform_bulk_detector_workflow_operations(
            detector_workflows_to_add=detector_workflows_to_add,
            detector_workflows_to_remove=detector_workflows_to_remove,
            request=request,
            organization=organization,
        )


def perform_bulk_detector_workflow_operations(
    detector_workflows_to_add: list[dict[Literal["detector_id", "workflow_id"], int]],
    detector_workflows_to_remove: Sequence[DetectorWorkflow],
    request: Request,
    organization: Organization,
) -> list[DetectorWorkflow]:
    created_detector_workflows: list[DetectorWorkflow] = []

    with transaction.atomic(router.db_for_write(DetectorWorkflow)):
        if detector_workflows_to_remove:
            DetectorWorkflow.objects.filter(
                id__in=[detector_workflow.id for detector_workflow in detector_workflows_to_remove]
            ).delete()

        if detector_workflows_to_add:
            created_detector_workflows = DetectorWorkflow.objects.bulk_create(
                [
                    DetectorWorkflow(
                        detector_id=pair["detector_id"], workflow_id=pair["workflow_id"]
                    )
                    for pair in detector_workflows_to_add
                ]
            )

    for detector_workflow in detector_workflows_to_remove:
        create_audit_entry(
            request=request,
            organization=organization,
            target_object=detector_workflow.id,
            event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
            data=detector_workflow.get_audit_log_data(),
        )

    for detector_workflow in created_detector_workflows:
        create_audit_entry(
            request=request,
            organization=organization,
            target_object=detector_workflow.id,
            event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
            data=detector_workflow.get_audit_log_data(),
        )

    return created_detector_workflows


def update_owner(owner: Actor | None) -> tuple[int | None, int | None]:
    if owner:
        if owner.is_user:
            owner_user_id = owner.id
            owner_team_id = None
        elif owner.is_team:
            owner_user_id = None
            owner_team_id = owner.id
    else:
        # Clear owner if None is passed
        owner_user_id = None
        owner_team_id = None

    return owner_user_id, owner_team_id


def log_alerting_quota_hit(
    object_type: str, organization: Organization, actor: User | RpcUser | None
) -> None:
    """Call when a create request is rejected because an org has reached its quota for object_type."""
    logger.info(
        "workflow_engine.quota.limit_hit",
        extra={
            "object_type": object_type,
            "organization_id": organization.id,
            "organization_slug": organization.slug,
            "actor_id": actor.id if actor is not None else None,
        },
    )
    metrics.incr("workflow_engine.quota.limit_hit", tags={"object_type": object_type})


def validate_json_schema[T](value: T, schema: Any) -> T:
    try:
        validate(value, schema)
    except JsonValidationError as e:
        raise ValidationError(str(e))

    return value


def validate_json_primitive(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        raise ValidationError(
            f"Invalid json primitive value: {value}. Must be a string, number, or boolean."
        )

    return value


def remove_items_by_api_input(
    input_data: list[dict[str, Any]], instance: Any, values_list_field: str
) -> None:
    data_ids = {int(item["id"]) for item in input_data if item.get("id") is not None}
    stored_ids = set(instance.values_list(values_list_field, flat=True))
    has_items_removed = data_ids != stored_ids

    if has_items_removed:
        filter_kwargs = {f"{values_list_field}__in": data_ids}
        instance.exclude(**filter_kwargs).delete()


def get_unknown_detector_type_error(bad_value: str, organization: Organization) -> str:
    available_types = [
        detector_type
        for detector_type in get_visible_detector_types(organization)
        if detector_settings_registry.get(detector_type).validator is not None
    ]
    available_types.sort()

    if available_types:
        available_str = ", ".join(available_types)
        return f"Unknown detector type '{bad_value}'. Must be one of: {available_str}"
    else:
        return f"Unknown detector type '{bad_value}'. No detector types are available."


def is_workflow_connected_to_all_projects_detector(workflow: Workflow) -> bool:
    from sentry.workflow_engine.processors.detector import get_all_projects_detector

    all_projects_detector = get_all_projects_detector(workflow.organization_id)
    if not all_projects_detector:
        return False
    return DetectorWorkflow.objects.filter(
        detector_id=all_projects_detector.id, workflow_id=workflow.id
    ).exists()


def can_edit_all_project_detector_workflow_connections(request: Request) -> bool:
    return request.access.has_scope("org:write")


def should_include_all_projects_detector(request: Request, organization: Organization) -> bool:
    return request.method == "GET"


def should_include_all_projects_detector_workflows(
    request: Request, organization: Organization
) -> bool:
    return request.method == "GET" or can_edit_all_project_detector_workflow_connections(
        request=request
    )


def should_include_all_projects_detector_workflows_or_raise(
    request: Request, organization: Organization
) -> bool:
    """
    The flag is always required to show these workflows, but if it isn't a GET request, also check
    that the caller has org:write. alerts:write is not sufficient to connect an all projects detector.
    """
    if request.method == "GET":
        return True
    enforce_scope(request, "org:write")
    return True
