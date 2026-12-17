from __future__ import annotations

from django.db import models

from sentry.db.models import control_silo_model
from sentry.hybridcloud.models.outbox.controloutboxbase import ControlOutboxBase


@control_silo_model
class ControlOutbox(ControlOutboxBase):
    class Meta:
        app_label = "sentry"
        db_table = "sentry_controloutbox"
        indexes = (
            models.Index(
                fields=(
                    "cell_name",
                    "shard_scope",
                    "shard_identifier",
                    "category",
                    "object_identifier",
                )
            ),
            models.Index(
                fields=(
                    "cell_name",
                    "shard_scope",
                    "shard_identifier",
                    "scheduled_for",
                )
            ),
            models.Index(fields=("cell_name", "shard_scope", "shard_identifier", "id")),
        )
