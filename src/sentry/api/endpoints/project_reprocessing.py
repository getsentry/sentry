from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectArtifactPermission, ProjectEndpoint
from sentry.models.project import Project


@cell_silo_endpoint
class ProjectReprocessingEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (ProjectArtifactPermission,)

    def post(self, request: Request, project: Project) -> Response:
        """
        Triggers the reprocessing process as a task
        """
        return Response(status=200)
