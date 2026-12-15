from dataclasses import dataclass

from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request

from sentry import features
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.models.organization import Organization
from sentry.seer.agent.client_utils import has_seer_agent_access_with_detail
from sentry.seer.seer_setup import has_seer_access_with_detail


@dataclass(frozen=True)
class BaseAgentAccessRules:
    request: Request
    organization: Organization

    def check_access(self) -> None:
        allowed, detail = has_seer_access_with_detail(self.organization)
        if not allowed:
            raise PermissionDenied(detail)

    def validate_create_request(
        self, endpoint: OrganizationEndpoint, body: dict[str, object]
    ) -> None:
        pass


class ChatAccessRules(BaseAgentAccessRules):
    def check_access(self) -> None:
        allowed, detail = has_seer_agent_access_with_detail(self.organization, self.request.user)
        if not allowed:
            raise PermissionDenied(detail)


class AssistedQueryAccessRules(BaseAgentAccessRules):
    def validate_create_request(
        self, endpoint: OrganizationEndpoint, body: dict[str, object]
    ) -> None:
        parameters = body.get("parameters")
        if not isinstance(parameters, dict):
            raise ValidationError("Expected Assisted Query parameters.")

        # Seer accepts both spellings. Authorize exactly one scope.
        if "projectIds" in parameters and "project_ids" in parameters:
            raise ValidationError("Provide projectIds only once.")
        ids = parameters.get("project_ids", parameters.get("projectIds"))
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

        endpoint.get_projects(self.request, self.organization, project_ids=set(ids))
