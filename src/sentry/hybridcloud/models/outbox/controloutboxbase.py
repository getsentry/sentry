from __future__ import annotations

from typing import Any

from django.db import models
from django.db.models import Count
from taskbroker_client.task import Task

from sentry.db.models import sane_repr
from sentry.hybridcloud.models.outbox.outboxbase import OutboxBase
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.hybridcloud.outbox.signals import process_control_outbox
from sentry.hybridcloud.rpc import CELL_NAME_LENGTH


# Outboxes bound from control silo -> cell silo
class ControlOutboxBase(OutboxBase):
    sharding_columns = ("cell_name", "shard_scope", "shard_identifier")
    coalesced_columns = (
        "cell_name",
        "shard_scope",
        "shard_identifier",
        "category",
        "object_identifier",
    )

    cell_name = models.CharField(max_length=CELL_NAME_LENGTH, db_column="region_name")

    @classmethod
    def get_cell_category_depths(cls) -> dict[tuple[str, int], int]:
        """
        Like get_category_depths, but also grouped by destination cell, so a
        backlog for one cell can be told apart from the rest.

        :return: A mapping of (cell name, category value) to total depth.
        """
        rows = cls.objects.values("cell_name", "category").annotate(depth=Count("*"))
        return {(row["cell_name"], row["category"]): row["depth"] for row in rows}

    def get_shard_drain_task(self) -> Task[Any, Any]:
        # Circular import: the task module imports these models.
        from sentry.hybridcloud.tasks.deliver_from_outbox import drain_outbox_shards_control

        return drain_outbox_shards_control

    def send_signal(self) -> None:
        process_control_outbox.send(
            sender=OutboxCategory(self.category),
            payload=self.payload,
            cell_name=self.cell_name,
            object_identifier=self.object_identifier,
            shard_identifier=self.shard_identifier,
            shard_scope=self.shard_scope,
            date_added=self.date_added,
            scheduled_for=self.scheduled_for,
        )

    class Meta:
        abstract = True

    __repr__ = sane_repr("payload", *coalesced_columns)
