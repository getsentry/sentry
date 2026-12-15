from typing import Annotated, Any, TypedDict

import sentry_sdk
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.bases.organization import OrganizationTelemetryPermission
from sentry.api.client_kind import get_client_kind
from sentry.api.helpers.data_annotations import (
    DATASET_TO_CATEGORY,
    DROPPED_OUTCOMES,
    Annotation,
    SuppressedDrop,
    classify_drop,
    get_dropped_data_annotations,
    record_dropped_events_telemetry,
)
from sentry.api.utils import handle_query_errors
from sentry.apidocs import constants as api_constants
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.parameters import GlobalParams, OrganizationParams, VisibilityParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization
from sentry.snuba.utils import DATASET_LABELS

_ENDPOINT = "events-dropped"

_ACCEPTED = "accepted"


class DroppedEventsBucket(TypedDict):
    type: Annotated[str, ApiDescription("Annotation type. Always `system`")]
    category: Annotated[str, ApiDescription("Data category of the events, such as `log_item`")]
    outcome: Annotated[
        str,
        ApiDescription(
            "Outcome of the events, such as `rate_limited` or `filtered`, or `accepted` for accepted events"
        ),
    ]
    reason: Annotated[
        str,
        ApiDescription(
            "Reason for the outcome within its outcome class, or `accepted` for accepted events"
        ),
    ]
    start: Annotated[
        float, ApiDescription("Start of the bucket, in milliseconds since the Unix epoch")
    ]
    end: Annotated[float, ApiDescription("End of the bucket, in milliseconds since the Unix epoch")]
    count: Annotated[float, ApiDescription("Number of events in the bucket")]
    tags: Annotated[
        list[str],
        ApiDescription(
            "Whether the drop is `intentional` (user-configured) or `unintentional`. Empty for accepted events"
        ),
    ]


class DroppedEventsMeta(TypedDict):
    dataset: Annotated[str, ApiDescription("Dataset that was queried")]
    start: Annotated[
        float,
        ApiDescription("Start of the queried time range, in milliseconds since the Unix epoch"),
    ]
    end: Annotated[
        float, ApiDescription("End of the queried time range, in milliseconds since the Unix epoch")
    ]
    interval: Annotated[float, ApiDescription("Width of each bucket, in milliseconds")]
    suppressedDrops: Annotated[
        list[SuppressedDrop],
        ApiDescription(
            "Dropped volume withheld from `droppedEvents` because it is a known SDK misreport"
        ),
    ]


class DroppedEventsResponse(TypedDict):
    meta: Annotated[DroppedEventsMeta, ApiDescription("Metadata about the query")]
    droppedEvents: Annotated[
        list[DroppedEventsBucket],
        ApiDescription("Dropped event volume, one entry per bucket, outcome and reason"),
    ]
    acceptedEvents: Annotated[
        list[DroppedEventsBucket], ApiDescription("Accepted event volume, one entry per bucket")
    ]


class DroppedEventsQueryParamsSerializer(serializers.Serializer[dict[str, Any]]):
    """The optional drop-scoping filters. Both document the params (via
    ``extend_schema``) and validate them: ``outcome`` is a closed choice of drop
    classifications, while ``reason`` is an open string since client-discard
    reasons are SDK-defined. The filters narrow the dropped side only."""

    outcome = serializers.ChoiceField(
        [o.api_name() for o in DROPPED_OUTCOMES],
        required=False,
        help_text=(
            "Narrow the dropped events (only) to a single top-level drop "
            "classification (e.g. `rate_limited`, `filtered`)."
        ),
    )
    reason = serializers.CharField(
        required=False,
        help_text=(
            "Narrow the dropped events to a single reason, the sub-classification "
            "within an outcome (e.g. `spike_protection` within `rate_limited`). "
            "Should be combined with `outcome`."
        ),
    )


@extend_schema(tags=["Explore"])
@cell_silo_endpoint
class OrganizationEventsDroppedEndpoint(OrganizationEventsEndpointBase):
    owner = ApiOwner.EXPLORE
    permission_classes = (OrganizationTelemetryPermission,)
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
    }

    @extend_schema(
        operation_id="listOrganizationEventsDropped",
        summary="Query Dropped and Accepted Events/Stats by Outcome and Reason",
        parameters=[
            GlobalParams.END,
            GlobalParams.ENVIRONMENT,
            GlobalParams.ORG_ID_OR_SLUG,
            OrganizationParams.PROJECT,
            GlobalParams.START,
            GlobalParams.STATS_PERIOD,
            VisibilityParams.DATASET,
            VisibilityParams.INTERVAL,
            DroppedEventsQueryParamsSerializer,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationEventsDroppedResponse", DroppedEventsResponse
            ),
            400: OpenApiResponse(description="Invalid Query"),
            404: api_constants.RESPONSE_NOT_FOUND,
        },
    )
    def get(self, request: Request, organization: Organization) -> Response[DroppedEventsResponse]:
        """Return the events Sentry received but dropped (rate limited, filtered,
        invalid, abuse, client discarded, cardinality limited) bucketed over the
        requested interval, alongside the accepted volume per bucket so a caller
        can compute the dropped share.

        Select the dropped-data type with ``dataset`` and the bucket size with
        ``interval``. Optionally scope the dropped side to one classification with
        ``outcome`` (top-level) and/or ``reason`` (sub-classification within an
        outcome); the accepted volume is always returned in full.
        """
        dataset = self.get_dataset(request, organization)
        if DATASET_TO_CATEGORY.get(dataset) is None:
            supported = ", ".join(
                sorted(DATASET_LABELS[ds] for ds in DATASET_TO_CATEGORY if ds in DATASET_LABELS)
            )
            raise ParseError(
                f"dataset does not support dropped events; must be one of: {supported}"
            )

        filters = DroppedEventsQueryParamsSerializer(data=request.GET)
        if not filters.is_valid():
            raise ParseError(filters.errors)
        outcome = filters.validated_data.get("outcome")
        reason = filters.validated_data.get("reason")

        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            empty: DroppedEventsResponse = {
                "meta": {
                    "dataset": DATASET_LABELS[dataset],
                    "start": 0,
                    "end": 0,
                    "interval": 0,
                    "suppressedDrops": [],
                },
                "droppedEvents": [],
                "acceptedEvents": [],
            }
            return Response(empty, status=200)

        with handle_query_errors():
            # top_events=0 / use_rpc=False: no aggregation query runs here, so this
            # only exercises get_rollup's interval validation.
            rollup = self.get_rollup(request, snuba_params, top_events=0, use_rpc=False)
            snuba_params.granularity_secs = rollup

            dropped_events: list[DroppedEventsBucket] = []
            accepted_events: list[DroppedEventsBucket] = []
            suppressed_drops: list[SuppressedDrop] = []
            with traces.start_span(
                name=_ENDPOINT,
                attributes={
                    "sentry.op": "dropped_events.serve",
                },
            ):
                try:
                    annotations = get_dropped_data_annotations(
                        dataset, snuba_params, rollup, outcome=outcome, reason=reason
                    )
                    dropped_events = [_to_bucket(bucket) for bucket in annotations.dropped]
                    accepted_events = [
                        _to_bucket(bucket, outcome=_ACCEPTED, reason=_ACCEPTED)
                        for bucket in annotations.accepted
                    ]
                    suppressed_drops = annotations.suppressed
                except ParseError:
                    # ParseErrors should bubble up so we 400 to the user
                    raise
                except Exception:
                    # An Outcomes failure degrades to empty rather than failing the request.
                    sentry_sdk.capture_exception()

            record_dropped_events_telemetry(
                endpoint=_ENDPOINT,
                client_kind=get_client_kind(request).value,
                dataset_label=DATASET_LABELS[dataset],
                dropped_count=len(dropped_events),
                accepted_count=len(accepted_events),
            )

        meta: DroppedEventsMeta = {
            "dataset": DATASET_LABELS[dataset],
            "start": snuba_params.start_date.timestamp() * 1000,
            "end": snuba_params.end_date.timestamp() * 1000,
            "interval": rollup * 1000,
            "suppressedDrops": suppressed_drops,
        }
        response: DroppedEventsResponse = {
            "meta": meta,
            "droppedEvents": dropped_events,
            "acceptedEvents": accepted_events,
        }
        return Response(response, status=200)


def _to_bucket(
    raw: Annotation, *, outcome: str | None = None, reason: str | None = None
) -> DroppedEventsBucket:
    bucket_outcome = outcome if outcome is not None else raw["outcome"]
    bucket_reason = reason if reason is not None else raw["reason"]
    # Accepted buckets (passed an explicit outcome override) are not drops, so
    # they carry no intentional/unintentional tag.
    tags = [] if outcome == _ACCEPTED else [classify_drop(bucket_outcome, bucket_reason)]
    return {
        "type": raw["type"],
        "category": raw["category"],
        "outcome": bucket_outcome,
        "reason": bucket_reason,
        "start": raw["start"],
        "end": raw["end"],
        "count": raw["eventCount"],
        "tags": tags,
    }
