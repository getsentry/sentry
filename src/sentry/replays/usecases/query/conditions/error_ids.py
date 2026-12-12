from __future__ import annotations

from uuid import UUID

from snuba_sdk import Column, Condition, Function, Op

from sentry.replays.lib.new_query.utils import to_uuid
from sentry.replays.usecases.query.conditions.base import ComputedBase


class ErrorIdsArray(ComputedBase):
    """Error ids array condition visitor."""

    @staticmethod
    def visit_eq(value: UUID) -> Condition:
        return Condition(has_error_id(value), Op.EQ, 1)

    @staticmethod
    def visit_neq(value: UUID) -> Condition:
        return Condition(has_error_id(value), Op.EQ, 0)

    @staticmethod
    def visit_in(value: list[UUID]) -> Condition:
        return Condition(has_any_error_id(value), Op.EQ, 1)

    @staticmethod
    def visit_not_in(value: list[UUID]) -> Condition:
        return Condition(has_any_error_id(value), Op.EQ, 0)


def has_error_id(error_id: UUID) -> Function:
    return Function(
        "has",
        parameters=[
            # Because this is an exact match operation we use the bloom filter index.
            Column("_error_ids_hashed"),
            Function("cityHash64", parameters=[to_uuid(error_id)]),
        ],
    )


def has_any_error_id(error_ids: list[UUID]) -> Function:
    return Function(
        "hasAny",
        parameters=[
            # Because this is an exact match operation we use the bloom filter index.
            Column("_error_ids_hashed"),
            [Function("cityHash64", parameters=[to_uuid(eid)]) for eid in error_ids],
        ],
    )
