import math
import re
from collections.abc import Collection, Iterable, Mapping
from datetime import datetime
from typing import Literal, Protocol, cast

from google.protobuf.timestamp_pb2 import Timestamp
from sentry_conventions.attributes import ATTRIBUTE_METADATA as ATTRIBUTE_METADATA
from sentry_protos.snuba.v1.endpoint_time_series_pb2 import TimeSeriesRequest
from sentry_protos.snuba.v1.endpoint_trace_item_attributes_pb2 import TraceItemAttributeNamesRequest
from sentry_protos.snuba.v1.request_common_pb2 import PageToken, RequestMeta
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey
from sentry_protos.snuba.v1.trace_item_filter_pb2 import ExistsFilter, OrFilter, TraceItemFilter

from sentry.discover.arithmetic import ArithmeticError, parse_arithmetic, resolve_arithmetic
from sentry.exceptions import InvalidSearchQuery
from sentry.explore.models import ExploreSavedFormula, KindItemTypes, ParamItemTypes
from sentry.search.eap.columns import ColumnDefinitions, ResolvedAttribute
from sentry.search.eap.constants import (
    ARRAY,
    BOOLEAN,
    DEFAULT_STATS_MAX_BUCKETS,
    MAX_STATS_REQUEST_ATTRIBUTES,
    MAX_STATS_RESPONSE_ROWS,
    SENTRY_INTERNAL_PREFIXES,
    STRING,
    TYPE_MAP,
    SearchType,
)
from sentry.search.eap.occurrences.attributes import (
    OCCURRENCE_ATTRIBUTE_DEFINITIONS,
    OCCURRENCE_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    OCCURRENCE_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    OCCURRENCE_PRIVATE_ATTRIBUTE_PREFIXES,
    OCCURRENCE_PRIVATE_ATTRIBUTES,
    OCCURRENCE_REPLACEMENT_ATTRIBUTES,
    OCCURRENCE_REPLACEMENT_MAP,
)
from sentry.search.eap.occurrences.definitions import OCCURRENCE_DEFINITIONS
from sentry.search.eap.ourlogs.attributes import (
    LOGS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    LOGS_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    LOGS_PRIVATE_ATTRIBUTE_PREFIXES,
    LOGS_PRIVATE_ATTRIBUTES,
    LOGS_REPLACEMENT_ATTRIBUTES,
    LOGS_REPLACEMENT_MAP,
    OURLOG_ATTRIBUTE_DEFINITIONS,
)
from sentry.search.eap.ourlogs.definitions import OURLOG_DEFINITIONS
from sentry.search.eap.preprod_size.attributes import (
    PREPROD_SIZE_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
)
from sentry.search.eap.profile_functions.attributes import (
    PROFILE_FUNCTIONS_ATTRIBUTE_DEFINITIONS,
    PROFILE_FUNCTIONS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    PROFILE_FUNCTIONS_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    PROFILE_FUNCTIONS_PRIVATE_ATTRIBUTE_PREFIXES,
    PROFILE_FUNCTIONS_PRIVATE_ATTRIBUTES,
    PROFILE_FUNCTIONS_REPLACEMENT_ATTRIBUTES,
    PROFILE_FUNCTIONS_REPLACEMENT_MAP,
)
from sentry.search.eap.profile_functions.definitions import PROFILE_FUNCTIONS_DEFINITIONS
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.sessions.attributes import (
    SESSIONS_ATTRIBUTE_DEFINITIONS,
    SESSIONS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
)
from sentry.search.eap.sessions.definitions import SESSIONS_DEFINITIONS
from sentry.search.eap.spans.attributes import (
    SPAN_ATTRIBUTE_DEFINITIONS,
    SPAN_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    SPANS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    SPANS_PRIVATE_ATTRIBUTE_PREFIXES,
    SPANS_PRIVATE_ATTRIBUTES,
    SPANS_REPLACEMENT_ATTRIBUTES,
    SPANS_REPLACEMENT_MAP,
)
from sentry.search.eap.spans.definitions import SPAN_DEFINITIONS
from sentry.search.eap.trace_metrics.attributes import (
    TRACE_METRICS_ATTRIBUTE_DEFINITIONS,
    TRACE_METRICS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    TRACE_METRICS_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    TRACE_METRICS_PRIVATE_ATTRIBUTE_PREFIXES,
    TRACE_METRICS_PRIVATE_ATTRIBUTES,
    TRACE_METRICS_REPLACEMENT_ATTRIBUTES,
    TRACE_METRICS_REPLACEMENT_MAP,
)
from sentry.search.eap.trace_metrics.definitions import TRACE_METRICS_DEFINITIONS
from sentry.search.eap.types import (
    AttributeSource,
    AttributeSourceType,
    ColumnType,
    SupportedTraceItemType,
)
from sentry.utils import snuba_rpc
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor


def add_start_end_conditions(
    in_msg: TimeSeriesRequest, start: datetime, end: datetime
) -> TimeSeriesRequest:
    start_time_proto = Timestamp()
    start_time_proto.FromDatetime(start)
    end_time_proto = Timestamp()
    end_time_proto.FromDatetime(end)
    in_msg.meta.start_timestamp.CopyFrom(start_time_proto)
    in_msg.meta.end_timestamp.CopyFrom(end_time_proto)

    return in_msg


INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS: dict[
    SupportedTraceItemType, dict[Literal["string", "number", "boolean"], dict[str, str]]
] = {
    SupportedTraceItemType.SPANS: SPANS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    SupportedTraceItemType.LOGS: LOGS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    SupportedTraceItemType.TRACEMETRICS: TRACE_METRICS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    SupportedTraceItemType.PROFILE_FUNCTIONS: PROFILE_FUNCTIONS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    SupportedTraceItemType.PREPROD: PREPROD_SIZE_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    SupportedTraceItemType.OCCURRENCES: OCCURRENCE_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
    SupportedTraceItemType.SESSIONS: SESSIONS_INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS,
}

PUBLIC_ALIAS_TO_INTERNAL_MAPPING: dict[SupportedTraceItemType, dict[str, ResolvedAttribute]] = {
    SupportedTraceItemType.SPANS: SPAN_ATTRIBUTE_DEFINITIONS,
    SupportedTraceItemType.LOGS: OURLOG_ATTRIBUTE_DEFINITIONS,
    SupportedTraceItemType.TRACEMETRICS: TRACE_METRICS_ATTRIBUTE_DEFINITIONS,
    SupportedTraceItemType.PROFILE_FUNCTIONS: PROFILE_FUNCTIONS_ATTRIBUTE_DEFINITIONS,
    SupportedTraceItemType.OCCURRENCES: OCCURRENCE_ATTRIBUTE_DEFINITIONS,
    SupportedTraceItemType.SESSIONS: SESSIONS_ATTRIBUTE_DEFINITIONS,
}


PRIVATE_ATTRIBUTES: dict[SupportedTraceItemType, set[str]] = {
    SupportedTraceItemType.SPANS: SPANS_PRIVATE_ATTRIBUTES,
    SupportedTraceItemType.LOGS: LOGS_PRIVATE_ATTRIBUTES,
    SupportedTraceItemType.TRACEMETRICS: TRACE_METRICS_PRIVATE_ATTRIBUTES,
    SupportedTraceItemType.PROFILE_FUNCTIONS: PROFILE_FUNCTIONS_PRIVATE_ATTRIBUTES,
    SupportedTraceItemType.OCCURRENCES: OCCURRENCE_PRIVATE_ATTRIBUTES,
}

PRIVATE_ATTRIBUTE_PREFIXES: dict[SupportedTraceItemType, set[str]] = {
    SupportedTraceItemType.SPANS: SPANS_PRIVATE_ATTRIBUTE_PREFIXES,
    SupportedTraceItemType.LOGS: LOGS_PRIVATE_ATTRIBUTE_PREFIXES,
    SupportedTraceItemType.TRACEMETRICS: TRACE_METRICS_PRIVATE_ATTRIBUTE_PREFIXES,
    SupportedTraceItemType.PROFILE_FUNCTIONS: PROFILE_FUNCTIONS_PRIVATE_ATTRIBUTE_PREFIXES,
    SupportedTraceItemType.OCCURRENCES: OCCURRENCE_PRIVATE_ATTRIBUTE_PREFIXES,
}

SENTRY_CONVENTIONS_REPLACEMENT_ATTRIBUTES: dict[SupportedTraceItemType, set[str]] = {
    SupportedTraceItemType.SPANS: SPANS_REPLACEMENT_ATTRIBUTES,
    SupportedTraceItemType.LOGS: LOGS_REPLACEMENT_ATTRIBUTES,
    SupportedTraceItemType.TRACEMETRICS: TRACE_METRICS_REPLACEMENT_ATTRIBUTES,
    SupportedTraceItemType.PROFILE_FUNCTIONS: PROFILE_FUNCTIONS_REPLACEMENT_ATTRIBUTES,
    SupportedTraceItemType.OCCURRENCES: OCCURRENCE_REPLACEMENT_ATTRIBUTES,
}

SENTRY_CONVENTIONS_REPLACEMENT_MAPPINGS: dict[SupportedTraceItemType, dict[str, str]] = {
    SupportedTraceItemType.SPANS: SPANS_REPLACEMENT_MAP,
    SupportedTraceItemType.LOGS: LOGS_REPLACEMENT_MAP,
    SupportedTraceItemType.TRACEMETRICS: TRACE_METRICS_REPLACEMENT_MAP,
    SupportedTraceItemType.PROFILE_FUNCTIONS: PROFILE_FUNCTIONS_REPLACEMENT_MAP,
    SupportedTraceItemType.OCCURRENCES: OCCURRENCE_REPLACEMENT_MAP,
}


SENTRY_CONVENTIONS_REVERSE_REPLACEMENT_MAP: dict[SupportedTraceItemType, dict[str, set[str]]] = {}
# Same as above, but excluding deprecated sources with `backfill` status. Backfilled
# attributes are intentionally stored under both the deprecated and the replacement
# name, so the presence of the deprecated name does not supersede the replacement.
SENTRY_CONVENTIONS_REVERSE_NON_BACKFILL_REPLACEMENT_MAP: dict[
    SupportedTraceItemType, dict[str, set[str]]
] = {}
for _item_type, _replacement_map in SENTRY_CONVENTIONS_REPLACEMENT_MAPPINGS.items():
    _internal_mapping = PUBLIC_ALIAS_TO_INTERNAL_MAPPING.get(_item_type, {})
    _reverse: dict[str, set[str]] = {}
    _reverse_non_backfill: dict[str, set[str]] = {}
    for _deprecated_alias, _replacement in _replacement_map.items():
        _resolved = _internal_mapping.get(_deprecated_alias)
        _internal_name = _resolved.internal_name if _resolved else _deprecated_alias
        _reverse.setdefault(_replacement, set()).add(_internal_name)
        if _resolved is None or _resolved.deprecation_status != "backfill":
            _reverse_non_backfill.setdefault(_replacement, set()).add(_internal_name)
    SENTRY_CONVENTIONS_REVERSE_REPLACEMENT_MAP[_item_type] = _reverse
    SENTRY_CONVENTIONS_REVERSE_NON_BACKFILL_REPLACEMENT_MAP[_item_type] = _reverse_non_backfill


INTERNAL_TO_SECONDARY_ALIASES: dict[SupportedTraceItemType, dict[str, set[str]]] = {
    SupportedTraceItemType.SPANS: SPAN_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    SupportedTraceItemType.LOGS: LOGS_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    SupportedTraceItemType.TRACEMETRICS: TRACE_METRICS_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    SupportedTraceItemType.PROFILE_FUNCTIONS: PROFILE_FUNCTIONS_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
    SupportedTraceItemType.OCCURRENCES: OCCURRENCE_INTERNAL_TO_SECONDARY_ALIASES_MAPPING,
}

TRACE_ITEM_TYPE_DEFINITIONS: dict[SupportedTraceItemType, ColumnDefinitions] = {
    SupportedTraceItemType.SPANS: SPAN_DEFINITIONS,
    SupportedTraceItemType.LOGS: OURLOG_DEFINITIONS,
    SupportedTraceItemType.TRACEMETRICS: TRACE_METRICS_DEFINITIONS,
    SupportedTraceItemType.PROFILE_FUNCTIONS: PROFILE_FUNCTIONS_DEFINITIONS,
    SupportedTraceItemType.OCCURRENCES: OCCURRENCE_DEFINITIONS,
    SupportedTraceItemType.SESSIONS: SESSIONS_DEFINITIONS,
}


def serialize_search_type(
    search_type: SearchType,
) -> Literal["string", "number", "boolean", "array"]:
    proto_type = TYPE_MAP.get(search_type)
    if proto_type == STRING:
        return "string"
    if proto_type == BOOLEAN:
        return "boolean"
    if proto_type == ARRAY:
        return "array"
    # DOUBLE, INT, or anything else numeric
    return "number"


def translate_search_type_for_internal_column(
    internal_name: str,
    item_type: SupportedTraceItemType,
) -> Literal["string", "number", "boolean"] | None:
    for search_type, mapping in INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS.get(item_type, {}).items():
        if internal_name in mapping:
            return search_type
    return None


def translate_internal_to_public_alias(
    internal_alias: str,
    search_type: ColumnType,
    item_type: SupportedTraceItemType,
) -> tuple[str | None, str | None, AttributeSource]:
    if search_type != "array":
        mapping = INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS.get(item_type, {}).get(search_type, {})
        public_alias = mapping.get(internal_alias)
        if public_alias is not None:
            return public_alias, public_alias, {"source_type": AttributeSourceType.SENTRY}

    resolved_column = PUBLIC_ALIAS_TO_INTERNAL_MAPPING.get(item_type, {}).get(internal_alias)
    if resolved_column is not None:
        # A data attribute whose name collides with a known public alias is a
        # user-sent attribute; it's wrapped in the explicitly typed tags syntax so
        # it references the user's column rather than the reserved alias. It is
        # user-sourced, not Sentry-defined (e.g. a customer's own `organization.id`).
        return (
            f"tags[{internal_alias},{search_type}]",
            internal_alias,
            {"source_type": AttributeSourceType.USER},
        )

    definitions = TRACE_ITEM_TYPE_DEFINITIONS.get(item_type)
    if definitions is not None:
        if definitions.column_to_alias is not None:
            column = definitions.column_to_alias(internal_alias)
            if column is not None:
                if search_type == "string":
                    return (
                        column,
                        column,
                        {
                            "source_type": AttributeSourceType.SENTRY,
                            "is_transformed_alias": True,
                        },
                    )
                return (
                    f"tags[{column},{search_type}]",
                    column,
                    {
                        "source_type": AttributeSourceType.SENTRY,
                        "is_transformed_alias": True,
                    },
                )

    return None, None, {"source_type": AttributeSourceType.USER}


def get_secondary_aliases(
    internal_alias: str, item_type: SupportedTraceItemType
) -> set[str] | None:
    mapping = INTERNAL_TO_SECONDARY_ALIASES.get(item_type, {})
    return mapping.get(internal_alias)


def can_expose_attribute(
    attribute: str, item_type: SupportedTraceItemType, include_internal: bool = False
) -> bool:
    # Always omit private attributes
    if attribute in PRIVATE_ATTRIBUTES.get(item_type, {}) or any(
        attribute.lower().startswith(prefix.lower())
        for prefix in PRIVATE_ATTRIBUTE_PREFIXES.get(item_type, {})
    ):
        return False

    # Omit internal attributes, unless explicitly requested. Usually, only
    # Sentry staff should see these.
    if any(attribute.lower().startswith(prefix.lower()) for prefix in SENTRY_INTERNAL_PREFIXES):
        return include_internal

    return True


def _has_internal_convention_visibility(attribute: str) -> bool:
    metadata = ATTRIBUTE_METADATA.get(attribute)
    if metadata is None:
        return False

    visibility = metadata.visibility
    return getattr(visibility, "value", visibility) == "internal"


def _get_sentry_convention_visibility_candidates(
    attribute: str, item_type: SupportedTraceItemType
) -> set[str]:
    candidates = {attribute}

    if attribute.startswith(("dsc.", "_internal.")):
        candidates.add(f"sentry.{attribute}")

    resolved_attribute = PUBLIC_ALIAS_TO_INTERNAL_MAPPING.get(item_type, {}).get(attribute)
    if resolved_attribute is not None:
        candidates.add(resolved_attribute.public_alias)
        candidates.add(resolved_attribute.internal_name)
        if resolved_attribute.replacement:
            candidates.add(resolved_attribute.replacement)

    for mapping in INTERNAL_TO_PUBLIC_ALIAS_MAPPINGS.get(item_type, {}).values():
        public_alias = mapping.get(attribute)
        if public_alias is not None:
            candidates.add(public_alias)

    replacement_map = SENTRY_CONVENTIONS_REPLACEMENT_MAPPINGS.get(item_type, {})
    pending = list(candidates)
    while pending:
        candidate = pending.pop()
        replacement = replacement_map.get(candidate)
        if replacement is not None and replacement not in candidates:
            candidates.add(replacement)
            pending.append(replacement)

    return candidates


def is_internal_sentry_convention_attribute(
    attribute: str, item_type: SupportedTraceItemType
) -> bool:
    return any(
        _has_internal_convention_visibility(candidate)
        for candidate in _get_sentry_convention_visibility_candidates(attribute, item_type)
    )


def can_expose_attribute_to_api(
    attribute: str,
    item_type: SupportedTraceItemType,
    include_internal: bool = False,
    include_internal_convention_attributes: bool = False,
) -> bool:
    """Return whether an attribute may be exposed by public API surfaces.

    The visibility check expands the requested attribute to its related public
    aliases, internal names, and replacement attributes because any of those may
    carry the metadata that marks the underlying convention as internal.
    `include_internal_convention_attributes` allows Sentry-owned attributes
    marked internal by conventions without exposing unrelated internal
    attributes. It does not bypass private attribute filtering.
    """
    candidates = _get_sentry_convention_visibility_candidates(attribute, item_type)
    is_internal_convention_attribute = any(
        is_internal_sentry_convention_attribute(candidate, item_type) for candidate in candidates
    )
    include_internal_for_visibility = include_internal or (
        include_internal_convention_attributes and is_internal_convention_attribute
    )

    for candidate in candidates:
        if not can_expose_attribute(
            candidate,
            item_type,
            include_internal=include_internal_for_visibility,
        ):
            return False

    if include_internal or include_internal_convention_attributes:
        return True

    return not is_internal_convention_attribute


def is_sentry_convention_replacement_attribute(
    public_alias: str, item_type: SupportedTraceItemType
) -> bool:
    return public_alias in SENTRY_CONVENTIONS_REPLACEMENT_ATTRIBUTES.get(item_type, {})


def get_deprecated_source_internal_names(
    replacement: str, item_type: SupportedTraceItemType
) -> set[str]:
    return SENTRY_CONVENTIONS_REVERSE_REPLACEMENT_MAP.get(item_type, {}).get(replacement, set())


def get_non_backfill_deprecated_source_internal_names(
    replacement: str, item_type: SupportedTraceItemType
) -> set[str]:
    """Like `get_deprecated_source_internal_names`, but excludes deprecated sources
    with `backfill` status, which are stored alongside their replacement."""
    return SENTRY_CONVENTIONS_REVERSE_NON_BACKFILL_REPLACEMENT_MAP.get(item_type, {}).get(
        replacement, set()
    )


# We want to limit the number of threads to avoid overwhelming the RPC server.
MAX_ATTRIBUTE_VALIDATION_THREADS = 3
ATTRIBUTE_NAME_LIMIT = 10_000
# Past this many pages we give up and report the name as missing rather than keep
# spending RPCs on an org whose attributes dwarf the limit.
MAX_ATTRIBUTE_NAME_PAGES = 3


def _attribute_names_request(
    meta: RequestMeta,
    attr_type: AttributeKey.Type.ValueType,
    names: Collection[str],
    value_substring_match: str = "",
    offset: int = 0,
) -> TraceItemAttributeNamesRequest:
    # TODO(wmak): Need to update snuba here so we can pass the list of attributes, snuba currently does a hasAll if we
    # pass names in a OrFilter which means only rows with _all_ attributes will return
    return TraceItemAttributeNamesRequest(
        meta=meta,
        limit=ATTRIBUTE_NAME_LIMIT,
        page_token=PageToken(offset=offset),
        type=attr_type,
        value_substring_match=value_substring_match,
        match_mode=TraceItemAttributeNamesRequest.MatchMode.MATCH_MODE_ANY,
        # Selects which items snuba scans, not which names come back from them: every
        # attribute co-occurring on a matching item is returned, so a wide filter can
        # collect far more names than were asked about
        intersecting_attributes_filter=TraceItemFilter(
            or_filter=OrFilter(
                filters=[
                    TraceItemFilter(
                        exists_filter=ExistsFilter(key=AttributeKey(type=attr_type, name=name))
                    )
                    for name in names
                ]
            )
        ),
    )


def attribute_name_exists(
    meta: RequestMeta,
    attr_type: AttributeKey.Type.ValueType,
    name: str,
) -> bool:
    """Check a single typed attribute name, matching on the name to narrow what we page through."""
    for page in range(MAX_ATTRIBUTE_NAME_PAGES):
        response = snuba_rpc.attribute_names_rpc(
            _attribute_names_request(
                meta,
                attr_type,
                [name],
                value_substring_match=name,
                offset=page * ATTRIBUTE_NAME_LIMIT,
            )
        )
        if any(attribute.name == name for attribute in response.attributes):
            return True
        # The substring match still returns every name containing this one, so a
        # short enough name can page itself out
        if len(response.attributes) < ATTRIBUTE_NAME_LIMIT:
            break

    return False


def _attribute_names_page(
    meta: RequestMeta,
    attr_type: AttributeKey.Type.ValueType,
    names: Collection[str],
    offset: int = 0,
) -> tuple[set[str], bool]:
    """One page of typed names matching the filter, and whether more pages remain."""
    requested_names = set(names)
    response = snuba_rpc.attribute_names_rpc(
        _attribute_names_request(meta, attr_type, requested_names, offset=offset)
    )
    found = {
        attribute.name for attribute in response.attributes if attribute.name in requested_names
    }
    return found, len(response.attributes) >= ATTRIBUTE_NAME_LIMIT


def _check_attribute_names_by_type(
    meta: RequestMeta,
    attr_type: AttributeKey.Type.ValueType,
    names: Collection[str],
) -> set[str]:
    """Check which of the typed names exist in storage for the meta's window."""
    if not names:
        return set()

    requested_names = set(names)
    found, more = _attribute_names_page(meta, attr_type, requested_names)
    if found == requested_names or not more:
        return found

    # Refiltering on just the missing names shrinks the set of items snuba scans, and
    # so the co-occurring names it collects, often back under the limit
    filter_names = requested_names - found
    if filter_names != requested_names:
        retry_found, more = _attribute_names_page(meta, attr_type, filter_names)
        found |= retry_found
        if found == requested_names or not more:
            return found

    for page in range(1, MAX_ATTRIBUTE_NAME_PAGES):
        page_found, more = _attribute_names_page(
            meta, attr_type, filter_names, offset=page * ATTRIBUTE_NAME_LIMIT
        )
        found |= page_found
        if found == requested_names or not more:
            break

    return found


def check_attribute_names_exist(
    meta: RequestMeta,
    names_by_type: Mapping[AttributeKey.Type.ValueType, Collection[str]],
) -> set[tuple[AttributeKey.Type.ValueType, str]]:
    """Check which typed attribute names exist in storage for the meta's window."""
    if not names_by_type:
        return set()

    found: set[tuple[AttributeKey.Type.ValueType, str]] = set()
    with ContextPropagatingThreadPoolExecutor(
        thread_name_prefix="attr_validate",
        max_workers=MAX_ATTRIBUTE_VALIDATION_THREADS,
    ) as pool:
        futures = {
            attr_type: pool.submit(_check_attribute_names_by_type, meta, attr_type, names)
            for attr_type, names in names_by_type.items()
        }
        for attr_type, future in futures.items():
            found.update((attr_type, name) for name in future.result())

    return found


FORMULA_FORMAT_RE = r"\{((?:\w|\.)+)\}"
FORMULA_EMPTY_FORMAT_RE = r"\{\}"


class FormulaParam(Protocol):
    name: str
    param_type: int | None


class FormulaTerm(Protocol):
    name: str
    value: str


def resolve_and_parse_formula(
    saved_formula: ExploreSavedFormula,
    arguments: list[str],
    resolver: SearchResolver,
) -> str:
    """Given a formula, parse its parameters and create its rpc definition"""
    saved_variables = sorted(
        saved_formula.variables.all(), key=lambda variable: variable.order if variable.order else 0
    )
    parameters = [variable for variable in saved_variables if variable.kind == KindItemTypes.PARAM]
    saved_args = [arg for arg in parameters if arg.param_type != ParamItemTypes.CALCULATION]
    saved_calculations = [arg for arg in parameters if arg.param_type == ParamItemTypes.CALCULATION]
    saved_references = [arg for arg in saved_variables if arg.kind == KindItemTypes.REFERENCE]
    if len(saved_args) != len(arguments):
        raise InvalidSearchQuery(
            f"{saved_formula.name} expected {len(saved_args)} arguments got {len(arguments)} instead"
        )
    return parse_formula(
        saved_formula.formula,
        arguments,
        saved_args,
        saved_calculations,
        saved_references,
        resolver,
    )


def check_unmatched(label: str, value: str, saved_columns: list[str] | None = None) -> None:
    """Raises an error if the formula value has any unmatched format strings"""
    if unmatched := re.findall(FORMULA_FORMAT_RE, value):
        if saved_columns is not None:
            for field in unmatched:
                if field in saved_columns:
                    raise InvalidSearchQuery("Columns cannot be used in calculations")
        raise InvalidSearchQuery(f"Missing parameters for {label}; {', '.join(unmatched)}")
    elif re.findall(FORMULA_EMPTY_FORMAT_RE, value):
        raise InvalidSearchQuery(
            "Formula either has empty format strings or resolved to empty format strings"
        )


def check_numeric(arg: str, label: str) -> float:
    float_value = float(arg)
    if not math.isfinite(float_value):
        raise InvalidSearchQuery(
            f"{label} resolved to {float_value}, which is outside the supported number range"
        )
    return float_value


def parse_formula(
    formula_definition: str,
    arguments: list[str],
    saved_args: Iterable[FormulaParam],
    saved_calculations: Iterable[FormulaTerm],
    saved_references: Iterable[FormulaTerm],
    resolver: SearchResolver,
) -> str:
    # Create a dict of param name -> the arg the user passed
    variables: dict[str, str | float] = {}
    saved_columns = []
    for saved_arg, arg in zip(saved_args, arguments):
        if saved_arg.param_type == ParamItemTypes.NUMBER:
            # Ensure that the user arg is a valid number
            try:
                float_value = check_numeric(arg, saved_arg.name)
                arg = str(float_value)
            except ValueError:
                raise InvalidSearchQuery(
                    f"{saved_arg.name} expected a number but got '{arg}' instead"
                )
            if "e" in arg or "E" in arg:
                raise InvalidSearchQuery(
                    f"{saved_arg.name} resolved to {arg}, which is outside the supported number range"
                )
        elif saved_arg.param_type == ParamItemTypes.COLUMN:
            saved_columns.append(saved_arg.name)
            try:
                resolver.resolve_column(arg)
            except InvalidSearchQuery:
                raise InvalidSearchQuery(
                    f"{saved_arg.name} expected a valid column but got '{arg}'"
                )
        variables[saved_arg.name] = arg

    # Resolve all the calculations
    calculations: dict[str, float] = {}
    for calculation in saved_calculations:
        value = calculation.value
        for param_name, user_arg in variables.items():
            # Don't sub columns since they aren't possible, ie. can't multiply a column if its used in a condition
            if param_name in saved_columns:
                continue
            value = value.replace(f"{{{param_name}}}", cast(str, user_arg))
        check_unmatched(calculation.name, value, saved_columns=saved_columns)
        try:
            parsed, _, _ = parse_arithmetic(value, definitions=resolver.definitions)
        except ArithmeticError as e:
            raise InvalidSearchQuery(e)
        calculations[calculation.name] = resolve_arithmetic(parsed)
    # Do this at the end so that calculations aren't accidentally used within each other
    variables.update(calculations)

    # Resolve all the references
    references = {}
    for reference in saved_references:
        value = reference.value
        for param_name, user_arg in variables.items():
            value = value.replace(f"{{{param_name}}}", str(user_arg))
        check_unmatched(reference.name, value)
        references[reference.name] = value
    variables.update(references)

    final_equation = formula_definition[:]
    for param_name, user_arg in variables.items():
        final_equation = final_equation.replace(f"{{{param_name}}}", str(user_arg))
    check_unmatched("formula", final_equation)
    try:
        _, _, _ = parse_arithmetic(final_equation, definitions=resolver.definitions)
    except ArithmeticError as e:
        raise InvalidSearchQuery(e)

    return f"{final_equation}"


def get_stats_chunk_count(
    attribute_count: int, min_chunks: int, max_buckets: int | None = None
) -> int:
    """
    Pass `max_buckets` when every attribute can fill its buckets, so that no chunk
    asks for more rows than Snuba returns.
    """
    max_attributes_per_request = MAX_STATS_REQUEST_ATTRIBUTES
    if max_buckets is not None:
        effective_max_buckets = max_buckets if max_buckets > 0 else DEFAULT_STATS_MAX_BUCKETS
        max_attributes_per_request = min(
            max_attributes_per_request, MAX_STATS_RESPONSE_ROWS // effective_max_buckets
        )
    return max(min_chunks, math.ceil(attribute_count / max_attributes_per_request))
