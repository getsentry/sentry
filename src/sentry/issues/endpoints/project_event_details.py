from datetime import datetime
from typing import Any

import sentry_sdk
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from snuba_sdk import Condition

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.bases.project import ProjectEndpoint, ProjectPermission
from sentry.api.permissions import with_read_only_bundle
from sentry.api.serializers import EventSerializer, IssueEventSerializer, serialize
from sentry.api.serializers.models.event import EventSerializerResponse, GroupEventDetailsResponse
from sentry.api.utils import get_date_range_from_params, to_valid_int_id
from sentry.apidocs.constants import (
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.event_examples import EventExamples
from sentry.apidocs.parameters import EventParams, GlobalParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.exceptions import InvalidParams
from sentry.models.project import Project
from sentry.ratelimits.config import RateLimitConfig
from sentry.services import eventstore
from sentry.services.eventstore.models import Event, GroupEvent
from sentry.types.ratelimit import RateLimit, RateLimitCategory

# Shared by the project and issue event-details endpoints so `collapse` means the same thing on
# both, letting API clients send one value list to either endpoint.
COLLAPSE_ADJACENT_EVENTS = "adjacentEvents"
COLLAPSE_FULL_RELEASE = "fullRelease"
COLLAPSE_STACKTRACE_ONLY = "stacktraceOnly"


def wrap_event_response(
    request_user: Any,
    event: Event | GroupEvent,
    environments: list[str],
    include_full_release_data: bool = False,
    conditions: list[Condition] | None = None,
    legacy_conditions: list[Any] | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    use_snql: bool = False,
    include_adjacent_events: bool = True,
) -> GroupEventDetailsResponse | None:
    event_data = serialize(
        event,
        request_user,
        IssueEventSerializer(),
        include_full_release_data=include_full_release_data,
    )

    if event_data is None:
        return None

    # Used for paginating through events of a single issue in group details
    # Skip next/prev for issueless events
    next_event_id = None
    prev_event_id = None

    if conditions is None:
        conditions = []
    if legacy_conditions is None:
        legacy_conditions = []

    if include_adjacent_events and event.group_id:
        if use_snql or options.get("eventstore.adjacent_event_ids_use_snql"):
            prev_ids, next_ids = eventstore.backend.get_adjacent_event_ids_snql(
                organization_id=event.organization.id,
                project_id=event.project_id,
                group_id=event.group_id,
                environments=environments,
                event=event,
                conditions=conditions,
                start=start,
                end=end,
            )
        else:
            filter_conditions: list[Any] = []
            if environments:
                filter_conditions.append(["environment", "IN", environments])

            if legacy_conditions:
                filter_conditions.extend(legacy_conditions)

            _filter = eventstore.Filter(
                conditions=filter_conditions,
                project_ids=[event.project_id],
                group_ids=[event.group_id],
                start=start,
                end=end,
            )

            prev_ids, next_ids = eventstore.backend.get_adjacent_event_ids(event, filter=_filter)

        next_event_id = next_ids[1] if next_ids else None
        prev_event_id = prev_ids[1] if prev_ids else None

    event_data["nextEventID"] = next_event_id
    event_data["previousEventID"] = prev_event_id
    return event_data


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class ProjectEventDetailsEndpoint(ProjectEndpoint):
    owner = ApiOwner.ISSUES
    permission_classes = (with_read_only_bundle(ProjectPermission),)
    max_acceptable_duration = DEFAULT_DURATION_BUDGET
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=5, window=1),
                RateLimitCategory.USER: RateLimit(limit=5, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=5, window=1),
            },
        }
    )

    @extend_schema(
        operation_id="getProjectEvent",
        summary="Retrieve an Event for a Project",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.PROJECT_ID_OR_SLUG,
            EventParams.EVENT_ID,
            GlobalParams.ENVIRONMENT,
            GlobalParams.START,
            GlobalParams.END,
            GlobalParams.STATS_PERIOD,
            GlobalParams.STATS_PERIOD_START,
            GlobalParams.STATS_PERIOD_END,
            EventParams.EVENT_DETAILS_COLLAPSE,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "ProjectEventDetailsResponse", GroupEventDetailsResponse
            ),
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=EventExamples.GROUP_EVENT_DETAILS,
    )
    def get(
        self, request: Request, project: Project, event_id: str
    ) -> (
        Response[GroupEventDetailsResponse]
        | Response[EventSerializerResponse]
        | Response[DetailResponse]
    ):
        """
        Return details on an individual event.
        """
        try:
            start, end = get_date_range_from_params(request.GET, optional=True)
        except InvalidParams:
            raise ParseError(detail="Invalid date range")

        group_id_s = request.GET.get("group_id")
        group_id = to_valid_int_id("group_id", group_id_s) if group_id_s else None

        event = eventstore.backend.get_event_by_id(project.id, event_id, group_id=group_id)

        if event is None:
            return Response({"detail": "Event not found"}, status=404)

        sentry_sdk.set_attribute("event.type", event.get_event_type())

        environments = set(request.GET.getlist("environment"))

        # TODO: Remove `for_group` check once performance issues are moved to the issue platform
        if hasattr(event, "for_group") and event.group:
            event = event.for_group(event.group)

        # `fullRelease` needs no handling: this endpoint always returns the short release.
        collapse = request.GET.getlist("collapse", [])
        if COLLAPSE_STACKTRACE_ONLY in collapse:
            stacktrace_body: EventSerializerResponse = serialize(
                event, request.user, EventSerializer()
            )
            return Response(stacktrace_body)

        data = wrap_event_response(
            request_user=request.user,
            event=event,
            environments=list(environments),
            start=start,
            end=end,
            include_adjacent_events=COLLAPSE_ADJACENT_EVENTS not in collapse,
        )
        if data is None:
            return Response({"detail": "Failed to load event"}, status=500)
        return Response(data)


from rest_framework.request import Request
from rest_framework.response import Response


@cell_silo_endpoint
class EventJsonEndpoint(ProjectEndpoint):
    owner = ApiOwner.ISSUES
    max_acceptable_duration = DEFAULT_DURATION_BUDGET
    publish_status = {
        "GET": ApiPublishStatus.EXPERIMENTAL,
    }

    def get(self, request: Request, project: Project, event_id: str) -> Response:
        event = eventstore.backend.get_event_by_id(project.id, event_id)

        if not event:
            return Response({"detail": "Event not found"}, status=404)

        sentry_sdk.set_attribute("event.type", event.get_event_type())

        event_dict = event.as_dict()
        if isinstance(event_dict["datetime"], datetime):
            event_dict["datetime"] = event_dict["datetime"].isoformat()

        try:
            scrub_ip_addresses = project.organization.get_option(
                "sentry:require_scrub_ip_address", False
            ) or project.get_option("sentry:scrub_ip_address", False)

            if scrub_ip_addresses:
                if "spans" in event_dict:
                    for span in event_dict["spans"]:
                        if "sentry_tags" not in span:
                            continue
                        if "user.ip" in span["sentry_tags"]:
                            del span["sentry_tags"]["user.ip"]
                        if "user" in span["sentry_tags"] and span["sentry_tags"]["user"].startswith(
                            "ip:"
                        ):
                            span["sentry_tags"]["user"] = "ip:[ip]"
        except Exception as e:
            sentry_sdk.capture_exception(e)

        return Response(event_dict, status=200)
