import logging
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, TypedDict, cast

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_protos.snuba.v1.endpoint_trace_item_attributes_pb2 import TraceItemAttributeNamesRequest
from sentry_protos.snuba.v1.endpoint_trace_item_stats_pb2 import (
    AttributeDistribution,
    AttributeDistributionsRequest,
    StatsType,
    TraceItemStatsRequest,
    TraceItemStatsResponse,
)
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, ExtrapolationMode
from sentry_protos.snuba.v1.trace_item_filter_pb2 import TraceItemFilter

from sentry import options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.bases.organization import OrganizationTelemetryPermission
from sentry.api.endpoints.organization_trace_item_attributes import (
    adjust_start_end_window,
    full_retention_window,
)
from sentry.api.endpoints.organization_trace_item_attributes_types import (
    AttributeBucket,
    RankedAttribute,
    RankedAttributesResponse,
)
from sentry.api.utils import handle_query_errors
from sentry.apidocs.constants import (
    RESPONSE_BAD_REQUEST,
    RESPONSE_FORBIDDEN,
    RESPONSE_NOT_FOUND,
    RESPONSE_UNAUTHORIZED,
)
from sentry.apidocs.examples.trace_item_attribute_examples import TraceItemAttributeExamples
from sentry.apidocs.parameters import GlobalParams, OrganizationParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user_id
from sentry.exceptions import InvalidSearchQuery
from sentry.models.organization import Organization
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.spans.attributes import SPANS_STATS_EXCLUDED_ATTRIBUTES
from sentry.search.eap.spans.definitions import SPAN_DEFINITIONS
from sentry.search.eap.types import EAPResponse, SearchResolverConfig, SupportedTraceItemType
from sentry.search.eap.utils import (
    can_expose_attribute,
    get_stats_chunk_count,
    translate_internal_to_public_alias,
)
from sentry.search.events import fields
from sentry.search.events.types import SnubaParams
from sentry.seer.endpoints.compare import compare_distributions
from sentry.seer.signed_seer_api import SeerViewerContext
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.utils import snuba_rpc
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.utils.snuba_rpc import trace_item_stats_rpc

logger = logging.getLogger(__name__)

PARALLELIZATION_FACTOR = 2
STATS_MAX_BUCKETS = 75


@extend_schema(tags=["Explore"])
@cell_silo_endpoint
class OrganizationTraceItemsAttributesRankedEndpoint(OrganizationEventsEndpointBase):
    permission_classes = (OrganizationTelemetryPermission,)
    publish_status = {
        "GET": ApiPublishStatus.PRIVATE,
    }
    owner = ApiOwner.DATA_BROWSING

    @extend_schema(
        operation_id="listOrganizationTraceItemRankedAttributes",
        summary="Rank Span Attributes by Cohort Difference",
        parameters=[
            GlobalParams.ORG_ID_OR_SLUG,
            OrganizationParams.PROJECT,
            GlobalParams.ENVIRONMENT,
            GlobalParams.STATS_PERIOD,
            GlobalParams.START,
            GlobalParams.END,
            OpenApiParameter(
                name="query_1",
                location="query",
                required=False,
                type=str,
                description=(
                    "[Search query](https://docs.sentry.io/concepts/search/) selecting the "
                    "suspect cohort of spans."
                ),
            ),
            OpenApiParameter(
                name="query_2",
                location="query",
                required=False,
                type=str,
                description=(
                    "[Search query](https://docs.sentry.io/concepts/search/) selecting all "
                    "spans to compare against. The baseline cohort is these spans minus the "
                    "suspect cohort. Returns no attributes when equal to `query_1`."
                ),
            ),
            OpenApiParameter(
                name="function",
                location="query",
                required=False,
                type=str,
                description=(
                    "The aggregate the comparison is focused on. Percentile and `avg` "
                    "functions narrow the suspect cohort to spans above or below the "
                    "function's value. `failure_rate` and `failure_count` narrow it to failed "
                    "spans. Defaults to `count(span.duration)`."
                ),
            ),
            OpenApiParameter(
                name="above",
                location="query",
                required=False,
                type=str,
                enum=["0", "1"],
                description=(
                    "Pass `1` to keep suspect spans at or above the function's value, "
                    "otherwise spans at or below it are kept. Only used with percentile and "
                    "`avg` functions."
                ),
            ),
        ],
        responses={
            200: inline_sentry_response_serializer(
                "RankedAttributesResponse", RankedAttributesResponse
            ),
            400: RESPONSE_BAD_REQUEST,
            401: RESPONSE_UNAUTHORIZED,
            403: RESPONSE_FORBIDDEN,
            404: RESPONSE_NOT_FOUND,
        },
        examples=TraceItemAttributeExamples.LIST_RANKED_ATTRIBUTES,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[RankedAttributesResponse]:
        """
        Compare the string attribute distributions of a suspect cohort of spans against a
        baseline cohort, and return the attributes ranked by how much they differ, most
        different first. Use it to find what sets a slow or failing set of spans apart.
        """
        try:
            snuba_params = self.get_snuba_params(request, organization)
        except NoProjects:
            return Response({"rankedAttributes": []})

        function_string = request.GET.get("function", "count(span.duration)")
        above = request.GET.get("above") == "1"
        query_1 = request.GET.get("query_1", "")  # Suspect query
        query_2 = request.GET.get("query_2", "")  # Query for all the spans with the base query

        if query_1 == query_2:
            return Response({"rankedAttributes": []})

        with handle_query_errors():
            distributions_result = query_attribute_distributions(
                snuba_params=snuba_params,
                function_string=function_string,
                above=above,
                query_1=query_1,
                query_2=query_2,
            )

        cohort_2_distribution = distributions_result["cohort_2_distribution"]
        cohort_2_distribution_map = distributions_result["cohort_2_distribution_map"]
        total_baseline = distributions_result["total_cohort_2"]

        cohort_1_distribution = distributions_result["cohort_1_distribution"]
        cohort_1_distribution_map = distributions_result["cohort_1_distribution_map"]
        total_outliers = distributions_result["total_cohort_1"]
        function_value = distributions_result["cohort_1_function_value"]

        ranked_distribution: RankedAttributesResponse = {
            "rankedAttributes": [],
            "rankingInfo": {
                "function": function_string,
                "value": function_value if function_value else "N/A",
                "above": above,
            },
            "cohort1Total": total_outliers,
            "cohort2Total": total_baseline,
        }

        # If baseline is empty or negative, comparison is not meaningful
        if total_baseline <= 0:
            logger.warning("total_baseline is <= 0 (%s). Returning empty response", total_baseline)
            return Response(ranked_distribution)

        # Aggregate filters (e.g. count_unique(user):>100) can drop the suspect total to 0
        # while its distributions are still populated, which Seer can't score.
        if total_outliers <= 0:
            logger.warning("total_outliers is <= 0 (%s). Returning empty response", total_outliers)
            return Response(ranked_distribution)

        logger.info(
            "compare_distributions params: baseline=%s, outliers=%s, total_outliers=%s, total_baseline=%s, config=%s, meta=%s",
            cohort_2_distribution,
            cohort_1_distribution,
            total_outliers,
            total_baseline,
            {"topKAttributes": 75, "topKBuckets": 75},
            {"referrer": Referrer.API_TRACE_EXPLORER_STATS.value},
        )

        viewer_context = SeerViewerContext(
            organization_id=organization.id, user_id=acting_user_id(request.user)
        )
        scored_attrs_rrr = compare_distributions(
            baseline=cast("list[dict[str, Any]]", cohort_2_distribution),
            outliers=cast("list[dict[str, Any]]", cohort_1_distribution),
            total_outliers=total_outliers,
            total_baseline=total_baseline,
            config={
                "topKAttributes": 75,
                "topKBuckets": 75,
            },
            meta={
                "referrer": Referrer.API_TRACE_EXPLORER_STATS.value,
            },
            viewer_context=viewer_context,
        )
        logger.info("scored_attrs_rrr: %s", scored_attrs_rrr)

        rrr_results = scored_attrs_rrr.get("results", [])

        for i, (attr, _) in enumerate(rrr_results):
            public_alias = get_rankable_public_alias(attr)
            if public_alias is None:
                continue

            distribution: RankedAttribute = {
                "attributeName": public_alias,
                "cohort1": cohort_1_distribution_map.get(attr),
                "cohort2": cohort_2_distribution_map.get(attr),
                # TODO(aayush-se): Remove order field once frontend stops using it
                "order": {"rrr": i},
            }
            ranked_distribution["rankedAttributes"].append(distribution)

        return Response(ranked_distribution)


def get_rankable_public_alias(attribute: str) -> str | None:
    """
    Return the public alias that the ranked response shows for an internal span attribute,
    or None when the attribute is never shown and should not be ranked.
    """
    if attribute in SPANS_STATS_EXCLUDED_ATTRIBUTES or not can_expose_attribute(
        attribute, SupportedTraceItemType.SPANS
    ):
        return None

    public_alias, _, _ = translate_internal_to_public_alias(
        attribute, "string", SupportedTraceItemType.SPANS
    )
    if public_alias is None:
        public_alias = attribute

    if public_alias.startswith("tags[") or (
        public_alias.startswith("sentry.") and public_alias != "sentry.normalized_description"
    ):
        return None

    return public_alias


def get_attribute_names_window(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    adjusted_start, adjusted_end = adjust_start_end_window(start, end)
    retention_start, retention_end = full_retention_window(SupportedTraceItemType.SPANS)
    # Snuba expires weekly names buckets a retention period after their Monday, before downsampled spans
    if adjusted_start - timedelta(days=adjusted_start.weekday()) <= retention_start:
        return retention_start, retention_end
    return adjusted_start, adjusted_end


class AttributeDistributionsResponse(TypedDict):
    """
    Response structure for query_attribute_distributions.

    Contains distribution data and total counts for both cohorts.
    `distribution_map` and `distribution` data structures contain the same data points, just in different formats.

    The result of applying the function to cohort 1 is also returned in `cohort_1_function_value`.
    """

    cohort_2_distribution: list[tuple[str, str, float]]  # list of (attribute_name, label, value)
    cohort_2_distribution_map: dict[str, list[AttributeBucket]]
    total_cohort_2: int

    cohort_1_distribution: list[tuple[str, str, float]]  # list of (attribute_name, label, value)
    cohort_1_distribution_map: dict[str, list[AttributeBucket]]
    total_cohort_1: int
    cohort_1_function_value: float | None


def query_attribute_distributions(
    snuba_params: SnubaParams,
    function_string: str,
    above: bool,
    query_1: str,
    query_2: str,
) -> AttributeDistributionsResponse:
    """
    Query for and compute span attribute distributions for outlier (query_1) and baseline (query_2) cohorts.

    Args:
        snuba_params: Snuba query parameters
        function_string: Function to apply (e.g., "count(span.duration)")
        above: Whether to filter above or below the function value
        query_1: Query for outlier cohort (suspect spans)
        query_2: Query for baseline cohort (all other spans)

    Returns:
        AttributeDistributionsResponse with distribution data and total counts for both cohorts
    """
    resolver_config = SearchResolverConfig(
        extrapolation_mode=ExtrapolationMode.EXTRAPOLATION_MODE_NONE
    )

    resolver = SearchResolver(
        params=snuba_params, config=resolver_config, definitions=SPAN_DEFINITIONS
    )

    meta = resolver.resolve_meta(
        referrer=Referrer.API_SPANS_FREQUENCY_STATS_RPC.value,
        sampling_mode=snuba_params.sampling_mode,
    )

    match = fields.is_function(function_string)
    if match is None:
        raise InvalidSearchQuery(f"{function_string} is not a function")

    function_name = match.group("function")
    columns = match.group("columns")
    arguments = fields.parse_arguments(function_name, columns)

    should_segment_suspect_cohort = len(arguments) == 1 and function_name in [
        "avg",
        "p50",
        "p75",
        "p90",
        "p95",
        "p99",
        "p100",
    ]

    function_parameter = arguments[0] if len(arguments) == 1 else None

    # For failure_rate and failure_count, we want the selected cohort to be
    # specifically failed spans. Sentry treats spans with status other than
    # "ok", "cancelled", and "unknown" as failures.
    # The baseline remains all other spans (not filtered to failures) to provide
    # a meaningful comparison with enough data points.
    is_failure_function = function_name in ("failure_rate", "failure_count")
    if is_failure_function:
        failure_filter = "has:span.status !span.status:[ok,cancelled,unknown]"
        query_1 = f"({query_1}) {failure_filter}" if query_1 else failure_filter
        # query_2 (baseline) intentionally not filtered - compare failed spans vs all other spans

    # Only segment on percentile functions
    function_value = None
    if should_segment_suspect_cohort:
        function_result = Spans.run_table_query(
            params=snuba_params,
            query_string=query_1,
            selected_columns=[f"{function_name}({function_parameter})"],
            orderby=None,
            config=resolver_config,
            offset=0,
            limit=1,
            sampling_mode=snuba_params.sampling_mode,
            referrer=Referrer.API_SPAN_SAMPLE_GET_SPAN_DATA.value,
        )
        function_value = (
            function_result["data"][0][f"{function_name}({function_parameter})"]
            if function_result["data"]
            else None
        )
        if function_value is not None:
            query_1 = (
                f"({query_1}) AND {function_parameter}:>={function_value}"
                if above
                else f"({query_1}) AND {function_parameter}:<={function_value}"
            )

    with handle_query_errors():
        cohort_1, _, _ = resolver.resolve_query(query_1)
        cohort_2, _, _ = resolver.resolve_query(query_2)

    # Fetch attribute names for parallelization
    adjusted_start_date, adjusted_end_date = get_attribute_names_window(
        snuba_params.start_date, snuba_params.end_date
    )
    attrs_snuba_params = snuba_params.copy()
    attrs_snuba_params.start = adjusted_start_date
    attrs_snuba_params.end = adjusted_end_date
    attrs_resolver = SearchResolver(
        params=attrs_snuba_params, config=resolver_config, definitions=SPAN_DEFINITIONS
    )
    attrs_meta = attrs_resolver.resolve_meta(referrer=Referrer.API_SPANS_FREQUENCY_STATS_RPC.value)
    attrs_meta.trace_item_type = TraceItemType.TRACE_ITEM_TYPE_SPAN

    attr_type = AttributeKey.Type.TYPE_STRING
    max_attributes = options.get("explore.trace-items.keys.max")

    with handle_query_errors():
        attrs_request = TraceItemAttributeNamesRequest(
            meta=attrs_meta,
            limit=max_attributes,
            type=attr_type,
        )
        attrs_response = snuba_rpc.attribute_names_rpc(attrs_request)

    # Attributes the response would drop are filtered before querying, so they don't cost
    # stats queries or take top-K slots in the comparison.
    rankable_attribute_names = [
        attr_proto.name
        for attr_proto in attrs_response.attributes
        if get_rankable_public_alias(attr_proto.name) is not None
    ]

    chunk_count = get_stats_chunk_count(
        len(rankable_attribute_names), PARALLELIZATION_FACTOR, max_buckets=STATS_MAX_BUCKETS
    )
    chunked_attributes: defaultdict[int, list[AttributeKey]] = defaultdict(list)
    for i, attribute_name in enumerate(rankable_attribute_names):
        chunked_attributes[i % chunk_count].append(
            AttributeKey(name=attribute_name, type=AttributeKey.TYPE_STRING)
        )

    def run_stats_request_with_error_handling(
        filter: TraceItemFilter | None, attributes: list[AttributeKey]
    ) -> TraceItemStatsResponse:
        with handle_query_errors():
            request = TraceItemStatsRequest(
                filter=filter,
                meta=meta,
                stats_types=[
                    StatsType(
                        attribute_distributions=AttributeDistributionsRequest(
                            max_buckets=STATS_MAX_BUCKETS,
                            attributes=attributes,
                        )
                    )
                ],
            )
            return trace_item_stats_rpc(request)

    def run_table_query_with_error_handling(query_string: str) -> EAPResponse:
        with handle_query_errors():
            return Spans.run_table_query(
                params=snuba_params,
                query_string=query_string,
                selected_columns=["count(span.duration)"],
                orderby=None,
                config=resolver_config,
                offset=0,
                limit=1,
                sampling_mode=snuba_params.sampling_mode,
                referrer=Referrer.API_SPAN_SAMPLE_GET_SPAN_DATA.value,
            )

    with ContextPropagatingThreadPoolExecutor(
        thread_name_prefix=__name__,
        max_workers=chunk_count * 2 + 2,  # 2 cohorts * chunks + 2 totals queries
    ) as query_thread_pool:
        cohort_1_futures = [
            query_thread_pool.submit(run_stats_request_with_error_handling, cohort_1, attributes)
            for attributes in chunked_attributes.values()
        ]
        cohort_2_futures = [
            query_thread_pool.submit(run_stats_request_with_error_handling, cohort_2, attributes)
            for attributes in chunked_attributes.values()
        ]

        totals_1_future = query_thread_pool.submit(run_table_query_with_error_handling, query_1)
        totals_2_future = query_thread_pool.submit(run_table_query_with_error_handling, query_2)

        # Merge cohort 1 results
        cohort_1_data: list[AttributeDistribution] = []
        for future in cohort_1_futures:
            result = future.result()
            if result.results:
                cohort_1_data.extend(result.results[0].attribute_distributions.attributes)

        # Merge cohort 2 results
        cohort_2_data: list[AttributeDistribution] = []
        for future in cohort_2_futures:
            result = future.result()
            if result.results:
                cohort_2_data.extend(result.results[0].attribute_distributions.attributes)

        totals_1_result = totals_1_future.result()
        totals_2_result = totals_2_future.result()

    cohort_1_distribution: list[tuple[str, str, float]] = []
    cohort_1_distribution_map: defaultdict[str, list[AttributeBucket]] = defaultdict(list)

    cohort_2_distribution: list[tuple[str, str, float]] = []
    cohort_2_distribution_map: defaultdict[str, list[AttributeBucket]] = defaultdict(list)
    processed_cohort_2_buckets = set()

    for attribute in cohort_2_data:
        for bucket in attribute.buckets:
            cohort_2_distribution_map[attribute.attribute_name].append(
                {"label": bucket.label, "value": bucket.value}
            )

    for attribute in cohort_1_data:
        for bucket in attribute.buckets:
            cohort_1_distribution.append((attribute.attribute_name, bucket.label, bucket.value))
            cohort_1_distribution_map[attribute.attribute_name].append(
                {"label": bucket.label, "value": bucket.value}
            )

            # Calculate the baseline value for the suspect cohort
            # If a value exists in the suspect, but not the baseline we should clip the value to 0
            for cohort_2_bucket in cohort_2_distribution_map[attribute.attribute_name]:
                if cohort_2_bucket["label"] == bucket.label:
                    baseline_value = max(0, cohort_2_bucket["value"] - bucket.value)
                    cohort_2_bucket["value"] = baseline_value
                    cohort_2_distribution.append(
                        (attribute.attribute_name, bucket.label, baseline_value)
                    )
                    processed_cohort_2_buckets.add((attribute.attribute_name, bucket.label))
                    break

    # Add remaining cohort_2 buckets that weren't in cohort_1 (exist only in baseline)
    cohort_2_distribution.extend(
        [
            (attribute_name, bucket["label"], bucket["value"])
            for attribute_name, buckets in cohort_2_distribution_map.items()
            for bucket in buckets
            if (attribute_name, bucket["label"]) not in processed_cohort_2_buckets
        ]
    )

    total_outliers = (
        int(totals_1_result["data"][0]["count(span.duration)"])
        if totals_1_result.get("data")
        else 0
    )
    total_spans = (
        int(totals_2_result["data"][0]["count(span.duration)"])
        if totals_2_result.get("data")
        else 0
    )
    total_baseline = total_spans - total_outliers

    return AttributeDistributionsResponse(
        cohort_2_distribution=cohort_2_distribution,
        cohort_2_distribution_map=cohort_2_distribution_map,
        total_cohort_2=total_baseline,
        cohort_1_distribution=cohort_1_distribution,
        cohort_1_distribution_map=cohort_1_distribution_map,
        total_cohort_1=total_outliers,
        cohort_1_function_value=function_value,
    )
