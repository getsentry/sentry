from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.request import Request

from sentry import features
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.models.organization import Organization
from sentry.seer.agent.client_utils import has_seer_agent_access_with_detail
from sentry.seer.seer_setup import has_seer_access_with_detail


@dataclass(frozen=True)
class AgentPermission(ABC):
    request: Request
    organization: Organization

    @abstractmethod
    def check_access(self) -> None:
        """Check access to this agent for every operation."""

    @abstractmethod
    def authorize_create(
        self, endpoint: OrganizationEndpoint, body: dict[str, Any]
    ) -> dict[str, Any]:
        """Apply rollout and resource checks only when starting a new conversation."""


class ChatPermission(AgentPermission):
    def check_access(self) -> None:
        allowed, detail = has_seer_agent_access_with_detail(self.organization, self.request.user)
        if not allowed:
            raise PermissionDenied(detail)

    def authorize_create(
        self, endpoint: OrganizationEndpoint, body: dict[str, Any]
    ) -> dict[str, Any]:
        if not features.has(
            "organizations:use-harness-v2-for-ask-seer", self.organization, actor=self.request.user
        ):
            raise NotFound
        return body


class AssistedQueryPermission(AgentPermission):
    def check_access(self) -> None:
        allowed, detail = has_seer_access_with_detail(self.organization)
        if not allowed:
            raise PermissionDenied(detail)

    def authorize_create(
        self, endpoint: OrganizationEndpoint, body: dict[str, Any]
    ) -> dict[str, Any]:
        if not features.has(
            "organizations:use-harness-v2-for-assisted-query",
            self.organization,
            actor=self.request.user,
        ):
            raise NotFound
        parameters = body.get("parameters")
        if not isinstance(parameters, dict):
            raise ValidationError("Expected Assisted Query parameters.")

        # Seer accepts both spellings. Authorize exactly one scope and send it in wire format.
        parameters = parameters.copy()
        if "projectIds" in parameters and "project_ids" in parameters:
            raise ValidationError("Provide projectIds only once.")
        ids = parameters.pop("project_ids", parameters.get("projectIds"))
        # Empty lists and -1 have special meanings in get_projects.
        if (
            not isinstance(ids, list)
            or not ids
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value <= 0 for value in ids
            )
        ):
            raise ValidationError("Expected a non-empty list of positive integer projectIds.")

        if parameters.get("strategy") == "Issues" and not features.has(
            "organizations:gen-ai-issues-search", self.organization, actor=self.request.user
        ):
            raise PermissionDenied("Feature flag not enabled")

        projects = endpoint.get_projects(self.request, self.organization, project_ids=set(ids))
        parameters["projectIds"] = sorted(project.id for project in projects)
        return {**body, "parameters": parameters}


_AGENT_PERMISSIONS: dict[str, type[AgentPermission]] = {
    "chat": ChatPermission,
    "assisted_query": AssistedQueryPermission,
}


def authorize_agent(request: Request, organization: Organization, agent: str) -> AgentPermission:
    """Only explicitly registered agents are available through the Sentry proxy."""
    permission_class = _AGENT_PERMISSIONS.get(agent)
    if permission_class is None or not features.has(
        "organizations:enable-harness-v2", organization, actor=request.user
    ):
        raise NotFound
    permission = permission_class(request, organization)
    permission.check_access()
    return permission
