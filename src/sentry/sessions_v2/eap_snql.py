"""A resolved EAP filter (`TraceItemFilter`) as a SnQL condition on the `eap_items` entity.

The Usage view counts users per day in ClickHouse with nested aggregates (per user and day,
then per user, then `countIf`), which the RPC endpoints can't express. Its rows are the
session rows the per-user daily aggregate is built from, read with SnQL; this turns the
search's filter, resolved as for any sessions query, into the same condition Snuba's RPC
would write (`snuba/web/rpc/common/common.py`, `trace_item_filters_to_expression`):

- attributes are read from their hash bucket, the first present of an attribute's deprecated
  names (as Snuba coalesces them), and an absent attribute reads as its type's default;
- a comparison that the default could satisfy (`= ''`, `!= 0`, LIKE) checks the key exists;
- `sentry.timestamp` and `sentry.project_id` are the table's own columns.

What it doesn't cover (booleans, arrays, regular expressions, any-attribute filters, other
normalized columns) raises Unsupported, and the caller reads another way.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from functools import cache
from typing import Any

from sentry_conventions.attributes import ATTRIBUTE_METADATA
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, AttributeValue
from sentry_protos.snuba.v1.trace_item_filter_pb2 import ComparisonFilter, TraceItemFilter
from snuba_sdk import Column, Function

from sentry.utils.hashlib import fnv1a_32

BUCKETS = 40
_COLUMNS = {
    AttributeKey.Type.TYPE_STRING: "attributes_string",
    AttributeKey.Type.TYPE_DOUBLE: "attributes_float",
    AttributeKey.Type.TYPE_FLOAT: "attributes_float",
    AttributeKey.Type.TYPE_INT: "attributes_float",
}


class Unsupported(Exception):
    """A filter this module can't write as SnQL."""


def _canonical(name: str) -> str:
    seen: set[str] = set()
    while name in ATTRIBUTE_METADATA and name not in seen:
        deprecation = ATTRIBUTE_METADATA[name].deprecation
        if not deprecation or not deprecation.replacement:
            break
        seen.add(name)
        name = deprecation.replacement
    return name


@cache
def _aliases() -> dict[str, list[str]]:
    """Each attribute's other names, in the order Snuba tries them (`ATTRIBUTES_TO_COALESCE`):
    a canonical name's deprecated names sorted; a deprecated name's canonical name first."""
    groups: dict[str, set[str]] = defaultdict(set)
    for name, metadata in ATTRIBUTE_METADATA.items():
        if metadata.deprecation and metadata.deprecation.replacement:
            groups[_canonical(name)].add(name)
    out: dict[str, list[str]] = {}
    for canonical, deprecated in groups.items():
        for member in {canonical} | deprecated:
            others = ({canonical} | deprecated) - {member}
            out[member] = (
                sorted(others)
                if member == canonical
                else [canonical, *sorted(others - {canonical})]
            )
    return out


def bucket_column(column: str, name: str) -> str:
    return f"{column}_{fnv1a_32(name.encode('utf-8')) % BUCKETS}"


def _exists_one(column: str, name: str) -> Function:
    return Function("mapContains", [Column(bucket_column(column, name)), name])


def attribute(key: AttributeKey) -> tuple[Any, Function]:
    """An attribute's value (its type's default when absent) and whether it is present."""
    column = _COLUMNS.get(key.type)
    if column is None:
        raise Unsupported(f"attribute type {AttributeKey.Type.Name(key.type)}")
    names = [key.name, *_aliases().get(key.name, [])]
    values: list[Any] = [Column(f"{column}[{name}]") for name in names]
    if key.type == AttributeKey.Type.TYPE_INT:
        values = [Function("toInt64", [value]) for value in values]
    exists = [_exists_one(column, name) for name in names]
    if len(names) == 1:
        return values[0], exists[0]
    args: list[Any] = []
    for present, value in zip(exists[:-1], values[:-1]):
        args.extend([present, value])
    args.append(values[-1])
    return Function("multiIf", args), Function("or", exists)


def _scalar(value: AttributeValue) -> Any:
    which = value.WhichOneof("value")
    if which in ("val_str", "val_int", "val_double", "val_float"):
        return getattr(value, which)
    raise Unsupported(f"value {which}")


def _scalars(value: AttributeValue) -> list[Any]:
    which = value.WhichOneof("value")
    if which in ("val_str_array", "val_int_array", "val_double_array", "val_float_array"):
        return list(getattr(value, which).values)
    if which == "val_array":
        return [_scalar(element) for element in value.val_array.values]
    raise Unsupported(f"value {which}")


def _and(*conditions: Any) -> Any:
    return conditions[0] if len(conditions) == 1 else Function("and", list(conditions))


def _or(*conditions: Any) -> Any:
    return conditions[0] if len(conditions) == 1 else Function("or", list(conditions))


def _not(condition: Any) -> Function:
    return Function("not", [condition])


_ORDER = {
    ComparisonFilter.OP_LESS_THAN: "less",
    ComparisonFilter.OP_LESS_THAN_OR_EQUALS: "lessOrEquals",
    ComparisonFilter.OP_GREATER_THAN: "greater",
    ComparisonFilter.OP_GREATER_THAN_OR_EQUALS: "greaterOrEquals",
}


def _timestamp(comparison: ComparisonFilter) -> Function:
    function = _ORDER.get(comparison.op)
    if function is None:
        raise Unsupported("timestamp comparison")
    seconds = float(_scalar(comparison.value))
    return Function(function, [Column("timestamp"), datetime.fromtimestamp(seconds, UTC)])


def _comparison(comparison: ComparisonFilter) -> Any:
    key, op, value = comparison.key, comparison.op, comparison.value
    if key.name == "sentry.timestamp":
        return _timestamp(comparison)
    if key.name == "sentry.project_id":
        if op == ComparisonFilter.OP_EQUALS:
            return Function("equals", [Column("project_id"), int(_scalar(value))])
        if op == ComparisonFilter.OP_IN:
            return Function("has", [[int(v) for v in _scalars(value)], Column("project_id")])
        raise Unsupported("project comparison")
    if key.name.startswith("sentry.") and key.name in (
        "sentry.trace_id",
        "sentry.item_id",
        "sentry.session_id",
        "sentry.organization_id",
        "sentry.sampling_weight",
        "sentry.sampling_factor",
    ):
        raise Unsupported(f"column {key.name}")
    attr, exists = attribute(key)
    lower = comparison.ignore_case
    if value.is_null or value.WhichOneof("value") == "val_null":
        if op == ComparisonFilter.OP_EQUALS:
            return _not(exists)
        if op == ComparisonFilter.OP_NOT_EQUALS:
            return exists
        raise Unsupported("null comparison")

    def cased(expression: Any) -> Any:
        return Function("lower", [expression]) if lower else expression

    if op in (ComparisonFilter.OP_EQUALS, ComparisonFilter.OP_NOT_EQUALS):
        literal = _scalar(value)
        target = literal.lower() if lower and isinstance(literal, str) else literal
        matches = Function("equals", [cased(attr), target])
        if not literal:
            # An absent key reads as '' or 0: only a present one may match.
            matches = _and(exists, matches)
        return matches if op == ComparisonFilter.OP_EQUALS else _not(matches)
    if op in (ComparisonFilter.OP_IN, ComparisonFilter.OP_NOT_IN):
        literals = _scalars(value)
        targets = [v.lower() if lower and isinstance(v, str) else v for v in literals]
        matches = Function("has", [targets, cased(attr)])
        if any(not v for v in literals):
            matches = _and(exists, matches)
        return matches if op == ComparisonFilter.OP_IN else _not(matches)
    if op in (ComparisonFilter.OP_LIKE, ComparisonFilter.OP_NOT_LIKE):
        if key.type != AttributeKey.Type.TYPE_STRING:
            raise Unsupported("LIKE on a number")
        matches = _and(exists, Function("ilike" if lower else "like", [attr, _scalar(value)]))
        return matches if op == ComparisonFilter.OP_LIKE else _not(matches)
    if op in _ORDER:
        return Function(_ORDER[op], [attr, _scalar(value)])
    raise Unsupported(f"operator {ComparisonFilter.Op.Name(op)}")


def condition(item_filter: TraceItemFilter) -> Any:
    """The filter as one SnQL boolean expression."""
    which = item_filter.WhichOneof("value")
    if which == "and_filter":
        children = [condition(child) for child in item_filter.and_filter.filters]
        return _and(*children) if children else Function("equals", [1, 1])
    if which == "or_filter":
        children = [condition(child) for child in item_filter.or_filter.filters]
        if not children:
            raise Unsupported("empty OR")
        return _or(*children)
    if which == "not_filter":
        children = [condition(child) for child in item_filter.not_filter.filters]
        if not children:
            raise Unsupported("empty NOT")
        return _not(_and(*children))
    if which == "comparison_filter":
        return _comparison(item_filter.comparison_filter)
    if which == "exists_filter":
        return attribute(item_filter.exists_filter.key)[1]
    raise Unsupported(f"filter {which}")
