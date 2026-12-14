from __future__ import annotations

import logging
import uuid
from enum import StrEnum
from typing import Any

import sentry_sdk
from django.conf import settings
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import OrganizationEndpoint
from sentry.api.client_kind import ClientKind, get_client_kind
from sentry.auth.principal import acting_user_id
from sentry.middleware import is_frontend_request
from sentry.models.organization import Organization
from sentry.seer.agent.client_utils import collect_user_org_context, enqueue_seer_run
from sentry.seer.assisted_query.capabilities import (
    get_transformation_capabilities,
    validate_search_agent_options,
)
from sentry.seer.assisted_query.harness_v2 import (
    ASSISTED_QUERY_AGENT,
    ASSISTED_QUERY_FLAG,
    CONVERSATION_ID_RE,
)
from sentry.seer.endpoints.organization_seer_agent_conversations import (
    OrganizationSeerAgentConversationEndpointBase,
)
from sentry.seer.endpoints.utils import OrganizationTraceExplorerAIPermission
from sentry.seer.models import SeerApiError
from sentry.seer.models.run import SeerRun, SeerRunType
from sentry.seer.seer_setup import has_seer_access_with_detail
from sentry.seer.signed_seer_api import (
    SearchAgentStartRequest,
    SeerViewerContext,
    TransformationCapabilities,
)

logger = logging.getLogger(__name__)


class SearchAgentResultTarget(StrEnum):
    """Where the caller will use the translated query."""

    UI_SEARCH = "ui_search"
    AGENT_SEARCH = "agent_search"


class SearchAgentReferrer(StrEnum):
    """Allowlist of callers that may start a search agent run.

    Forwarded to Seer as the run's source; every caller gets its own
    `assisted_query.<source>.<strategy>` RPC referrer there. To add a caller, add a
    value here and to Seer's `ASSISTED_QUERY_SOURCES`.
    """

    SEARCH_BAR = "search_bar"
    MCP = "mcp"
    # Web UI request that didn't declare which surface it came from
    FRONTEND = "frontend"
    UNKNOWN = "unknown"


def resolve_referrer(request: Request, raw: str | None) -> SearchAgentReferrer:
    client_kind = get_client_kind(request)
    if client_kind == ClientKind.MCP:
        return SearchAgentReferrer.MCP
    if raw:
        try:
            return SearchAgentReferrer(raw)
        except ValueError:
            logger.warning("search_agent.unknown_referrer", extra={"referrer": raw})
    if client_kind == ClientKind.FRONTEND:
        return SearchAgentReferrer.FRONTEND
    return SearchAgentReferrer.UNKNOWN


def infer_result_target(request: Request) -> SearchAgentResultTarget:
    """Classify web UI requests as ``ui_search`` and all other callers as ``agent_search``."""
    if is_frontend_request(request):
        return SearchAgentResultTarget.UI_SEARCH
    return SearchAgentResultTarget.AGENT_SEARCH


class SearchAgentStartSerializer(serializers.Serializer):
    project_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=True,
        allow_empty=False,
        help_text="List of project IDs to search in.",
    )
    natural_language_query = serializers.CharField(
        required=True,
        allow_blank=False,
        help_text="Natural language query to translate.",
    )
    strategy = serializers.CharField(
        required=False,
        default="Traces",
        help_text="Search strategy to use (Traces, Issues, Logs, Errors, Metrics).",
    )
    options = serializers.DictField(
        required=False,
        allow_null=True,
        help_text="Optional configuration options.",
    )
    referrer = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        help_text="Which caller started the run (e.g. `search_bar`). Unknown values are ignored.",
    )

    def validate_options(self, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_search_agent_options(value)


def send_search_agent_start_request(
    organization: Organization,
    user_id: int | None,
    project_ids: list[int],
    natural_language_query: str,
    strategy: str = "Traces",
    user_email: str | None = None,
    timezone: str | None = None,
    model_name: str | None = None,
    metric_context: dict[str, Any] | None = None,
    viewer_context: SeerViewerContext | None = None,
    cross_event: bool = False,
    code_mode: bool = False,
    result_target: SearchAgentResultTarget | None = None,
    referrer: SearchAgentReferrer | None = None,
    transformation_capabilities: TransformationCapabilities | None = None,
) -> SeerRun:
    """Create the SeerRun mirror and enqueue the outbox that starts the agent in Seer."""
    body = SearchAgentStartRequest(
        org_id=organization.id,
        org_slug=organization.slug,
        project_ids=project_ids,
        natural_language_query=natural_language_query,
        strategy=strategy,
    )
    if user_email:
        body["user_email"] = user_email
    if timezone:
        body["timezone"] = timezone

    options: dict[str, Any] = {
        "cross_event": cross_event,
        "code_mode": code_mode,
    }
    if model_name is not None:
        options["model_name"] = model_name
    if metric_context is not None:
        options["metric_context"] = metric_context
    if code_mode and transformation_capabilities is not None:
        options["transformation_capabilities"] = transformation_capabilities
    if result_target is not None:
        options["result_target"] = result_target.value
    if referrer is not None:
        # Seer combines this with the strategy to pick the RPC referrer.
        options["source"] = referrer.value
    body["options"] = options

    return enqueue_seer_run(
        organization=organization,
        run_type=SeerRunType.ASSISTED_QUERY,
        body=body,
        viewer_context=viewer_context,
        user_id=user_id,
    )


@cell_silo_endpoint
class SearchAgentStartEndpoint(OrganizationEndpoint):
    """
    Endpoint to start an async search agent and return a run_id for polling.

    This starts the agent processing in the background and immediately returns
    a run_id that can be used with the /search-agent/state/ endpoint to poll
    for progress and results.
    """

    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI

    permission_classes = (OrganizationTraceExplorerAIPermission,)

    def post(self, request: Request, organization: Organization) -> Response:
        """
        Start an async search agent and return a run_id for polling.

        Returns:
            {"run_id": int, "sentry_run_id": str}
        """
        serializer = SearchAgentStartSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated_data = serializer.validated_data
        natural_language_query = validated_data["natural_language_query"]
        strategy = validated_data.get("strategy", "Traces")
        options = validated_data.get("options") or {}
        model_name = options.get("model_name")
        metric_context = options.get("metric_context")
        result_target = infer_result_target(request)
        sentry_sdk.set_tag("search_agent.result_target", result_target.value)
        referrer = resolve_referrer(request, validated_data.get("referrer"))
        sentry_sdk.set_tag("referrer", referrer.value)

        projects = self.get_projects(
            request, organization, project_ids=set(validated_data["project_ids"])
        )
        project_ids = [project.id for project in projects]

        if strategy == "Issues" and not features.has(
            "organizations:gen-ai-issues-search",
            organization,
            actor=request.user,
        ):
            return Response(
                {"detail": "Feature flag not enabled"},
                status=status.HTTP_403_FORBIDDEN,
            )

        has_seer_access, detail = has_seer_access_with_detail(organization)
        if not has_seer_access:
            return Response(
                {"detail": detail},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not settings.SEER_AUTOFIX_URL:
            return Response(
                {"detail": "Seer is not properly configured."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Collect user context for the agent
        user_org_context = collect_user_org_context(request.user, organization)
        user_email = user_org_context.get("user_email")
        timezone = user_org_context.get("user_timezone")
        user_id = acting_user_id(request.user)
        try:
            viewer_context = SeerViewerContext(organization_id=organization.id, user_id=user_id)
            cross_event = features.has(
                "organizations:seer-assisted-query-cross-event-explorer",
                organization,
                actor=request.user,
            )
            transformation_capabilities = get_transformation_capabilities(
                organization, actor=request.user
            )
            if (
                result_target == SearchAgentResultTarget.UI_SEARCH
                and referrer == SearchAgentReferrer.SEARCH_BAR
                and user_id is not None
                and project_ids
                and model_name is None
                and features.has(ASSISTED_QUERY_FLAG, organization, actor=request.user)
            ):
                parameters: dict[str, Any] = {
                    "strategy": strategy,
                    "projectIds": project_ids,
                    "crossEvent": cross_event,
                    "transformationCapabilities": transformation_capabilities,
                }
                if timezone:
                    parameters["timezone"] = timezone
                if metric_context is not None:
                    parameters["metricContext"] = metric_context

                response = OrganizationSeerAgentConversationEndpointBase.proxy(
                    request,
                    organization,
                    "POST",
                    ASSISTED_QUERY_AGENT,
                    query={},
                    body={
                        "message": {"content": [{"type": "text", "text": natural_language_query}]},
                        "parameters": parameters,
                    },
                    idempotency_key=str(uuid.uuid4()),
                )
                if response.status_code >= 400:
                    raise SeerApiError(
                        "Failed to create Assisted Query conversation", response.status_code
                    )
                conversation_id = response.data["conversation"]["id"]
                if not isinstance(conversation_id, str) or not CONVERSATION_ID_RE.fullmatch(
                    conversation_id
                ):
                    raise ValueError("Seer returned an invalid conversation ID")
                return Response({"run_id": None, "sentry_run_id": conversation_id})

            result = send_search_agent_start_request(
                organization=organization,
                user_id=user_id,
                project_ids=project_ids,
                natural_language_query=natural_language_query,
                strategy=strategy,
                user_email=user_email,
                timezone=timezone,
                model_name=model_name,
                metric_context=metric_context,
                viewer_context=viewer_context,
                cross_event=cross_event,
                code_mode=features.has(
                    "organizations:seer-assisted-query-codemode",
                    organization,
                    actor=request.user,
                ),
                result_target=result_target,
                referrer=referrer,
                transformation_capabilities=transformation_capabilities,
            )
            return Response(
                {
                    "run_id": result.seer_run_state_id,
                    "sentry_run_id": str(result.uuid),
                }
            )

        except SeerApiError as e:
            logger.exception(
                "search_agent.start_error",
                extra={
                    "organization_id": organization.id,
                    "project_ids": project_ids,
                    "status_code": e.status,
                },
            )
            return Response(
                {"detail": "Failed to start search agent"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        except (NotFound, PermissionDenied):
            raise
        except Exception:
            logger.exception(
                "search_agent.start_error",
                extra={
                    "organization_id": organization.id,
                    "project_ids": project_ids,
                },
            )
            return Response(
                {"detail": "Failed to start search agent"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
