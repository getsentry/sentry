from collections.abc import Callable, Mapping
from typing import Any

from snuba_sdk import Column, Entity, Function

from sentry.exceptions import IncompatibleMetricsQuery, InvalidSearchQuery
from sentry.search.events import constants
from sentry.search.events.builder.base import BaseQueryBuilder
from sentry.search.events.types import SelectType
from sentry.utils.hashlib import fnv1a_32


def resolve_metrics_percentile(
    args: Mapping[str, str | Column | SelectType | int | float],
    alias: str | None,
    fixed_percentile: float | None = None,
    extra_conditions: list[Function] | None = None,
) -> SelectType:
    if fixed_percentile is None and isinstance(args["percentile"], float):
        fixed_percentile = args["percentile"]
    if fixed_percentile not in constants.METRIC_PERCENTILES:
        raise IncompatibleMetricsQuery("Custom quantile incompatible with metrics")

    conditions = [Function("equals", [Column("metric_id"), args["metric_id"]])]
    if extra_conditions is not None:
        conditions.extend(extra_conditions)

    if len(conditions) == 2:
        condition = Function("and", conditions)
    elif len(conditions) != 1:
        # Need to chain multiple and functions here to allow more than 2 conditions (ie. and(and(a, b), c))
        raise InvalidSearchQuery("Only 1 additional condition is currently available")
    else:
        condition = conditions[0]

    return (
        Function(
            "maxIf",
            [
                Column("value"),
                condition,
            ],
            alias,
        )
        if fixed_percentile == 1
        else Function(
            "arrayElement",
            [
                Function(
                    f"quantilesIf({fixed_percentile})",
                    [Column("value"), condition],
                ),
                1,
            ],
            alias,
        )
    )


def resolve_percent_change(
    first_value: SelectType, second_value: SelectType, alias: str | None = None
) -> SelectType:
    """(v2-v1)/abs(v1)"""
    return resolve_division(
        Function("minus", [second_value, first_value]),
        Function("abs", [first_value]),
        alias,
    )


def resolve_avg_compare_if(
    column_resolver: Callable[[str], Column],
    args: Mapping[str, str | Column | SelectType | int | float],
    value_key: str,
    alias: str | None,
) -> SelectType:
    """Helper function for avg compare"""
    if not isinstance(args["comparison_column"], str):
        raise InvalidSearchQuery(
            f"Invalid column type: expected <str> got {args['comparison_column']}"
        )
    return Function(
        "avgIf",
        [
            Column("value"),
            Function(
                "and",
                [
                    Function("equals", [Column("metric_id"), args["metric_id"]]),
                    Function(
                        "equals",
                        [column_resolver(args["comparison_column"]), args[value_key]],
                    ),
                ],
            ),
        ],
        f"{alias}__{value_key}",
    )


def resolve_avg_compare(
    column_resolver: Callable[[str], Column],
    args: Mapping[str, str | Column | SelectType | int | float],
    alias: str | None = None,
) -> SelectType:
    return resolve_percent_change(
        resolve_avg_compare_if(column_resolver, args, "first_value", alias),
        resolve_avg_compare_if(column_resolver, args, "second_value", alias),
        alias,
    )


def resolve_division(
    dividend: SelectType, divisor: SelectType, alias: str | None, fallback: Any | None = None
) -> SelectType:
    return Function(
        "if",
        [
            Function(
                "greater",
                [divisor, 0],
            ),
            Function(
                "divide",
                [
                    dividend,
                    divisor,
                ],
            ),
            fallback,
        ],
        alias,
    )


def resolve_rounded_timestamp(
    interval: int, alias: str, timestamp_column: str = "timestamp"
) -> SelectType:
    return Function(
        "toUInt32",
        [
            Function(
                "multiply",
                [
                    Function(
                        "intDiv",
                        [Function("toUInt32", [Column(timestamp_column)]), interval],
                    ),
                    interval,
                ],
            ),
        ],
        alias,
    )


def resolve_random_samples(
    columns: list[SelectType],
    alias: str,
    offset: int,
    limit: int,
    size: int = 1,
) -> SelectType:
    seed_str = f"{offset}-{limit}"
    seed = fnv1a_32(seed_str.encode("utf-8"))
    return Function(
        f"groupArraySample({size}, {seed})",
        [Function("tuple", columns)],
        alias,
    )


def resolve_eps(
    args: Mapping[str, str | Column | SelectType | int | float],
    alias: str,
    builder: BaseQueryBuilder,
) -> SelectType:
    if hasattr(builder, "interval"):
        interval = builder.interval
    else:
        interval = args["interval"]
    return Function("divide", [Function("count", []), interval], alias)


def resolve_upsampled_eps(
    args: Mapping[str, str | Column | SelectType | int | float],
    alias: str,
    builder: BaseQueryBuilder,
) -> SelectType:
    if hasattr(builder, "interval"):
        interval = builder.interval
    else:
        interval = args["interval"]
    return Function(
        "divide",
        [
            Function(
                "sum",
                [
                    Function(
                        "ifNull",
                        [Column("sample_weight", entity=Entity("events", alias="events")), 1],
                    )
                ],
            ),
            interval,
        ],
        alias,
    )


def resolve_epm(
    args: Mapping[str, str | Column | SelectType | int | float],
    alias: str,
    builder: BaseQueryBuilder,
) -> SelectType:
    if hasattr(builder, "interval"):
        interval = builder.interval
    else:
        interval = args["interval"]
    return Function(
        "divide",
        [Function("count", []), Function("divide", [interval, 60])],
        alias,
    )


def resolve_upsampled_epm(
    args: Mapping[str, str | Column | SelectType | int | float],
    alias: str,
    builder: BaseQueryBuilder,
) -> SelectType:
    if hasattr(builder, "interval"):
        interval = builder.interval
    else:
        interval = args["interval"]
    return Function(
        "divide",
        [
            Function(
                "sum",
                [
                    Function(
                        "ifNull",
                        [Column("sample_weight", entity=Entity("events", alias="events")), 1],
                    )
                ],
            ),
            Function("divide", [interval, 60]),
        ],
        alias,
    )
