from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, TypeAlias, TypedDict, cast

from dateutil.tz import tz
from sentry_protos.snuba.v1.attribute_conditional_aggregation_pb2 import (
    AttributeConditionalAggregation,
)
from sentry_protos.snuba.v1.endpoint_trace_item_table_pb2 import Column
from sentry_protos.snuba.v1.formula_pb2 import Literal as LiteralValue
from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeAggregation,
    AttributeKey,
    ExtrapolationMode,
    Function,
    RankedBy,
    VirtualColumnContext,
)
from sentry_protos.snuba.v1.trace_item_filter_pb2 import AndFilter, TraceItemFilter

from sentry.api.event_search import SearchFilter
from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap import constants
from sentry.search.eap.extrapolation_mode import resolve_extrapolation_mode
from sentry.search.eap.trace_metrics.types import TraceMetric, TraceMetricType
from sentry.search.eap.types import EAPResponse, SearchResolverConfig
from sentry.search.events.constants import NUMERIC_FIELD_TYPES
from sentry.search.events.types import SnubaParams

ResolvedArgument: TypeAlias = AttributeKey | str | int | float | TraceItemFilter
ResolvedArguments: TypeAlias = list[ResolvedArgument]
ProtoDefinition: TypeAlias = (
    LiteralValue
    | AttributeKey
    | AttributeAggregation
    | AttributeConditionalAggregation
    | Column.BinaryFormula
)


class ResolverSettings(TypedDict):
    extrapolation_mode: ExtrapolationMode.ValueType
    snuba_params: SnubaParams
    query_result_cache: dict[str, EAPResponse]
    search_config: SearchResolverConfig
    conditional: bool


@dataclass(frozen=True, kw_only=True)
class AttributeContext:
    """User-facing context for a Sentry-defined (non-convention) attribute.

    Mirrors the subset of the ``/attributes`` endpoint's ``expand=context``
    response that a definition can supply on its own (``brief`` and ``examples``);
    the endpoint combines this with ``isConvention``/deprecation at serialization
    time. Conventions get their context from ``sentry_conventions`` instead.
    """

    brief: str
    examples: Sequence[str] | None = None


@dataclass(frozen=True, kw_only=True)
class ResolvedColumn:
    # The alias for this column
    public_alias: (
        str  # `p95() as foo` has the public alias `foo` and `p95()` has the public alias `p95()`
    )
    # The public type for this column
    search_type: constants.SearchType
    # The internal rpc type for this column, optional as it can mostly be inferred from search_type
    internal_type: AttributeKey.Type.ValueType | None = None
    # Processor is the function run in the post process step to transform a row into the final result
    processor: Callable[[Any], Any] | None = None
    # Validator to check if the value in a query is correct
    validator: Callable[[Any], bool] | list[Callable[[Any], bool]] | None = None
    # Normalizer transforms a search value before sending to Snuba (e.g. stripping dashes from UUIDs).
    # Called after validation, before building the AttributeValue proto.
    normalizer: Callable[[Any], Any] | None = None
    # Values are stored and searched in one canonical case, so case insensitive search is skipped:
    # wrapping an indexed column like trace_id in lower() stops ClickHouse from narrowing by it.
    canonical_case: bool = False
    wildcard_allowed: bool = True
    # The series depends on who is asking or on a formula body that is not in the request.
    # The timeseries cache must not store it under a shared key.
    externally_scoped: bool = False
    # Indicates this attribute is a secondary alias for the attribute.
    # It exists for compatibility or convenience reasons and should NOT be preferred.
    secondary_alias: bool = False
    is_aggregate: bool

    def __post_init__(self) -> None:
        # Without ignore_case, snuba parses ID values as UUIDs or integers and errors on anything
        # else, so only validated and normalized values are safe to send in canonical case.
        if self.canonical_case and (self.validator is None or self.normalizer is None):
            raise ValueError(
                f"{self.public_alias} needs a validator and normalizer to use canonical_case"
            )

    def process_column(self, value: Any) -> Any:
        """Given the value from results, return a processed value if a processor is defined otherwise return it"""
        if self.processor:
            return self.processor(value)
        return value

    def normalize(
        self, value: str | float | datetime | Sequence[float] | Sequence[str]
    ) -> str | float | datetime | Sequence[float] | Sequence[str]:
        """Normalize a search value before building the AttributeValue proto.

        If a normalizer is defined, applies it to each element of a list or to the scalar value.
        Returns the value unchanged when no normalizer is set.
        """
        if self.normalizer is None:
            return value
        if isinstance(value, list):
            return cast(
                "Sequence[float] | Sequence[str]",
                [self.normalizer(item) for item in value],
            )
        return self.normalizer(value)

    def validate(self, value: Any) -> None:
        if callable(self.validator):
            if self.validator(value):
                return
            raise InvalidSearchQuery(f"{value} is an invalid value for {self.public_alias}")

        elif isinstance(self.validator, Iterable):
            for validator in self.validator:
                if validator(value):
                    return
            raise InvalidSearchQuery(f"{value} is an invalid value for {self.public_alias}")

    def allows_value(self, value: Any) -> bool:
        try:
            self.validate(value)
        except InvalidSearchQuery:
            return False
        return True

    @property
    def proto_type(self) -> AttributeKey.Type.ValueType:
        """The proto's AttributeKey type for this column"""
        if self.internal_type is not None:
            return self.internal_type
        else:
            return constants.TYPE_MAP[self.search_type]

    @property
    def proto_definition(
        self,
    ) -> ProtoDefinition:
        raise NotImplementedError


@dataclass(frozen=True, kw_only=True)
class ResolvedLiteral(ResolvedColumn):
    value: float
    is_aggregate: bool = False

    @property
    def proto_definition(self) -> Column.BinaryFormula:
        """rpc doesn't understand a bare literal, so we return a no-op formula"""
        return Column.BinaryFormula(
            op=constants.ARITHMETIC_OPERATOR_MAP["plus"],
            left=Column(literal=LiteralValue(val_double=self.value)),
            right=Column(literal=LiteralValue(val_double=0)),
        )


@dataclass(frozen=True, kw_only=True)
class ResolvedAttribute(ResolvedColumn):
    # The internal rpc alias for this column
    internal_name: str
    is_aggregate: bool = field(default=False, init=False)
    # There are columns in RPC that are available but we don't want rendered to the user
    private: bool = False
    replacement: str | None = field(default=None)
    deprecation_status: str | None = field(default=None)
    # User-facing context for this Sentry-defined attribute. Only set for
    # attributes that aren't sentry-conventions (those get their context from
    # `sentry_conventions`); briefs/examples sourced from Seer's
    # `attributes_reference.py`.
    context: AttributeContext | None = field(default=None)

    @property
    def proto_definition(self) -> AttributeKey:
        """The definition of this function as needed by the RPC"""
        return AttributeKey(
            name=self.internal_name,
            type=self.proto_type,
        )


@dataclass
class BaseArgumentDefinition:
    # The public alias for the default arg, the SearchResolver will resolve this value
    default_arg: str | None = None
    # Validator to check if the value is allowed for this argument
    validator: Callable[[str], bool] | None = None
    # Whether this argument is completely ignored, used for `count()`
    ignored: bool = False


@dataclass
class ValueArgumentDefinition(BaseArgumentDefinition):
    # the type of the argument itself, if the type is a non-string you should ensure an appropriate validator is provided to avoid conversion errors
    argument_types: set[Literal["integer", "string", "number", "query"]] | None = None


@dataclass
class AttributeArgumentDefinition(BaseArgumentDefinition):
    # the allowed types of data stored in the attribute
    attribute_types: set[constants.SearchType] | None = None
    field_allowlist: set[str] | None = None


@dataclass
class NumericArgumentDefinition(AttributeArgumentDefinition):
    """Helper so we don't have to define types everywhere"""

    attribute_types: set[constants.SearchType] | None = field(
        default_factory=lambda: {
            "duration",
            *NUMERIC_FIELD_TYPES,
            *constants.SIZE_TYPE,
            *constants.DURATION_TYPE,
        }
    )


@dataclass
class VirtualColumnDefinition:
    constructor: Callable[[SnubaParams, Any], VirtualColumnContext]
    # Need a type for the attributes endpoint
    search_type: constants.SearchType
    secondary_alias: bool = False
    # Allows additional processing to the term after its been resolved
    term_resolver: (
        Callable[
            [str | list[str]],
            int | str | list[int] | list[str],
        ]
        | None
    ) = None
    filter_column: str | None = None
    default_value: str | None = None
    # Processor is the function run in the post process step to transform a row into the final result
    processor: Callable[[Any], Any] | None = None
    # The raw source column to use for ORDER BY instead of the virtual column.
    # When set, sorting uses this column (with original values) rather than the
    # transformed virtual column values, which may not sort in the desired order.
    sort_column: str | None = None
    # User-facing context (brief/examples) surfaced by the /attributes endpoint.
    context: AttributeContext | None = None
    # The constructor reads the requesting user, so the resolved value is not shared.
    externally_scoped: bool = False


@dataclass(frozen=True, kw_only=True)
class ResolvedFunction(ResolvedColumn):
    """
    A Function should be used as a non-attribute column, this means an aggregate or formula is a type of function.
    The function is considered resolved when it can be passed in directly to the RPC (typically meaning arguments are resolved).
    """

    is_aggregate: bool
    default_value: float | None = None

    @property
    def proto_definition(
        self,
    ) -> Column.BinaryFormula | AttributeAggregation | AttributeConditionalAggregation:
        raise NotImplementedError()

    @property
    def proto_type(self) -> AttributeKey.Type.ValueType:
        return constants.TYPE_MAP[self.search_type]


@dataclass(frozen=True, kw_only=True)
class ResolvedFormula(ResolvedFunction):
    """
    A formula is a type of function that may accept a parameter, it divides an attribute, aggregate or formula by another.
    The FormulaDefinition contains a method `resolve`, which takes in the argument passed into the function and returns the resolved formula.
    For example if the user queries for `http_response_rate(5), the FormulaDefinition calles `resolve` with the argument `5` and returns the `ResolvedFormula`.
    """

    formula: Column.BinaryFormula

    @property
    def proto_definition(self) -> Column.BinaryFormula:
        """The definition of this function as needed by the RPC"""
        return self.formula


@dataclass(frozen=True, kw_only=True)
class ResolvedTraceMetricFormula(ResolvedFormula):
    trace_metric: TraceMetric | None


@dataclass(frozen=True, kw_only=True)
class ResolvedMultiTraceMetricFormula(ResolvedFormula):
    """A formula that reads from several trace metrics at once."""

    trace_metrics: frozenset[TraceMetric]


@dataclass(frozen=True, kw_only=True)
class ResolvedAggregate(ResolvedFunction):
    """
    An aggregate is the most primitive type of function, these are the ones that are availble via the RPC directly and contain no logic
    Examples of this are `sum()` and `avg()`.
    """

    # The internal rpc alias for this column
    internal_name: Function.ValueType
    extrapolation_mode: ExtrapolationMode.ValueType
    is_aggregate: bool = field(default=True, init=False)
    ranked_by: RankedBy | None = None
    # Only for aggregates, we only support functions with 1 argument right now
    argument: AttributeKey | None = None

    @property
    def proto_definition(self) -> AttributeAggregation:
        """The definition of this function as needed by the RPC"""
        if self.default_value is not None:
            if self.proto_type == constants.INT:
                return AttributeAggregation(
                    aggregate=self.internal_name,
                    key=self.argument,
                    label=self.public_alias,
                    extrapolation_mode=self.extrapolation_mode,
                    default_value_int64=int(self.default_value),
                    ranked_by=self.ranked_by,
                )
            else:
                return AttributeAggregation(
                    aggregate=self.internal_name,
                    key=self.argument,
                    label=self.public_alias,
                    extrapolation_mode=self.extrapolation_mode,
                    default_value_double=self.default_value,
                    ranked_by=self.ranked_by,
                )
        else:
            return AttributeAggregation(
                aggregate=self.internal_name,
                key=self.argument,
                label=self.public_alias,
                extrapolation_mode=self.extrapolation_mode,
                ranked_by=self.ranked_by,
            )


@dataclass(frozen=True, kw_only=True)
class ResolvedTraceMetricAggregate(ResolvedFunction):
    # The internal rpc alias for this column
    internal_name: Function.ValueType
    extrapolation_mode: ExtrapolationMode.ValueType
    # The attribute to conditionally aggregate on
    key: AttributeKey

    is_aggregate: bool = field(default=True, init=False)
    trace_metric: TraceMetric | None
    trace_filter: TraceItemFilter | None
    # Only required for ordered aggregates such as `last`
    ranked_by: RankedBy | None = None

    @property
    def proto_definition(
        self,
    ) -> AttributeAggregation | AttributeConditionalAggregation:
        if self.trace_metric is None and self.trace_filter is None:
            if self.default_value is not None:
                if self.proto_type == constants.INT:
                    return AttributeAggregation(
                        aggregate=self.internal_name,
                        key=self.key,
                        label=self.public_alias,
                        extrapolation_mode=self.extrapolation_mode,
                        ranked_by=self.ranked_by,
                        default_value_int64=int(self.default_value),
                    )
                else:
                    return AttributeAggregation(
                        aggregate=self.internal_name,
                        key=self.key,
                        label=self.public_alias,
                        extrapolation_mode=self.extrapolation_mode,
                        ranked_by=self.ranked_by,
                        default_value_double=self.default_value,
                    )
            else:
                return AttributeAggregation(
                    aggregate=self.internal_name,
                    key=self.key,
                    label=self.public_alias,
                    extrapolation_mode=self.extrapolation_mode,
                    ranked_by=self.ranked_by,
                )

        if self.trace_filter is None and self.trace_metric is not None:
            trace_filter = self.trace_metric.get_filter()
        elif self.trace_filter is not None and self.trace_metric is None:
            trace_filter = self.trace_filter
        elif self.trace_filter is not None and self.trace_metric is not None:
            trace_filter = TraceItemFilter(
                and_filter=AndFilter(filters=[self.trace_metric.get_filter(), self.trace_filter])
            )

        if self.default_value is not None:
            if self.proto_type == constants.INT:
                return AttributeConditionalAggregation(
                    aggregate=self.internal_name,
                    key=self.key,
                    filter=trace_filter,
                    label=self.public_alias,
                    extrapolation_mode=self.extrapolation_mode,
                    ranked_by=self.ranked_by,
                    default_value_int64=int(self.default_value),
                )
            else:
                return AttributeConditionalAggregation(
                    aggregate=self.internal_name,
                    key=self.key,
                    filter=trace_filter,
                    label=self.public_alias,
                    extrapolation_mode=self.extrapolation_mode,
                    ranked_by=self.ranked_by,
                    default_value_double=self.default_value,
                )
        else:
            return AttributeConditionalAggregation(
                aggregate=self.internal_name,
                key=self.key,
                filter=trace_filter,
                label=self.public_alias,
                extrapolation_mode=self.extrapolation_mode,
                ranked_by=self.ranked_by,
            )


@dataclass(frozen=True, kw_only=True)
class ResolvedConditionalAggregate(ResolvedFunction):
    # The internal rpc alias for this column
    internal_name: Function.ValueType
    extrapolation_mode: ExtrapolationMode.ValueType
    # The condition to filter on
    trace_filter: TraceItemFilter
    # The attribute to conditionally aggregate on
    key: AttributeKey
    # Only required for OrderedAggregationDefinitions
    ranked_by: RankedBy | None = None

    is_aggregate: bool = field(default=True, init=False)

    @property
    def proto_definition(self) -> AttributeConditionalAggregation:
        """The definition of this function as needed by the RPC"""
        if self.default_value is not None:
            if self.proto_type == constants.INT:
                return AttributeConditionalAggregation(
                    aggregate=self.internal_name,
                    key=self.key,
                    filter=self.trace_filter,
                    label=self.public_alias,
                    extrapolation_mode=self.extrapolation_mode,
                    default_value_int64=int(self.default_value),
                    ranked_by=self.ranked_by,
                )
            else:
                return AttributeConditionalAggregation(
                    aggregate=self.internal_name,
                    key=self.key,
                    filter=self.trace_filter,
                    label=self.public_alias,
                    extrapolation_mode=self.extrapolation_mode,
                    default_value_double=self.default_value,
                    ranked_by=self.ranked_by,
                )
        else:
            return AttributeConditionalAggregation(
                aggregate=self.internal_name,
                key=self.key,
                filter=self.trace_filter,
                label=self.public_alias,
                extrapolation_mode=self.extrapolation_mode,
                ranked_by=self.ranked_by,
            )


@dataclass(frozen=True, kw_only=True)
class ResolvedEquation(ResolvedFunction):
    operator: Column.BinaryFormula.Op.ValueType
    lhs: Column | None
    rhs: Column | None

    @property
    def proto_definition(self) -> Column.BinaryFormula:
        return Column.BinaryFormula(
            op=self.operator,
            left=self.lhs,
            right=self.rhs,
        )


@dataclass(kw_only=True)
class FunctionDefinition:
    """
    The FunctionDefinition is a base class for defining a function, a function is a non-attribute column.
    """

    # The list of arguments for this function
    arguments: list[ValueArgumentDefinition | AttributeArgumentDefinition]
    # The search_type the argument should be the default type for this column
    default_search_type: constants.SearchType
    # Try to infer the search type from the function arguments
    infer_search_type_from_arguments: bool = True
    # The internal rpc type for this function, optional as it can mostly be inferred from search_type
    internal_type: AttributeKey.Type.ValueType | None = None
    # Extrapolation mode to be used
    extrapolation_mode_override: ExtrapolationMode.ValueType | None = None
    # Processor is the function run in the post process step to transform a row into the final result
    processor: Callable[[Any], Any] | None = None
    # if a function is private, assume it can't be used unless it's provided in `SearchResolverConfig.functions_acl`
    private: bool = False
    # Usable in arithmetic
    valid_arithmetic: bool = False

    @property
    def required_arguments(
        self,
    ) -> list[ValueArgumentDefinition | AttributeArgumentDefinition]:
        return [arg for arg in self.arguments if arg.default_arg is None and not arg.ignored]

    def resolve(
        self,
        alias: str,
        search_type: constants.SearchType,
        resolved_arguments: ResolvedArguments,
        snuba_params: SnubaParams,
        query_result_cache: dict[str, EAPResponse],
        search_config: SearchResolverConfig,
        default_value: float | None = None,
        externally_scoped: bool = False,
    ) -> ResolvedFunction:
        raise NotImplementedError()


@dataclass(kw_only=True)
class AggregateDefinition(FunctionDefinition):
    # The type of aggregation (ex. sum, avg)
    internal_function: Function.ValueType
    # An optional function that takes in the resolved argument and returns the
    # attribute key to aggregate on. If not provided, assumes the aggregate is
    # on the first argument.
    attribute_resolver: Callable[[ResolvedArgument], AttributeKey] | None = None

    def resolve(
        self,
        alias: str,
        search_type: constants.SearchType,
        resolved_arguments: ResolvedArguments,
        snuba_params: SnubaParams,
        query_result_cache: dict[str, EAPResponse],
        search_config: SearchResolverConfig,
        default_value: float | None = None,
        externally_scoped: bool = False,
    ) -> ResolvedFunction:
        if len(resolved_arguments) > len(self.arguments):
            raise InvalidSearchQuery(
                f"Aggregates expects exactly {len(self.arguments)} argument, got {len(resolved_arguments)}"
            )

        resolved_attribute = None
        trace_filter = None

        for index, arg_definition in enumerate(self.arguments):
            resolved_argument = resolved_arguments[index]
            # Current assumption is that there should only be 1 attribute per aggregate
            if isinstance(arg_definition, AttributeArgumentDefinition):
                if not isinstance(resolved_argument, AttributeKey):
                    raise InvalidSearchQuery("Aggregates accept attribute keys only")
                if self.attribute_resolver is not None:
                    resolved_attribute = self.attribute_resolver(resolved_argument)
                else:
                    resolved_attribute = resolved_argument
            elif isinstance(resolved_argument, TraceItemFilter):
                trace_filter = resolved_argument

        if trace_filter is not None:
            if resolved_attribute is None:
                raise InvalidSearchQuery(f"{alias} requires an attribute to aggregate on")
            return ResolvedConditionalAggregate(
                public_alias=alias,
                internal_name=self.internal_function,
                search_type=search_type,
                internal_type=self.internal_type,
                processor=self.processor,
                trace_filter=trace_filter,
                extrapolation_mode=resolve_extrapolation_mode(
                    search_config, self.extrapolation_mode_override
                ),
                key=resolved_attribute,
                default_value=default_value,
                externally_scoped=externally_scoped,
            )
        else:
            return ResolvedAggregate(
                public_alias=alias,
                internal_name=self.internal_function,
                search_type=search_type,
                internal_type=self.internal_type,
                processor=self.processor,
                extrapolation_mode=resolve_extrapolation_mode(
                    search_config, self.extrapolation_mode_override
                ),
                argument=resolved_attribute,
                default_value=default_value,
                externally_scoped=externally_scoped,
            )


@dataclass(kw_only=True)
class OrderedAggregationDefinition(AggregateDefinition):
    def resolve(
        self,
        alias: str,
        search_type: constants.SearchType,
        resolved_arguments: ResolvedArguments,
        snuba_params: SnubaParams,
        query_result_cache: dict[str, EAPResponse],
        search_config: SearchResolverConfig,
        default_value: float | None = None,
        externally_scoped: bool = False,
    ) -> ResolvedFunction:
        if len(resolved_arguments) > len(self.arguments):
            raise InvalidSearchQuery(
                f"Aggregates expects exactly {len(self.arguments)} argument, got {len(resolved_arguments)}"
            )

        resolved_attributes = []
        trace_filter = None

        for index, arg_definition in enumerate(self.arguments):
            resolved_argument = resolved_arguments[index]
            if isinstance(arg_definition, AttributeArgumentDefinition):
                if not isinstance(resolved_argument, AttributeKey):
                    raise InvalidSearchQuery("Aggregates accept attribute keys only")
                if self.attribute_resolver is not None:
                    resolved_attributes.append(self.attribute_resolver(resolved_argument))
                else:
                    resolved_attributes.append(resolved_argument)
            elif isinstance(resolved_argument, TraceItemFilter):
                trace_filter = resolved_argument

        if len(resolved_attributes) != 2:
            raise InvalidSearchQuery(
                "This function needs a column to retrieve and what to order by"
            )

        resolved_key, resolved_order_by = resolved_attributes[0], resolved_attributes[1]

        # RankedBy takes a Sort type, but other than semver this isn't actually implemented in snuba, and is
        # currently only included for completeness since ranked by can use DEFAULT without any issue

        if trace_filter is not None:
            return ResolvedConditionalAggregate(
                public_alias=alias,
                internal_name=self.internal_function,
                search_type=search_type,
                internal_type=self.internal_type,
                processor=self.processor,
                trace_filter=trace_filter,
                extrapolation_mode=resolve_extrapolation_mode(
                    search_config, self.extrapolation_mode_override
                ),
                key=resolved_key,
                ranked_by=RankedBy(key=resolved_order_by),
                default_value=default_value,
                externally_scoped=externally_scoped,
            )
        else:
            return ResolvedAggregate(
                public_alias=alias,
                internal_name=self.internal_function,
                search_type=search_type,
                internal_type=self.internal_type,
                processor=self.processor,
                extrapolation_mode=resolve_extrapolation_mode(
                    search_config, self.extrapolation_mode_override
                ),
                argument=resolved_key,
                ranked_by=RankedBy(key=resolved_order_by),
                default_value=default_value,
                externally_scoped=externally_scoped,
            )


@dataclass(kw_only=True)
class TraceMetricAggregateDefinition(AggregateDefinition):
    offset = 0
    expected_args = 4
    # Ordered aggregates such as `last` pick the value at the max/min of this attribute
    ranked_by: AttributeKey | None = None

    def __post_init__(self) -> None:
        validate_trace_metric_aggregate_arguments(self.arguments, self.offset, self.expected_args)

    def resolve(
        self,
        alias: str,
        search_type: constants.SearchType,
        resolved_arguments: ResolvedArguments,
        snuba_params: SnubaParams,
        query_result_cache: dict[str, EAPResponse],
        search_config: SearchResolverConfig,
        default_value: float | None = None,
        externally_scoped: bool = False,
    ) -> ResolvedFunction:
        if not isinstance(resolved_arguments[self.offset], AttributeKey):
            raise InvalidSearchQuery(
                f"Trace metric aggregates expect argument {self.offset} to be of type AttributeArgumentDefinition"
            )

        trace_metric = extract_trace_metric_aggregate_arguments(
            resolved_arguments, offset=self.offset
        )
        resolved_attribute = resolved_arguments[self.offset]
        is_histogram = is_histogram_metric(search_config, trace_metric)
        # Snuba only reads histogram buckets for 'value'
        if is_histogram and (
            self.internal_function not in HISTOGRAM_BUCKET_FUNCTIONS
            or resolved_attribute
            != AttributeKey(name="sentry.value", type=AttributeKey.Type.TYPE_DOUBLE)
        ):
            raise InvalidSearchQuery(f"{alias} is not supported for histogram metrics")
        # For histograms we do not want the resolver optimizing sentry.value away.
        if self.attribute_resolver is not None and not is_histogram:
            resolved_attribute = self.attribute_resolver(resolved_attribute)

        if (
            trace_metric is not None
            and trace_metric.metric_type == "counter"
            and self.internal_function == Function.FUNCTION_COUNT
        ):
            # A count of 'counter' rows is irrelevant, but here is a nice error for robots.
            raise InvalidSearchQuery(
                "count is not supported for counter metrics, use sum, per_second, or per_minute instead"
            )

        # The unit in the metric_unit field belongs to the metric's value, so only
        # aggregates of `value` take it. Other attributes keep their own search type.
        resolved_search_type = search_type
        if (
            trace_metric
            and trace_metric.metric_unit
            and cast(AttributeKey, resolved_attribute).name == "sentry.value"
            and self.internal_function not in [Function.FUNCTION_COUNT, Function.FUNCTION_UNIQ]
        ):
            if (
                trace_metric.metric_unit in constants.DURATION_TYPE
                or trace_metric.metric_unit in constants.SIZE_TYPE
            ):
                resolved_search_type = trace_metric.metric_unit

        return ResolvedTraceMetricAggregate(
            public_alias=alias,
            internal_name=self.internal_function,
            search_type=resolved_search_type,
            internal_type=self.internal_type,
            processor=self.processor,
            extrapolation_mode=resolve_extrapolation_mode(
                search_config, self.extrapolation_mode_override
            ),
            key=cast(AttributeKey, resolved_attribute),
            trace_metric=trace_metric,
            trace_filter=(
                cast(TraceItemFilter, resolved_arguments[0])
                if isinstance(self, ConditionalTraceMetricAggregateDefinition)
                else None
            ),
            ranked_by=RankedBy(key=self.ranked_by) if self.ranked_by is not None else None,
            default_value=default_value,
            externally_scoped=externally_scoped,
        )


@dataclass(kw_only=True)
class ConditionalTraceMetricAggregateDefinition(TraceMetricAggregateDefinition):
    offset = 1
    expected_args = 5


@dataclass(kw_only=True)
class ConditionalAggregateDefinition(AggregateDefinition):
    """
    The definition of a conditional aggregation,
    Conditionally aggregates the `key`, if it passes the `filter`.
    The type of aggregation is defined by the `internal_name`.
    The `filter` is returned by the `filter_resolver` function which takes in the args from the user and returns a `TraceItemFilter`.
    """

    # A function that takes in the resolved argument and returns the condition to filter on and the key to aggregate on
    aggregate_resolver: Callable[[ResolvedArguments], tuple[AttributeKey, TraceItemFilter]]

    def resolve(
        self,
        alias: str,
        search_type: constants.SearchType,
        resolved_arguments: ResolvedArguments,
        snuba_params: SnubaParams,
        query_result_cache: dict[str, EAPResponse],
        search_config: SearchResolverConfig,
        default_value: float | None = None,
        externally_scoped: bool = False,
    ) -> ResolvedFunction:
        key, aggregate_filter = self.aggregate_resolver(resolved_arguments)
        return ResolvedConditionalAggregate(
            public_alias=alias,
            internal_name=self.internal_function,
            search_type=search_type,
            internal_type=self.internal_type,
            trace_filter=aggregate_filter,
            key=key,
            processor=self.processor,
            extrapolation_mode=resolve_extrapolation_mode(
                search_config, self.extrapolation_mode_override
            ),
            default_value=default_value,
            externally_scoped=externally_scoped,
        )


@dataclass(kw_only=True)
class FormulaDefinition(FunctionDefinition):
    # A function that takes in the resolved argument and returns a Column.BinaryFormula
    formula_resolver: Callable[[ResolvedArguments, ResolverSettings], Column.BinaryFormula]
    is_aggregate: bool

    @property
    def required_arguments(
        self,
    ) -> list[ValueArgumentDefinition | AttributeArgumentDefinition]:
        return [arg for arg in self.arguments if arg.default_arg is None and not arg.ignored]

    def resolve(
        self,
        alias: str,
        search_type: constants.SearchType,
        resolved_arguments: list[AttributeKey | Any],
        snuba_params: SnubaParams,
        query_result_cache: dict[str, EAPResponse],
        search_config: SearchResolverConfig,
        default_value: float | None = None,
        externally_scoped: bool = False,
    ) -> ResolvedFunction:
        resolver_settings = ResolverSettings(
            extrapolation_mode=resolve_extrapolation_mode(
                search_config, self.extrapolation_mode_override
            ),
            snuba_params=snuba_params,
            query_result_cache=query_result_cache,
            search_config=search_config,
            conditional=False,
        )

        return ResolvedFormula(
            public_alias=alias,
            search_type=search_type,
            formula=self.formula_resolver(resolved_arguments, resolver_settings),
            is_aggregate=self.is_aggregate,
            internal_type=self.internal_type,
            processor=self.processor,
            default_value=default_value,
            externally_scoped=externally_scoped,
        )


@dataclass(kw_only=True)
class TraceMetricFormulaDefinition(FormulaDefinition):
    offset = 0
    expected_args = 4

    def __post_init__(self) -> None:
        validate_trace_metric_aggregate_arguments(
            self.arguments, offset=self.offset, expected_args=self.expected_args
        )

    def resolve(
        self,
        alias: str,
        search_type: constants.SearchType,
        resolved_arguments: list[AttributeKey | Any],
        snuba_params: SnubaParams,
        query_result_cache: dict[str, EAPResponse],
        search_config: SearchResolverConfig,
        default_value: float | None = None,
        externally_scoped: bool = False,
    ) -> ResolvedFunction:
        resolver_settings = ResolverSettings(
            extrapolation_mode=resolve_extrapolation_mode(
                search_config, self.extrapolation_mode_override
            ),
            snuba_params=snuba_params,
            query_result_cache=query_result_cache,
            search_config=search_config,
            conditional=isinstance(self, ConditionalTraceMetricFormulaDefinition),
        )

        trace_metric = extract_trace_metric_aggregate_arguments(
            resolved_arguments, offset=self.offset
        )

        return ResolvedTraceMetricFormula(
            public_alias=alias,
            search_type=search_type,
            formula=self.formula_resolver(
                resolved_arguments,
                resolver_settings,
            ),
            is_aggregate=self.is_aggregate,
            internal_type=self.internal_type,
            processor=self.processor,
            trace_metric=trace_metric,
            default_value=default_value,
            externally_scoped=externally_scoped,
        )


@dataclass(kw_only=True)
class ConditionalTraceMetricFormulaDefinition(TraceMetricFormulaDefinition):
    offset = 1
    expected_args = 5


@dataclass(kw_only=True)
class MultiTraceMetricFormulaDefinition(FormulaDefinition):
    """
    A formula over several trace metrics at once.

    Uses `trace_metrics_resolver` to derive the metrics the formula reads.
    """

    trace_metrics_resolver: Callable[[ResolvedArguments], frozenset[TraceMetric]]

    def resolve(
        self,
        alias: str,
        search_type: constants.SearchType,
        resolved_arguments: list[AttributeKey | Any],
        snuba_params: SnubaParams,
        query_result_cache: dict[str, EAPResponse],
        search_config: SearchResolverConfig,
        default_value: float | None = None,
        externally_scoped: bool = False,
    ) -> ResolvedFunction:
        resolver_settings = ResolverSettings(
            extrapolation_mode=resolve_extrapolation_mode(
                search_config, self.extrapolation_mode_override
            ),
            snuba_params=snuba_params,
            query_result_cache=query_result_cache,
            search_config=search_config,
            conditional=False,
        )

        return ResolvedMultiTraceMetricFormula(
            public_alias=alias,
            search_type=search_type,
            formula=self.formula_resolver(resolved_arguments, resolver_settings),
            is_aggregate=self.is_aggregate,
            internal_type=self.internal_type,
            processor=self.processor,
            default_value=default_value,
            trace_metrics=self.trace_metrics_resolver(resolved_arguments),
            externally_scoped=externally_scoped,
        )


def simple_sentry_field(
    field: str,
    search_type: constants.SearchType = "string",
    context: AttributeContext | None = None,
) -> ResolvedAttribute:
    """For a good number of fields, the public alias matches the internal alias
    without the `sentry.` suffix. This helper functions makes defining them easier"""
    return ResolvedAttribute(
        public_alias=field,
        internal_name=f"sentry.{field}",
        search_type=search_type,
        context=context,
    )


def simple_measurements_field(
    field: str,
    search_type: constants.SearchType = "number",
    secondary_alias: bool = False,
    context: AttributeContext | None = None,
) -> ResolvedAttribute:
    """For a good number of fields, the public alias matches the internal alias
    with the `measurements.` prefix. This helper functions makes defining them easier"""
    return ResolvedAttribute(
        public_alias=f"measurements.{field}",
        internal_name=field,
        search_type=search_type,
        secondary_alias=secondary_alias,
        context=context,
    )


def datetime_processor(datetime_value: str | float) -> str:
    if isinstance(datetime_value, float):
        # assumes that the timestamp is in seconds
        return datetime.fromtimestamp(datetime_value).replace(tzinfo=tz.tzutc()).isoformat()
    return datetime.fromisoformat(datetime_value).replace(tzinfo=tz.tzutc()).isoformat()


def project_context_constructor(
    column_name: str,
) -> Callable[[SnubaParams, Any], VirtualColumnContext]:
    def context_constructor(params: SnubaParams, _resolver: Any) -> VirtualColumnContext:
        return VirtualColumnContext(
            from_column_name="sentry.project_id",
            to_column_name=column_name,
            value_map={
                str(project_id): project_name
                for project_id, project_name in params.project_id_map.items()
            },
        )

    return context_constructor


def project_term_resolver(
    raw_value: str | list[str],
) -> list[int] | int:
    if isinstance(raw_value, list):
        return [int(val) for val in raw_value]
    else:
        return int(raw_value)


@dataclass(frozen=True)
class ColumnDefinitions:
    aggregates: dict[str, AggregateDefinition]
    formulas: dict[str, FormulaDefinition]
    columns: dict[str, ResolvedAttribute]
    contexts: dict[str, VirtualColumnDefinition]
    trace_item_type: TraceItemType.ValueType
    filter_aliases: Mapping[str, Callable[[SnubaParams, SearchFilter, Any], list[SearchFilter]]]
    alias_to_column: Callable[[str], str | None] | None
    column_to_alias: Callable[[str], str | None] | None
    aggregate_deprecations: dict[str, AggregateDefinition] | None = None


def attribute_key_to_tuple(
    attribute_key: AttributeKey,
) -> tuple[str, AttributeKey.Type.ValueType]:
    return (attribute_key.name, attribute_key.type)


def count_argument_resolver_optimized(
    always_present_attributes: list[AttributeKey],
) -> Callable[[ResolvedArgument], AttributeKey]:
    always_present_attributes_set = {
        attribute_key_to_tuple(attribute) for attribute in always_present_attributes
    }

    def count_argument_resolver(resolved_argument: ResolvedArgument) -> AttributeKey:
        if not isinstance(resolved_argument, AttributeKey):
            raise InvalidSearchQuery("Aggregates accept attribute keys only")

        if attribute_key_to_tuple(resolved_argument) in always_present_attributes_set:
            return AttributeKey(name="sentry.project_id", type=AttributeKey.Type.TYPE_INT)

        return resolved_argument

    return count_argument_resolver


def validate_trace_metric_aggregate_arguments(
    arguments: list[ValueArgumentDefinition | AttributeArgumentDefinition],
    offset: int = 0,
    expected_args: int = 4,
) -> None:
    if len(arguments) != expected_args:
        raise InvalidSearchQuery(
            f"Trace metric aggregates expects exactly {expected_args} arguments to be defined, got {len(arguments)}"
        )

    if not isinstance(arguments[offset], AttributeArgumentDefinition):
        raise InvalidSearchQuery(
            f"Trace metric aggregates expect argument {offset} to be of type AttributeArgumentDefinition"
        )

    for i in range(offset + 1, expected_args):
        if not isinstance(arguments[i], ValueArgumentDefinition):
            raise InvalidSearchQuery(
                f"Trace metric aggregates expects argument {i} to be of type ValueArgumentDefinition"
            )


HISTOGRAM_BUCKET_FUNCTIONS = {
    Function.FUNCTION_COUNT,
    Function.FUNCTION_SUM,
    Function.FUNCTION_AVG,
    Function.FUNCTION_MIN,
    Function.FUNCTION_MAX,
    Function.FUNCTION_P50,
    Function.FUNCTION_P75,
    Function.FUNCTION_P90,
    Function.FUNCTION_P95,
    Function.FUNCTION_P99,
}


def is_histogram_metric(
    search_config: SearchResolverConfig, trace_metric: TraceMetric | None
) -> bool:
    if trace_metric is None or trace_metric.metric_type != "histogram":
        return False
    if not search_config.otlp_histograms:
        raise InvalidSearchQuery("Invalid parameter histogram")
    return True


def extract_trace_metric_aggregate_arguments(
    resolved_arguments: ResolvedArguments,
    offset: int = 0,
) -> TraceMetric | None:
    if all(
        isinstance(resolved_argument, str) and resolved_argument != ""
        for resolved_argument in resolved_arguments[offset + 1 :]
    ):
        # a metric was passed
        return TraceMetric(
            metric_name=cast(str, resolved_arguments[offset + 1]),
            metric_type=cast(TraceMetricType, resolved_arguments[offset + 2]),
            metric_unit=(
                None
                if resolved_arguments[offset + 3] == "-"
                else cast(str, resolved_arguments[offset + 3])
            ),
        )
    elif all(resolved_argument == "" for resolved_argument in resolved_arguments[offset + 1 :]):
        # no metrics were specified, assume we query all metrics
        return None

    raise InvalidSearchQuery(
        f"Trace metric aggregates expect the full metric to be specified, got name:{resolved_arguments[offset + 1]} type:{resolved_arguments[offset + 2]} unit:{resolved_arguments[offset + 3]}"
    )
