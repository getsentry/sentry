from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.models.organization import Organization


# Test fixture for decision model lint annotations. Do not merge.
@cell_silo_endpoint
class OrganizationLintCanaryEndpoint(OrganizationEndpoint):
    owner = ApiOwner.ISSUES
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    def get(self, request: Request, organization: Organization) -> Response:
        projects = self.get_projects(request, organization)
        return Response(
            [
                {
                    "id": project.id,
                    "slug": project.slug,
                    "name": project.name,
                }
                for project in projects
            ]
        )
