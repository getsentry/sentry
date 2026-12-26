from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, ValidationError
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from urllib3.exceptions import HTTPError

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.auth.principal import acting_user_id
from sentry.constants import ALL_ACCESS_PROJECT_ID
from sentry.models.organization import Organization
from sentry.ratelimits.config import RateLimitConfig
from sentry.seer.agent.client_utils import has_seer_agent_access_with_detail
from sentry.seer.endpoints.organization_seer_agent_chat import (
    OrganizationSeerAgentChatPermission,
)
from sentry.seer.models import SeerApiError
from sentry.seer.oneshot import run_oneshot
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import metrics

logger = logging.getLogger(__name__)

MAX_PAGE_CONTEXT_LENGTH = 50_000
MAX_PROJECTS = 10


class ChatSuggestion(BaseModel):
    text: str
    kind: Literal["question", "action"]
    action_type: str | None = None


class ChatSuggestionsResult(BaseModel):
    suggestions: list[ChatSuggestion]


class ChatSuggestionsSerializer(serializers.Serializer):
    route = serializers.CharField(allow_blank=True)
    page_context = serializers.CharField(allow_blank=True, trim_whitespace=False)
    project_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list
    )


@cell_silo_endpoint
class OrganizationSeerChatSuggestionsEndpoint(OrganizationEndpoint):
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.ML_AI
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.IP: RateLimit(limit=30, window=60),
                RateLimitCategory.USER: RateLimit(limit=30, window=60),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=100, window=60),
            },
        }
    )
    permission_classes = (OrganizationSeerAgentChatPermission,)

    def post(self, request: Request, organization: Organization) -> Response:
        """
        Generate suggested prompts for the Seer Agent chat empty state from the user's page.
        """
        if not features.has(
            "organizations:seer-chat-suggestions", organization, actor=request.user
        ):
            raise PermissionDenied("Your organization does not have access to this feature.")

        has_access, error = has_seer_agent_access_with_detail(organization, request.user)
        if not has_access:
            raise PermissionDenied(error)

        serializer = ChatSuggestionsSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        data = dict(serializer.validated_data)
        project_ids = set(data.pop("project_ids"))

        # Only explicit selections: My/All Projects can be thousands of projects in large orgs.
        projects = []
        if project_ids and ALL_ACCESS_PROJECT_ID not in project_ids:
            projects = self.get_projects(
                request, organization, project_ids=set(sorted(project_ids)[:MAX_PROJECTS])
            )

        payload = {
            **data,
            "page_context": data["page_context"][:MAX_PAGE_CONTEXT_LENGTH],
            "projects": [
                {"slug": project.slug, "platform": project.platform} for project in projects
            ],
            "code_mode": True,
            "actions_enabled": False,
        }

        try:
            result = run_oneshot(
                "chat_suggestions",
                payload,
                organization,
                user_id=acting_user_id(request.user),
                timeout=3.5,
            )
        except HTTPError:
            logger.warning("seer.chat_suggestions.request_failed", exc_info=True)
            metrics.incr("seer.chat_suggestions", tags={"result": "request_error"})
            return Response({"detail": "Failed to generate suggestions"}, status=502)
        except SeerApiError as e:
            if e.status >= 500:
                logger.warning(
                    "seer.chat_suggestions.request_failed",
                    exc_info=True,
                    extra={"status": e.status},
                )
            else:
                logger.exception("seer.chat_suggestions.failed", extra={"status": e.status})
            metrics.incr("seer.chat_suggestions", tags={"result": "request_error"})
            return Response({"detail": "Failed to generate suggestions"}, status=502)
        except Exception:
            logger.exception("seer.chat_suggestions.failed")
            metrics.incr("seer.chat_suggestions", tags={"result": "request_error"})
            return Response({"detail": "Failed to generate suggestions"}, status=502)

        if not result:
            logger.warning("seer.chat_suggestions.generation_failed")
            metrics.incr("seer.chat_suggestions", tags={"result": "generation_failed"})
            return Response({"detail": "Failed to generate suggestions"}, status=502)

        try:
            suggestions = ChatSuggestionsResult.parse_obj(result).suggestions
        except ValidationError:
            logger.exception("seer.chat_suggestions.invalid_result")
            metrics.incr("seer.chat_suggestions", tags={"result": "invalid_result"})
            return Response({"detail": "Failed to generate suggestions"}, status=502)

        metrics.incr(
            "seer.chat_suggestions", tags={"result": "success" if suggestions else "empty"}
        )
        return Response({"suggestions": [s.dict() for s in suggestions]})
