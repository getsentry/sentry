from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any, Literal

from django.conf import settings
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from urllib3.exceptions import HTTPError

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.api.helpers.projects import filter_projects_by_permissions
from sentry.auth.principal import RequestPrincipal, acting_user_id
from sentry.constants import ObjectStatus
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.ratelimits.config import RateLimitConfig
from sentry.seer.agent.client_utils import has_seer_agent_access_with_detail
from sentry.seer.assisted_query.harness_v2 import ASSISTED_QUERY_AGENT, ASSISTED_QUERY_FLAG
from sentry.seer.endpoints.utils import refuse_service_account_token
from sentry.seer.seer_setup import has_seer_access_with_detail
from sentry.seer.signed_seer_api import SeerViewerContext, make_agent_conversations_request
from sentry.types.ratelimit import RateLimit, RateLimitCategory

logger = logging.getLogger(__name__)

SEER_TIMEOUT = 10

# The URL pattern matches any path segment, so Seer's id format is enforced here.
CONVERSATION_ID_RE = re.compile(r"[A-Za-z0-9_-]+")


def _has_assisted_query_access(
    organization: Organization, actor: RequestPrincipal
) -> tuple[bool, str | None]:
    if not features.has(ASSISTED_QUERY_FLAG, organization, actor=actor):
        raise NotFound
    return has_seer_access_with_detail(organization)


def _check_assisted_query_projects(
    request: Request, organization: Organization, body: dict[str, Any]
) -> None:
    parameters = body.get("parameters")
    if not isinstance(parameters, dict):
        raise ValidationError({"detail": "Assisted Query requires conversation parameters."})
    project_ids = parameters.get("projectIds", parameters.get("project_ids"))
    if (
        not isinstance(project_ids, list)
        or not project_ids
        or not all(
            isinstance(project_id, int) and not isinstance(project_id, bool) and project_id > 0
            for project_id in project_ids
        )
    ):
        raise ValidationError(
            {"detail": "Assisted Query requires a non-empty list of project IDs."}
        )

    requested_ids = set(project_ids)
    projects = list(
        Project.objects.filter(
            organization_id=organization.id, status=ObjectStatus.ACTIVE, id__in=requested_ids
        )
    )
    if len(filter_projects_by_permissions(projects, request)) != len(requested_ids):
        raise PermissionDenied


AGENT_ACCESS_CHECKS: dict[
    str, Callable[[Organization, RequestPrincipal], tuple[bool, str | None]]
] = {
    "chat": has_seer_agent_access_with_detail,
    ASSISTED_QUERY_AGENT: _has_assisted_query_access,
}


class OrganizationSeerAgentConversationPermission(OrganizationPermission):
    scope_map = {
        "GET": ["org:read"],
        "POST": ["org:read"],
    }

    def has_permission(self, request: Request, view: Any) -> bool:
        if request.method == "POST":
            refuse_service_account_token(request)
        return super().has_permission(request, view)


class OrganizationSeerAgentConversationEndpointBase(OrganizationEndpoint):
    owner = ApiOwner.ML_AI
    permission_classes = (OrganizationSeerAgentConversationPermission,)
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.USER: RateLimit(limit=100, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=1000, window=60),
            },
            "POST": {
                RateLimitCategory.USER: RateLimit(limit=25, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=1000, window=60 * 60),
            },
        }
    )

    @staticmethod
    def check_access(request: Request, organization: Organization, agent: str) -> None:
        if not features.has("organizations:enable-harness-v2", organization, actor=request.user):
            raise NotFound
        access_check = AGENT_ACCESS_CHECKS.get(agent)
        if access_check is None:
            raise NotFound
        has_access, detail = access_check(organization, request.user)
        if not has_access:
            raise PermissionDenied(detail)

    @classmethod
    def proxy(
        cls,
        request: Request,
        organization: Organization,
        method: Literal["GET", "POST"],
        agent: str,
        conversation_id: str | None = None,
        *,
        suffix: Literal["messages", "cancel"] | None = None,
        query: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> Response:
        cls.check_access(request, organization, agent)
        if conversation_id is not None and not CONVERSATION_ID_RE.fullmatch(conversation_id):
            raise NotFound

        if method == "POST":
            from_request = body is None
            if body is None:
                data: object = request.data
                if not isinstance(data, dict):
                    return Response({"detail": "Expected a JSON object."}, status=400)
                idempotency_key = request.headers.get("Idempotency-Key")
                body = data
            if not idempotency_key:
                return Response({"detail": "The Idempotency-Key header is required."}, status=400)
            # The search start endpoint has already authorized the projects in its prepared body.
            if from_request and agent == ASSISTED_QUERY_AGENT and conversation_id is None:
                _check_assisted_query_projects(request, organization, body)

        if query is None:
            query = request.GET.dict()

        if not settings.SEER_AUTOFIX_URL:
            return Response({"detail": "Seer is not configured."}, status=503)

        try:
            response = make_agent_conversations_request(
                method,
                agent,
                conversation_id,
                suffix=suffix,
                query=query,
                body=body,
                timeout=SEER_TIMEOUT,
                viewer_context=SeerViewerContext(
                    organization_id=organization.id, user_id=acting_user_id(request.user)
                ),
                idempotency_key=idempotency_key,
            )
        except HTTPError:
            logger.warning("seer.agent_conversations.request_failed", exc_info=True)
            return Response({"detail": "Seer is unavailable."}, status=502)

        if response.status < 300:
            try:
                return Response(response.json(), status=response.status)
            except ValueError:
                logger.warning(
                    "seer.agent_conversations.invalid_response",
                    extra={"status": response.status, "agent": agent},
                )
                return Response({"detail": "Seer is unavailable."}, status=502)

        if response.status >= 500:
            logger.warning(
                "seer.agent_conversations.error_response",
                extra={"status": response.status, "agent": agent},
            )
        try:
            data = response.json()
        except ValueError:
            data = {"detail": "Seer returned an error."}
        return Response(data, status=response.status)


@cell_silo_endpoint
class OrganizationSeerAgentConversationsEndpoint(OrganizationSeerAgentConversationEndpointBase):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "POST": ApiPublishStatus.PRIVATE,
    }

    def get(self, request: Request, organization: Organization, agent: str) -> Response:
        return self.proxy(request, organization, "GET", agent)

    def post(self, request: Request, organization: Organization, agent: str) -> Response:
        return self.proxy(request, organization, "POST", agent)


@cell_silo_endpoint
class OrganizationSeerAgentConversationDetailsEndpoint(
    OrganizationSeerAgentConversationEndpointBase
):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    def get(
        self, request: Request, organization: Organization, agent: str, conversation_id: str
    ) -> Response:
        return self.proxy(request, organization, "GET", agent, conversation_id)


@cell_silo_endpoint
class OrganizationSeerAgentConversationMessagesEndpoint(
    OrganizationSeerAgentConversationEndpointBase
):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
        "POST": ApiPublishStatus.PRIVATE,
    }

    def get(
        self, request: Request, organization: Organization, agent: str, conversation_id: str
    ) -> Response:
        return self.proxy(request, organization, "GET", agent, conversation_id, suffix="messages")

    def post(
        self, request: Request, organization: Organization, agent: str, conversation_id: str
    ) -> Response:
        return self.proxy(request, organization, "POST", agent, conversation_id, suffix="messages")


@cell_silo_endpoint
class OrganizationSeerAgentConversationCancelEndpoint(
    OrganizationSeerAgentConversationEndpointBase
):
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    def post(
        self, request: Request, organization: Organization, agent: str, conversation_id: str
    ) -> Response:
        return self.proxy(request, organization, "POST", agent, conversation_id, suffix="cancel")
