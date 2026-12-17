from __future__ import annotations

from typing import Any, TypedDict
from uuid import UUID

from django.db import router, transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.exceptions import ResourceDoesNotExist
from sentry.api.helpers.creator import get_creator_reference
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.access import ServiceAccountAccess
from sentry.constants import ObjectStatus
from sentry.db.models.fields.bounded import BoundedPositiveIntegerField
from sentry.investigations.contracts import ActionSuggestionSerializer, trim_action_request
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.notebooks.access import service_account_reaches
from sentry.notebooks.endpoints.base import (
    OrganizationNotebooksBaseEndpoint,
    require_notebook_writer,
)
from sentry.notebooks.endpoints.validators.base import StrictCamelSnakeValidator
from sentry.notebooks.endpoints.validators.block import validate_writer, writer_conversation_field
from sentry.notebooks.models import Notebook, NotebookBlock, NotebookWorkflowRun
from sentry.notebooks.services import NotebookValidationError
from sentry.notebooks.services.notebooks import _validate_project_ids, validate_evidence_scope
from sentry.notebooks.services.producer_sources import workflow_block_key
from sentry.notebooks.services.workflow import (
    content_revision,
    deliver_finalizer,
    link_writer_run,
    open_workflow_notebook,
    save_summary,
)
from sentry.seer.agent.embed_widgets import get_embed_widgets
from sentry.seer.agent_token import is_agent_auth
from sentry.seer.auth import SeerRpcViewerContextAuthentication
from sentry.service_accounts.auth import is_service_account_auth
from sentry.service_accounts.endpoints.organization_service_account_viewer_context import (
    SeerSystemViewerContextPermission,
)

WORKFLOW_RUN_ID = OpenApiParameter(
    "workflow_run_id",
    OpenApiTypes.UUID,
    OpenApiParameter.PATH,
    description="UUID of the parent workflow execution in Seer.",
)


def _validate_payload(
    validator: type[StrictCamelSnakeValidator[None]],
    data: Any,
    *,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    serializer = validator(data=data, context=context or {})
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class WorkflowDestination(StrictCamelSnakeValidator[None]):
    notebook_id = serializers.IntegerField(
        min_value=1,
        required=False,
        help_text="Existing notebook ID to open. Omit to create a notebook for this run.",
    )
    project_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        default=list,
        help_text="Projects represented by the workflow evidence. An empty list means all projects.",
    )


class OpenWorkflowNotebook(WorkflowDestination):
    previous_run_id = serializers.UUIDField(
        required=False, help_text="Current owner when replacing a notebook workflow."
    )
    title = serializers.CharField(
        max_length=255, help_text="Title to use when creating a notebook."
    )


class ProjectAccessDenied(PermissionDenied):
    def __init__(self, projects: list[dict[str, Any]]) -> None:
        super().__init__()
        # Set after init so DRF doesn't coerce the project IDs to strings.
        self.detail = {
            "detail": str(self.default_detail),
            "code": "project_access_denied",
            "projects": projects,
        }


def _require_project_access(
    request: Request, organization: Organization, project_ids: list[int]
) -> None:
    access = request.access
    if not isinstance(access, ServiceAccountAccess) or service_account_reaches(access, project_ids):
        return
    # An empty request means every project, so every project the account can't reach is denied.
    denied = Project.objects.filter(organization=organization, status=ObjectStatus.ACTIVE).exclude(
        id__in=access.accessible_project_ids
    )
    if project_ids:
        denied = denied.filter(id__in=project_ids)
    raise ProjectAccessDenied(list(denied.order_by("id").values("id", "slug")))


def _authorized_destination(
    request: Request, organization: Organization, values: dict[str, Any]
) -> Notebook | None:
    destination = None
    if "notebook_id" in values:
        destination = Notebook.objects.get_or_none(
            organization=organization, pk=values["notebook_id"], status="active"
        )
        if destination is None:
            raise ResourceDoesNotExist
    require_notebook_writer(request, destination)
    _require_project_access(request, organization, values["project_ids"])
    return destination


class SummaryWrite(StrictCamelSnakeValidator[None]):
    writer_run_id = serializers.IntegerField(
        min_value=1,
        max_value=2**63 - 1,
        required=False,
        help_text="Registered Seer writer attempt.",
    )
    writer_conversation_id = writer_conversation_field()
    block_id = serializers.IntegerField(min_value=1, help_text="ID of the saved embed block.")
    version = serializers.IntegerField(
        min_value=1, help_text="Version of the block used to generate the finding."
    )
    finding = serializers.RegexField(
        r"\A[^\r\n]+\Z", max_length=2000, help_text="One sentence describing what the widget shows."
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        validate_writer(attrs, required=True)
        return attrs


class MetadataWrite(StrictCamelSnakeValidator[None]):
    title = serializers.CharField(max_length=255, help_text="Generated notebook title.")
    summary = serializers.CharField(max_length=255, help_text="Short summary of the notebook.")
    description = serializers.CharField(
        max_length=5000, help_text="Longer description of the findings."
    )


class WorkflowSuggestionWrite(ActionSuggestionSerializer):
    def to_internal_value(self, data: Any) -> dict[str, Any]:
        if isinstance(data, dict):
            data = trim_action_request({"impact": None, **data})
        return super().to_internal_value(data)

    def validate_anchor(self, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is not None and value["type"] == "block":
            stored = workflow_block_key(self.context["workflow_run_id"], value["id"])
            limit = NotebookBlock._meta.get_field("producer_key").max_length
            if limit is not None and len(stored) > limit:
                raise serializers.ValidationError({"id": "The workflow block key is too long."})
            return {**value, "id": stored}
        return value


class StepsWrite(StrictCamelSnakeValidator[None]):
    suggestions: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=WorkflowSuggestionWrite(),
        max_length=10,
        help_text="Suggested next steps with a key, title and rationale.",
    )


class FinalizerWrite(StrictCamelSnakeValidator[None]):
    writer_run_id = serializers.IntegerField(
        min_value=1,
        max_value=2**63 - 1,
        required=False,
        help_text="Writer attempt that completed this notebook revision.",
    )
    writer_conversation_id = writer_conversation_field()
    revision = serializers.RegexField(
        "^[a-f0-9]{64}$", help_text="Content revision returned by the final notebook read."
    )
    section = serializers.ChoiceField(
        choices=["metadata", "nextSteps"], help_text="Completed finalizer to deliver."
    )
    result = serializers.DictField(
        help_text="Structured metadata or suggestions produced by this finalizer."
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        validate_writer(attrs, required=True)
        result_type = MetadataWrite if attrs["section"] == "metadata" else StepsWrite
        try:
            result = _validate_payload(result_type, attrs["result"], context=self.context)
        except serializers.ValidationError as error:
            raise serializers.ValidationError({"result": error.detail}) from error
        return {**attrs, "result": result}


class WorkflowNotebookContext(TypedDict):
    widgets: list[dict[str, Any]]
    notebookId: str | None
    revision: str | None
    writerRunUuid: str | None


class OpenedNotebook(TypedDict):
    notebookId: str
    version: int


class SavedSummary(TypedDict):
    version: int
    summary: str


@extend_schema(
    tags=["Notebooks"],
    parameters=[GlobalParams.ORG_ID_OR_SLUG, WORKFLOW_RUN_ID],
)
@cell_silo_endpoint
class OrganizationNotebookWorkflowEndpoint(OrganizationNotebooksBaseEndpoint):
    """Headless producer contract. Block content is read from the ordinary Notebook API."""

    publish_status = dict.fromkeys(("GET", "POST", "PATCH", "PUT"), ApiPublishStatus.PRIVATE)

    def convert_args(
        self, request: Request, organization_id_or_slug: str | int, *args: Any, **kwargs: Any
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        args, kwargs = super().convert_args(request, organization_id_or_slug, *args, **kwargs)
        if not (is_agent_auth(request.auth) or is_service_account_auth(request.auth)):
            raise PermissionDenied
        binding = NotebookWorkflowRun.objects.select_related("notebook", "writer_run").get_or_none(
            organization=kwargs["organization"], run_id=kwargs["workflow_run_id"]
        )
        if binding:
            require_notebook_writer(request, binding.notebook)
        elif request.method in ("PATCH", "PUT"):
            raise ResourceDoesNotExist
        kwargs["binding"] = binding
        return args, kwargs

    @extend_schema(
        operation_id="getWorkflowNotebookContext",
        parameters=[
            OpenApiParameter(
                "preflight",
                OpenApiTypes.INT,
                description="Set to 1 to check the proposed destination without creating a binding.",
            ),
            OpenApiParameter(
                "notebookId", OpenApiTypes.INT, description="Existing destination for a preflight."
            ),
            OpenApiParameter(
                "projectId",
                OpenApiTypes.INT,
                many=True,
                description="Evidence project for a preflight. Repeat for multiple projects.",
            ),
        ],
        request=None,
        responses={
            200: inline_sentry_response_serializer(
                "WorkflowNotebookContext", WorkflowNotebookContext
            )
        },
    )
    def get(
        self,
        request: Request,
        organization: Organization,
        workflow_run_id: UUID,
        binding: NotebookWorkflowRun | None,
    ) -> Response:
        """Retrieve the caller's block widgets and the current notebook content revision."""
        if request.query_params.get("preflight") == "1":
            params = request.query_params
            values = _validate_payload(
                WorkflowDestination,
                {
                    "projectIds": params.getlist("projectId"),
                    **({"notebookId": params["notebookId"]} if "notebookId" in params else {}),
                },
            )
            destination = _authorized_destination(request, organization, values)
            try:
                evidence = _validate_project_ids(organization.id, values["project_ids"])
                if destination is not None:
                    validate_evidence_scope(
                        list(destination.projects.values_list("id", flat=True)), evidence
                    )
            except NotebookValidationError as error:
                raise serializers.ValidationError(error.errors) from error
        widgets = [
            w for w in get_embed_widgets(organization, request.user) if "block" in w["level"]
        ]
        return Response(
            {
                "widgets": widgets,
                "notebookId": str(binding.notebook_id) if binding else None,
                "revision": content_revision(binding.notebook) if binding else None,
                "writerRunUuid": str(binding.writer_run.uuid)
                if binding and binding.writer_run
                else None,
            }
        )

    @extend_schema(
        operation_id="openWorkflowNotebook",
        request=OpenWorkflowNotebook,
        responses={
            200: inline_sentry_response_serializer("OpenedWorkflowNotebook", OpenedNotebook)
        },
    )
    def post(
        self,
        request: Request,
        organization: Organization,
        workflow_run_id: UUID,
        binding: NotebookWorkflowRun | None,
    ) -> Response:
        """Bind this run to an existing notebook or create its destination exactly once."""
        values = _validate_payload(OpenWorkflowNotebook, request.data)
        destination = _authorized_destination(request, organization, values)
        try:
            with transaction.atomic(using=router.db_for_write(Notebook)):
                notebook = open_workflow_notebook(
                    organization,
                    workflow_run_id,
                    destination=destination,
                    previous_run_id=values.get("previous_run_id"),
                    creator=get_creator_reference(request),
                    title=values["title"],
                    project_ids=values["project_ids"],
                )
                require_notebook_writer(request, notebook)
        except NotebookValidationError as error:
            raise serializers.ValidationError(error.errors) from error
        return Response({"notebookId": str(notebook.id), "version": notebook.version})

    @extend_schema(
        operation_id="summarizeWorkflowNotebookBlock",
        request=SummaryWrite,
        responses={
            200: inline_sentry_response_serializer("SavedWorkflowNotebookSummary", SavedSummary)
        },
    )
    def patch(self, request: Request, binding: NotebookWorkflowRun, **kwargs: Any) -> Response:
        """Attach the finding to the exact block version used to generate it."""
        block = save_summary(binding, **_validate_payload(SummaryWrite, request.data))
        return Response({"version": block.version, "summary": block.embed_summary})

    @extend_schema(
        operation_id="finalizeWorkflowNotebook", request=FinalizerWrite, responses={204: None}
    )
    def put(self, request: Request, binding: NotebookWorkflowRun, **kwargs: Any) -> Response:
        """Deliver one finalizer's result for the completed content revision."""
        values = _validate_payload(
            FinalizerWrite, request.data, context={"workflow_run_id": binding.run_id}
        )
        deliver_finalizer(
            binding,
            values.get("writer_run_id"),
            values["revision"],
            values["section"],
            values["result"],
            writer_conversation_id=values.get("writer_conversation_id"),
        )
        return Response(status=204)


class WriterRunWrite(StrictCamelSnakeValidator[None]):
    seer_run_state_id = serializers.IntegerField(
        min_value=1,
        max_value=2**63 - 1,
        required=False,
        help_text="The Explorer run state ID of the notebook writer.",
    )
    conversation_id = serializers.CharField(
        required=False,
        max_length=255,
        help_text="The harness conversation of the notebook writer, sent instead of seerRunStateId.",
    )
    node_run_id = serializers.UUIDField(
        required=False, help_text="The workflow node run the conversation belongs to."
    )
    attempt = serializers.IntegerField(
        min_value=0,
        max_value=BoundedPositiveIntegerField.MAX_VALUE,
        required=False,
        help_text="The node attempt; a higher attempt replaces the writer.",
    )
    user_id = serializers.IntegerField(
        min_value=1,
        allow_null=True,
        help_text="The Sentry user who started the writer, or null for a service account.",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        harness = {"conversation_id", "node_run_id", "attempt"}
        sent = harness & attrs.keys()
        if ("seer_run_state_id" in attrs) == bool(sent) or sent not in (set(), harness):
            raise serializers.ValidationError(
                {"detail": "Send seerRunStateId, or conversationId, nodeRunId and attempt."}
            )
        attrs.pop("node_run_id", None)
        return attrs


class RegisteredNotebookWriter(TypedDict):
    writerRunUuid: str | None


@extend_schema(tags=["Notebooks"], parameters=[GlobalParams.ORG_ID_OR_SLUG, WORKFLOW_RUN_ID])
@cell_silo_endpoint
class OrganizationNotebookWorkflowWriterEndpoint(OrganizationNotebooksBaseEndpoint):
    """Only the authenticated Seer worker can register a child run in Sentry's mirror."""

    publish_status = {"PUT": ApiPublishStatus.PRIVATE}
    authentication_classes = (SeerRpcViewerContextAuthentication,)
    permission_classes = (SeerSystemViewerContextPermission,)

    @extend_schema(
        operation_id="registerWorkflowNotebookWriter",
        request=WriterRunWrite,
        responses={
            200: inline_sentry_response_serializer(
                "RegisteredNotebookWriter", RegisteredNotebookWriter
            )
        },
    )
    def put(self, request: Request, organization: Organization, workflow_run_id: UUID) -> Response:
        """Attach the worker's Explorer run or harness conversation to a workflow notebook."""
        values = _validate_payload(WriterRunWrite, request.data)
        try:
            writer = link_writer_run(
                organization,
                workflow_run_id,
                values.get("seer_run_state_id"),
                values["user_id"],
                conversation_id=values.get("conversation_id"),
                attempt=values.get("attempt"),
            )
        except NotebookWorkflowRun.DoesNotExist:
            raise ResourceDoesNotExist from None
        return Response({"writerRunUuid": str(writer) if writer else None})
