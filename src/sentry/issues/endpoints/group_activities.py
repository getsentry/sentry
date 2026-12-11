import logging
from typing import Annotated, Any, TypedDict

from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.helpers.deprecation import deprecated
from sentry.api.serializers import serialize
from sentry.api.serializers.models.activity_response_schemas import group_activity_schema
from sentry.api.serializers.models.groupactionlogentry import get_serialized_activity_items
from sentry.apidocs.constants import RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND, RESPONSE_UNAUTHORIZED
from sentry.apidocs.descriptions import ApiDescription, ApiSchema
from sentry.apidocs.examples.issue_examples import IssueExamples
from sentry.apidocs.parameters import GlobalParams, IssueParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import CELL_API_DEPRECATION_DATE
from sentry.issues.action_log.read_metrics import activity_read_endpoint
from sentry.issues.endpoints.bases.group import GroupEndpoint
from sentry.models.activity import Activity
from sentry.models.group import Group

logger = logging.getLogger(__name__)


class GroupActivitiesResponse(TypedDict):
    activity: Annotated[
        list[Annotated[dict[str, Any], ApiSchema(group_activity_schema)]],
        ApiDescription("The issue's activity, newest first, up to 100 items"),
    ]


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class GroupActivitiesEndpoint(GroupEndpoint):
    owner = ApiOwner.ISSUES
    max_acceptable_duration = DEFAULT_DURATION_BUDGET

    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    @extend_schema(
        operation_id="listOrganizationIssueActivities",
        summary="List an Issue's Activity",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "GroupActivitiesResponse", GroupActivitiesResponse
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=IssueExamples.LIST_ISSUE_ACTIVITIES,
    )
    @deprecated(
        CELL_API_DEPRECATION_DATE,
        suggested_api="sentry-api-0-organization-group-group-activities",
        url_names=["sentry-api-0-group-activities"],
    )
    def get(self, request: Request, group: Group) -> Response[GroupActivitiesResponse]:
        """
        List an issue's activity, newest first: comments, status and assignee changes,
        regressions, and the other changes to the issue. Returns up to 100 items.
        """
        activity_items = get_serialized_activity_items(
            group,
            request.user,
            access=request.access,
            endpoint=activity_read_endpoint(request),
        )
        if activity_items is not None:
            return Response({"activity": activity_items})

        activity = Activity.objects.get_activities_for_group(group, num=100)
        return Response(
            {
                "activity": serialize(activity, request.user),
            }
        )
