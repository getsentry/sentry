from dataclasses import dataclass
from typing import Any, ClassVar

from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.request import Request

from sentry import features
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.models.organization import Organization
from sentry.seer.agent.client_utils import has_seer_agent_access_with_detail
from sentry.seer.seer_setup import has_seer_access_with_detail


@dataclass(frozen=True)
class BaseAgentPermission:
    request: Request
    organization: Organization
    create_feature: ClassVar[str | None] = None

    def check_access(self) -> None:
        allowed, detail = has_seer_access_with_detail(self.organization)
        if not allowed:
            raise PermissionDenied(detail)

    def authorize_create(
        self, endpoint: OrganizationEndpoint, body: dict[str, Any]
    ) -> dict[str, Any]:
        # Rollout flags gate new conversations so existing runs can finish.
        if self.create_feature is not None and not features.has(
            self.create_feature, self.organization, actor=self.request.user
        ):
            raise NotFound
        return self._authorize_body(endpoint, body)

    def _authorize_body(
        self, endpoint: OrganizationEndpoint, body: dict[str, Any]
    ) -> dict[str, Any]:
        return body


class ChatPermission(BaseAgentPermission):
    create_feature = "organizations:use-harness-v2-for-ask-seer"

    def check_access(self) -> None:
        allowed, detail = has_seer_agent_access_with_detail(self.organization, self.request.user)
        if not allowed:
            raise PermissionDenied(detail)


class AssistedQueryPermission(BaseAgentPermission):
    create_feature = "organizations:use-harness-v2-for-assisted-query"

    def _authorize_body(
        self, endpoint: OrganizationEndpoint, body: dict[str, Any]
    ) -> dict[str, Any]:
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


_AGENT_PERMISSIONS: dict[str, type[BaseAgentPermission]] = {}


def register_agent(name: str, permission: type[BaseAgentPermission] = BaseAgentPermission) -> None:
    if name in _AGENT_PERMISSIONS:
        raise ValueError(f"Agent {name!r} is already registered")
    _AGENT_PERMISSIONS[name] = permission


register_agent("chat", ChatPermission)
register_agent("assisted_query", AssistedQueryPermission)


def authorize_agent(
    request: Request, organization: Organization, agent: str
) -> BaseAgentPermission:
    """Only explicitly registered agents are available through the Sentry proxy."""
    permission_class = _AGENT_PERMISSIONS.get(agent)
    if permission_class is None or not features.has(
        "organizations:enable-harness-v2", organization, actor=request.user
    ):
        raise NotFound
    permission = permission_class(request, organization)
    permission.check_access()
    return permission
