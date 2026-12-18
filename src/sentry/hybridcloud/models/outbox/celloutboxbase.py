from __future__ import annotations

from typing import Any

from taskbroker_client.task import Task

from sentry.db.models import sane_repr
from sentry.hybridcloud.models.outbox.outboxbase import OutboxBase
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.hybridcloud.outbox.signals import process_cell_outbox


# Outboxes bound from cell silo -> control silo
class CellOutboxBase(OutboxBase):
    def get_shard_drain_task(self) -> Task[Any, Any]:
        # Circular import: the task module imports these models.
        from sentry.hybridcloud.tasks.deliver_from_outbox import drain_outbox_shards

        return drain_outbox_shards

    def send_signal(self) -> None:
        process_cell_outbox.send(
            sender=OutboxCategory(self.category),
            payload=self.payload,
            object_identifier=self.object_identifier,
            shard_identifier=self.shard_identifier,
            shard_scope=self.shard_scope,
        )

    sharding_columns = ("shard_scope", "shard_identifier")
    coalesced_columns = ("shard_scope", "shard_identifier", "category", "object_identifier")

    class Meta:
        abstract = True

    __repr__ = sane_repr("payload", *coalesced_columns)
