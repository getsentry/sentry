from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, ClassVar, Self

from django.db import models, router, transaction
from django.utils import timezone

from sentry.backup.dependencies import NormalizedModelName, get_model_name
from sentry.backup.sanitize import SanitizableField, Sanitizer
from sentry.backup.scopes import RelocationScope
from sentry.constants import ObjectStatus
from sentry.db.models import BoundedPositiveIntegerField, FlexibleForeignKey, control_silo_model
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.hybridcloud.outbox.base import ControlOutboxProducingManager, ReplicatedControlModel
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.integrations.services.cell import integration_cell_service


@control_silo_model
class OrganizationIntegration(ReplicatedControlModel):
    __relocation_scope__ = RelocationScope.Global
    category = OutboxCategory.ORGANIZATION_INTEGRATION_UPDATE
    default_flush = False

    date_updated = models.DateTimeField(default=timezone.now)
    date_added = models.DateTimeField(default=timezone.now, null=True)

    organization_id = HybridCloudForeignKey("sentry.Organization", on_delete="CASCADE")
    integration = FlexibleForeignKey("sentry.Integration")
    config = models.JSONField(default=dict)

    default_auth_id = BoundedPositiveIntegerField(db_index=True, null=True)
    status = BoundedPositiveIntegerField(
        default=ObjectStatus.ACTIVE, choices=ObjectStatus.as_choices()
    )
    # After the grace period, we will mark the status as disabled.
    grace_period_end = models.DateTimeField(null=True, blank=True, db_index=True)

    objects: ClassVar[ControlOutboxProducingManager[Self]] = ControlOutboxProducingManager()

    class Meta:
        app_label = "sentry"
        db_table = "sentry_organizationintegration"
        unique_together = (("organization_id", "integration"),)

    @classmethod
    def update_if_config_matches(
        cls,
        *,
        org_integration_id: int,
        expected_config: dict[str, Any],
        config: dict[str, Any] | None = None,
        status: int | None = None,
        grace_period_end: datetime | None = None,
        set_grace_period_end_null: bool | None = None,
    ) -> Self | None:
        """Apply the supplied fields only if the stored config equals the caller's full snapshot.

        This lets a caller record a verification result without overwriting settings changed
        since verification. Return the matching row, or None if it is missing or stale.
        A supplied config replaces the whole config. None leaves a field untouched; to clear
        the grace period, pass set_grace_period_end_null=True.
        """
        updates: dict[str, Any] = {}
        if config is not None:
            updates["config"] = config
        if status is not None:
            updates["status"] = status
        if grace_period_end is not None or set_grace_period_end_null:
            updates["grace_period_end"] = None if set_grace_period_end_null else grace_period_end

        using = router.db_for_write(cls)
        matching = cls.objects.using(using).filter(pk=org_integration_id, config=expected_config)

        # If nothing to update then we can return the model as is.
        if not updates:
            return matching.get_or_none()

        with outbox_context(transaction.atomic(using=using), flush=False):
            # CAS query. A sucessfully updated row returns the id. If nothing updated then
            # this is a no-op and we exit.
            if not matching.update(**updates):
                return None

            # QuerySet.update() bypasses the model's outbox hooks. Save the outboxes here so
            # a failure rolls back the update.
            oi = cls.objects.using(using).get(pk=org_integration_id)
            for outbox in oi.outboxes_for_update():
                outbox.save()
            return oi

    def payload_for_update(self) -> dict[str, Any] | None:
        return {"integration_id": self.integration_id}

    def handle_async_replication(self, cell_name: str, shard_identifier: int) -> None:
        pass

    @classmethod
    def handle_async_deletion(
        cls,
        identifier: int,
        cell_name: str,
        shard_identifier: int,
        payload: Mapping[str, Any] | None,
    ) -> None:
        # Outboxes written before the payload existed have none.
        if not payload or payload.get("integration_id") is None:
            return
        integration_id = payload["integration_id"]
        if cls.objects.filter(
            organization_id=shard_identifier, integration_id=integration_id
        ).exists():
            return
        integration_cell_service.clear_integration_references(
            organization_id=shard_identifier,
            integration_id=integration_id,
            organization_integration_id=identifier,
        )

    @classmethod
    def sanitize_relocation_json(
        cls, json: Any, sanitizer: Sanitizer, model_name: NormalizedModelName | None = None
    ) -> None:
        model_name = get_model_name(cls) if model_name is None else model_name
        super().sanitize_relocation_json(json, sanitizer, model_name)

        sanitizer.set_json(json, SanitizableField(model_name, "config"), {})
