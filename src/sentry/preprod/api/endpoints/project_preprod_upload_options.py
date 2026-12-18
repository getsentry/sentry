from __future__ import annotations

from datetime import timedelta

from django.urls import reverse
from objectstore_client import Permission, TimeToIdle
from objectstore_client.metadata import format_expiration
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectArtifactPermission, ProjectEndpoint
from sentry.api.utils import generate_locality_url
from sentry.models.project import Project
from sentry.objectstore import UsecaseId, get_session
from sentry.objectstore.types import ObjectstoreUploadOptions
from sentry.utils.http import absolute_uri


class SnapshotUploadPermission(ProjectArtifactPermission):
    # This GET issues a write credential, so require the same scopes as publishing a snapshot.
    scope_map = {"GET": ProjectArtifactPermission.scope_map["POST"]}


@cell_silo_endpoint
class ProjectPreprodUploadOptionsEndpoint(ProjectEndpoint):
    owner = ApiOwner.EMERGE_TOOLS
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    permission_classes = (SnapshotUploadPermission,)

    def get(self, request: Request, project: Project) -> Response:
        requested = request.GET.get("usecase")
        if requested is None:
            usecase = UsecaseId.PREPROD
        elif requested == "auto":
            usecase = UsecaseId.PREPROD_SNAPSHOTS
        else:
            return Response({"detail": "Invalid usecase"}, status=400)

        organization = project.organization
        session = get_session(usecase, project)

        path = reverse(
            "sentry-api-0-organization-objectstore",
            kwargs={
                "organization_id_or_slug": organization.id,
                "path": "",
            },
        )
        # Strip trailing slash so the objectstore client can append subpaths
        # without producing a double slash (e.g. /objectstore//v1/...).
        url = absolute_uri(path, generate_locality_url()).rstrip("/")

        options = ObjectstoreUploadOptions(
            url=url,
            usecase=usecase.value,
            scopes=[
                ("org", str(organization.id)),
                ("project", str(project.id)),
            ],
            authToken=session.mint_token(
                permissions=[Permission.OBJECT_READ, Permission.OBJECT_WRITE],
                expiry_seconds=60 * 60,
            ),
            expirationPolicy=format_expiration(TimeToIdle(timedelta(days=30))),
        )

        return Response({"objectstore": options})
