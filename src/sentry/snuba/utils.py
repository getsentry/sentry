import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sentry.discover.models import DiscoverSavedQueryTypes
from sentry.search.eap.types import SupportedTraceItemType
from sentry.snuba import (
    discover,
    errors,
    functions,
    issue_platform,
    profiles,
    transactions,
)
from sentry.snuba.enrichment_attributes_rpc import EnrichmentAttributes
from sentry.snuba.models import QuerySubscription, SnubaQuery
from sentry.snuba.occurrences_rpc import Occurrences
from sentry.snuba.ourlogs import OurLogs
from sentry.snuba.preprod_size import PreprodSize
from sentry.snuba.processing_errors_rpc import ProcessingErrors
from sentry.snuba.profile_functions import ProfileFunctions
from sentry.snuba.replays import Replays
from sentry.snuba.sessions_rpc import Sessions
from sentry.snuba.spans_rpc import Spans
from sentry.snuba.trace_metrics import TraceMetrics
from sentry.snuba.uptime_results import UptimeResults

logger = logging.getLogger(__name__)

# Legacy performance metrics requests query indexed transactions.
LEGACY_METRICS_DATASET_LABELS = {"metrics", "metricsEnhanced"}

# Doesn't map 1:1 with real datasets, but rather what we present to users.
DATASET_OPTIONS = {
    "discover": discover,
    SupportedTraceItemType.ENRICHMENT_ATTRIBUTES.value: EnrichmentAttributes,
    "errors": errors,
    "metricsEnhanced": transactions,
    "metrics": transactions,
    SupportedTraceItemType.OCCURRENCES.value: Occurrences,
    # ourlogs is deprecated, please use logs instead
    "ourlogs": OurLogs,
    SupportedTraceItemType.LOGS.value: OurLogs,
    SupportedTraceItemType.UPTIME_RESULTS.value: UptimeResults,
    "preprodSize": PreprodSize,
    "profiles": profiles,
    "issuePlatform": issue_platform,
    "profileFunctions": functions,
    SupportedTraceItemType.PROFILE_FUNCTIONS.value: ProfileFunctions,
    SupportedTraceItemType.REPLAYS.value: Replays,
    SupportedTraceItemType.SESSIONS.value: Sessions,
    # Keep the legacy label for clients that still request span metrics.
    "spansMetrics": Spans,
    SupportedTraceItemType.SPANS.value: Spans,
    SupportedTraceItemType.TRACEMETRICS.value: TraceMetrics,
    SupportedTraceItemType.PROCESSING_ERRORS.value: ProcessingErrors,
    "transactions": transactions,
}
DEPRECATED_LABELS = {"ourlogs"}
FEATURE_FLAGGED_DATASETS = {
    SupportedTraceItemType.ENRICHMENT_ATTRIBUTES.value,
    SupportedTraceItemType.OCCURRENCES.value,
    SupportedTraceItemType.REPLAYS.value,
    SupportedTraceItemType.SESSIONS.value,
}
# Labels that we're okay showing to users; not behind a feature flag and not deprecated
PUBLIC_DATASET_LABELS = sorted(
    key
    for key in DATASET_OPTIONS.keys()
    if key not in DEPRECATED_LABELS and key not in FEATURE_FLAGGED_DATASETS
)
RPC_DATASETS = {
    EnrichmentAttributes,
    Occurrences,
    OurLogs,
    PreprodSize,
    ProcessingErrors,
    ProfileFunctions,
    Replays,
    Sessions,
    Spans,
    TraceMetrics,
    UptimeResults,
}
DATASET_LABELS = {
    value: key for key, value in DATASET_OPTIONS.items() if key not in DEPRECATED_LABELS
}


TRANSACTION_ONLY_FIELDS = [
    "transaction.duration",
    "transaction.op",
    "transaction.status",
    "measurements.lcp",
    "measurements.cls",
    "measurements.fcp",
    "measurements.fid",
    "measurements.inp",
    "measurements.ttfb.requesttime",
    "measurements.app_start_cold",
    "measurements.app_start_warm",
    "measurements.frames_total",
    "measurements.frames_slow",
    "measurements.frames_frozen",
    "measurements.frames_slow_rate",
    "measurements.frames_frozen_rate",
    "measurements.stall_count",
    "measurements.stall_total_time",
    "measurements.stall_longest_time",
    "measurements.stall_percentage",
    "measurements.time_to_full_display",
    "measurements.time_to_initial_display",
    "spans.browser",
    "spans.http",
    "spans.db",
    "spans.resource",
    "spans.ui",
]

ERROR_ONLY_FIELDS = [
    "location",
    "error.type",
    "error.value",
    "error.mechanism",
    "error.handled",
    "error.unhandled",
    "error.received",
    "error.main_thread",
    "level",
    "stack.abs_path",
    "stack.colno",
    "stack.filename",
    "stack.function",
    "stack.in_app",
    "stack.lineno",
    "stack.module",
    "stack.package",
    "stack.resource",
    "stack.stack_level",
    "symbolicated_in_app",
]


def get_dataset(dataset_label: str | None) -> Any | None:
    if dataset_label in DEPRECATED_LABELS:
        logger.warning("query.deprecated_dataset.%s", dataset_label)
    if dataset_label is None:
        return None
    return DATASET_OPTIONS.get(dataset_label)


@dataclass
class QueryStrings:
    query_string: str
    query_extra: str
    query: str


def build_query_strings(
    subscription: QuerySubscription | None, snuba_query: SnubaQuery
) -> QueryStrings:
    """
    Constructs a QueryStrings dataclass given a QuerySubscription and SnubaQuery.
    query_string value is derived from the snuba_query.query and the subscription.query_extra.

    TODO: determine whether this is necessary in all places where `snuba_query.query` is used.
    """
    query_extra = ""
    if subscription and subscription.query_extra:
        if snuba_query.query:
            query_extra = " and "
        query_extra += subscription.query_extra

    return QueryStrings(
        query=snuba_query.query,
        query_extra=query_extra,
        query_string=f"{snuba_query.query}{query_extra}",
    )


def dataset_split_decision_inferred_from_query(columns: Sequence[str], query: str) -> int | None:
    """
    Infers split decision based on fields we know exclusively belong to one
    dataset or the other. Biases towards Errors dataset.
    """
    for field in ERROR_ONLY_FIELDS:
        if field in query:
            return DiscoverSavedQueryTypes.ERROR_EVENTS

    for field in TRANSACTION_ONLY_FIELDS:
        if field in query:
            return DiscoverSavedQueryTypes.TRANSACTION_LIKE

    for column in columns:
        for field in ERROR_ONLY_FIELDS:
            if field in column:
                return DiscoverSavedQueryTypes.ERROR_EVENTS

        for field in TRANSACTION_ONLY_FIELDS:
            if field in column:
                return DiscoverSavedQueryTypes.TRANSACTION_LIKE

    return None
