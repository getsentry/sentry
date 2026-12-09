from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectAttachmentDetailsPermission, ProjectEndpoint
from sentry.models.project import Project
from sentry.ratelimits.config import RateLimitConfig
from sentry.symbolicator.tools import get_minidump_metadata
from sentry.types.ratelimit import RateLimit, RateLimitCategory


@cell_silo_endpoint
class ProjectNativeToolsMetadataEndpoint(ProjectEndpoint):
    owner = ApiOwner.OWNERS_INGEST
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
    }

    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=10, window=60, concurrent_limit=5),
                RateLimitCategory.USER: RateLimit(limit=10, window=60, concurrent_limit=5),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=10, window=60, concurrent_limit=5),
            },
        }
    )

    # Make sure a user has permissions to view attachment (minidump) details.
    permission_classes = (ProjectAttachmentDetailsPermission,)

    def get(self, request: Request, project: Project, event_id: str) -> Response:
        """
        Retrieve the metadata (system info) of an event's minidump.

        This invokes Symbolicator's `get_metadata` tool on the minidump attached to
        the given event. The call blocks until Symbolicator responds.
        """

        return get_minidump_metadata(request.user, project, event_id)
