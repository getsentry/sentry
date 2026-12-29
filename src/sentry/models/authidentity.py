from __future__ import annotations

import logging
from collections.abc import Collection
from typing import Any

from django.conf import settings
from django.db import models
from django.utils import timezone

from sentry.backup.dependencies import NormalizedModelName, get_model_name
from sentry.backup.sanitize import SanitizableField, Sanitizer
from sentry.backup.scopes import RelocationScope
from sentry.db.models import FlexibleForeignKey, control_silo_model, sane_repr
from sentry.hybridcloud.outbox.base import ReplicatedControlModel
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.types.cell import find_cells_for_orgs

logger = logging.getLogger("sentry.auth.identity")

_MEANINGFUL_UPDATE_FIELDS = frozenset({"user", "user_id", "ident", "data"})


@control_silo_model
class AuthIdentity(ReplicatedControlModel):
    __relocation_scope__ = RelocationScope.Global
    category = OutboxCategory.AUTH_IDENTITY_UPDATE
    default_flush = True
    replication_version = 2

    # NOTE: not a fk to sentry user
    user = FlexibleForeignKey(settings.AUTH_USER_MODEL)
    auth_provider = FlexibleForeignKey("sentry.AuthProvider")
    ident = models.CharField(max_length=128)
    data = models.JSONField(default=dict)
    last_verified = models.DateTimeField(default=timezone.now)
    last_synced = models.DateTimeField(default=timezone.now)
    date_added = models.DateTimeField(default=timezone.now)

    def outbox_cell_names(self) -> Collection[str]:
        return find_cells_for_orgs([self.auth_provider.organization_id])

    def handle_async_replication(self, cell_name: str, shard_identifier: int) -> None:
        from sentry.auth.services.auth.serial import serialize_auth_identity
        from sentry.hybridcloud.services.replica.service import cell_replica_service

        serialized = serialize_auth_identity(self)
        cell_replica_service.upsert_replicated_auth_identity(
            auth_identity=serialized, cell_name=cell_name
        )

    @classmethod
    def sanitize_relocation_json(
        cls, json: Any, sanitizer: Sanitizer, model_name: NormalizedModelName | None = None
    ) -> None:
        model_name = get_model_name(cls) if model_name is None else model_name
        super().sanitize_relocation_json(json, sanitizer, model_name)

        sanitizer.set_json(json, SanitizableField(model_name, "data"), {})
        sanitizer.set_string(json, SanitizableField(model_name, "ident"))

    def update(self, *args: Any, **kwds: Any) -> int:
        changed_fields = _MEANINGFUL_UPDATE_FIELDS.intersection(kwds)
        old_user_id = self.user_id
        result = super().update(*args, **kwds)
        if changed_fields:
            extra: dict[str, Any] = {
                "auth_identity_id": self.id,
                "auth_provider_id": self.auth_provider_id,
                "user_id": old_user_id,
                "changed_fields": sorted(changed_fields),
            }
            if self.user_id != old_user_id:
                extra["new_user_id"] = self.user_id
            logger.info("auth_identity.update", extra=extra)
        return result

    def delete(self, *args: Any, **kwds: Any) -> tuple[int, dict[str, Any]]:
        logger.info(
            "auth_identity.delete",
            extra={
                "auth_identity_id": self.id,
                "auth_provider_id": self.auth_provider_id,
                "user_id": self.user_id,
            },
        )
        return super().delete(*args, **kwds)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_authidentity"
        unique_together = (("auth_provider", "ident"), ("auth_provider", "user"))
        indexes = [
            models.Index(fields=["last_synced"], name="auth_identity_last_synced_idx"),
        ]

    __repr__ = sane_repr("user_id", "auth_provider_id")

    def __str__(self) -> str:
        return self.ident

    def get_audit_log_data(self) -> dict[str, object]:
        return {"user_id": self.user_id, "data": self.data}

    def get_display_name(self) -> str:
        return self.user.get_display_name()

    def get_label(self) -> str:
        return self.user.get_label()
