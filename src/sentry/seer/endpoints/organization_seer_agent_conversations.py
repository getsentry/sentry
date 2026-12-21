from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from django.conf import settings
from django.db import DatabaseError
from django.utils import timezone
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
from sentry.seer.endpoints.utils import refuse_service_account_token
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.seer.signed_seer_api import (
    SeerViewerContext,
    make_agent_conversations_request,
    make_agent_details_request,
)
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils.safe import get_path
from sentry.viewer_context import get_viewer_context

logger = logging.getLogger(__name__)

SEER_TIMEOUT = 10

# The URL pattern matches any path segment, so Seer's id format is enforced here.
CONVERSATION_ID_RE = re.compile(r"[A-Za-z0-9_-]+")

RUN_TYPE_BY_AGENT = {
    "chat": SeerRunType.EXPLORER,
    "assisted_query": SeerRunType.ASSISTED_QUERY,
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
        sentry_run_id: UUID | None = None,
    ) -> Response:
        access_rules = self.get_access_rules(request, organization, agent)
        access_rules.check_access()
        if conversation_id is not None and not CONVERSATION_ID_RE.fullmatch(conversation_id):
            raise NotFound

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
                if sentry_run_id is not None:
                    body["sentry_run_id"] = str(sentry_run_id)

        query = request.GET.dict()

        return self.forward(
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
        run_type = RUN_TYPE_BY_AGENT.get(agent)
        idempotency_key = request.headers.get("Idempotency-Key")
        viewer = get_viewer_context()
        if run_type is None or not idempotency_key or viewer is None:
            return self.proxy(request, organization, "POST", agent)

        # Match Seer's conversation create retry scope. If a 201 is lost, the retry
        # must send and save the same UUID even though we have no local row yet.
        actor = viewer.actor
        sentry_run_id = uuid5(
            NAMESPACE_URL,
            f"urn:sentry:seer:conversation:{organization.id}:{agent}:"
            f"{actor.type.value}:{actor.actor_id}:{idempotency_key}",
        )
        response = self.proxy(request, organization, "POST", agent, sentry_run_id=sentry_run_id)
        if response.status_code != 201:
            return response

        conversation_id = get_path(response.data, "conversation", "id")
        if (
            not isinstance(conversation_id, str)
            or len(conversation_id) > 255
            or not CONVERSATION_ID_RE.fullmatch(conversation_id)
        ):
            logger.warning(
                "seer.agent_conversations.invalid_conversation_id", extra={"agent": agent}
            )
            return response

        # Seer returns the same conversation on a retried create. Keep its original UUID.
        try:
            SeerRun.objects.get_or_create(
                organization=organization,
                conversation_id=conversation_id,
                defaults={
                    "uuid": sentry_run_id,
                    "type": run_type,
                    "user_id": acting_user_id(request.user),
                    "mirror_status": SeerRunMirrorStatus.LIVE,
                    "last_triggered_at": timezone.now,
                },
            )
        except DatabaseError:
            # Seer has already accepted the message. Don't prompt the user to send it twice.
            logger.exception(
                "seer.agent_conversations.mirror_failed",
                extra={"organization_id": organization.id, "agent": agent},
            )
        return response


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
