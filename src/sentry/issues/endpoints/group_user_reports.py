from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.helpers.deprecation import deprecated
from sentry.api.helpers.environments import get_environment
from sentry.api.paginator import DateTimePaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.userreport import UserReportSerializerResponse
from sentry.apidocs.constants import RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND, RESPONSE_UNAUTHORIZED
from sentry.apidocs.examples.user_feedback_examples import UserFeedbackExamples
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, IssueParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import CELL_API_DEPRECATION_DATE
from sentry.issues.endpoints.bases.group import GroupEndpoint
from sentry.models.environment import Environment
from sentry.models.group import Group
from sentry.models.userreport import UserReport


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class GroupUserReportsEndpoint(GroupEndpoint):
    owner = ApiOwner.FEEDBACK
    max_acceptable_duration = DEFAULT_DURATION_BUDGET

    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    @extend_schema(
        operation_id="listOrganizationIssueUserReports",
        summary="List an Issue's User Reports",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
            OpenApiParameter(
                name="environment",
                location="query",
                required=False,
                type=str,
                description="The name of an environment to list the user reports of. An unknown environment returns no reports.",
            ),
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ListGroupUserReportsResponse", list[UserReportSerializerResponse]
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=UserFeedbackExamples.LIST_ISSUE_USER_REPORTS,
    )
    @deprecated(
        CELL_API_DEPRECATION_DATE,
        suggested_api="sentry-api-0-organization-group-group-user-reports",
        url_names=["sentry-api-0-group-user-reports"],
    )
    def get(self, request: Request, group: Group) -> Response[list[UserReportSerializerResponse]]:
        """
        List the user reports for an issue, newest first.

        *User reports are the older feedback format. This list does not include submissions from the [User Feedback Widget](https://docs.sentry.io/product/user-feedback/#user-feedback-widget), which are issues of their own.*
        """

        try:
            environment = get_environment(request, group.organization.id)
        except Environment.DoesNotExist:
            report_list = UserReport.objects.none()
        else:
            report_list = UserReport.objects.filter(group_id=group.id)
            if environment is not None:
                report_list = report_list.filter(environment_id=environment.id)
        return self.paginate(
            request=request,
            queryset=report_list,
            order_by="-date_added",
            on_results=lambda x: serialize(x, request.user),
            paginator_cls=DateTimePaginator,
        )
