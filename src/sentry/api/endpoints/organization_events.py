import logging
from collections.abc import Mapping, Sequence
from concurrent.futures import as_completed
from typing import Annotated, Any, Literal, TypedDict, cast

import sentry_sdk
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response
from sentry_protos.snuba.v1.request_common_pb2 import PageToken
from sentry_sdk import traces

from sentry import features
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases import NoProjects, OrganizationEventsEndpointBase
from sentry.api.bases.organization import OrganizationPermission
from sentry.api.bases.organization_events import (
    LEGACY_DATASETS_BROWNOUT_KEY,
    LEGACY_DATASETS_DEPRECATION_DATE,
    LEGACY_DATASETS_GONE_MESSAGE,
    LEGACY_DATASETS_GONE_RESPONSE,
    legacy_dataset_metric_attributes,
    requests_legacy_dataset,
)
from sentry.api.helpers.deprecation import deprecated
from sentry.api.helpers.error_upsampling import (
    is_errors_query_for_error_upsampled_projects,
    transform_orderby_for_error_upsampling,
    transform_query_columns_for_error_upsampling,
)
from sentry.api.helpers.ingestion_delay import (
    get_ingestion_delay_status,
    serialize_ingestion_status,
)
from sentry.api.paginator import EAPPageTokenPaginator, GenericOffsetPaginator
from sentry.api.permissions import with_read_only_bundle
from sentry.api.utils import handle_query_errors
from sentry.apidocs import constants as api_constants
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.examples.discover_performance_examples import DiscoverAndPerformanceExamples
from sentry.apidocs.parameters import (
    CursorQueryParam,
    GlobalParams,
    OrganizationParams,
    VisibilityParams,
)
from sentry.apidocs.response_types import DetailResponse
from sentry.apidocs.utils import inline_sentry_response_serializer
from sentry.auth.principal import acting_user
from sentry.discover.models import DiscoverSavedQuery, DiscoverSavedQueryTypes
from sentry.explore.models import ExploreSavedFormula, ExploreSavedQueryDataset
from sentry.ingestion_delay.meta import IngestionMeta
from sentry.models.dashboard_widget import DashboardWidget, DashboardWidgetTypes
from sentry.models.organization import Organization
from sentry.ratelimits.config import RateLimitConfig
from sentry.search.eap.preprod_size.config import PreprodSizeSearchResolverConfig
from sentry.search.eap.trace_metrics.config import (
    TraceMetricsSearchResolverConfig,
    get_trace_metric_from_request,
)
from sentry.search.eap.types import FieldsACL, SearchResolverConfig
from sentry.snuba import (
    discover,
    errors,
    metrics_enhanced_performance,
    metrics_performance,
    transactions,
    uptime_results,
)
from sentry.snuba.metrics.extraction import MetricSpecType
from sentry.snuba.ourlogs import OurLogs
from sentry.snuba.preprod_size import PreprodSize
from sentry.snuba.processing_errors_rpc import ProcessingErrors
from sentry.snuba.profile_functions import ProfileFunctions
from sentry.snuba.referrer import Referrer, is_valid_referrer, resolve_client_referrer
from sentry.snuba.rpc_dataset_common import RPCBase
from sentry.snuba.spans_rpc import Spans
from sentry.snuba.trace_metrics import TraceMetrics
from sentry.snuba.types import DatasetQuery
from sentry.snuba.utils import (
    DATASET_LABELS,
    RPC_DATASETS,
    dataset_split_decision_inferred_from_query,
    get_dataset,
)
from sentry.types.ratelimit import RateLimit, RateLimitCategory
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.utils.cursors import Cursor, EAPPageTokenCursor
from sentry.utils.sdk import sdk_logger
from sentry.utils.snuba import SnubaError

logger = logging.getLogger(__name__)

METRICS_ENHANCED_REFERRERS = {Referrer.API_INSIGHTS_LANDING_TABLE.value}
SAVED_QUERY_DATASET_MAP = {
    DiscoverSavedQueryTypes.TRANSACTION_LIKE: get_dataset("transactions"),
    DiscoverSavedQueryTypes.ERROR_EVENTS: get_dataset("errors"),
}
# TODO: Adjust this once we make a decision in the DACI for global views restriction
# Do not add more referrers to this list as it is a temporary solution
GLOBAL_VIEW_ALLOWLIST = {Referrer.API_ISSUES_ISSUE_EVENTS.value}
DATASET_TO_FORMULA_DATASET = {
    Spans: ExploreSavedQueryDataset.SPANS,
    OurLogs: ExploreSavedQueryDataset.OURLOGS,
    TraceMetrics: ExploreSavedQueryDataset.METRICS,
}


class DiscoverDatasetSplitException(Exception):
    pass


class EventsMeta(TypedDict, total=False):
    """Meta envelope emitted by `handle_results_with_meta` and the
    empty-projects short-circuit. Every key is optional because the path
    that emits it depends on flags (`standard_meta`, debug, dataset) — the
    no-projects path only carries `tips`, the standard path carries
    everything below."""

    fields: Annotated[
        dict[str, str], ApiDescription("Type of each returned field, keyed by field name")
    ]
    units: Annotated[
        dict[str, str | None],
        ApiDescription(
            "Unit of each returned field, keyed by field name, or null if the field has no unit"
        ),
    ]
    tips: Annotated[
        dict[str, str],
        ApiDescription("Suggestions for improving the query, under the `query` and `columns` keys"),
    ]
    datasetReason: Annotated[
        str, ApiDescription("Why the query ran on a different dataset than requested, or unchanged")
    ]
    isMetricsData: Annotated[bool, ApiDescription("Whether the results came from metrics data")]
    isMetricsExtractedData: Annotated[
        bool, ApiDescription("Whether the results came from metrics extracted on demand")
    ]
    dataset: Annotated[str, ApiDescription("Dataset that was queried")]
    discoverSplitDecision: Annotated[
        Literal["error-events", "transaction-like"],
        ApiDescription(
            "Dataset the results were taken from when a Discover dashboard widget query was split between errors and transactions"
        ),
    ]
    dataScanned: Annotated[
        str,
        ApiDescription("Whether the query scanned the `full` data set or only a `partial` sample"),
    ]
    bytesScanned: Annotated[int, ApiDescription("Number of bytes the query scanned")]
    routingHint: Annotated[
        str,
        ApiDescription(
            "Opaque routing hint of an EAP table query. Pass it unchanged as routing_hint when fetching item details for a row"
        ),
    ]
    debug_info: Annotated[
        Any,
        ApiDescription("Debug information about the query. Only present when `debug` is passed"),
    ]
    ingestion: IngestionMeta


# Only used for api docs
class EventsApiResponse(TypedDict):
    data: Annotated[
        list[dict[str, Any]],
        ApiDescription("Rows returned by the query, keyed by the requested fields"),
    ]
    meta: EventsMeta


@extend_schema(tags=["Explore"])
@cell_silo_endpoint
class OrganizationEventsEndpoint(OrganizationEventsEndpointBase):
    publish_status = {
        "GET": ApiPublishStatus.PUBLIC,
    }
    permission_classes = (with_read_only_bundle(OrganizationPermission),)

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

    def get_features(self, organization: Organization, request: Request) -> Mapping[str, bool]:
        feature_names = [
            "organizations:profiling",
            "organizations:dynamic-sampling",
            "organizations:on-demand-metrics-extraction",
            "organizations:on-demand-metrics-extraction-widgets",
            "organizations:events-endpoint-transactions-discover-blocked",
            "organizations:measured-ingestion-delay-metadata",
        ]
        batch_features = features.batch_has(
            feature_names,
            organization=organization,
            actor=acting_user(request.user),
        )

        all_features: dict[str, bool] = {}

        if batch_features is not None:
            for feature_name, result in batch_features.get(
                f"organization:{organization.id}", {}
            ).items():
                all_features[feature_name] = bool(result)

        for feature_name in feature_names:
            if feature_name not in all_features:
                all_features[feature_name] = features.has(
                    feature_name, organization=organization, actor=request.user
                )

        return all_features

    @extend_schema(
        operation_id="listOrganizationEvents",
        summary="Query Explore Events in Table Format",
        parameters=[
            GlobalParams.END,
            GlobalParams.ENVIRONMENT,
            GlobalParams.ORG_ID_OR_SLUG,
            GlobalParams.REFERRER,
            OrganizationParams.PROJECT,
            GlobalParams.START,
            GlobalParams.STATS_PERIOD,
            VisibilityParams.FIELD,
            VisibilityParams.PER_PAGE,
            VisibilityParams.EXPLORE_QUERY,
            VisibilityParams.SORT,
            VisibilityParams.DATASET,
            VisibilityParams.ALLOW_AGGREGATE_CONDITIONS,
            CursorQueryParam,
        ],
        responses={
            200: inline_sentry_response_serializer(
                "OrganizationEventsResponseDict", EventsApiResponse
            ),
            400: OpenApiResponse(description="Invalid Query"),
            403: api_constants.RESPONSE_FORBIDDEN,
            410: LEGACY_DATASETS_GONE_RESPONSE,
        },
        examples=DiscoverAndPerformanceExamples.QUERY_DISCOVER_EVENTS,
    )
    @deprecated(
        LEGACY_DATASETS_DEPRECATION_DATE,
        key=LEGACY_DATASETS_BROWNOUT_KEY,
        applies_to=requests_legacy_dataset,
        gone_message=LEGACY_DATASETS_GONE_MESSAGE,
        metric_attributes=legacy_dataset_metric_attributes,
    )
    def get(
        self, request: Request, organization: Organization
    ) -> Response[EventsApiResponse] | Response[DetailResponse]:
        """
        Retrieves explore data for a given organization.

        **Note**: This endpoint is intended to get a table of results, and is not for doing a full export of data sent to
        Sentry.

        The `field` query parameter determines what fields will be selected in the `data` and `meta` keys of the endpoint response.
        - The `data` key contains a list of results row by row that match the `query` made
        - The `meta` key contains information about the response, including the unit or type of the fields requested
        - EAP table results may include `meta.routingHint`. Pass this opaque value unchanged as
          `routing_hint` when fetching item details for a row in this response. It identifies how
          the table query was routed and is omitted when no hint is available.
        """

        referrer = request.GET.get("referrer")
        sentry_sdk.set_attribute("query.raw_referrer", referrer or "")

        try:
            snuba_params = self.get_snuba_params(
                request,
                organization,
            )
        except NoProjects:
            empty_body: EventsApiResponse = {
                "data": [],
                "meta": {
                    "tips": {
                        "query": "Need at least one valid project to query.",
                    },
                },
            }
            return Response(empty_body)

        batch_features = self.get_features(organization, request)

        try:
            use_on_demand_metrics, on_demand_metrics_type = self.handle_on_demand(request)
        except ValueError:
            metric_type_values = [e.value for e in MetricSpecType]
            metric_types = ",".join(metric_type_values)
            return Response(
                {"detail": f"On demand metric type must be one of: {metric_types}"}, status=400
            )

        on_demand_metrics_enabled = (
            batch_features.get("organizations:on-demand-metrics-extraction", False)
            or batch_features.get("organizations:on-demand-metrics-extraction-widgets", False)
        ) and use_on_demand_metrics

        save_discover_dataset_decision = True

        dataset = self.get_dataset(request, organization)
        metrics_enhanced = dataset in {metrics_performance, metrics_enhanced_performance}

        sentry_sdk.set_tag("performance.metrics_enhanced", metrics_enhanced)
        sentry_sdk.set_attribute("performance.metrics_enhanced", metrics_enhanced)
        allow_metric_aggregates = request.GET.get("preventMetricAggregates") != "1"

        # Force the referrer to "api.auth-token.events" for events requests authorized through a bearer token
        if request.auth:
            if referrer and referrer.startswith("seer.") and is_valid_referrer(referrer):
                sentry_sdk.set_tag("query.from_seer", True)
                sentry_sdk.set_attribute("query.from_seer", True)
            elif referrer and referrer.startswith("api.mcp.") and is_valid_referrer(referrer):
                sentry_sdk.set_tag("query.from_mcp", True)
                sentry_sdk.set_attribute("query.from_mcp", True)
            else:
                referrer = Referrer.API_AUTH_TOKEN_EVENTS.value
        else:
            referrer = resolve_client_referrer(referrer, Referrer.API_ORGANIZATION_EVENTS.value)

        sentry_sdk.set_tag("query.referrer", referrer)
        sentry_sdk.set_attribute("query.referrer", referrer)

        # We are going to start ratcheting usage of this endpoint for legacy
        # datasets. For now, log all external usage but still permit the
        # request. Logging allowlisted (unblocked) orgs too lets us see who
        # still relies on these datasets before shrinking the allowlist.
        is_external_api_request = request.auth and referrer == Referrer.API_AUTH_TOKEN_EVENTS
        is_legacy_dataset = dataset in {transactions, discover, metrics_enhanced_performance}
        is_blocked = batch_features.get(
            "organizations:events-endpoint-transactions-discover-blocked", False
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
                    "endpoint_name": "organization-events",
                },
            )

        use_aggregate_conditions = request.GET.get("allowAggregateConditions", "1") in ("1", "true")

        max_string_length: int | None = None
        truncate_str = request.GET.get("truncate")
        if truncate_str is not None:
            try:
                max_string_length = int(truncate_str)
                if max_string_length < 64:
                    raise ValueError
            except ValueError:
                return Response({"detail": "truncate must be a positive integer >= 64"}, status=400)

        def _data_fn(
            dataset_query: DatasetQuery,
            offset: int,
            limit: int,
            query: str | None,
        ) -> dict[str, Any]:
            selected_columns = self.get_field_list(organization, request)
            orderby = self.get_orderby(request)
            if is_errors_query_for_error_upsampled_projects(
                snuba_params, organization, dataset, request
            ):
                selected_columns = transform_query_columns_for_error_upsampling(
                    selected_columns, False
                )
                if orderby:
                    orderby = transform_orderby_for_error_upsampling(orderby)

            query_source = self.get_request_source(request)
            sentry_sdk.set_tag("query.query_source", query_source.value)
            sentry_sdk.set_attribute("query.query_source", query_source.value)

            return cast(
                dict[str, Any],
                dataset_query(
                    selected_columns=selected_columns,
                    query=query or "",
                    snuba_params=snuba_params,
                    equations=self.get_equation_list(organization, request),
                    orderby=orderby,
                    offset=offset,
                    limit=limit,
                    referrer=referrer,
                    auto_fields=True,
                    auto_aggregations=True,
                    allow_metric_aggregates=allow_metric_aggregates,
                    use_aggregate_conditions=use_aggregate_conditions,
                    transform_alias_to_input_format=True,
                    # Whether the flag is enabled or not, regardless of the referrer
                    has_metrics=True,
                    on_demand_metrics_enabled=on_demand_metrics_enabled,
                    on_demand_metrics_type=on_demand_metrics_type,
                    fallback_to_transactions=True,
                    query_source=query_source,
                ),
            )

        @traces.trace
        def _dashboards_data_fn(
            scoped_dataset_query: DatasetQuery,
            offset: int,
            limit: int,
            scoped_query: str | None,
            dashboard_widget_id: str,
        ) -> dict[str, Any]:
            try:
                widget = DashboardWidget.objects.get(
                    id=dashboard_widget_id, dashboard__organization_id=organization.id
                )
                does_widget_have_split = widget.discover_widget_split is not None

                if does_widget_have_split:
                    dataset_query: DatasetQuery

                    # This is essentially cached behaviour and we skip the check
                    if widget.discover_widget_split == DashboardWidgetTypes.ERROR_EVENTS:
                        dataset_query = errors.query
                    elif widget.discover_widget_split == DashboardWidgetTypes.TRANSACTION_LIKE:
                        # We can't add event.type:transaction for now because of on-demand.
                        dataset_query = scoped_dataset_query
                    else:
                        dataset_query = discover.query

                    return _data_fn(dataset_query, offset, limit, scoped_query)

                with handle_query_errors():
                    try:
                        error_results = _data_fn(errors.query, offset, limit, scoped_query)
                        # Widget has not split the discover dataset yet, so we need to check if there are errors etc.
                        has_errors = len(error_results["data"]) > 0
                    except SnubaError:
                        has_errors = False
                        error_results = None

                    original_results = _data_fn(scoped_dataset_query, offset, limit, scoped_query)
                    if original_results.get("data") is not None:
                        dataset_meta = original_results.get("meta", {})
                    else:
                        dataset_meta = (
                            list(original_results.values())[0].get("data").get("meta", {})
                        )
                    using_metrics = dataset_meta.get("isMetricsData", False) or dataset_meta.get(
                        "isMetricsExtractedData", False
                    )
                    has_other_data = len(original_results["data"]) > 0

                    has_transactions = has_other_data
                    transaction_results = None
                    if has_errors and has_other_data and not using_metrics:
                        # In the case that the original request was not using the metrics dataset, we cannot be certain that other data is solely transactions.
                        sentry_sdk.set_tag("third_split_query", True)
                        sentry_sdk.set_attribute("third_split_query", True)
                        transaction_results = _data_fn(
                            transactions.query, offset, limit, scoped_query
                        )
                        has_transactions = len(transaction_results["data"]) > 0

                    decision = self.save_split_decision(
                        widget, has_errors, has_transactions, organization, request.user
                    )

                    if decision == DashboardWidgetTypes.DISCOVER:
                        return _data_fn(discover.query, offset, limit, scoped_query)
                    elif decision == DashboardWidgetTypes.TRANSACTION_LIKE:
                        original_results["meta"]["discoverSplitDecision"] = (
                            DashboardWidgetTypes.get_type_name(
                                DashboardWidgetTypes.TRANSACTION_LIKE
                            )
                        )
                        return original_results
                    elif decision == DashboardWidgetTypes.ERROR_EVENTS and error_results:
                        error_results["meta"]["discoverSplitDecision"] = (
                            DashboardWidgetTypes.get_type_name(DashboardWidgetTypes.ERROR_EVENTS)
                        )
                        return error_results
                    else:
                        return original_results
            except Exception as e:
                # Swallow the exception if it was due to the discover split, and try again one more time.
                if isinstance(e, ParseError):
                    return _data_fn(scoped_dataset_query, offset, limit, scoped_query)

                sentry_sdk.capture_exception(e)
                return _data_fn(scoped_dataset_query, offset, limit, scoped_query)

        @traces.trace
        def _discover_data_fn(
            scoped_dataset_query: DatasetQuery,
            offset: int,
            limit: int,
            scoped_query: str | None,
            discover_saved_query_id: str,
        ) -> dict[str, Any]:
            try:
                discover_query = DiscoverSavedQuery.objects.get(
                    id=discover_saved_query_id, organization=organization
                )
                does_widget_have_split = (
                    discover_query.dataset is not DiscoverSavedQueryTypes.DISCOVER
                )
                if does_widget_have_split:
                    with handle_query_errors():
                        return _data_fn(scoped_dataset_query, offset, limit, scoped_query)

                dataset_inferred_from_query = dataset_split_decision_inferred_from_query(
                    self.get_field_list(organization, request),
                    scoped_query or "",
                )
                has_errors = False
                has_transactions = False

                # See if we can infer which dataset based on selected columns and query string.
                with handle_query_errors():
                    if (
                        dataset_inferred_from_query is not None
                        and (dataset := SAVED_QUERY_DATASET_MAP.get(dataset_inferred_from_query))
                        is not None
                    ):
                        result = _data_fn(
                            dataset.query,
                            offset,
                            limit,
                            scoped_query,
                        )
                        result["meta"]["discoverSplitDecision"] = (
                            DiscoverSavedQueryTypes.get_type_name(dataset_inferred_from_query)
                        )

                        self.save_discover_saved_query_split_decision(
                            discover_query,
                            dataset_inferred_from_query,
                            has_errors,
                            has_transactions,
                        )

                        return result

                    # Unable to infer based on selected fields and query string, so run both queries.
                    else:
                        map = {}
                        with ContextPropagatingThreadPoolExecutor(max_workers=3) as exe:
                            futures = {
                                exe.submit(
                                    _data_fn, dataset_query, offset, limit, scoped_query
                                ): dataset_name
                                for dataset_name, dataset_query in [
                                    ("errors", errors.query),
                                    ("transactions", transactions.query),
                                ]
                            }

                            for future in as_completed(futures):
                                dataset_ = futures[future]
                                try:
                                    result = future.result()
                                    map[dataset_] = result
                                except SnubaError:
                                    pass

                        try:
                            error_results = map["errors"]
                            error_results["meta"]["discoverSplitDecision"] = (
                                DiscoverSavedQueryTypes.get_type_name(
                                    DiscoverSavedQueryTypes.ERROR_EVENTS
                                )
                            )
                            has_errors = len(error_results["data"]) > 0
                        except KeyError:
                            error_results = None

                        try:
                            transaction_results = map["transactions"]
                            transaction_results["meta"]["discoverSplitDecision"] = (
                                DiscoverSavedQueryTypes.get_type_name(
                                    DiscoverSavedQueryTypes.TRANSACTION_LIKE
                                )
                            )
                            has_transactions = len(transaction_results["data"]) > 0
                        except KeyError:
                            transaction_results = None

                        decision = self.save_discover_saved_query_split_decision(
                            discover_query,
                            dataset_inferred_from_query,
                            has_errors,
                            has_transactions,
                        )

                        if (
                            decision == DiscoverSavedQueryTypes.TRANSACTION_LIKE
                            and transaction_results
                        ):
                            return transaction_results
                        elif error_results:
                            return error_results
                        else:
                            raise DiscoverDatasetSplitException

            except Exception as e:
                # Swallow the exception if it was due to the discover split, and try again one more time.
                if isinstance(e, ParseError):
                    return _data_fn(scoped_dataset_query, offset, limit, scoped_query)

                sentry_sdk.capture_exception(e)
                return _data_fn(scoped_dataset_query, offset, limit, scoped_query)

        def paginator_factory(
            scoped_dataset: Any,
        ) -> tuple[GenericOffsetPaginator | EAPPageTokenPaginator, type[Cursor]]:
            """
            This factory closes over query and dataset in order to make an additional request to the errors dataset
            in the case that this request is from a dashboard widget or a discover query and we're trying to split
            their discover dataset.

            This should be removed once the discover dataset is completely split in dashboards and discover.
            """
            scoped_query = request.GET.get("query")
            dashboard_widget_id = request.GET.get("dashboardWidgetId", None)
            discover_saved_query_id = request.GET.get("discoverSavedQueryId", None)
            additional_queries = self.get_additional_queries(request)

            def get_rpc_config() -> SearchResolverConfig:
                if scoped_dataset not in RPC_DATASETS:
                    raise NotImplementedError

                disable_aggregate_extrapolation = (
                    request.GET.get("disableAggregateExtrapolation", "0") == "1"
                )

                extrapolation_mode = self.get_extrapolation_mode(request)

                disable_array_attributes = not features.has(
                    "organizations:trace-item-details-array-fields",
                    organization,
                    actor=request.user,
                )

                if scoped_dataset in DATASET_TO_FORMULA_DATASET and features.has(
                    "organizations:explore-saved-formulas", organization, actor=request.user
                ):
                    saved_formulas = {
                        formula.name: formula
                        for formula in ExploreSavedFormula.objects.filter(
                            organization=organization,
                            dataset=DATASET_TO_FORMULA_DATASET[scoped_dataset],
                            prebuilt_deleted=False,
                        ).prefetch_related("variables")
                    }
                else:
                    saved_formulas = None

                if scoped_dataset == Spans:
                    return SearchResolverConfig(
                        auto_fields=True,
                        use_aggregate_conditions=use_aggregate_conditions,
                        fields_acl=FieldsACL(
                            functions={"time_spent_percentage"}, attributes={"sentry.links"}
                        ),
                        disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                        extrapolation_mode=extrapolation_mode,
                        disable_array_attributes=disable_array_attributes,
                        disable_deprecated_functions=features.has(
                            "organizations:explore-disable-deprecated-if-functions",
                            organization,
                            actor=request.user,
                        ),
                        saved_formulas=saved_formulas,
                    )
                elif scoped_dataset == OurLogs:
                    return SearchResolverConfig(
                        use_aggregate_conditions=use_aggregate_conditions,
                        disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                        extrapolation_mode=extrapolation_mode,
                        disable_array_attributes=disable_array_attributes,
                        saved_formulas=saved_formulas,
                    )
                elif scoped_dataset == TraceMetrics:
                    # tracemetrics uses aggregate conditions
                    metric = get_trace_metric_from_request(request)

                    return TraceMetricsSearchResolverConfig(
                        metric=metric,
                        use_aggregate_conditions=use_aggregate_conditions,
                        auto_fields=True,
                        disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                        extrapolation_mode=extrapolation_mode,
                        disable_array_attributes=disable_array_attributes,
                        saved_formulas=saved_formulas,
                    )
                elif scoped_dataset == ProfileFunctions:
                    # profile_functions uses aggregate conditions
                    return SearchResolverConfig(
                        use_aggregate_conditions=use_aggregate_conditions,
                        auto_fields=True,
                        disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                        extrapolation_mode=extrapolation_mode,
                        disable_array_attributes=disable_array_attributes,
                    )
                elif scoped_dataset == uptime_results.UptimeResults:
                    return SearchResolverConfig(
                        use_aggregate_conditions=use_aggregate_conditions,
                        auto_fields=True,
                        disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                        extrapolation_mode=extrapolation_mode,
                        disable_array_attributes=disable_array_attributes,
                    )
                elif scoped_dataset == ProcessingErrors:
                    return SearchResolverConfig(
                        use_aggregate_conditions=use_aggregate_conditions,
                        auto_fields=True,
                        disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                        extrapolation_mode=extrapolation_mode,
                        disable_array_attributes=disable_array_attributes,
                    )
                elif scoped_dataset == PreprodSize:
                    return PreprodSizeSearchResolverConfig(
                        use_aggregate_conditions=use_aggregate_conditions,
                        disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                        extrapolation_mode=extrapolation_mode,
                        disable_array_attributes=disable_array_attributes,
                    )
                else:
                    return SearchResolverConfig(
                        use_aggregate_conditions=use_aggregate_conditions,
                        disable_aggregate_extrapolation=disable_aggregate_extrapolation,
                        extrapolation_mode=extrapolation_mode,
                        disable_array_attributes=disable_array_attributes,
                    )

            if snuba_params.sampling_mode == "HIGHEST_ACCURACY_FLEX_TIME":

                def flex_time_data_fn(limit: int, page_token: PageToken | None) -> dict[str, Any]:
                    config = get_rpc_config()

                    return scoped_dataset.run_table_query(
                        params=snuba_params,
                        query_string=scoped_query or "",
                        selected_columns=self.get_field_list(organization, request),
                        equations=self.get_equation_list(organization, request),
                        orderby=self.get_orderby(request),
                        offset=0,  # required but not used because we're using page tokens here
                        limit=limit,
                        referrer=referrer,
                        config=config,
                        sampling_mode=snuba_params.sampling_mode,
                        page_token=page_token,
                        additional_queries=additional_queries,
                        max_string_length=max_string_length,
                    )

                return EAPPageTokenPaginator(data_fn=flex_time_data_fn), EAPPageTokenCursor

            def data_fn(offset: int, limit: int) -> dict[str, Any]:
                if scoped_dataset in RPC_DATASETS:
                    config = get_rpc_config()

                    return cast(
                        dict[str, Any],
                        scoped_dataset.run_table_query(
                            params=snuba_params,
                            query_string=scoped_query or "",
                            selected_columns=self.get_field_list(organization, request),
                            equations=self.get_equation_list(organization, request),
                            orderby=self.get_orderby(request),
                            offset=offset,
                            limit=limit,
                            referrer=referrer,
                            config=config,
                            sampling_mode=snuba_params.sampling_mode,
                            additional_queries=additional_queries,
                            max_string_length=max_string_length,
                        ),
                    )

                if save_discover_dataset_decision and discover_saved_query_id:
                    return _discover_data_fn(
                        scoped_dataset.query, offset, limit, scoped_query, discover_saved_query_id
                    )

                if not (metrics_enhanced and dashboard_widget_id):
                    return _data_fn(scoped_dataset.query, offset, limit, scoped_query)

                return _dashboards_data_fn(
                    scoped_dataset.query, offset, limit, scoped_query, dashboard_widget_id
                )

            return GenericOffsetPaginator(data_fn=data_fn), Cursor

        paginator, cursor_cls = paginator_factory(dataset)

        max_per_page = 9999 if dataset in RPC_DATASETS else None

        # Only the EAP RPC datasets can measure ingestion delay, and only the item types the
        # outcomes lookup understands. The rest would just log an unsupported item type.

        include_measured_ingestion_delay_metadata = batch_features.get(
            "organizations:measured-ingestion-delay-metadata", False
        )

        def _handle_results(results: Sequence[object]) -> EventsApiResponse:
            # Apply error upsampling for regular Events API
            results_dict = cast(dict[str, Any], results)
            self.handle_error_upsampling(snuba_params.project_ids, results_dict)
            handled = self.handle_results_with_meta(
                request,
                organization,
                snuba_params.project_ids,
                results_dict,
                standard_meta=True,
                dataset=dataset,
            )
            if (
                include_measured_ingestion_delay_metadata
                and isinstance(dataset, type)
                and issubclass(dataset, RPCBase)
            ):
                status = get_ingestion_delay_status(dataset, snuba_params)
                if status is not None:
                    handled["meta"]["ingestion"] = serialize_ingestion_status(status)
            return cast(EventsApiResponse, handled)

        with handle_query_errors():
            # Don't include cursor headers if the client won't be using them
            if request.GET.get("noPagination"):
                per_page = self.get_per_page(request)
                result = paginator.get_result(limit=per_page, cursor=None)
                body: EventsApiResponse = _handle_results(result.results)
                return Response(body)
            else:
                return self.paginate(
                    request=request,
                    paginator=paginator,
                    cursor_cls=cursor_cls,
                    on_results=_handle_results,
                    max_per_page=max_per_page,
                )
