from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import DatabaseError

if TYPE_CHECKING:
    from sentry.hybridcloud.models.outbox.outboxbase import OutboxBase


class OutboxFlushError(Exception):
    def __init__(self, message: str, outbox: OutboxBase) -> None:
        super().__init__(message)
        self.outbox = outbox


class OutboxDatabaseError(DatabaseError):
    pass


class InvalidOutboxError(Exception):
    pass
