import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, TypedDict

from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import READ_ONLY_METHODS, cell_silo_endpoint
from sentry.api.bases.project import ProjectPermission
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NO_CONTENT,
    RESPONSE_NOT_FOUND,
)
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.replay_examples import ReplayExamples
from sentry.apidocs.formats import NumericId
from sentry.apidocs.parameters import GlobalParams, ReplayParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id, require_user
from sentry.models.project import Project
from sentry.replays.endpoints.project_replay_endpoint import ProjectReplayEndpoint
from sentry.replays.lib.kafka import publish_replay_event
from sentry.replays.query import query_replay_viewed_by_ids
from sentry.replays.usecases.events import viewed_event
from sentry.replays.usecases.query import execute_query, make_full_aggregation_query
from sentry.users.api.serializers.user import SerializedAvatarFields
from sentry.users.services.user.serial import serialize_generic_user
from sentry.users.services.user.service import user_service


class ReplayViewerEmailResponse(TypedDict):
    id: Annotated[str, ApiDescription("Email ID")]
    email: Annotated[str, ApiDescription("Email address")]
    is_verified: Annotated[bool, ApiDescription("Whether the email address is verified")]


class ReplayViewerResponse(TypedDict):
    id: Annotated[NumericId, ApiDescription("User ID")]
    name: Annotated[str, ApiDescription("Display name of the user")]
    username: Annotated[str, ApiDescription("Username")]
    email: Annotated[str, ApiDescription("Primary email address")]
    avatarUrl: Annotated[str, ApiDescription("Gravatar URL for the primary email address")]
    avatar: Annotated[SerializedAvatarFields, ApiDescription("User avatar")]
    isActive: Annotated[bool, ApiDescription("Whether the account is active")]
    hasPasswordAuth: Annotated[bool, ApiDescription("Whether the user has a password set")]
    isManaged: Annotated[
        bool,
        ApiDescription(
            "Whether the account is managed, which stops the user from changing their username, password and similar details"
        ),
    ]
    dateJoined: Annotated[datetime, ApiDescription("When the account was created (ISO 8601)")]
    lastLogin: Annotated[
        datetime | None, ApiDescription("When the user last signed in (ISO 8601), or null")
    ]
    has2fa: Annotated[bool, ApiDescription("Whether the user has two-factor authentication on")]
    lastActive: Annotated[
        datetime | None, ApiDescription("When the user was last active (ISO 8601), or null")
    ]
    isSuperuser: Annotated[bool, ApiDescription("Whether the user is a superuser")]
    isStaff: Annotated[bool, ApiDescription("Whether the user has staff status")]
    experiments: Annotated[dict[str, str], ApiDescription("Deprecated. Always an empty object")]
    emails: Annotated[
        list[ReplayViewerEmailResponse],
        ApiDescription(
            "Email addresses of the user. Only included for the requesting user or superusers; empty otherwise"
        ),
    ]
    type: Annotated[Literal["user"], ApiDescription("Kind of viewer. Always user")]


class ReplayViewedByResponsePayload(TypedDict):
    viewed_by: Annotated[
        list[ReplayViewerResponse], ApiDescription("Users who have viewed the replay")
    ]


class ReplayViewedByResponse(TypedDict):
    data: Annotated[ReplayViewedByResponsePayload, ApiDescription("Viewers of the replay")]


class ReplayViewedByPermission(ProjectPermission):
    # Recording a view is a read: it changes no replay data.
    scope_map = {
        "GET": ["event:read", "event:write", "event:admin", "replay:read"],
        "POST": ["event:write", "event:admin", "replay:read"],
    }


@cell_silo_endpoint
@extend_schema(tags=["Replays"])
class ProjectReplayViewedByEndpoint(ProjectReplayEndpoint):
    publish_status = {"GET": ApiPublishStatus.PUBLIC, "POST": ApiPublishStatus.PRIVATE}
    permission_classes = (ReplayViewedByPermission,)
    read_only_methods = READ_ONLY_METHODS | {"POST"}

    @extend_schema(
        operation_id="listProjectReplayViewedBy",
        summary="List Users Who Have Viewed a Replay",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ReplayParams.REPLAY_ID,
        ],
        responses={
            200: inline_sentry_response_serializer("GetReplayViewedBy", ReplayViewedByResponse),
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ReplayExamples.GET_REPLAY_VIEWED_BY,
    )
    def get(
        self, request: Request, project: Project, replay_id: str
    ) -> Response[ReplayViewedByResponse]:
        """Return a list of users who have viewed a replay."""
        self.check_replay_access(request, project)

        # query for user ids who viewed the replay
        filter_params = self.get_filter_params(request, project, date_filter_optional=False)

        # If no rows were found then the replay does not exist and a 404 is returned.
        with handle_query_errors():
            viewed_by_ids_response: list[dict[str, Any]] = query_replay_viewed_by_ids(
                project_id=project.id,
                replay_id=replay_id,
                start=filter_params["start"],
                end=filter_params["end"],
                request_user_id=acting_user_id(request.user),
                organization=project.organization,
            )
        if not viewed_by_ids_response:
            return Response(status=404)

        viewed_by_ids = viewed_by_ids_response[0]["viewed_by_ids"]
        if viewed_by_ids == []:
            return Response({"data": {"viewed_by": []}}, status=200)

        serialized_users = user_service.serialize_many(
            filter=dict(user_ids=viewed_by_ids, organization_id=project.organization.id),
            as_user=serialize_generic_user(request.user),
        )

        serialized_users = [_normalize_user(user) for user in serialized_users]

        return Response({"data": {"viewed_by": serialized_users}}, status=200)

    @extend_schema(
        operation_id="createProjectReplayViewedBy",
        summary="Mark a Replay as Viewed",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            ReplayParams.REPLAY_ID,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
        ],
        request=None,
        responses={
            204: RESPONSE_NO_CONTENT,
            400: RESPONSE_BAD_REQUEST,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def post(self, request: Request, project: Project, replay_id: str) -> Response:
        """
        Record that the requesting user has viewed a replay. The time range is used to look up
        the replay and defaults to the last 90 days. Requests from users outside the replay's
        organization are accepted but not recorded.
        """
        if not request.user.is_authenticated:
            return Response(status=400)

        self.check_replay_access(request, project)

        replay_id = str(uuid.UUID(replay_id))

        user = require_user(request)
        user_orgs = user_service.get_organizations(user_id=user.id)
        if project.organization.id not in [org.id for org in user_orgs]:
            # If the user is not in the same organization as the replay, we don't need to do anything.
            return Response(status=204)

        # make a query to avoid overwriting the `finished_at` column
        filter_params = self.get_filter_params(request, project, date_filter_optional=False)
        with handle_query_errors():
            finished_at_response = execute_query(
                query=make_full_aggregation_query(
                    fields=["finished_at"],
                    replay_ids=[replay_id],
                    project_ids=[project.id],
                    period_start=filter_params["start"],
                    period_end=filter_params["end"],
                    request_user_id=acting_user_id(request.user),
                ),
                tenant_id={"organization_id": project.organization.id}
                if project.organization
                else {},
                referrer="replays.endpoints.viewed_by_post",
            )["data"]
        if not finished_at_response:
            return Response(status=404)

        finished_at = finished_at_response[0]["finished_at"]
        finished_at_ts = datetime.fromisoformat(finished_at).timestamp()

        message = viewed_event(
            project.id,
            replay_id,
            user.id,
            finished_at_ts,
        )
        publish_replay_event(message)
        return Response(status=204)


def _normalize_user(user: dict[str, Any]) -> ReplayViewerResponse:
    """Return a normalized user dictionary.

    The viewed-by resource is expected to return a subset of the user_service's
    response output.
    """
    return {
        "avatar": {
            "avatarType": user["avatar"]["avatarType"],
            "avatarUuid": user["avatar"]["avatarUuid"],
            "avatarUrl": user["avatar"]["avatarUrl"],
        },
        "avatarUrl": user["avatarUrl"],
        "dateJoined": user["dateJoined"],
        "email": user["email"],
        "emails": [
            {
                "id": email["id"],
                "email": email["email"],
                "is_verified": email["is_verified"],
            }
            for email in user["emails"]
        ],
        "experiments": user["experiments"],
        "has2fa": user["has2fa"],
        "hasPasswordAuth": user["hasPasswordAuth"],
        "id": user["id"],
        "isActive": user["isActive"],
        "isManaged": user["isManaged"],
        "isStaff": user["isStaff"],
        "isSuperuser": user["isSuperuser"],
        "lastActive": user["lastActive"],
        "lastLogin": user["lastLogin"],
        "name": user["name"],
        "type": "user",
        "username": user["username"],
    }
