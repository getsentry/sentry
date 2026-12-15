import functools
import logging
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from datetime import datetime, timedelta
from types import ModuleType
from typing import Any

import sentry_sdk
from django.db import connections
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import traces

from sentry import features, options, quotas
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.bases.organization import OrganizationTelemetryPermission
from sentry.api.bases.organization_events import (
    LEGACY_DATASETS_BROWNOUT_KEY,
    LEGACY_DATASETS_DEPRECATION_DATE,
    LEGACY_DATASETS_GONE_MESSAGE,
    LEGACY_DATASETS_GONE_RESPONSE,
    legacy_dataset_metric_attributes,
    requests_legacy_dataset,
)
from sentry.api.endpoints.organization_events_stats import SENTRY_BACKEND_REFERRERS
from sentry.api.endpoints.timeseries import (
    EMPTY_STATS_RESPONSE,
    INGESTION_DELAY,
    BucketBoundaries,
    Row,
    SeriesMeta,
    StatsMeta,
    StatsResponse,
    TimeSeries,
)
from sentry.api.helpers.deprecation import deprecated
from sentry.api.helpers.ingestion_delay import (
    get_ingestion_delay_status,
    serialize_ingestion_status,
)
from sentry.api.helpers.timeseries_cache import (
    DASHBOARD_TIMESERIES_REFERRER_PREFIX,
    REJECTED_ROUTING_HINT_MESSAGE,
    TimeseriesCache,
    drop_cached_series,
    is_dashboard_chart_referrer,
    read_timeseries_cache,
    read_top_events_cache,
    store_complete_through,
    update_result_with_cache,
    update_top_events_result_with_cache,
)
from sentry.api.helpers.timeseries_transformations import Transformation, get_transformations
from sentry.api.utils import handle_query_errors
from sentry.apidocs import constants as api_constants
from sentry.apidocs.examples.discover_performance_examples import DiscoverAndPerformanceExamples
from sentry.apidocs.parameters import GlobalParams, OrganizationParams, VisibilityParams
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.constants import MAX_TOP_EVENTS
from sentry.discover.arithmetic import is_equation
from sentry.explore.models import ExploreSavedFormula, ExploreSavedQueryDataset
from sentry.ingestion_delay.status import IngestionDelayStatus
from sentry.models.organization import Organization
from sentry.ratelimits.config import RateLimitConfig
from sentry.search.eap.preprod_size.config import PreprodSizeSearchResolverConfig
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.trace_metrics.config import (
    TraceMetricsSearchResolverConfig,
    get_trace_metric_from_request,
)
from sentry.search.eap.types import AdditionalQueries, SearchResolverConfig
from sentry.search.events import fields
from sentry.search.events.types import SnubaParams
from sentry.snuba import (
    discover,
    errors,
    functions,
    transactions,
)
from sentry.snuba.enrichment_attributes_rpc import EnrichmentAttributes
from sentry.snuba.ourlogs import OurLogs
from sentry.snuba.preprod_size import PreprodSize
from sentry.snuba.query_sources import QuerySource
from sentry.snuba.referrer import Referrer, resolve_client_referrer
from sentry.snuba.rpc_dataset_common import RPCBase
from sentry.snuba.spans_rpc import Spans
from sentry.snuba.trace_metrics import TraceMetrics
from sentry.snuba.uptime_results import UptimeResults
from sentry.snuba.utils import DATASET_LABELS, RPC_DATASETS
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils import json
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.utils.sdk import sdk_logger
from sentry.utils.snuba import SnubaTSResult
from sentry.utils.snuba_rpc import SnubaRPCBadRequest

TOP_EVENTS_DATASETS = {
    discover,
    EnrichmentAttributes,
    functions,
    Spans,
    OurLogs,
    PreprodSize,
    TraceMetrics,
    errors,
    transactions,
}
DATASET_TO_FORMULA_DATASET = {
    Spans: ExploreSavedQueryDataset.SPANS,
    OurLogs: ExploreSavedQueryDataset.OURLOGS,
    TraceMetrics: ExploreSavedQueryDataset.METRICS,
}

logger = logging.getLogger(__name__)


def record_dashboard_timeseries_result_size(
    referrer: str,
    dataset_label: str,
    result: SnubaTSResult,
) -> None:
    """Record the JSON size of a dashboard timeseries result's rows.

    The serialized HTTP body adds meta and confidence fields that are not part
    of this payload.
    """
    try:
        if not is_dashboard_chart_referrer(referrer):
            return
        sentry_sdk.metrics.distribution(
            "events.timeseries.dashboard_widget.result_bytes",
            len(json.dumps(result.data["data"]).encode()),
            unit="byte",
            attributes={
                "dataset": dataset_label,
                "widget": referrer.removeprefix(DASHBOARD_TIMESERIES_REFERRER_PREFIX).split(".", 1)[
                    0
                ],
            },
        )
    except Exception:
        logger.exception("events.timeseries.dashboard_widget.result_bytes")


INGESTION_DELAY_TIMEOUT = 1.0  # p99 returns in less than 1 second
# Windows that ended longer ago than this have finished ingesting, so the lookup is skipped.
INGESTION_DELAY_MAX_WINDOW_AGE = timedelta(hours=24)


def _window_needs_ingestion_delay(snuba_params: SnubaParams) -> bool:
    if not options.get("ingestion-delay.skip-for-past-windows"):
        return True
    end = snuba_params.end_date
    return end >= timezone.now() - INGESTION_DELAY_MAX_WINDOW_AGE


def _get_ingestion_delay_status_in_thread(
    dataset: type[RPCBase], snuba_params: SnubaParams
) -> IngestionDelayStatus | None:
    with sentry_sdk.new_scope():
        try:
            return get_ingestion_delay_status(dataset, snuba_params)
        finally:
            connections.close_all()


def _wait_for_ingestion_delay_status(
    ingestion_delay_future: Future[IngestionDelayStatus | None],
) -> IngestionDelayStatus | None:
    """Wait for the background ingestion delay lookup. It is non-critical, so failures return None."""
    try:
        return ingestion_delay_future.result(timeout=INGESTION_DELAY_TIMEOUT)
    except Exception:
        logger.warning("Failed to fetch ingestion delay status", exc_info=True)
        return None


def null_zero(value: float) -> float | None:
    if value == 0:
        return None
    else:
        return value


@extend_schema(tags=["Explore"])
@cell_silo_endpoint
class OrganizationEventsTimeseriesEndpoint(OrganizationEventsEndpointBase):
    permission_classes = (OrganizationTelemetryPermission,)
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }

    enforce_rate_limit = True

    rate_limits = RateLimitConfig(
        limit_overrides={
            "GET": {
                RateLimitCategory.IP: RateLimit(limit=30, window=1, concurrent_limit=15),
                RateLimitCategory.USER: RateLimit(limit=30, window=1, concurrent_limit=15),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=30, window=1, concurrent_limit=15),
            }
        }
    )

    def get_request_querysource(self, request: Request, referrer: str) -> QuerySource:
        if referrer in SENTRY_BACKEND_REFERRERS:
            return QuerySource.SENTRY_BACKEND
        else:
            return self.get_request_source(request)

    def get_top_events(self, request: Request) -> int:
        if "topEvents" in request.GET:
            try:
                top_events = int(request.GET.get("topEvents", 0))
            except ValueError:
                raise ParseError(detail="topEvents must be an integer")
            if top_events > MAX_TOP_EVENTS:
                raise ParseError(detail=f"Can only get up to {MAX_TOP_EVENTS} top events")
            elif top_events <= 0:
                raise ParseError(detail="topEvents needs to be at least 1")

            return top_events
        else:
            return 0

    def get_comparison_delta(self, request: Request) -> timedelta | None:
        if "comparisonDelta" in request.GET:
            try:
                return timedelta(seconds=int(request.GET["comparisonDelta"]))
            except ValueError:
                raise ParseError(detail="comparisonDelta must be an integer")
        else:
            return None

    @extend_schema(
        operation_id="listOrganizationEventsTimeseries",
        summary="Query Explore Events in Timeseries Format",
        parameters=[
            GlobalParams.END,
            GlobalParams.ENVIRONMENT,
            GlobalParams.ORG_ID_OR_SLUG,
            OrganizationParams.PROJECT,
            GlobalParams.START,
            GlobalParams.STATS_PERIOD,
            VisibilityParams.TOP_EVENTS,
            VisibilityParams.COMPARISON_DELTA,
            VisibilityParams.DATASET,
            VisibilityParams.INTERVAL,
            VisibilityParams.SORT,
            VisibilityParams.GROUP_BY,
            VisibilityParams.Y_AXIS,
            VisibilityParams.TRANSFORMATIONS,
            VisibilityParams.EXPLORE_QUERY,
            VisibilityParams.SPAN_QUERY,
            VisibilityParams.LOG_QUERY,
            VisibilityParams.METRIC_QUERY,
            VisibilityParams.DISABLE_AGGREGATE_EXTRAPOLATION,
            VisibilityParams.PREVENT_METRIC_AGGREGATES,
            VisibilityParams.EXCLUDE_OTHER,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationEventsTimeseriesResponse", StatsResponse
            ),
            400: OpenApiResponse(description="Invalid Query"),
            404: api_constants.RESPONSE_NOT_FOUND,
            410: LEGACY_DATASETS_GONE_RESPONSE,
        },
        examples=DiscoverAndPerformanceExamples.QUERY_TIMESERIES,
    )
    @deprecated(
        LEGACY_DATASETS_DEPRECATION_DATE,
        key=LEGACY_DATASETS_BROWNOUT_KEY,
        applies_to=requests_legacy_dataset,
        gone_message=LEGACY_DATASETS_GONE_MESSAGE,
        metric_attributes=legacy_dataset_metric_attributes,
    )
    def get(self, request: Request, organization: Organization) -> Response[StatsResponse]:
        """
        Retrieves explore data for a given organization as a timeseries.

        This endpoint can return timeseries for either 1 or many axis, and results grouped to the top events depending
        on the parameters passed

        Explicitly requested transformations return HTTP 400 with a `detail` message when the
        interpolation and smoothing feature is disabled or the dataset cannot execute them.
        Timeseries queries are not supported for the uptime results dataset.
        Queries cannot combine `topEvents` with `comparisonDelta`.

        **Note**: For queries extending past `30d`, spanning billions of rows, or running on projects with low
        sample rates, the aggregation `yAxis=count_unique()` and filters on high-cardinality
        fields (such as `query=user.id:bc`) will not return accurate results. Use these queries for rough
        estimation only.
        """
        with traces.start_span(
            name="filter_params",
            attributes={
                "sentry.op": "discover.endpoint",
                "organization": repr(organization),
            },
        ):
            top_events = self.get_top_events(request)
            comparison_delta = self.get_comparison_delta(request)
            transformations = get_transformations(request)
            dataset = self.get_dataset(request, organization)
            if dataset == UptimeResults:
                raise ParseError(
                    detail="Timeseries queries are not supported for dataset uptime_results"
                )
            if top_events > 0 and comparison_delta is not None:
                raise ParseError(detail="comparisonDelta is not supported with topEvents")

            if transformations and not features.has(
                "organizations:explore-interpolation-and-smoothing",
                organization,
                actor=request.user,
            ):
                raise ParseError(
                    detail="Timeseries transformations are not enabled for this organization"
                )

            if transformations and dataset not in RPC_DATASETS:
                raise ParseError(
                    detail="Timeseries transformations are not supported for dataset "
                    f"{request.GET.get('dataset', 'discover')}"
                )
            # Add more here until top events is supported on all the datasets
            if top_events > 0:
                if dataset not in TOP_EVENTS_DATASETS:
                    raise ParseError(detail=f"{dataset} doesn't support topEvents yet")

            use_rpc = dataset in RPC_DATASETS

            try:
                snuba_params = self.get_snuba_params(
                    request,
                    organization,
                )
            except NoProjects:
                return Response(EMPTY_STATS_RESPONSE, status=200)
            additional_queries = self.get_additional_queries(request)

        with handle_query_errors():
            self.validate_comparison_delta(comparison_delta, snuba_params, organization)
            rollup = self.get_rollup(request, snuba_params, top_events, use_rpc)
            snuba_params.granularity_secs = rollup
            query_range = (snuba_params.start_date, snuba_params.end_date)
            axes = request.GET.getlist("yAxis", ["count()"])
            for axis in axes:
                if not (is_equation(axis) or fields.is_function(axis)):
                    raise ParseError(
                        detail=f"Invalid yAxis '{axis}': expected a function or equation"
                    )
            include_measured_ingestion_delay_metadata = features.has(
                "organizations:measured-ingestion-delay-metadata",
                organization,
                actor=request.user,
            )
            # Only the EAP RPC datasets allow measured ingestion delay metadata.
            pool = ContextPropagatingThreadPoolExecutor(max_workers=1)
            try:
                ingestion_delay_future = (
                    pool.submit(_get_ingestion_delay_status_in_thread, dataset, snuba_params)
                    if include_measured_ingestion_delay_metadata
                    and isinstance(dataset, type)
                    and issubclass(dataset, RPCBase)
                    and _window_needs_ingestion_delay(snuba_params)
                    else None
                )
                # Memoized so the cache write and the response share one wait and one answer,
                # even when the lookup times out.
                wait_for_ingestion_delay = (
                    functools.cache(
                        functools.partial(_wait_for_ingestion_delay_status, ingestion_delay_future)
                    )
                    if ingestion_delay_future is not None
                    else None
                )
                events_stats = self.get_event_stats(
                    request,
                    organization,
                    top_events,
                    dataset,
                    axes,
                    request.GET.get("query", ""),
                    snuba_params,
                    rollup,
                    comparison_delta,
                    additional_queries,
                    transformations,
                    wait_for_ingestion_delay,
                )
                ingestion_delay_status = (
                    wait_for_ingestion_delay() if wait_for_ingestion_delay is not None else None
                )
            finally:
                pool.shutdown(wait=False)
            return Response(
                self.serialize_stats_data(
                    events_stats,
                    axes,
                    snuba_params,
                    rollup,
                    dataset,
                    organization,
                    query_range,
                    ingestion_delay_status,
                ),
                status=200,
            )

    def get_rpc_config(
        self, dataset: Any, request: Request, organization: Organization
    ) -> SearchResolverConfig | None:
        """The resolver config for an RPC dataset, or None for any other dataset."""
        if dataset not in RPC_DATASETS:
            return None

        extrapolation_mode = self.get_extrapolation_mode(request)
        disable_aggregate_extrapolation = (
            request.GET.get("disableAggregateExtrapolation", "0") == "1"
        )
        disable_array_attributes = not features.has(
            "organizations:trace-item-details-array-fields",
            organization,
            actor=request.user,
        )

        if dataset in DATASET_TO_FORMULA_DATASET and features.has(
            "organizations:explore-saved-formulas", organization, actor=request.user
        ):
            saved_formulas = {
                formula.name: formula
                for formula in ExploreSavedFormula.objects.filter(
                    organization=organization,
                    dataset=DATASET_TO_FORMULA_DATASET[dataset],
                    prebuilt_deleted=False,
                ).prefetch_related("variables")
            }
        else:
            saved_formulas = None

        if dataset == TraceMetrics:
            # tracemetrics uses aggregate conditions
            return TraceMetricsSearchResolverConfig(
                metric=get_trace_metric_from_request(request),
                auto_fields=False,
                use_aggregate_conditions=True,
                disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                extrapolation_mode=extrapolation_mode,
                disable_array_attributes=disable_array_attributes,
                saved_formulas=saved_formulas,
                otlp_histograms=features.has(
                    "organizations:tracemetrics-otlp-histograms", organization, actor=request.user
                ),
            )
        elif dataset == PreprodSize:
            return PreprodSizeSearchResolverConfig(
                auto_fields=False,
                use_aggregate_conditions=True,
                disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                extrapolation_mode=extrapolation_mode,
                disable_array_attributes=disable_array_attributes,
                # A bucket without a build has no size. A zero would read as an
                # app that shrank to nothing between builds.
                zerofill_timeseries=False,
            )
        else:
            return SearchResolverConfig(
                auto_fields=False,
                use_aggregate_conditions=True,
                disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                extrapolation_mode=extrapolation_mode,
                disable_array_attributes=disable_array_attributes,
                disable_deprecated_functions=(
                    dataset == Spans
                    and features.has(
                        "organizations:explore-disable-deprecated-if-functions",
                        organization,
                        actor=request.user,
                    )
                ),
                saved_formulas=saved_formulas if dataset in [Spans, OurLogs] else None,
            )

    def get_top_events_series(
        self,
        *,
        request: Request,
        organization: Organization,
        top_events: int,
        dataset: Any,
        query_columns: list[str],
        query: str,
        snuba_params: SnubaParams,
        rollup: int,
        additional_queries: AdditionalQueries,
        rpc_config: SearchResolverConfig | None,
        transformations: Mapping[int, Sequence[Transformation]] | None,
        wait_for_ingestion_delay: Callable[[], IngestionDelayStatus | None] | None,
        referrer: str,
        query_source: QuerySource,
        include_other: bool,
        loaded_cache: TimeseriesCache,
    ) -> SnubaTSResult | dict[str, SnubaTSResult]:
        raw_groupby = self.get_field_list(organization, request, param_name="groupBy")
        raw_orderby = self.get_orderby(request)
        groupby_equations = self.get_equation_list(organization, request, param_name="groupBy")
        if len(raw_groupby) == 0:
            raise ParseError("groupBy is a required parameter when doing topEvents")
        if "timestamp" in raw_groupby:
            raise ParseError("Cannot group by timestamp")
        if raw_orderby:
            if "timestamp" in [col.strip("-") for col in raw_orderby]:
                raise ParseError("Cannot order by timestamp")
        if rpc_config is not None:
            top_events_data = dataset.run_top_events_table_query(
                params=snuba_params,
                query_string=query,
                y_axes=query_columns,
                raw_groupby=raw_groupby,
                orderby=raw_orderby,
                limit=top_events,
                referrer=referrer,
                config=rpc_config,
                sampling_mode=snuba_params.sampling_mode,
                equations=groupby_equations,
                additional_queries=additional_queries,
            )
            series_caches, filter_start = read_top_events_cache(
                loaded_cache,
                top_events_data,
                raw_groupby,
                include_other,
                snuba_params,
                rollup,
            )
            top_events_result = dataset.run_top_events_timeseries_query(
                params=snuba_params,
                query_string=query,
                y_axes=query_columns,
                raw_groupby=raw_groupby,
                orderby=raw_orderby,
                limit=top_events,
                include_other=include_other,
                referrer=referrer,
                config=rpc_config,
                sampling_mode=snuba_params.sampling_mode,
                equations=groupby_equations,
                additional_queries=additional_queries,
                transformations=transformations,
                top_events=top_events_data,
                timeseries_start=filter_start,
            )
            top_events_result = update_top_events_result_with_cache(
                series_caches, top_events_result, snuba_params, query_columns, rpc_config
            )
            store_complete_through(series_caches.values(), wait_for_ingestion_delay)
            return top_events_result
        else:
            return dataset.top_events_timeseries(
                timeseries_columns=query_columns,
                selected_columns=raw_groupby,
                equations=self.get_equation_list(organization, request),
                user_query=query,
                snuba_params=snuba_params,
                orderby=raw_orderby,
                rollup=rollup,
                limit=top_events,
                organization=organization,
                referrer=referrer + ".find-topn",
                allow_empty=False,
                zerofill_results=True,
                include_other=include_other,
                query_source=query_source,
                transform_alias_to_input_format=True,
            )

    def get_single_series(
        self,
        *,
        dataset: Any,
        query_columns: list[str],
        query: str,
        snuba_params: SnubaParams,
        rollup: int,
        comparison_delta: timedelta | None,
        additional_queries: AdditionalQueries,
        rpc_config: SearchResolverConfig | None,
        transformations: Mapping[int, Sequence[Transformation]] | None,
        wait_for_ingestion_delay: Callable[[], IngestionDelayStatus | None] | None,
        referrer: str,
        query_source: QuerySource,
        dataset_label: str,
        loaded_cache: TimeseriesCache,
        search_resolver: SearchResolver | None,
    ) -> SnubaTSResult:
        if rpc_config is not None:
            query_params = snuba_params
            if (
                loaded_cache.candidate
                and loaded_cache.filter_start is not None
                and search_resolver is not None
            ):
                query_params = dataset.refresh_params(
                    snuba_params, search_resolver, loaded_cache.filter_start
                )
                # Build a new resolver with the smaller window.
                search_resolver = None

            def run_query(
                params: SnubaParams, resolver: SearchResolver | None, routing_hint: str | None
            ) -> SnubaTSResult:
                return dataset.run_timeseries_query(
                    params=params,
                    query_string=query,
                    y_axes=query_columns,
                    referrer=referrer,
                    config=rpc_config,
                    sampling_mode=snuba_params.sampling_mode,
                    comparison_delta=comparison_delta,
                    additional_queries=additional_queries,
                    transformations=transformations,
                    search_resolver=resolver,
                    routing_hint=routing_hint,
                )

            try:
                result = run_query(query_params, search_resolver, loaded_cache.routing_hint)
            except SnubaRPCBadRequest as error:
                if loaded_cache.routing_hint is None or REJECTED_ROUTING_HINT_MESSAGE not in str(
                    error
                ):
                    raise
                # The stored series came from a tier Snuba no longer accepts, so start over.
                loaded_cache = drop_cached_series(loaded_cache)
                result = run_query(snuba_params, None, None)
            update_result_with_cache(loaded_cache, result, snuba_params)
            store_complete_through([loaded_cache], wait_for_ingestion_delay)
            record_dashboard_timeseries_result_size(referrer, dataset_label, result)
            return result
        else:
            return dataset.timeseries_query(
                selected_columns=query_columns,
                query=query,
                snuba_params=snuba_params,
                rollup=rollup,
                referrer=referrer,
                zerofill_results=True,
                comparison_delta=comparison_delta,
                query_source=query_source,
                transform_alias_to_input_format=True,
            )

    def get_event_stats(
        self,
        request: Request,
        organization: Organization,
        top_events: int,
        dataset: Any,
        query_columns: list[str],
        query: str,
        snuba_params: SnubaParams,
        rollup: int,
        comparison_delta: timedelta | None,
        additional_queries: AdditionalQueries,
        transformations: Mapping[int, Sequence[Transformation]] | None = None,
        wait_for_ingestion_delay: Callable[[], IngestionDelayStatus | None] | None = None,
    ) -> SnubaTSResult | dict[str, SnubaTSResult]:
        include_other = request.GET.get("excludeOther") != "1"
        referrer = request.GET.get("referrer")
        sentry_sdk.set_attribute("query.raw_referrer", referrer or "")
        # Force the referrer to "api.auth-token.events" for events requests authorized through a bearer token
        if request.auth:
            referrer = Referrer.API_AUTH_TOKEN_EVENTS.value
        else:
            referrer = resolve_client_referrer(referrer, Referrer.API_ORGANIZATION_EVENTS.value)
        dataset_label = DATASET_LABELS.get(dataset, "unknown")

        sentry_sdk.set_tag("query.referrer", referrer)
        sentry_sdk.set_attribute("query.referrer", referrer)

        query_source = self.get_request_querysource(request, referrer)
        sentry_sdk.set_tag("query.query_source", query_source.value)
        sentry_sdk.set_attribute("query.query_source", query_source.value)

        # We are going to start ratcheting usage of this endpoint for legacy
        # datasets. For now, log all external usage but still permit the
        # request. Logging allowlisted (unblocked) orgs too lets us see who
        # still relies on these datasets before shrinking the allowlist.
        is_external_api_request = request.auth and referrer == Referrer.API_AUTH_TOKEN_EVENTS
        is_legacy_dataset = dataset in {transactions, discover}
        is_blocked = features.has(
            "organizations:events-endpoint-transactions-discover-blocked",
            organization,
            actor=request.user,
        )
        if is_external_api_request and is_legacy_dataset:
            sdk_logger.warning(
                "events endpoint called with legacy dataset",
                attributes={
                    "org_id": organization.id,
                    "org_slug": organization.slug,
                    "is_blocked": is_blocked,
                    "effective_dataset": DATASET_LABELS.get(dataset, ""),
                    "requested_dataset": request.GET.get("dataset", ""),
                    "endpoint_name": "organization-events-timeseries",
                },
            )
        if transformations:
            cache_disabled_reason: str | None = "transformations"
        elif not features.has(
            "organizations:explore-incremental-timeseries",
            organization,
            actor=request.user,
        ):
            cache_disabled_reason = "flag_off"
        elif request.GET.get("skipCache") == "1":
            cache_disabled_reason = "skip_cache"
        else:
            cache_disabled_reason = None
        loaded_cache = read_timeseries_cache(
            disabled_reason=cache_disabled_reason,
            request=request,
            dataset=dataset,
            rollup=rollup,
            top_events=top_events,
            comparison_delta=comparison_delta,
            snuba_params=snuba_params,
            additional_queries=additional_queries,
        )
        rpc_config = self.get_rpc_config(dataset, request, organization)
        search_resolver = None
        if loaded_cache.candidate and rpc_config is not None:
            # update_timestamps rounds start and end on the params it is given.
            params = snuba_params.copy()
            search_resolver = dataset.get_resolver(params, rpc_config)
            _, _, _, externally_scoped = dataset.get_timeseries_query(
                search_resolver=search_resolver,
                params=params,
                query_string=query,
                y_axes=query_columns,
                groupby=[],
                referrer=referrer,
                sampling_mode=snuba_params.sampling_mode,
                additional_queries=additional_queries,
            )
            if externally_scoped:
                loaded_cache.candidate = False
                # read_timeseries_cache already recorded a hit or miss for the shared cache.
                sentry_sdk.set_attribute("query.cache.hit", "false")
                sentry_sdk.set_attribute("query.cache.invalid_reason", "externally_scoped")
                sentry_sdk.set_attribute("query.cache.truncated", "None")

        if top_events > 0:
            return self.get_top_events_series(
                request=request,
                organization=organization,
                top_events=top_events,
                dataset=dataset,
                query_columns=query_columns,
                query=query,
                snuba_params=snuba_params,
                rollup=rollup,
                additional_queries=additional_queries,
                rpc_config=rpc_config,
                transformations=transformations,
                wait_for_ingestion_delay=wait_for_ingestion_delay,
                referrer=referrer,
                query_source=query_source,
                include_other=include_other,
                loaded_cache=loaded_cache,
            )
        else:
            return self.get_single_series(
                dataset=dataset,
                query_columns=query_columns,
                query=query,
                snuba_params=snuba_params,
                rollup=rollup,
                comparison_delta=comparison_delta,
                additional_queries=additional_queries,
                rpc_config=rpc_config,
                transformations=transformations,
                wait_for_ingestion_delay=wait_for_ingestion_delay,
                referrer=referrer,
                query_source=query_source,
                dataset_label=dataset_label,
                loaded_cache=loaded_cache,
                search_resolver=search_resolver,
            )

    def serialize_stats_data(
        self,
        result: SnubaTSResult | dict[str, SnubaTSResult],
        axes: list[str],
        snuba_params: SnubaParams,
        rollup: int,
        dataset: ModuleType,
        organization: Organization,
        query_range: tuple[datetime, datetime],
        ingestion_delay_status: IngestionDelayStatus | None = None,
    ) -> StatsResponse:
        # We need the current timestamp for the Ingestion Delay incomplete reason
        now = datetime.now().timestamp()
        complete_through = now - INGESTION_DELAY
        stats_meta = StatsMeta(
            dataset=DATASET_LABELS[dataset],
            start=snuba_params.start_date.timestamp() * 1000,
            end=snuba_params.end_date.timestamp() * 1000,
        )
        if snuba_params.debug:
            debug_info = None
            if isinstance(result, SnubaTSResult) and "debug_info" in result.data["meta"]:
                debug_info = result.data["meta"]["debug_info"]
            elif isinstance(result, dict):
                debug_info = {}
                for key, keyed_result in result.items():
                    if "debug_info" in keyed_result.data["meta"]:
                        debug_info[key] = keyed_result.data["meta"]["debug_info"]
            # ignore typing here cause we don't want the openapi docs to include debug_info
            stats_meta["debug_info"] = debug_info  #  type: ignore[typeddict-unknown-key]
        if isinstance(result, SnubaTSResult) and "is_cached" in result.data:
            stats_meta["isCached"] = bool(result.data["is_cached"])
        elif isinstance(result, dict) and any(
            "is_cached" in series.data for series in result.values()
        ):
            # Top events series share a query so they should be cached together
            stats_meta["isCached"] = all(
                series.data.get("is_cached", False) for series in result.values()
            )
        if ingestion_delay_status is not None:
            stats_meta["ingestion"] = serialize_ingestion_status(ingestion_delay_status)
            if ingestion_delay_status.complete_through is not None:
                complete_through = ingestion_delay_status.complete_through.timestamp()

        retention_days = quotas.backend.get_event_retention(organization=organization)
        boundaries = BucketBoundaries(
            now=now,
            complete_through=complete_through,
            retention_start=now - timedelta(days=retention_days).total_seconds()
            if retention_days
            else None,
            query_start=query_range[0].timestamp(),
            query_end=query_range[1].timestamp(),
        )

        response = StatsResponse(
            meta=stats_meta,
            timeSeries=self.serialize_result(result, axes, rollup, boundaries),
        )
        return response

    def serialize_result(
        self,
        result: SnubaTSResult | dict[str, SnubaTSResult],
        axes: list[str],
        rollup: int,
        boundaries: BucketBoundaries,
    ) -> list[TimeSeries]:
        serialized_result = []
        if isinstance(result, SnubaTSResult):
            for axis_index, axis in enumerate(axes):
                serialized_result.append(
                    self.serialize_timeseries(result, axis, rollup, boundaries, axis_index)
                )
        else:
            for key, value in result.items():
                for axis_index, axis in enumerate(axes):
                    serialized_result.append(
                        self.serialize_timeseries(value, axis, rollup, boundaries, axis_index)
                    )
        return serialized_result

    def serialize_timeseries(
        self,
        result: SnubaTSResult,
        axis: str,
        rollup: int,
        boundaries: BucketBoundaries,
        axis_index: int = 0,
    ) -> TimeSeries:
        unit, field_type = self.get_unit_and_type(axis, result.data["meta"]["fields"][axis])
        series_meta = SeriesMeta(
            valueType=field_type,
            valueUnit=unit,
            interval=rollup * 1000,
        )
        if "is_other" in result.data:
            series_meta["isOther"] = result.data["is_other"]
        if "order" in result.data:
            series_meta["order"] = result.data["order"]
        if "full_scan" in result.data["meta"]:
            series_meta["dataScanned"] = "full" if result.data["meta"]["full_scan"] else "partial"

        timeseries = TimeSeries(
            values=[],
            yAxis=axis,
            meta=series_meta,
        )

        timeseries_values = []
        value_column = axis
        transformation_flags = None
        comparison_transformation_flags = None
        if "processed_timeseries" in result.data:
            processed_timeseries = result.data["processed_timeseries"]
            value_column = processed_timeseries.transformation_aliases.get(axis_index, axis)
            transformation_flags = processed_timeseries.transformation_flags.get(axis_index)
            comparison_transformation_flags = processed_timeseries.comparison_transformation_flags
        for index, row in enumerate(result.data["data"]):
            value_row = Row(
                timestamp=row["time"] * 1000, value=row.get(value_column, 0), incomplete=False
            )

            if reason := boundaries.incomplete_reason(row["time"], rollup):
                value_row["incomplete"] = True
                value_row["incompleteReason"] = reason
            if "comparisonCount" in row:
                value_row["comparisonValue"] = row["comparisonCount"]
                if comparison_transformation_flags is not None:
                    value_row["comparisonFilled"] = comparison_transformation_flags.filled[index]
                    value_row["comparisonSmoothed"] = comparison_transformation_flags.smoothed[
                        index
                    ]
            if transformation_flags is not None:
                value_row["filled"] = transformation_flags.filled[index]
                value_row["smoothed"] = transformation_flags.smoothed[index]
            timeseries_values.append(value_row)

        if "groupby" in result.data:
            timeseries["groupBy"] = result.data["groupby"]

        if "processed_timeseries" in result.data:
            processed_timeseries = result.data["processed_timeseries"]
            for value, count, rate, confidence in zip(
                timeseries_values,
                processed_timeseries.sample_count,
                processed_timeseries.sampling_rate,
                processed_timeseries.confidence,
            ):
                value["sampleCount"] = count.get(axis)
                # We want to null sample rates that are 0 since that means we received no data during this bucket
                value["sampleRate"] = null_zero(rate.get(axis))
                value["confidence"] = confidence.get(axis)

        timeseries["values"] = timeseries_values

        return timeseries
