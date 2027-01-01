from rest_framework.request import Request
from rest_framework.response import Response

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization import OrganizationEndpoint
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers.models.organization import SlackDefaultChannelResponse
from sentry.integrations.slack.default_channel import (
    SLACK_DEFAULT_CHANNEL_FEATURE,
    SLACK_DEFAULT_CHANNEL_OPTION,
    serialize_default_channel,
)
from sentry.models.options.project_option import ProjectOption
from sentry.models.organization import Organization


class ProjectSlackDefaultChannelResponse(SlackDefaultChannelResponse):
    projectId: str


def _serialize(options: list[ProjectOption]) -> list[ProjectSlackDefaultChannelResponse]:
    return [
        {"projectId": str(option.project_id), **channel}
        for option in options
        if (channel := serialize_default_channel(option.value))
    ]


@cell_silo_endpoint
class OrganizationSlackDefaultChannelsEndpoint(OrganizationEndpoint):
    owner = ApiOwner.MESSAGING_INTEGRATIONS
    publish_status = {"GET": ApiPublishStatus.PRIVATE}

    def get(self, request: Request, organization: Organization) -> Response:
        """
        Lists the projects that override the organization's default Slack channel, by project ID.
        Filter to some projects with the project query parameter.
        """
        if not features.has(SLACK_DEFAULT_CHANNEL_FEATURE, organization, actor=request.user):
            return Response(status=404)
        projects = self.get_projects(request, organization, include_all_accessible=True)
        return self.paginate(
            request=request,
            queryset=ProjectOption.objects.filter(
                project__in=projects, key=SLACK_DEFAULT_CHANNEL_OPTION
            ),
            order_by="project_id",
            paginator_cls=OffsetPaginator,
            on_results=_serialize,
        )
