from __future__ import annotations

import functools
import logging
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any, cast

import sentry_sdk
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from snuba_sdk import Column, Condition, Op, Or
from snuba_sdk.legacy import is_condition, parse_condition

from sentry import features
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import DEFAULT_DURATION_BUDGET, cell_silo_endpoint
from sentry.api.event_search import (
    ParenExpression,
    SearchBoolean,
    SearchConfig,
    SearchFilter,
    parse_search_query,
)
from sentry.api.helpers.deprecation import deprecated
from sentry.api.helpers.environments import get_environments
from sentry.api.helpers.group_index import parse_and_convert_issue_search_query
from sentry.api.helpers.group_index.validators import ValidationError
from sentry.api.serializers import EventSerializer, GroupSerializerSnuba, serialize
from sentry.api.serializers.models.event import (
    EventSerializerResponse,
    GroupEventDetailsResponse,
)
from sentry.api.utils import get_date_range_from_params
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.event_examples import EventExamples
from sentry.apidocs.parameters import EventParams, GlobalParams, IssueParams
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import RequestPrincipal
from sentry.constants import CELL_API_DEPRECATION_DATE
from sentry.exceptions import InvalidParams, InvalidSearchQuery
from sentry.issues.endpoints.bases.group import GroupEndpoint
from sentry.issues.endpoints.project_event_details import (
    COLLAPSE_ADJACENT_EVENTS,
    COLLAPSE_FULL_RELEASE,
    COLLAPSE_STACKTRACE_ONLY,
    wrap_event_response,
)
from sentry.issues.formatting.formatter import FormattedResponse
from sentry.issues.formatting.mixin import (
    VALID_FORMATS,
    FormattableResponseMixin,
    format_event_response,
)
from sentry.issues.grouptype import GroupCategory
from sentry.issues.issue_search import issue_search_config
from sentry.models.environment import Environment
from sentry.models.group import Group
from sentry.ratelimits.config import RateLimitConfig
from sentry.search.events.builder.discover import DiscoverQueryBuilder
from sentry.search.events.filter import (
    FilterConvertParams,
    convert_search_filter_to_snuba_query,
    format_search_filter,
)
from sentry.search.events.types import QueryBuilderConfig, SnubaParams, WhereType
from sentry.services import eventstore
from sentry.services.eventstore.models import Event, GroupEvent
from sentry.snuba.dataset import Dataset
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import metrics
from sentry.utils.snuba import QueryOutsideRetentionError, get_snuba_column_name

BOOLEAN_SEARCH_CONFIG = SearchConfig.create_from(issue_search_config, allow_boolean=True)
OUTSIDE_RETENTION_MESSAGE = "Invalid date range. Please try a more recent date range."


class IssueEventQueryBuilder(DiscoverQueryBuilder):
    def format_search_filter(self, term: SearchFilter) -> WhereType | None:
        # Like the legacy path, ignore issue-only filters when selecting events.
        if term.key.name in GroupSerializerSnuba.skip_snuba_fields:
            return None
        return super().format_search_filter(term)


def issue_search_query_to_conditions(
    query: str, group: Group, user: RequestPrincipal, environments: Sequence[Environment]
) -> tuple[list[Condition], list[Any]]:
    from sentry.utils.snuba import resolve_conditions

    dataset = (
        Dataset.Events if group.issue_category == GroupCategory.ERROR else Dataset.IssuePlatform
    )

    # syntactically correct search filters
    search_filters = parse_and_convert_issue_search_query(
        query, group.project.organization, [group.project], environments, user
    )

    # transform search filters -> the legacy condition format
    legacy_conditions: list[Any] = []
    if search_filters:
        for search_filter in search_filters:
            if search_filter.key.name not in GroupSerializerSnuba.skip_snuba_fields:
                filter_keys: FilterConvertParams = {
                    "organization_id": group.project.organization.id,
                    "project_id": [group.project.id],
                    "environment": [env.name for env in environments],
                }
                legacy_condition, projects_to_filter, group_ids = format_search_filter(
                    search_filter, params=filter_keys
                )

                # if no re-formatted conditions, use fallback method
                new_condition = None
                if legacy_condition:
                    new_condition = legacy_condition[0]
                elif group_ids:
                    new_condition = convert_search_filter_to_snuba_query(
                        search_filter,
                        params=filter_keys,
                    )

                if new_condition:
                    legacy_conditions.append(new_condition)

    # the transformed conditions is generic and isn't 'dataset aware', we need to map the generic columns
    # being queried to the appropriate dataset column
    column_resolver = functools.partial(get_snuba_column_name, dataset=dataset)

    resolved_legacy_conditions = resolve_conditions(legacy_conditions, column_resolver) or []

    # convert the legacy condition format into the SnQL condition format
    snql_conditions: list[Condition] = []
    for cond in resolved_legacy_conditions:
        if not is_condition(cond):
            # this shouldn't be possible since issue search only allows ands
            or_conditions = []
            for or_cond in cond:
                or_conditions.append(parse_condition(or_cond))

            if len(or_conditions) > 1:
                snql_conditions.append(Or(or_conditions))
            else:
                snql_conditions.extend(or_conditions)
        else:
            snql_conditions.append(parse_condition(cond))

    # Adjacent event lookups resolve columns against the dataset of the fetched event, which can
    # differ from the group's dataset, so return the legacy conditions unresolved.
    return snql_conditions, legacy_conditions


# total=False rather than NotRequired: this module uses `from __future__ import annotations`, so
# NotRequired arrives as a string, TypedDict marks the key required, and the openapi schema then
# fails the api-docs example validator. Inherited keys keep their own totality.
class GroupEventDetailsFormattedResponse(GroupEventDetailsResponse, total=False):
    # present only when ``?llmFormat`` is requested and the formatter feature is on
    formatted: FormattedResponse


@extend_schema(tags=["Events"])
@cell_silo_endpoint
class GroupEventDetailsEndpoint(FormattableResponseMixin, GroupEndpoint):
    max_acceptable_duration = DEFAULT_DURATION_BUDGET

    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    formatter_adapter = staticmethod(format_event_response)
    enforce_rate_limit = True
    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=15, window=1),
                RateLimitCategory.USER: RateLimit(limit=15, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=15, window=1),
            }
        }
    )

    @extend_schema(
        operation_id="getOrganizationIssueEvent",
        summary="Retrieve an Issue Event",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            IssueParams.ISSUES_OR_GROUPS,
            IssueParams.ISSUE_ID,
            GlobalParams.ENVIRONMENT,
            GlobalParams.START,
            GlobalParams.END,
            GlobalParams.STATS_PERIOD,
            GlobalParams.STATS_PERIOD_START,
            GlobalParams.STATS_PERIOD_END,
            EventParams.EVENT_ID_EXTENDED,
            EventParams.EVENT_DETAILS_COLLAPSE,
            OpenApiParameter(
                name="llmFormat",
                location=OpenApiParameter.QUERY,
                required=False,
                type=str,
                enum=list(VALID_FORMATS),
                description=(
                    "If set, adds a `formatted` field to the response with the event rendered "
                    "as the requested format for LLM consumption."
                ),
            ),
        ],
        responses={
            200: inline_sentry_response_serializer(
                "IssueEventDetailsResponse", GroupEventDetailsFormattedResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=EventExamples.GROUP_EVENT_DETAILS,
    )
    @deprecated(
        CELL_API_DEPRECATION_DATE,
        suggested_api="sentry-api-0-organization-group-group-event-details",
        url_names=["sentry-api-0-group-event-details"],
    )
    def get(
        self, request: Request, group: Group, event_id: str
    ) -> (
        Response[GroupEventDetailsFormattedResponse]
        | Response[EventSerializerResponse]
        | Response[DetailResponse]
    ):
        """
        Retrieves the details of an issue event.
        """
        organization = group.project.organization
        environments = [e for e in get_environments(request, organization)]
        environment_names = [e.name for e in environments]

        try:
            start, end = get_date_range_from_params(request.GET, optional=True)
        except InvalidParams:
            raise ParseError(detail="Invalid date range")

        query = request.GET.get("query")
        boolean_search = False
        conditions: list[Condition] = []
        legacy_conditions: list[Any] = []
        if query:
            try:
                if features.has(
                    "organizations:issue-details-boolean-search", organization, actor=request.user
                ):
                    parsed_query = parse_search_query(
                        query,
                        config=BOOLEAN_SEARCH_CONFIG,
                    )
                    boolean_search = any(
                        isinstance(term, ParenExpression) or SearchBoolean.is_operator(term)
                        for term in parsed_query
                    )
                if boolean_search:
                    dataset = (
                        Dataset.Events
                        if group.issue_category == GroupCategory.ERROR
                        else Dataset.IssuePlatform
                    )
                    builder = IssueEventQueryBuilder(
                        dataset=dataset,
                        params={},
                        snuba_params=SnubaParams(
                            organization=organization,
                            projects=[group.project],
                            environments=environments,
                        ),
                        query=query,
                        config=QueryBuilderConfig(
                            parser_config_overrides=asdict(BOOLEAN_SEARCH_CONFIG),
                            skip_time_conditions=True,
                            use_aggregate_conditions=True,
                            column_resolver=functools.partial(
                                get_snuba_column_name, dataset=dataset
                            ),
                        ),
                    )
                    if builder.having:
                        raise InvalidSearchQuery(
                            "Aggregate filters are not supported for individual events."
                        )
                    conditions = builder.where
                else:
                    conditions, legacy_conditions = issue_search_query_to_conditions(
                        query, group, request.user, environments
                    )
            except ValidationError:
                raise ParseError(detail="Invalid event query")
            except InvalidSearchQuery as error:
                message = str(error)
                raise ParseError(detail=message)
            except Exception:
                logging.exception(
                    "group_event_details.parse_query",
                    extra={"query": query, "group": group.id, "organization": organization.id},
                )
                raise ParseError(detail="Unable to parse query")

        if environments:
            conditions.append(Condition(Column("environment"), Op.IN, environment_names))

        metric = "api.endpoints.group_event_details.get"
        error_response: DetailResponse = {
            "detail": "Unable to apply query. Change or remove it and try again."
        }

        event: Event | GroupEvent | None = None

        if event_id == "latest":
            with metrics.timer(metric, tags={"type": "latest", "query": bool(query)}):
                try:
                    event = group.get_latest_event(conditions=conditions, start=start, end=end)
                except ValueError:
                    return Response(error_response, status=400)
                except QueryOutsideRetentionError:
                    raise ParseError(detail=OUTSIDE_RETENTION_MESSAGE) from None

        elif event_id == "oldest":
            with metrics.timer(metric, tags={"type": "oldest", "query": bool(query)}):
                try:
                    event = group.get_oldest_event(conditions=conditions, start=start, end=end)
                except ValueError:
                    return Response(error_response, status=400)
                except QueryOutsideRetentionError:
                    raise ParseError(detail=OUTSIDE_RETENTION_MESSAGE) from None

        elif event_id == "recommended":
            verify_replay_exists = features.has(
                "organizations:issue-details-verify-recommended-replay",
                organization,
                actor=request.user,
            )
            with metrics.timer(metric, tags={"type": "helpful", "query": bool(query)}):
                try:
                    event = group.get_recommended_event(
                        conditions=conditions,
                        start=start,
                        end=end,
                        verify_replay_exists=verify_replay_exists,
                    )
                except ValueError:
                    return Response(error_response, status=400)
                except QueryOutsideRetentionError:
                    raise ParseError(detail=OUTSIDE_RETENTION_MESSAGE) from None

        else:
            with metrics.timer(metric, tags={"type": "event"}):
                event = eventstore.backend.get_event_by_id(
                    project_id=group.project.id, event_id=event_id, group_id=group.id
                )
            if isinstance(event, Event) and event.group:
                event = event.for_group(event.group)

        if event is None:
            error_text = (
                "Event not found. The event ID may be incorrect, or its age exceeded the retention period."
                if event_id not in {"recommended", "latest", "oldest"}
                else "No matching event found. Try changing the environments, date range, or query."
            )
            return Response({"detail": error_text}, status=404)

        sentry_sdk.set_attribute("event.type", event.get_event_type())

        collapse = request.GET.getlist("collapse", [])
        if COLLAPSE_STACKTRACE_ONLY in collapse:
            stacktrace_body: EventSerializerResponse = serialize(
                event, request.user, EventSerializer()
            )
            return Response(stacktrace_body)

        data = wrap_event_response(
            request_user=request.user,
            event=event,
            environments=environment_names,
            include_full_release_data=COLLAPSE_FULL_RELEASE not in collapse,
            conditions=conditions,
            legacy_conditions=legacy_conditions,
            use_snql=boolean_search,
            start=start,
            end=end,
            include_adjacent_events=COLLAPSE_ADJACENT_EVENTS not in collapse,
        )
        if data is None:
            return Response({"detail": "Failed to load event"}, status=500)
        return Response(cast(GroupEventDetailsFormattedResponse, data))
