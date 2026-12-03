from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, ClassVar, Self

from django.db import connections, models, router, transaction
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
        using = router.db_for_write(cls)
        if (
            config is None
            and status is None
            and grace_period_end is None
            and not set_grace_period_end_null
        ):
            # With no fields to write, check the primary without producing an outbox record.
            q = cls.objects.db_manager(using)
            return q.get_or_none(pk=org_integration_id, config=expected_config)

        # Raw SQL bypasses JSONField's parameter conversion. Keep an omitted config as SQL
        # NULL (not JSON null) so COALESCE preserves the stored value.
        adapt_json = connections[using].ops.adapt_json_value

        with outbox_context(transaction.atomic(using=using), flush=False):
            # Compare and write in one statement so a concurrent edit cannot slip between
            # the two. RETURNING supplies the updated row without a second lookup.
            rows = cls.objects.raw(
                """
                UPDATE sentry_organizationintegration
                   SET config = COALESCE(%s::jsonb, config),
                       status = COALESCE(%s, status),
                       grace_period_end = CASE WHEN %s THEN NULL
                                               ELSE COALESCE(%s, grace_period_end) END
                 WHERE id = %s AND config = %s::jsonb
                RETURNING *
                """,
                [
                    adapt_json(config, encoder=None) if config is not None else None,
                    status,
                    set_grace_period_end_null,
                    grace_period_end,
                    org_integration_id,
                    adapt_json(expected_config, encoder=None),
                ],
                using=using,
            )
            oi = next(iter(rows), None)
            if oi is not None:
                # Raw SQL also bypasses the model's outbox hooks. Save the outboxes here so
                # a failure rolls back the update; leave delivery to the outbox worker.
                for outbox in oi.outboxes_for_update():
                    outbox.save()
            return oi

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
        pass

    @classmethod
    def sanitize_relocation_json(
        cls, json: Any, sanitizer: Sanitizer, model_name: NormalizedModelName | None = None
    ) -> None:
        model_name = get_model_name(cls) if model_name is None else model_name
        super().sanitize_relocation_json(json, sanitizer, model_name)

        sanitizer.set_json(json, SanitizableField(model_name, "config"), {})
