from typing import Annotated

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.helpers.deprecation import deprecated
from sentry.api.paginator import DateTimePaginator
from sentry.api.serializers.models.activity import (
    GroupNoteSerializerResponse,
    serialize_group_notes,
)
from sentry.api.serializers.models.activity_response_schemas import group_note_schema
from sentry.api.serializers.rest_framework.group_notes import NoteSerializer
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.descriptions import ApiSchema
from sentry.apidocs.examples.issue_examples import IssueExamples
from sentry.apidocs.parameters import CursorQueryParam, GlobalParams, IssueParams
from sentry.apidocs.response_types import (
    DetailResponse,
    ValidationErrorResponse,
    as_validation_errors,
)
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user
from sentry.constants import CELL_API_DEPRECATION_DATE
from sentry.issues.action_log.read_metrics import (
    ActivityReadResult,
    activity_read_endpoint,
    record_activity_read,
)
from sentry.issues.action_log.request import resolve_action_source
from sentry.issues.comments import create_comment
from sentry.issues.endpoints.bases.group import GroupEndpoint
from sentry.issues.related.follow_ups import COMMENT, record_follow_up
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.service_accounts.auth import is_service_account_auth
from sentry.types.activity import ActivityType

# The note item of the activity feed schema, which pins `data` down.
GroupNoteResponse = Annotated[GroupNoteSerializerResponse, ApiSchema(group_note_schema)]


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class GroupNotesEndpoint(GroupEndpoint):
    owner = ApiOwner.ISSUES
    max_acceptable_duration = DEFAULT_DURATION_BUDGET

    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
        "POST": ApiPublishStatus.PUBLIC,
    }
    # A resent comment is refused with a 400 ("You have already posted that comment.").
    idempotent_methods = frozenset()

    @extend_schema(
        operation_id="listOrganizationIssueNotes",
        summary="List an Issue's Comments",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer("ListGroupNotes", list[GroupNoteResponse]),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=IssueExamples.LIST_ISSUE_NOTES,
    )
    @deprecated(
        CELL_API_DEPRECATION_DATE,
        suggested_api="sentry-api-0-organization-group-group-notes",
        url_names=["sentry-api-0-group-notes"],
    )
    def get(self, request: Request, group: Group) -> Response[list[GroupNoteResponse]]:
        """
        List the comments on an issue, newest first.
        """
        notes = Activity.objects.filter(group=group, type=ActivityType.NOTE.value)

        response = self.paginate(
            request=request,
            queryset=notes,
            paginator_cls=DateTimePaginator,
            order_by="-datetime",
            on_results=lambda page: serialize_group_notes(group, page, request.user),
        )
        record_activity_read(activity_read_endpoint(request), ActivityReadResult.ACTIVITY)
        return response

    @extend_schema(
        operation_id="createOrganizationIssueNote",
        summary="Add a Comment to an Issue",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
        ],
        request=NoteSerializer,
        responses={
            201: inline_sentry_response_serializer("CreateGroupNote", GroupNoteResponse),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=IssueExamples.CREATE_ISSUE_NOTE,
    )
    @deprecated(
        CELL_API_DEPRECATION_DATE,
        suggested_api="sentry-api-0-organization-group-group-notes",
        url_names=["sentry-api-0-group-notes"],
    )
    def post(
        self, request: Request, group: Group
    ) -> Response[GroupNoteResponse] | Response[ValidationErrorResponse] | Response[DetailResponse]:
        """
        Add a comment to an issue's activity. Posting a comment you already posted on the
        issue returns a 400.
        """
        user = acting_user(request.user)
        service_account_id = None
        if is_service_account_auth(request.auth):
            service_account_id = request.auth.entity_id
        if user is None and service_account_id is None:
            raise PermissionDenied(detail="Key doesn't have permission to create Note")

        serializer = NoteSerializer(
            data=request.data,
            context={
                "organization": group.organization,
                "organization_id": group.organization.id,
                "projects": [group.project],
            },
        )

        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=status.HTTP_400_BAD_REQUEST)

        data = dict(serializer.validated_data)
        if "mentions" in data:
            data["mentions"] = [m.dict() for m in data["mentions"]]

        activity = create_comment(
            group=group,
            user=user,
            data=data,
            source=resolve_action_source(request),
            service_account_id=service_account_id,
        )
        if activity is None:
            return Response(
                {"detail": "You have already posted that comment."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        record_activity_read(activity_read_endpoint(request), ActivityReadResult.ACTIVITY)
        record_follow_up(request, [group], COMMENT)
        return Response(serialize_group_notes(group, [activity], request.user)[0], status=201)
