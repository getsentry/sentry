import logging
from typing import Any
from uuid import UUID

from django.db import router, transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.apidocs import constants
from sentry.apidocs.parameters import GlobalParams
from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.actor_access import workflow_owner_has_project_access
from sentry.investigations.services.orchestration import rebuild_orchestration_source
from sentry.investigations.services.workflow_client import (
    WorkflowRunStart,
    forward_workflow_request,
    start_workflow_run,
    viewer_monitoring_providers,
)
from sentry.investigations.services.workflow_runtime import public_snapshot, run_owner
from sentry.models.organization import Organization
from sentry.notebooks.endpoints.base import OrganizationNotebooksBaseEndpoint, request_creator_actor
from sentry.notebooks.models import NotebookSourceType, NotebookWorkflowRun
from sentry.seer.workflows.prompt import AUTOMATION_AUTONOMOUS_WORKFLOW

logger = logging.getLogger(__name__)

RUN_ID = OpenApiParameter(
    name="run_id",
    type=OpenApiTypes.UUID,
    location=OpenApiParameter.PATH,
    description="The UUID returned when the workflow started.",
)


class StartWorkflowRequest(serializers.Serializer):
    workflow = serializers.CharField(help_text="The registered workflow name.")
    input = serializers.DictField(help_text="Input fields declared by the workflow.")
    requestId = serializers.UUIDField(help_text="A stable request ID used to deduplicate retries.")
    maxAttempts = serializers.IntegerField(
        required=False, min_value=1, max_value=10, help_text="Maximum attempts for a node."
    )


class WorkflowCommandRequest(serializers.Serializer):
    requestId = serializers.UUIDField(
        required=False, help_text="Stable ID for retrying this command."
    )
    nodeId = serializers.UUIDField(required=False, help_text="ID of the node awaiting input.")
    inputId = serializers.CharField(required=False, help_text="ID of the pending input request.")
    answers = serializers.ListField(
        child=serializers.CharField(max_length=4000),
        max_length=4,
        required=False,
        help_text="Answers in question order.",
    )
    note = serializers.CharField(
        max_length=2000,
        required=False,
        help_text="Optional instructions to the running investigation.",
    )
    command = serializers.ChoiceField(
        choices=["cancel", "provide_input", "steer", "retry", "recheck"],
        help_text="The command to deliver.",
    )


@extend_schema(tags=["Investigations"], parameters=[GlobalParams.ORG_ID_OR_SLUG])
class WorkflowEndpoint(OrganizationNotebooksBaseEndpoint):
    """A workflow run belongs to the user or service account that started it."""


@cell_silo_endpoint
class OrganizationWorkflowRunsEndpoint(WorkflowEndpoint):
    publish_status = {"POST": ApiPublishStatus.PRIVATE}

    @extend_schema(
        request=StartWorkflowRequest,
        responses={200: OpenApiTypes.OBJECT, 400: constants.RESPONSE_BAD_REQUEST},
    )
    def post(self, request: Request, organization: Organization) -> Response:
        """Start an investigation workflow and retrieve its run ID, notebook flag and notebook ID."""
        request_creator_actor(request)
        serializer = StartWorkflowRequest(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        # Only automation dispatch can supply a validated report and its scoped notebook.
        if values["workflow"] == AUTOMATION_AUTONOMOUS_WORKFLOW:
            raise ResourceDoesNotExist
        start: WorkflowRunStart = {
            "workflow": values["workflow"],
            "requestId": str(values["requestId"]),
            "input": values["input"],
        }
        if "maxAttempts" in values:
            start["maxAttempts"] = values["maxAttempts"]
        response = start_workflow_run(start)
        if response.status_code == 200 and isinstance(response.data, dict):
            response.data = _with_notebook_id(organization, response.data)
        return response


def _with_notebook_id(organization: Organization, response: dict[str, Any]) -> dict[str, Any]:
    """Seer's start response with the notebook Sentry opened for the run when Seer saved its
    first checkpoint, or None.

    TODO: this is temporarily used for _start_agentic_triage. Replace with an outbox handler
    that makes the seer workflow request on drain.
    """
    run_id = response.get("id")
    log_extra = {"organization_id": organization.id, "workflow_run_id": repr(run_id)}
    try:
        run_uuid = UUID(str(run_id))
    except ValueError:
        logger.warning("invalid_run_id", extra=log_extra)
        return {**response, "notebookId": None}
    run = WorkflowRun.objects.filter(organization=organization, uuid=run_uuid).get_or_none()
    notebook_id = run.checkpoint.get("notebook_id") if run is not None else None
    if not isinstance(notebook_id, int):
        logger.warning(
            "invalid_notebook_id",
            extra={**log_extra, "notebook_id": repr(notebook_id)},
        )
        return {**response, "notebookId": None}
    return {**response, "notebookId": str(notebook_id)}


@cell_silo_endpoint
class OrganizationWorkflowRunEndpoint(WorkflowEndpoint):
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    @extend_schema(
        request=None,
        parameters=[
            RUN_ID,
            OpenApiParameter(
                "activity", str, description="Set to 1 to include public node activity."
            ),
        ],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request: Request, organization: Organization, run_id: str) -> Response:
        """Retrieve the workflow status, node checkpoints, output, and reported usage."""
        with transaction.atomic(using=router.db_for_write(WorkflowRun)):
            run = (
                WorkflowRun.objects.select_for_update()
                .filter(
                    organization=organization,
                    uuid=run_id,
                    **run_owner(request_creator_actor(request)),
                )
                .get_or_none()
            )
            if run is None or not workflow_owner_has_project_access(organization, run):
                raise ResourceDoesNotExist
            return Response(public_snapshot(run, activity=request.GET.get("activity") == "1"))


@cell_silo_endpoint
class OrganizationWorkflowCommandsEndpoint(WorkflowEndpoint):
    publish_status = {"POST": ApiPublishStatus.PRIVATE}

    @extend_schema(
        parameters=[RUN_ID],
        request=WorkflowCommandRequest,
        responses={200: OpenApiTypes.OBJECT, 409: constants.RESPONSE_CONFLICT},
    )
    def post(self, request: Request, organization: Organization, run_id: str) -> Response:
        """Send a command to a workflow run owned by the current user or service account."""
        owner = run_owner(request_creator_actor(request))
        validator = WorkflowCommandRequest(data=request.data)
        validator.is_valid(raise_exception=True)
        payload = dict(validator.data)
        if payload["command"] == "recheck":
            owned = WorkflowRun.objects.filter(
                organization=organization,
                uuid=run_id,
                **owner,
                definition__name="breached_metrics",
            )
            binding = (
                NotebookWorkflowRun.objects.select_related("notebook")
                .filter(
                    organization=organization,
                    run_id__in=owned.values("uuid"),
                    notebook__source_type=NotebookSourceType.METRIC_OPEN_PERIOD,
                )
                .get_or_none()
            )
            if binding:
                source = rebuild_orchestration_source(binding.notebook)
                if source is None:
                    return Response({"detail": "The source monitor is unavailable."}, status=409)
                payload["source"] = source
        payload["monitoringProviders"] = viewer_monitoring_providers()
        return forward_workflow_request(
            "POST", f"/runs/{UUID(str(run_id))}/commands", operation="commands", data=payload
        )
