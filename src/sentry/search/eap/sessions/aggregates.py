from collections.abc import Callable

from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeKey,
    ExtrapolationMode,
    Function,
)

from sentry.search.eap import constants
from sentry.search.eap.aggregate_utils import apply_combinators, count_processor, if_combinator
from sentry.search.eap.columns import (
    AggregateDefinition,
    AttributeArgumentDefinition,
    OrderedAggregationDefinition,
    count_argument_resolver_optimized,
)
from sentry.search.eap.common_aggregates import count_unique_aggregate_definition
from sentry.search.eap.ourlogs.aggregates import NumericDefinition
from sentry.search.eap.sessions.attributes import SESSION_ID_ALIAS

SESSIONS_ALWAYS_PRESENT_ATTRIBUTES = [
    AttributeKey(name="session.status", type=AttributeKey.Type.TYPE_STRING),
]

_ANY_ATTRIBUTE_TYPES = {
    "string",
    "duration",
    "number",
    "integer",
    "percentage",
    "currency",
    *constants.SIZE_TYPE,
    *constants.DURATION_TYPE,
}

SESSIONS_AGGREGATE_DEFINITIONS: dict[str, AggregateDefinition] = {
    # Counts rows, i.e. session updates. Use count_unique(session.id) to count sessions.
    "count": AggregateDefinition(
        internal_function=Function.FUNCTION_COUNT,
        infer_search_type_from_arguments=False,
        processor=count_processor,
        default_search_type="integer",
        arguments=[
            AttributeArgumentDefinition(
                attribute_types={"string", "number", "integer"},
                default_arg="session.status",
            )
        ],
        attribute_resolver=count_argument_resolver_optimized(SESSIONS_ALWAYS_PRESENT_ATTRIBUTES),
        valid_arithmetic=True,
    ),
    "count_unique": count_unique_aggregate_definition(default_arg=SESSION_ID_ALIAS),
    "sum": NumericDefinition(internal_function=Function.FUNCTION_SUM),
    "avg": NumericDefinition(internal_function=Function.FUNCTION_AVG),
    "p50": NumericDefinition(internal_function=Function.FUNCTION_P50),
    "p75": NumericDefinition(internal_function=Function.FUNCTION_P75),
    "p90": NumericDefinition(internal_function=Function.FUNCTION_P90),
    "p95": NumericDefinition(internal_function=Function.FUNCTION_P95),
    "p99": NumericDefinition(internal_function=Function.FUNCTION_P99),
    "max": NumericDefinition(internal_function=Function.FUNCTION_MAX),
    "min": NumericDefinition(internal_function=Function.FUNCTION_MIN),
    "any": AggregateDefinition(
        internal_function=Function.FUNCTION_ANY,
        default_search_type="string",
        arguments=[AttributeArgumentDefinition(attribute_types=_ANY_ATTRIBUTE_TYPES)],
    ),
    "collect_unique": AggregateDefinition(
        internal_function=Function.FUNCTION_COLLECT_UNIQUE,
        default_search_type="array",
        infer_search_type_from_arguments=False,
        private=True,
        extrapolation_mode_override=ExtrapolationMode.EXTRAPOLATION_MODE_NONE,
        arguments=[AttributeArgumentDefinition(attribute_types=_ANY_ATTRIBUTE_TYPES)],
    ),
    # last(session.status, session.sequence) is the session's current state.
    "first": OrderedAggregationDefinition(
        internal_function=Function.FUNCTION_FIRST,
        default_search_type="string",
        arguments=[AttributeArgumentDefinition(), AttributeArgumentDefinition()],
    ),
    "last": OrderedAggregationDefinition(
        internal_function=Function.FUNCTION_LAST,
        default_search_type="string",
        arguments=[AttributeArgumentDefinition(), AttributeArgumentDefinition()],
    ),
}

SESSIONS_AGGREGATE_COMBINATORS: dict[str, Callable[[AggregateDefinition], AggregateDefinition]] = {
    "if": if_combinator,
}

apply_combinators(SESSIONS_AGGREGATE_COMBINATORS, SESSIONS_AGGREGATE_DEFINITIONS)
