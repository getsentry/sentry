"""Resolved EAP filters as SnQL on eap_items: the conditions written, evaluated over sample rows
in Python, never against ClickHouse."""

from datetime import UTC, datetime
from typing import Any

import pytest
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import (
    AttributeKey,
    AttributeValue,
    IntArray,
    StrArray,
)
from sentry_protos.snuba.v1.trace_item_filter_pb2 import (
    AndFilter,
    ComparisonFilter,
    ExistsFilter,
    NotFilter,
    OrFilter,
    TraceItemFilter,
)
from snuba_sdk import Column, Function

from sentry.sessions_v2 import eap_snql

S = AttributeKey.Type.TYPE_STRING
D = AttributeKey.Type.TYPE_DOUBLE


def compare(name: str, op: Any, value: AttributeValue, kind: Any = S, **kw: Any) -> TraceItemFilter:
    return TraceItemFilter(
        comparison_filter=ComparisonFilter(
            key=AttributeKey(name=name, type=kind), op=op, value=value, **kw
        )
    )


def evaluate(expression: Any, row: dict[str, Any]) -> Any:
    """A SnQL expression over a row: {"timestamp": datetime, "project_id": int, and attributes
    by name}. Map columns read as ClickHouse does: an absent key is the type's default."""
    if isinstance(expression, Column):
        name = expression.name
        if "[" in name:
            column, key = name[:-1].split("[", 1)
            default = "" if column == "attributes_string" else 0.0
            return row.get(key, default)
        return row[name]
    if not isinstance(expression, Function):
        return expression
    f, args = expression.function, expression.parameters
    if f == "mapContains":
        return args[1] in row
    values = [evaluate(arg, row) for arg in args]
    if f == "and":
        return all(values)
    if f == "or":
        return any(values)
    if f == "not":
        return not values[0]
    if f == "multiIf":
        for i in range(0, len(values) - 1, 2):
            if values[i]:
                return values[i + 1]
        return values[-1]
    if f == "equals":
        return values[0] == values[1]
    if f == "has":
        return values[1] in values[0]
    if f == "lower":
        return values[0].lower()
    if f == "toInt64":
        return int(values[0])
    if f in ("like", "ilike"):
        import re

        pattern = "^" + re.escape(values[1]).replace("%", ".*").replace("_", ".") + "$"
        flags = re.IGNORECASE if f == "ilike" else 0
        return re.match(pattern, values[0], flags) is not None
    ops = {
        "less": lambda a, b: a < b,
        "lessOrEquals": lambda a, b: a <= b,
        "greater": lambda a, b: a > b,
        "greaterOrEquals": lambda a, b: a >= b,
    }
    return ops[f](*values)


ROWS: list[dict[str, Any]] = [
    {"id": "human-mac", "cli.invoked_by": "human", "os.name": "macOS", "session.duration": 12.0},
    {"id": "agent", "cli.invoked_by": "agent", "os.name": "Linux", "session.duration": 3.0},
    {"id": "empty", "cli.invoked_by": "", "session.duration": 1.0},
    {"id": "absent"},
]


def matching(item_filter: TraceItemFilter) -> list[str]:
    condition = eap_snql.condition(item_filter)
    return [row["id"] for row in ROWS if evaluate(condition, row)]


def test_equals_and_not_equals() -> None:
    human = AttributeValue(val_str="human")
    assert matching(compare("cli.invoked_by", ComparisonFilter.OP_EQUALS, human)) == ["human-mac"]
    assert matching(compare("cli.invoked_by", ComparisonFilter.OP_NOT_EQUALS, human)) == [
        "agent",
        "empty",
        "absent",
    ]


def test_empty_value_matches_only_a_present_key() -> None:
    # As Snuba: an absent key reads as '' but isn't equal to ''.
    empty = AttributeValue(val_str="")
    assert matching(compare("cli.invoked_by", ComparisonFilter.OP_EQUALS, empty)) == ["empty"]
    assert "absent" in matching(compare("cli.invoked_by", ComparisonFilter.OP_NOT_EQUALS, empty))


def test_in_lists_and_case() -> None:
    values = AttributeValue(val_str_array=StrArray(values=["HUMAN", "agent"]))
    assert matching(compare("cli.invoked_by", ComparisonFilter.OP_IN, values)) == ["agent"]
    assert matching(
        compare("cli.invoked_by", ComparisonFilter.OP_IN, values, ignore_case=True)
    ) == ["human-mac", "agent"]
    assert matching(compare("cli.invoked_by", ComparisonFilter.OP_NOT_IN, values)) == [
        "human-mac",
        "empty",
        "absent",
    ]


def test_like_needs_the_key() -> None:
    pattern = AttributeValue(val_str="MAC%")
    assert matching(compare("os.name", ComparisonFilter.OP_LIKE, pattern)) == []
    assert matching(compare("os.name", ComparisonFilter.OP_LIKE, pattern, ignore_case=True)) == [
        "human-mac"
    ]
    # NOT LIKE keeps the rows without the attribute, as Snuba does.
    assert matching(
        compare("os.name", ComparisonFilter.OP_NOT_LIKE, pattern, ignore_case=True)
    ) == ["agent", "empty", "absent"]


def test_numbers_exists_and_boolean_trees() -> None:
    long = compare(
        "session.duration", ComparisonFilter.OP_GREATER_THAN, AttributeValue(val_double=2.0), D
    )
    assert matching(long) == ["human-mac", "agent"]
    has_os = TraceItemFilter(exists_filter=ExistsFilter(key=AttributeKey(name="os.name", type=S)))
    assert matching(has_os) == ["human-mac", "agent"]
    tree = TraceItemFilter(
        and_filter=AndFilter(
            filters=[
                long,
                TraceItemFilter(
                    not_filter=NotFilter(
                        filters=[
                            compare(
                                "os.name",
                                ComparisonFilter.OP_EQUALS,
                                AttributeValue(val_str="Linux"),
                            )
                        ]
                    )
                ),
            ]
        )
    )
    assert matching(tree) == ["human-mac"]
    either = TraceItemFilter(
        or_filter=OrFilter(
            filters=[
                has_os,
                compare("cli.invoked_by", ComparisonFilter.OP_EQUALS, AttributeValue(val_str="")),
            ]
        )
    )
    assert matching(either) == ["human-mac", "agent", "empty"]


def test_deprecated_names_are_read_too() -> None:
    # `release` is written as `sentry.release` too: the first present of them, as Snuba reads.
    value, exists = eap_snql.attribute(AttributeKey(name="release", type=S))
    assert evaluate(value, {"sentry.release": "1.0"}) == "1.0"
    assert evaluate(value, {"release": "2.0", "sentry.release": "1.0"}) == "2.0"
    assert evaluate(exists, {"sentry.release": "1.0"})
    assert not evaluate(exists, {})


def test_bucket_matches_snuba() -> None:
    # Snuba's fnv_1a hash bucket of each name (checked against snuba.utils.hashes).
    assert eap_snql.bucket_column("attributes_string", "user.id") == "attributes_string_1"
    assert eap_snql.bucket_column("attributes_string", "cli.invoked_by") == "attributes_string_25"
    assert eap_snql.bucket_column("attributes_float", "session.started") == "attributes_float_24"


def test_timestamp_and_project_are_columns() -> None:
    since = compare(
        "sentry.timestamp",
        ComparisonFilter.OP_GREATER_THAN_OR_EQUALS,
        AttributeValue(val_double=1797141600.0),
        D,
    )
    condition = eap_snql.condition(since)
    assert condition.parameters[0] == Column("timestamp")
    assert condition.parameters[1] == datetime.fromtimestamp(1797141600, UTC)
    project = compare(
        "sentry.project_id",
        ComparisonFilter.OP_IN,
        AttributeValue(val_int_array=IntArray(values=[4, 5])),
        AttributeKey.Type.TYPE_INT,
    )
    assert evaluate(eap_snql.condition(project), {"project_id": 5})


@pytest.mark.parametrize(
    "unsupported",
    [
        compare(
            "flag",
            ComparisonFilter.OP_EQUALS,
            AttributeValue(val_bool=True),
            AttributeKey.Type.TYPE_BOOLEAN,
        ),
        compare("os.name", ComparisonFilter.OP_REGEXP, AttributeValue(val_str="^mac")),
        compare("sentry.trace_id", ComparisonFilter.OP_EQUALS, AttributeValue(val_str="a")),
    ],
)
def test_what_it_cannot_write(unsupported: TraceItemFilter) -> None:
    with pytest.raises(eap_snql.Unsupported):
        eap_snql.condition(unsupported)
