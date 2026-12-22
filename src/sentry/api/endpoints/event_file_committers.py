from collections.abc import Sequence
from typing import Annotated, TypedDict

import sentry_sdk
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint
from sentry.apidocs.constants import RESPONSE_FORBIDDEN, RESPONSE_NOT_FOUND, RESPONSE_UNAUTHORIZED
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.event_examples import EventExamples
from sentry.apidocs.parameters import GlobalParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.project import Project
from sentry.services import eventstore
from sentry.utils.committers import AuthorCommitsSerialized, get_serialized_event_file_committers


class EventCommittersResponse(TypedDict):
    committers: Annotated[
        Sequence[AuthorCommitsSerialized],
        ApiDescription("Authors of the suspect commits of the event's issue, with their commits"),
    ]


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class EventFileCommittersEndpoint(ProjectEndpoint):
    owner = ApiOwner.ISSUES
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    @extend_schema(
        operation_id="listProjectEventCommitters",
        summary="List an Event's Suspect Commits",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            GlobalParams.EVENT_ID,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "EventCommittersResponse", EventCommittersResponse
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=EventExamples.EVENT_COMMITTERS,
    )
    def get(
        self, request: Request, project: Project, event_id: str
    ) -> Response[EventCommittersResponse]:
        """
        List the suspect commits of an event's issue, grouped by author. Returns a 404
        when the event, its issue, or a suspect commit isn't found.
        """
        event = eventstore.backend.get_event_by_id(project.id, event_id)
        if event is None:
            raise NotFound(detail="Event not found")
        elif event.group_id is None:
            raise NotFound(detail="Issue not found")

        sentry_sdk.set_attribute("event.type", event.get_event_type())

        committers = get_serialized_event_file_committers(project, event)

        if not committers:
            raise NotFound(detail="No committers found")

        data: EventCommittersResponse = {"committers": committers}
        return Response(data)
