from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, ClassVar

from django.db import models, router, transaction

from sentry.backup.scopes import RelocationScope
from sentry.db.models import FlexibleForeignKey, Model, cell_silo_model, sane_repr
from sentry.db.models.manager.option import OptionManager
from sentry.utils.cache import cache

if TYPE_CHECKING:
    from sentry.models.organization import Organization

logger = logging.getLogger(__name__)


class OrganizationOptionManager(OptionManager["OrganizationOption"]):
    def get_value_bulk(
        self, instances: Sequence[Organization], key: str, default: Any = None
    ) -> Mapping[Organization, Any]:
        instance_map = {i.id: i for i in instances}
        queryset = self.filter(organization__in=instances, key=key)
        result = {i: default for i in instances}
        for obj in queryset:
            result[instance_map[obj.organization_id]] = obj.value
        return result

    def get_value_bulk_id(
        self, ids: Sequence[int], key: str, default: Any = None
    ) -> Mapping[int, Any]:
        queryset = self.filter(organization_id__in=ids, key=key)
        result = {i: default for i in ids}
        for obj in queryset:
            result[obj.organization_id] = obj.value
        return result

    def get_value(
        self,
        organization: Organization | int,
        key: str,
        default: Any | None = None,
        validate: Callable[[object], bool] | None = None,
    ) -> Any:
        result = self.get_all_values(organization)
        return result.get(key, default)

    def unset_value(self, organization: Organization, key: str) -> None:
        deleted, _ = self.filter(organization=organization, key=key).delete()
        if not deleted:
            # A missing row sends no post_delete signal, but the cache may still hold a value.
            self.invalidate_cache(organization.id, "organizationoption.unset_value")

    def set_value(self, organization: Organization, key: str, value: Any) -> bool:
        # update_or_create sends post_save for both inserts and updates.
        self.update_or_create(organization=organization, key=key, defaults={"value": value})
        return True

    def get_all_values(self, organization: Organization | int) -> Mapping[str, Any]:
        if isinstance(organization, models.Model):
            organization_id = organization.id
        else:
            organization_id = organization

        using = self._db or router.db_for_write(self.model)
        connection = transaction.get_connection(using)
        # Don't open a connection just to check autocommit on a cache hit.
        if connection.in_atomic_block or (
            connection.connection is not None and not connection.autocommit
        ):
            # Read from the database so this transaction sees its own writes.
            # Caching the result could leave either cache serving rolled-back values.
            return self._get_values_from_database(organization_id, using)

        cache_key = self._make_key(organization_id)
        if cache_key in self._option_cache:
            return self._option_cache[cache_key]

        result = cache.get(cache_key)
        if result is None:
            result = self._get_values_from_database(organization_id, using)
            cache.set(cache_key, result)
        self._option_cache[cache_key] = result
        return result

    def _get_values_from_database(self, organization_id: int, using: str) -> dict[str, Any]:
        return dict(
            self.using(using).filter(organization_id=organization_id).values_list("key", "value")
        )

    def invalidate_cache(
        self, organization_id: int, update_reason: str, *, using: str | None = None
    ) -> None:
        """Evict after commit and let the next reader refill the caches.

        Commit callbacks can finish out of order. Publishing a snapshot here
        could overwrite a newer value from another writer.
        """
        from sentry.tasks.relay import schedule_invalidate_project_config

        using = using or self._db or router.db_for_write(self.model)
        cache_key = self._make_key(organization_id)
        self._option_cache.pop(cache_key, None)

        def invalidate_relay_config(*, evicted: bool) -> None:
            schedule_invalidate_project_config(
                organization_id=organization_id,
                trigger=update_reason,
                transaction_db=using,
                retry_option_eviction=not evicted,
            )

        # Relay caches its own config and still needs to rebuild if eviction fails.
        if transaction.get_autocommit(using):
            evicted = False
            try:
                evicted = self.evict_shared_cache(organization_id, scope="organization")
            finally:
                invalidate_relay_config(evicted=evicted)
            return

        def invalidate_after_commit() -> None:
            # An earlier commit hook may have repopulated the local cache.
            self._option_cache.pop(cache_key, None)
            log_context = {
                "organization_id": organization_id,
                "using": using,
                "update_reason": update_reason,
            }
            try:
                evicted = self.evict_shared_cache(organization_id, scope="organization")
            except Exception:
                evicted = False
                logger.exception("organizationoption.cache_eviction_failed", extra=log_context)

            # A failed invalidation must not interrupt unrelated commit hooks.
            try:
                invalidate_relay_config(evicted=evicted)
            except Exception:
                logger.exception("organizationoption.relay_invalidation_failed", extra=log_context)

        # Django requires an atomic block to register callbacks under manual autocommit control.
        with transaction.atomic(using=using, savepoint=False):
            transaction.on_commit(invalidate_after_commit, using=using)

    def post_save(
        self,
        *,
        instance: OrganizationOption,
        created: bool,
        using: str | None = None,
        **kwargs: object,
    ) -> None:
        self.invalidate_cache(instance.organization_id, "organizationoption.post_save", using=using)

    def post_delete(
        self, instance: OrganizationOption, using: str | None = None, **kwargs: Any
    ) -> None:
        self.invalidate_cache(
            instance.organization_id, "organizationoption.post_delete", using=using
        )


@cell_silo_model
class OrganizationOption(Model):
    """
    Organization options apply only to an instance of a organization.

    Options which are specific to a plugin should namespace
    their key. e.g. key='myplugin:optname'

    key: onboarding:complete
    value: { updated: datetime }
    """

    __relocation_scope__ = RelocationScope.Organization

    organization = FlexibleForeignKey("sentry.Organization")
    key = models.CharField(max_length=64)
    value = models.JSONField(null=True)

    objects: ClassVar[OrganizationOptionManager] = OrganizationOptionManager()

    class Meta:
        app_label = "sentry"
        db_table = "sentry_organizationoptions"
        unique_together = (("organization", "key"),)

    __repr__ = sane_repr("organization_id", "key")


def get_option(
    organization: int | Organization,
    key: str,
    default: Any | None = None,
    validate: Callable[[object], bool] | None = None,
) -> Any:
    return OrganizationOption.objects.get_value(organization, key, default, validate)
