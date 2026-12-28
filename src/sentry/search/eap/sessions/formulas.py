"""Session health formulas.

A session is a series of rows sharing `sentry.session_id`, and a session's status only moves
from healthy to unhealthy. So a session is unhealthy when any of its rows is, and every rate
here is `uniqIf(session_id, condition) / uniq(session_id)` over all rows in range.
"""

from collections.abc import Callable
from typing import cast

from sentry_protos.snuba.v1.attribute_conditional_aggregation_pb2 import (
    AttributeConditionalAggregation,
)
from sentry_protos.snuba.v1.endpoint_trace_item_table_pb2 import Column
from sentry_protos.snuba.v1.formula_pb2 import Literal as LiteralValue
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeAggregation,
    AttributeKey,
    AttributeValue,
    Function,
    StrArray,
)
from sentry_protos.snuba.v1.trace_item_filter_pb2 import (
    ComparisonFilter,
    OrFilter,
    TraceItemFilter,
)

from sentry.search.eap.aggregate_utils import if_query_validator
from sentry.search.eap.columns import (
    FormulaDefinition,
    ResolvedArguments,
    ResolverSettings,
    ValueArgumentDefinition,
)
from sentry.search.eap.sessions.attributes import (
    SESSION_ID_INTERNAL,
    UNHEALTHY_SESSION_STATUSES,
)
from sentry.search.eap.sessions.classifiers import CLASSIFIER_FORMULA_DEFINITIONS

SESSION_ID_KEY = AttributeKey(name=SESSION_ID_INTERNAL, type=AttributeKey.Type.TYPE_STRING)
USER_ID_KEY = AttributeKey(name="user.id", type=AttributeKey.Type.TYPE_STRING)
_STATUS_KEY = AttributeKey(name="session.status", type=AttributeKey.Type.TYPE_STRING)
_ERRORS_KEY = AttributeKey(name="session.errors", type=AttributeKey.Type.TYPE_DOUBLE)


def _status_in(statuses: tuple[str, ...]) -> TraceItemFilter:
    return TraceItemFilter(
        comparison_filter=ComparisonFilter(
            key=_STATUS_KEY,
            op=ComparisonFilter.OP_IN,
            value=AttributeValue(val_str_array=StrArray(values=list(statuses))),
        )
    )


def unhealthy_filter() -> TraceItemFilter:
    """A row of an unhealthy session: an unhealthy status, or any error counted."""
    return TraceItemFilter(
        or_filter=OrFilter(
            filters=[
                _status_in(UNHEALTHY_SESSION_STATUSES),
                TraceItemFilter(
                    comparison_filter=ComparisonFilter(
                        key=_ERRORS_KEY,
                        op=ComparisonFilter.OP_GREATER_THAN,
                        value=AttributeValue(val_double=0),
                    )
                ),
            ]
        )
    )


def crashed_filter() -> TraceItemFilter:
    return _status_in(("crashed",))


def _one_row_per_session(key: AttributeKey, settings: ResolverSettings) -> bool:
    """Whether sessions are counted on the sessions' last state, one row each: there a count of
    rows is the exact number of sessions, where `uniq` (approximate in ClickHouse) is off by
    up to a few tenths of a percent past ~100k."""
    config = settings["search_config"]
    return key.name == SESSION_ID_INTERNAL and bool(getattr(config, "last_state", False))


def _uniq(key: AttributeKey, settings: ResolverSettings) -> Column:
    return Column(
        aggregation=AttributeAggregation(
            aggregate=(
                Function.FUNCTION_COUNT
                if _one_row_per_session(key, settings)
                else Function.FUNCTION_UNIQ
            ),
            key=key,
            extrapolation_mode=settings["extrapolation_mode"],
        )
    )


def _uniq_if(key: AttributeKey, filt: TraceItemFilter, settings: ResolverSettings) -> Column:
    return Column(
        conditional_aggregation=AttributeConditionalAggregation(
            aggregate=(
                Function.FUNCTION_COUNT
                if _one_row_per_session(key, settings)
                else Function.FUNCTION_UNIQ
            ),
            key=key,
            filter=filt,
            extrapolation_mode=settings["extrapolation_mode"],
        )
    )


def _share(key: AttributeKey, filt: TraceItemFilter, settings: ResolverSettings) -> Column:
    """uniqIf(key, filt) / uniq(key), as a double."""
    return Column(
        formula=Column.BinaryFormula(
            left=Column(
                formula=Column.BinaryFormula(
                    default_value_double=0.0,
                    left=_uniq_if(key, filt, settings),
                    op=Column.BinaryFormula.OP_MULTIPLY,
                    right=Column(literal=LiteralValue(val_double=1.0)),
                )
            ),
            op=Column.BinaryFormula.OP_DIVIDE,
            right=_uniq(key, settings),
        )
    )


def _one_minus(column: Column) -> Column.BinaryFormula:
    return Column.BinaryFormula(
        left=Column(literal=LiteralValue(val_double=1.0)),
        op=Column.BinaryFormula.OP_SUBTRACT,
        right=column,
    )


def _as_formula(column: Column) -> Column.BinaryFormula:
    return column.formula


def unhealthy_rate(_: ResolvedArguments, settings: ResolverSettings) -> Column.BinaryFormula:
    return _as_formula(_share(SESSION_ID_KEY, unhealthy_filter(), settings))


def healthy_rate(_: ResolvedArguments, settings: ResolverSettings) -> Column.BinaryFormula:
    return _one_minus(_share(SESSION_ID_KEY, unhealthy_filter(), settings))


def crash_free_rate(_: ResolvedArguments, settings: ResolverSettings) -> Column.BinaryFormula:
    return _one_minus(_share(SESSION_ID_KEY, crashed_filter(), settings))


def healthy_user_rate(_: ResolvedArguments, settings: ResolverSettings) -> Column.BinaryFormula:
    return _one_minus(_share(USER_ID_KEY, unhealthy_filter(), settings))


def crash_free_user_rate(_: ResolvedArguments, settings: ResolverSettings) -> Column.BinaryFormula:
    return _one_minus(_share(USER_ID_KEY, crashed_filter(), settings))


def marker_rate(args: ResolvedArguments, settings: ResolverSettings) -> Column.BinaryFormula:
    """The share of sessions with at least one row matching the marker's query."""
    return _as_formula(_share(SESSION_ID_KEY, cast(TraceItemFilter, args[0]), settings))


def _no_args(
    resolver: Callable[[ResolvedArguments, ResolverSettings], Column.BinaryFormula],
) -> FormulaDefinition:
    return FormulaDefinition(
        default_search_type="percentage",
        arguments=[],
        formula_resolver=resolver,
        is_aggregate=True,
        valid_arithmetic=True,
    )


SESSIONS_FORMULA_DEFINITIONS = {
    # classifier_rate(<attribute>): see classifiers.py.
    **CLASSIFIER_FORMULA_DEFINITIONS,
    "healthy_rate": _no_args(healthy_rate),
    "unhealthy_rate": _no_args(unhealthy_rate),
    "crash_free_rate": _no_args(crash_free_rate),
    "healthy_user_rate": _no_args(healthy_user_rate),
    "crash_free_user_rate": _no_args(crash_free_user_rate),
    "marker_rate": FormulaDefinition(
        default_search_type="percentage",
        arguments=[
            ValueArgumentDefinition(argument_types={"query"}, validator=if_query_validator),
        ],
        formula_resolver=marker_rate,
        is_aggregate=True,
        valid_arithmetic=True,
    ),
}
