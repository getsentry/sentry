from dataclasses import dataclass, field
from typing import Callable

from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeKey,
    ExtrapolationMode,
    Function,
)

from sentry.search.eap import constants
from sentry.search.eap.aggregate_utils import apply_combinators, count_processor, if_query_validator
from sentry.search.eap.columns import (
    AggregateDefinition,
    AttributeArgumentDefinition,
    ConditionalTraceMetricAggregateDefinition,
    NumericArgumentDefinition,
    TraceMetricAggregateDefinition,
    ValueArgumentDefinition,
    count_argument_resolver_optimized,
)
from sentry.search.eap.validator import literal_validator

TRACE_METRICS_ALWAYS_PRESENT_ATTRIBUTES = [
    AttributeKey(name="sentry.metric_name", type=AttributeKey.Type.TYPE_STRING),
    AttributeKey(name="sentry.metric_type", type=AttributeKey.Type.TYPE_STRING),
    AttributeKey(name="sentry.value", type=AttributeKey.Type.TYPE_DOUBLE),
]


TRACE_METRIC_DEFAULT_ARGUMENTS = [
    ValueArgumentDefinition(argument_types={"string"}, default_arg=""),
    ValueArgumentDefinition(
        argument_types={"string"},
        validator=literal_validator(
            [
                "",
                "counter",
                "gauge",
                "distribution",
                "histogram",
            ]
        ),
        default_arg="",
    ),
    ValueArgumentDefinition(argument_types={"string"}, default_arg=""),
]


@dataclass(kw_only=True)
class PercentileDefinition(TraceMetricAggregateDefinition):
    default_search_type: constants.SearchType = "number"
    arguments: list[ValueArgumentDefinition | AttributeArgumentDefinition] = field(
        default_factory=lambda: [
            NumericArgumentDefinition(),
            *TRACE_METRIC_DEFAULT_ARGUMENTS,
        ]
    )
    valid_arithmetic: bool = True


TRACE_METRICS_AGGREGATE_DEFINITIONS: dict[str, AggregateDefinition] = {
    "count": TraceMetricAggregateDefinition(
        internal_function=Function.FUNCTION_COUNT,
        infer_search_type_from_arguments=False,
        processor=count_processor,
        default_search_type="integer",
        arguments=[
            AttributeArgumentDefinition(
                attribute_types={
                    "string",
                    "number",
                    "integer",
                    "percentage",
                },
            ),
            *TRACE_METRIC_DEFAULT_ARGUMENTS,
        ],
        attribute_resolver=count_argument_resolver_optimized(
            TRACE_METRICS_ALWAYS_PRESENT_ATTRIBUTES
        ),
        valid_arithmetic=True,
    ),
    "count_unique": TraceMetricAggregateDefinition(
        internal_function=Function.FUNCTION_UNIQ,
        default_search_type="integer",
        infer_search_type_from_arguments=False,
        processor=count_processor,
        arguments=[
            AttributeArgumentDefinition(
                attribute_types={
                    "string",
                    "duration",
                    "number",
                    "integer",
                    "percentage",
                    "currency",
                    *constants.SIZE_TYPE,
                    *constants.DURATION_TYPE,
                },
            ),
            *TRACE_METRIC_DEFAULT_ARGUMENTS,
        ],
        valid_arithmetic=True,
    ),
    "sum": TraceMetricAggregateDefinition(
        internal_function=Function.FUNCTION_SUM,
        default_search_type="number",
        arguments=[
            NumericArgumentDefinition(),
            *TRACE_METRIC_DEFAULT_ARGUMENTS,
        ],
        valid_arithmetic=True,
    ),
    "avg": TraceMetricAggregateDefinition(
        internal_function=Function.FUNCTION_AVG,
        default_search_type="number",
        arguments=[
            NumericArgumentDefinition(),
            *TRACE_METRIC_DEFAULT_ARGUMENTS,
        ],
        valid_arithmetic=True,
    ),
    "p50": PercentileDefinition(
        internal_function=Function.FUNCTION_P50,
    ),
    "p75": PercentileDefinition(
        internal_function=Function.FUNCTION_P75,
    ),
    "p90": PercentileDefinition(
        internal_function=Function.FUNCTION_P90,
    ),
    "p95": PercentileDefinition(
        internal_function=Function.FUNCTION_P95,
    ),
    "p99": PercentileDefinition(
        internal_function=Function.FUNCTION_P99,
    ),
    "max": PercentileDefinition(
        internal_function=Function.FUNCTION_MAX,
    ),
    "min": PercentileDefinition(
        internal_function=Function.FUNCTION_MIN,
    ),
    "last": TraceMetricAggregateDefinition(
        internal_function=Function.FUNCTION_LAST,
        default_search_type="number",
        arguments=[
            NumericArgumentDefinition(),
            *TRACE_METRIC_DEFAULT_ARGUMENTS,
        ],
        ranked_by=AttributeKey(name="sentry.timestamp", type=AttributeKey.Type.TYPE_DOUBLE),
        # Snuba can't extrapolate ordered aggregates
        extrapolation_mode_override=ExtrapolationMode.EXTRAPOLATION_MODE_NONE,
        # Snuba rejects a default value on ordered aggregates, and equations always set one
        valid_arithmetic=False,
    ),
}


def if_combinator(definition: AggregateDefinition) -> AggregateDefinition:
    # Copy the TraceMetricAggregateDefinition but make it Conditional
    return ConditionalTraceMetricAggregateDefinition(
        attribute_resolver=definition.attribute_resolver,
        default_search_type=definition.default_search_type,
        extrapolation_mode_override=definition.extrapolation_mode_override,
        infer_search_type_from_arguments=definition.infer_search_type_from_arguments,
        internal_function=definition.internal_function,
        internal_type=definition.internal_type,
        processor=definition.processor,
        private=definition.private,
        ranked_by=definition.ranked_by
        if isinstance(definition, TraceMetricAggregateDefinition)
        else None,
        arguments=[
            ValueArgumentDefinition(argument_types={"query"}, validator=if_query_validator),
            *definition.arguments,
        ],
        valid_arithmetic=definition.valid_arithmetic,
    )


TRACE_METRICS_AGGREGATE_COMBINATORS: dict[
    str, Callable[[AggregateDefinition], AggregateDefinition]
] = {
    "if": if_combinator,
}

apply_combinators(TRACE_METRICS_AGGREGATE_COMBINATORS, TRACE_METRICS_AGGREGATE_DEFINITIONS)
