from dataclasses import dataclass

from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request

from sentry import features
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.constants import ALL_ACCESS_PROJECT_ID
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
    ) -> dict[str, object]:
        return body


class ChatAccessRules(BaseAgentAccessRules):
    def check_access(self) -> None:
        allowed, detail = has_seer_agent_access_with_detail(self.organization, self.request.user)
        if not allowed:
            raise PermissionDenied(detail)


class AssistedQueryAccessRules(BaseAgentAccessRules):
    def validate_create_request(
        self, endpoint: OrganizationEndpoint, body: dict[str, object]
    ) -> dict[str, object]:
        parameters = body.get("parameters")
        if not isinstance(parameters, dict):
            raise ValidationError("Expected Assisted Query parameters.")

        # Seer accepts both spellings. Authorize exactly one scope.
        if "projectIds" in parameters and "project_ids" in parameters:
            raise ValidationError("Provide projectIds only once.")
        key = "project_ids" if "project_ids" in parameters else "projectIds"
        ids = parameters.get(key)
        # get_projects treats any list containing -1 as all accessible projects.
        all_projects = ids == [ALL_ACCESS_PROJECT_ID]
        if (
            not isinstance(ids, list)
            or not ids
            or any(not isinstance(value, int) or isinstance(value, bool) for value in ids)
            or (not all_projects and any(value <= 0 for value in ids))
        ):
            raise ValidationError("Expected [-1] or a non-empty list of positive project IDs.")

        if parameters.get("strategy") == "Issues" and not features.has(
            "organizations:gen-ai-issues-search", self.organization, actor=self.request.user
        ):
            raise PermissionDenied("Feature flag not enabled")

        projects = endpoint.get_projects(self.request, self.organization, project_ids=set(ids))
        if not all_projects:
            return body
        if not projects:
            raise PermissionDenied("No accessible projects.")
        project_ids = sorted(project.id for project in projects)
        return {**body, "parameters": {**parameters, key: project_ids}}
