from __future__ import annotations

from contextlib import nullcontext
from uuid import uuid4

from django.db import router, transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.serializers import serialize
from sentry.apidocs import constants
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.investigations.endpoints.validators import InvestigationStartValidator
from sentry.investigations.services import breached_metric_orchestration_source, start_investigation
from sentry.investigations.services.workflow_client import forward_workflow_request
from sentry.investigations.services.workflow_runtime import (
    public_workflow_launch,
    workflow_launch_request_id,
)
from sentry.issues.action_log import action_context_scope
from sentry.issues.action_log.request import resolve_action_actor, resolve_action_source
from sentry.models.organization import Organization
from sentry.notebooks.endpoints.base import (
    OrganizationNotebooksBaseEndpoint,
    organization_project_ids,
    request_creator_actor,
    require_authenticated_user,
    service_error,
)
from sentry.notebooks.endpoints.serializers import (
    NotebookDetailsSerializer,
    NotebookDetailsSerializerResponse,
)
from sentry.notebooks.models import Notebook
from sentry.notebooks.telemetry import record_notebook_started


@extend_schema(tags=["Investigations"])
@cell_silo_endpoint
class OrganizationInvestigationStartEndpoint(OrganizationNotebooksBaseEndpoint):
    owner = ApiOwner.ML_AI
    publish_status = {"POST": ApiPublishStatus.PRIVATE}

    @extend_schema(
        operation_id="Start an Investigation",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OpenApiParameter(
                "version",
                str,
                OpenApiParameter.QUERY,
                enum=["2"],
                description="Use the durable workflow. A manual source requires a non-blank prompt.",
            ),
        ],
        request=InvestigationStartValidator,
        responses={
            200: inline_sentry_response_serializer(
                "InvestigationDetailsResponse", NotebookDetailsSerializerResponse
            ),
            201: inline_sentry_response_serializer(
                "InvestigationDetailsResponse", NotebookDetailsSerializerResponse
            ),
            400: constants.RESPONSE_BAD_REQUEST,
            401: constants.RESPONSE_UNAUTHORIZED,
            403: constants.RESPONSE_FORBIDDEN,
            404: constants.RESPONSE_NOT_FOUND,
        },
        examples=[
            OpenApiExample(
                "Example request",
                value={
                    "source": {"type": "manual", "prompt": "Investigate checkout latency"},
                    "projectIds": [1],
                },
                request_only=True,
            )
        ],
    )
    def post(self, request: Request, organization: Organization) -> Response:
        """
        Start an agentic investigation from a source. Returns 201 for a new investigation and
        200 when a metric source reuses an active one. Use `?version=2` to start the durable
        workflow from a manual question or a metric open period.
        """
        require_authenticated_user(request)
        use_workflow = request.query_params.get("version") == "2"
        validator = InvestigationStartValidator(data=request.data)
        if not validator.is_valid():
            return Response(validator.errors, status=status.HTTP_400_BAD_REQUEST)
        values = validator.validated_data
        attempt = None
        try:
            with (
                action_context_scope(
                    source=resolve_action_source(request), actor=resolve_action_actor(request)
                ),
                transaction.atomic(using=router.db_for_write(Notebook))
                if use_workflow
                else nullcontext(),
            ):
                investigation, created = start_investigation(
                    organization=organization,
                    creator=lambda: request_creator_actor(request),
                    title=values.get("title"),
                    source=values["source"],
                    project_ids=values.get("project_ids", []),
                    accessible_project_ids=organization_project_ids(organization),
                    filters=values.get("filters", {}),
                    use_workflow=use_workflow,
                )
                if use_workflow:
                    investigation = Notebook.objects.select_for_update().get(pk=investigation.pk)
                    launch = public_workflow_launch(investigation)
                    if not investigation.notebookworkflowrun_set.exists() and (
                        launch is None or launch["status"] != "starting"
                    ):
                        attempt = {
                            "attempt": str(uuid4()),
                            "requestId": str(workflow_launch_request_id(investigation.id)),
                            "startedAt": timezone.now().isoformat(),
                            "status": "starting",
                        }
                        investigation.update(workflow_launch=attempt)
        except Exception as error:
            response = service_error(error)
            if response is not None:
                return response
            raise
        if created:
            record_notebook_started(investigation)
        if attempt is not None:
            if investigation.source["type"] == "manual":
                workflow_input = {
                    **investigation.source,
                    "projectIds": values.get("project_ids", []),
                }
            else:
                workflow_input = breached_metric_orchestration_source(investigation.source)
            accepted = forward_workflow_request(
                "POST",
                "/runs",
                operation="runs",
                data={
                    "workflow": "breached_metrics",
                    "requestId": attempt["requestId"],
                    "input": {**workflow_input, "notebookId": str(investigation.id)},
                },
            )
            # create_run clears this attempt in the same transaction as its binding.
            # A late response from an earlier attempt must never overwrite that commit.
            rejected = 400 <= accepted.status_code < 500 and accepted.status_code not in (408, 429)
            detail = accepted.data.get("detail") if isinstance(accepted.data, dict) else None
            Notebook.objects.filter(pk=investigation.pk, workflow_launch=attempt).update(
                workflow_launch={
                    **attempt,
                    "status": "failed" if rejected else "unconfirmed",
                    "detail": str(detail or "Seer rejected the investigation.")[:1000]
                    if rejected
                    else "Waiting for Seer to confirm the start.",
                }
            )
            investigation.refresh_from_db()
        body: NotebookDetailsSerializerResponse = serialize(
            investigation, request.user, NotebookDetailsSerializer(access=request.access)
        )
        if launch := public_workflow_launch(investigation):
            body["workflowLaunch"] = launch
        return Response(body, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)
