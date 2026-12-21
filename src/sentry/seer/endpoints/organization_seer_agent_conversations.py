from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any, Literal

from django.conf import settings
from django.db import DatabaseError
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response
from urllib3 import BaseHTTPResponse
from urllib3.exceptions import HTTPError

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint, OrganizationPermission
from sentry.auth.principal import acting_user_id
from sentry.models.organization import Organization
from sentry.ratelimits.config import RateLimitConfig
from sentry.seer.agent.agent_access_rules import BaseAgentAccessRules
from sentry.seer.agent.agent_registry import AGENT_ACCESS_RULES
from sentry.seer.agent.conversation_runs import finish_conversation_run, reserve_conversation_run
from sentry.seer.endpoints.utils import refuse_service_account_token
from sentry.seer.models.run import SeerRun
from sentry.seer.signed_seer_api import (
    SeerViewerContext,
    make_agent_conversations_request,
    make_agent_details_request,
)
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils.safe import get_path

logger = logging.getLogger(__name__)

SEER_TIMEOUT = 10

# The URL pattern matches any path segment, so Seer's id format is enforced here.
CONVERSATION_ID_RE = re.compile(r"[A-Za-z0-9_-]+")


def _created_conversation_id(response: Response, agent: str) -> str | None:
    if response.status_code != 201:
        return None
    value = get_path(response.data, "conversation", "id")
    if isinstance(value, str) and len(value) <= 255 and CONVERSATION_ID_RE.fullmatch(value):
        return value
    logger.warning("seer.agent_conversations.invalid_conversation_id", extra={"agent": agent})
    return None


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

    def get_access_rules(
        self, request: Request, organization: Organization, agent: str
    ) -> BaseAgentAccessRules:
        rules_class = AGENT_ACCESS_RULES.get(agent)
        if rules_class is None or not features.has(
            "organizations:enable-harness-v2", organization, actor=request.user
        ):
            raise NotFound
        return rules_class(request, organization)

    def proxy(
        self,
        request: Request,
        organization: Organization,
        method: Literal["GET", "POST"],
        agent: str,
        conversation_id: str | None = None,
        *,
        suffix: Literal["messages", "cancel"] | None = None,
    ) -> Response:
        access_rules = self.get_access_rules(request, organization, agent)
        access_rules.check_access()
        if conversation_id is not None and not CONVERSATION_ID_RE.fullmatch(conversation_id):
            raise NotFound

        run: SeerRun | None = None
        body: dict[str, Any] | None = None
        idempotency_key: str | None = None
        if method == "POST":
            data: object = request.data
            if not isinstance(data, dict):
                return Response({"detail": "Expected a JSON object."}, status=400)
            idempotency_key = request.headers.get("Idempotency-Key")
            if not idempotency_key:
                return Response({"detail": "The Idempotency-Key header is required."}, status=400)
            # Reserve both spellings for Sentry since the harness accepts camelCase aliases.
            body = dict(data)
            body.pop("sentryRunId", None)
            body.pop("sentry_run_id", None)
            if conversation_id is None:
                body = access_rules.validate_create_request(self, body)
                if settings.SEER_AUTOFIX_URL:
                    try:
                        run = reserve_conversation_run(
                            organization=organization,
                            user_id=acting_user_id(request.user),
                            agent=agent,
                            idempotency_key=idempotency_key,
                        )
                    except DatabaseError:
                        logger.exception(
                            "seer.agent_conversations.reserve_failed", extra={"agent": agent}
                        )
                        return Response({"detail": "Failed to create a Sentry run."}, status=503)
                    if run is not None:
                        body["sentry_run_id"] = str(run.uuid)

        query = request.GET.dict()

        response = self.forward(
            agent,
            lambda: make_agent_conversations_request(
                method,
                agent,
                conversation_id,
                suffix=suffix,
                query=query,
                body=body,
                timeout=SEER_TIMEOUT,
                viewer_context=self.viewer_context(request, organization),
                idempotency_key=idempotency_key,
            ),
        )

        if run is not None:
            try:
                finish_conversation_run(run, _created_conversation_id(response, agent))
            except DatabaseError:
                # Seer may already have accepted the message. Preserve its response.
                logger.exception(
                    "seer.agent_conversations.mirror_failed",
                    extra={"organization_id": organization.id, "seer_run_id": run.id},
                )
        return response

    def viewer_context(self, request: Request, organization: Organization) -> SeerViewerContext:
        return SeerViewerContext(
            organization_id=organization.id, user_id=acting_user_id(request.user)
        )

    def forward(self, agent: str, send: Callable[[], BaseHTTPResponse]) -> Response:
        if not settings.SEER_AUTOFIX_URL:
            return Response({"detail": "Seer is not configured."}, status=503)

        try:
            response = send()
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
class OrganizationSeerAgentDetailsEndpoint(OrganizationSeerAgentConversationEndpointBase):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    def get(self, request: Request, organization: Organization, agent: str) -> Response:
        self.get_access_rules(request, organization, agent).check_access()
        return self.forward(
            agent,
            lambda: make_agent_details_request(
                agent,
                timeout=SEER_TIMEOUT,
                viewer_context=self.viewer_context(request, organization),
            ),
        )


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
