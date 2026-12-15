from typing import Any

import sentry_sdk
from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces
from snuba_sdk import Column, Condition, Limit, Op, Query, Storage
from snuba_sdk import Request as SnqlRequest

from sentry import features
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.bases.organization import OrganizationTelemetryPermission
from sentry.api.paginator import OffsetPaginator
from sentry.api.serializers import serialize
from sentry.api.serializers.models.profilechunkattachment import (
    ProfileChunkAttachmentSerializer,
    ProfileChunkAttachmentSerializerResponse,
)
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.profiling_examples import ProfilingExamples
from sentry.apidocs.parameters import GlobalParams, OrganizationParams
from sentry.apidocs.response_types import ValidationErrorResponse, as_validation_errors
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.models.organization import Organization
from sentry.models.profilechunkattachment import ProfileChunkAttachment
from sentry.profiles.flamegraph import FlamegraphExecutor
from sentry.profiles.profile_chunks import get_chunk_ids
from sentry.profiles.utils import proxy_profiling_service
from sentry.snuba.dataset import Dataset, StorageKey
from sentry.snuba.referrer import Referrer
from sentry.utils.sdk import sdk_logger
from sentry.utils.snuba import raw_snql_query


class OrganizationProfilingBaseEndpoint(OrganizationEventsEndpointBase):
    permission_classes = (OrganizationTelemetryPermission,)
    owner = ApiOwner.PROFILING
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }


class OrganizationProfilingFlamegraphSerializer(serializers.Serializer):
    # fingerprint is an UInt32
    fingerprint = serializers.IntegerField(
        min_value=0,
        max_value=(1 << 32) - 1,
        required=False,
        help_text="A UInt32 function fingerprint. Only valid when `dataSource=functions`.",
    )
    dataSource = serializers.ChoiceField(
        ["transactions", "profiles", "functions", "spans"],
        required=False,
        help_text=(
            "Source dataset to build the flamegraph from. Defaults to `functions` when "
            "`fingerprint` is set and `transactions` otherwise."
        ),
    )
    query = serializers.CharField(
        required=False,
        help_text="Sentry [search syntax](https://docs.sentry.io/concepts/search/) to filter the candidate profiles.",
    )
    expand = serializers.ListField(
        child=serializers.ChoiceField(["metrics"]),
        required=False,
        help_text="Optional expansions. Pass `metrics` to include flamegraph metric aggregates in the response.",
    )

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        source = attrs.get("dataSource")

        if source is None:
            if attrs.get("fingerprint") is not None:
                attrs["dataSource"] = "functions"
            else:
                attrs["dataSource"] = "transactions"
        elif source == "functions":
            attrs["dataSource"] = "functions"
        elif attrs.get("fingerprint") is not None:
            raise ParseError(
                detail='"fingerprint" is only permitted when using dataSource: "functions"'
            )
        elif source == "profiles":
            attrs["dataSource"] = "profiles"
        elif source == "spans":
            attrs["dataSource"] = "spans"
        else:
            attrs["dataSource"] = "transactions"

        return attrs


@extend_schema(tags=["Profiling"])
@cell_silo_endpoint
class OrganizationProfilingFlamegraphEndpoint(OrganizationProfilingBaseEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    @extend_schema(
        operation_id="getOrganizationProfilingFlamegraph",
        summary="Retrieve a Flamegraph for an Organization",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OrganizationParams.PROJECT,
            GlobalParams.ENVIRONMENT,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            OrganizationProfilingFlamegraphSerializer,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationProfilingFlamegraphResponse", dict[str, Any]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProfilingExamples.FLAMEGRAPH,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[None] | Response[ValidationErrorResponse] | HttpResponse:
        """
        Retrieve an aggregated flamegraph for the organization, built from the
        requested data source (transactions, profiles, functions, or spans).

        Pass `expand=metrics` to include aggregated function metrics in the response.

        Requires profiling to be enabled for the organization.
        """
        if not features.has("organizations:profiling", organization, actor=request.user):
            return Response(status=404)

        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)

        serializer = OrganizationProfilingFlamegraphSerializer(data=request.GET)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        serialized = serializer.validated_data

        sentry_sdk.set_tag("query.dataSource", serialized["dataSource"])
        sentry_sdk.set_attribute("query.dataSource", serialized["dataSource"])

        with handle_query_errors():
            executor = FlamegraphExecutor(
                request=request,
                snuba_params=snuba_params,
                data_source=serialized["dataSource"],
                query=serialized.get("query", ""),
                fingerprint=serialized.get("fingerprint"),
            )
            profile_candidates = executor.get_profile_candidates()

        expand = serialized.get("expand") or []
        if expand:
            if "metrics" in expand:
                profile_candidates["generate_metrics"] = True

        return proxy_profiling_service(
            method="POST",
            path=f"/organizations/{organization.id}/flamegraph",
            json_data=profile_candidates,
        )


CHUNKS_PROJECT_PARAM = OpenApiParameter(
    name="project",
    location="query",
    required=True,
    type=str,
    description="The ID or slug of the project to fetch chunks for. Exactly one project must be specified.",
)


class OrganizationProfilingChunksQuerySerializer(serializers.Serializer):
    profiler_id = serializers.UUIDField(
        format="hex",
        help_text="The continuous-profiler ID to fetch chunks for.",
    )


@extend_schema(tags=["Profiling"])
@cell_silo_endpoint
class OrganizationProfilingChunksEndpoint(OrganizationProfilingBaseEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    @extend_schema(
        operation_id="listOrganizationProfilingChunks",
        summary="Retrieve Profile Chunks for an Organization",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            CHUNKS_PROJECT_PARAM,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            OrganizationProfilingChunksQuerySerializer,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationProfilingChunksResponse", dict[str, Any]
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=ProfilingExamples.PROFILE_CHUNKS,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[None] | Response[ValidationErrorResponse] | HttpResponse:
        """
        Retrieve continuous profiling data for a profiler over a time range.

        Exactly one project must be specified via the `project` query parameter.

        Requires continuous profiling to be enabled for the organization.
        """
        if not features.has("organizations:continuous-profiling", organization, actor=request.user):
            return Response(status=404)

        # We disable the date quantizing here because we need the timestamps to be precise.
        try:
            snuba_params = self.get_snuba_params(request, organization, quantize_date_params=False)
        except NoProjects:
            return Response(status=404)

        project_ids = snuba_params.project_ids
        if project_ids is None or len(project_ids) != 1:
            raise ParseError(detail="one project_id must be specified.")

        serializer = OrganizationProfilingChunksQuerySerializer(data=request.query_params)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        profiler_id = serializer.validated_data["profiler_id"].hex

        chunk_ids = get_chunk_ids(snuba_params, profiler_id, project_ids[0])

        span = traces.get_current_span()
        if span:
            span.set_attribute("profiling.chunks.count", len(chunk_ids))

        # Vroom fails with "no chunks found to merge" when given no chunk IDs, which the UI
        # shows as "Failed to fetch profiles". Log it so we can track how often a span
        # references a profiler ID that has no chunks in the requested window.
        if not chunk_ids:
            sdk_logger.warning(
                "profiling.chunks.no_chunks_found",
                attributes={
                    "organization_id": organization.id,
                    "project_id": project_ids[0],
                    "profiler_id": profiler_id,
                    "start": snuba_params.start_date.isoformat(),
                    "end": snuba_params.end_date.isoformat(),
                    "window_seconds": (
                        snuba_params.end_date - snuba_params.start_date
                    ).total_seconds(),
                },
            )

        return proxy_profiling_service(
            method="POST",
            path=f"/organizations/{organization.id}/projects/{project_ids[0]}/chunks",
            json_data={
                "profiler_id": profiler_id,
                "chunk_ids": chunk_ids,
                "start": str(int(snuba_params.start_date.timestamp() * 1e9)),
                "end": str(int(snuba_params.end_date.timestamp() * 1e9)),
            },
        )


CHUNK_ID_QUERY_PARAM = OpenApiParameter(
    name="chunk_id",
    location="query",
    required=False,
    type=str,
    description=(
        "A specific chunk ID to fetch attachments for. When omitted, attachments "
        "for every chunk in the given time range are returned."
    ),
)


@extend_schema(tags=["Profiling"])
@cell_silo_endpoint
class OrganizationProfilingChunkAttachmentsEndpoint(OrganizationProfilingBaseEndpoint):
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }

    @extend_schema(
        operation_id="listOrganizationProfilingChunkAttachments",
        summary="List Attachments for Profile Chunks",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            CHUNKS_PROJECT_PARAM,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            OrganizationProfilingChunksQuerySerializer,
            CHUNK_ID_QUERY_PARAM,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationProfilingChunkAttachmentsResponse",
                list[ProfileChunkAttachmentSerializerResponse],
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[ValidationErrorResponse] | HttpResponse:
        """
        List attachments (e.g. Perfetto traces) for a profiler's chunks.

        The visible chunks are resolved from the `profiler_id` and time range
        using the same logic as the flamegraph, so the result matches what is
        rendered. Pass `chunk_id` to scope the lookup to a single chunk.
        """
        if not features.has(
            "organizations:continuous-profiling-perfetto", organization, actor=request.user
        ):
            return Response(status=404)

        # We disable date quantizing here because we need the timestamps to be
        # precise enough to resolve the exact chunks in view.
        try:
            snuba_params = self.get_snuba_params(request, organization, quantize_date_params=False)
        except NoProjects:
            return Response(status=404)

        project_ids = snuba_params.project_ids
        if project_ids is None or len(project_ids) != 1:
            raise ParseError(detail="one project_id must be specified.")

        serializer = OrganizationProfilingChunksQuerySerializer(data=request.query_params)
        if not serializer.is_valid():
            return Response(as_validation_errors(serializer), status=400)
        profiler_id = serializer.validated_data["profiler_id"].hex

        chunk_id = request.query_params.get("chunk_id")
        if chunk_id is not None:
            chunk_ids = [chunk_id]
        else:
            with handle_query_errors():
                chunk_ids = get_chunk_ids(snuba_params, profiler_id, project_ids[0])

        queryset = ProfileChunkAttachment.objects.filter(
            project_id=project_ids[0],
            profiler_id=profiler_id,
            chunk_id__in=chunk_ids,
        )

        return self.paginate(
            request=request,
            queryset=queryset,
            order_by="id",
            on_results=lambda results: serialize(
                results, request.user, ProfileChunkAttachmentSerializer()
            ),
            paginator_cls=OffsetPaginator,
        )


@cell_silo_endpoint
class OrganizationProfilingHasChunksEndpoint(OrganizationProfilingBaseEndpoint):
    def get(self, request: Request, organization: Organization) -> HttpResponse:
        if not features.has("organizations:profiling", organization, actor=request.user):
            return Response(status=404)

        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response(status=404)

        with handle_query_errors():
            # We just need to query to see if any chunks exists in that time range.
            query = Query(
                match=Storage(StorageKey.ProfileChunks.value),
                select=[Column("project_id")],
                where=[
                    Condition(Column("project_id"), Op.IN, snuba_params.project_ids),
                    Condition(Column("end_timestamp"), Op.GTE, snuba_params.start),
                    Condition(Column("start_timestamp"), Op.LT, snuba_params.end),
                ],
                limit=Limit(1),
            )

            referrer = Referrer.API_PROFILING_PROFILE_HAS_CHUNKS.value

            request = SnqlRequest(
                dataset=Dataset.Profiles.value,
                app_id="default",
                query=query,
                tenant_ids={
                    "referrer": referrer,
                    "organization_id": organization.id,
                },
            )

            data = raw_snql_query(request, referrer)["data"]

        return Response({"hasChunks": len(data) > 0}, status=200)
