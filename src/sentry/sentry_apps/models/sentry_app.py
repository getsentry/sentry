from __future__ import annotations

import hmac
import itertools
import uuid
from hashlib import sha256
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

from django.contrib.postgres.fields.array import ArrayField
from django.db import models, router, transaction
from django.db.models import QuerySet
from django.utils import timezone
from rest_framework.request import Request

from sentry import options
from sentry.backup.dependencies import NormalizedModelName, get_model_name
from sentry.backup.sanitize import SanitizableField, Sanitizer
from sentry.backup.scopes import RelocationScope
from sentry.constants import (
    SENTRY_APP_SLUG_MAX_LENGTH,
    SentryAppInstallationStatus,
    SentryAppStatus,
)
from sentry.db.models import (
    BoundedPositiveIntegerField,
    FlexibleForeignKey,
    Model,
    control_silo_model,
)
from sentry.db.models.fields.encryption import EncryptedTextField
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey
from sentry.db.models.fields.slug import SentrySlugField
from sentry.db.models.paranoia import ParanoidManager, ParanoidModel
from sentry.hybridcloud.models.outbox import ControlOutbox, outbox_context
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.models.apiscopes import HasApiScopes
from sentry.sentry_apps.utils.webhooks import EVENT_EXPANSION, resource_of
from sentry.types.cell import find_all_cell_names, find_cells_for_sentry_app
from sentry.utils import metrics

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models.base import ModelBase

    from sentry.models.organization import Organization


class HasScopes(Protocol):
    @property
    def scopes(self) -> Iterable[str]: ...


REQUIRED_EVENT_PERMISSIONS = {
    "issue": "event:read",
    "error": "event:read",
    "seer": "event:read",
    "project": "project:read",
    "member": "member:read",
    "organization": "org:read",
    "team": "team:read",
    "comment": "event:read",
    "preprod_artifact": "project:read",
}

# The only events valid for Sentry Apps are the ones listed in the values of
# EVENT_EXPANSION above. This list is likely a subset of all valid ServiceHook
# events.
VALID_EVENTS = tuple(itertools.chain(*EVENT_EXPANSION.values()))


def required_scope_for_subscription(subscription: str) -> str:
    """The API scope a subscription (a resource or one of its events) requires."""
    resource = resource_of(subscription) or subscription
    return REQUIRED_EVENT_PERMISSIONS[resource]


MASKED_VALUE = "*" * 64

UUID_CHARS_IN_SLUG = 6


# Sales-led integrations are sold to enterprise customers, so only organizations
# with SALES_ONLY_FEATURE may list or install them. Staff set the mark.
SALES_ONLY_METADATA_KEY = "sales_only"
SALES_ONLY_FEATURE = "organizations:integrations-sales-only"


def default_uuid() -> str:
    return str(uuid.uuid4())


def track_response_code(status: int | str, integration_slug: str, webhook_event: str) -> None:
    metrics.incr(
        "integration-platform.http_response",
        sample_rate=1.0,
        tags={"status": status, "integration": integration_slug, "webhook_event": webhook_event},
    )


class SentryAppManager(ParanoidManager["SentryApp"]):
    def get_alertable_sentry_apps(self, organization_id: int) -> QuerySet[SentryApp]:
        return self.filter(
            installations__organization_id=organization_id,
            is_alertable=True,
            installations__status=SentryAppInstallationStatus.INSTALLED,
            installations__date_deleted=None,
        ).distinct()

    def visible_for_user(self, request: Request) -> QuerySet[SentryApp]:
        from sentry.auth.superuser import is_active_superuser

        if is_active_superuser(request):
            return self.all()

        return self.filter(status=SentryAppStatus.PUBLISHED)


@control_silo_model
class SentryApp(ParanoidModel, HasApiScopes, Model):
    __relocation_scope__ = RelocationScope.Global

    application = models.OneToOneField(
        "sentry.ApiApplication", null=True, on_delete=models.SET_NULL, related_name="sentry_app"
    )

    # Much of the OAuth system in place currently depends on a User existing.
    # This "proxy user" represents the SentryApp in those cases.
    proxy_user = models.OneToOneField(
        "sentry.User", null=True, on_delete=models.SET_NULL, related_name="sentry_app"
    )

    # The Organization the Sentry App was created in "owns" it. Members of that
    # Org have differing access, dependent on their role within the Org.
    owner_id = HybridCloudForeignKey("sentry.Organization", on_delete="CASCADE")

    name = models.TextField()
    slug = SentrySlugField(max_length=SENTRY_APP_SLUG_MAX_LENGTH, unique=True, db_index=False)
    author = models.TextField(null=True)
    status = BoundedPositiveIntegerField(
        default=SentryAppStatus.UNPUBLISHED, choices=SentryAppStatus.as_choices(), db_index=True
    )
    uuid = models.CharField(max_length=64, default=default_uuid, unique=True)

    redirect_url = models.URLField(null=True)
    webhook_url = models.URLField(max_length=512, null=True)
    # does the application subscribe to `event.alert`,
    # meaning can it be used in alert rules as a {service} ?
    is_alertable = models.BooleanField(default=False)
    is_disabled = models.BooleanField(default=False, db_default=False)

    # does the application need to wait for verification
    # on behalf of the external service to know if its installations
    # are successfully installed ?
    verify_install = models.BooleanField(default=True)

    events = ArrayField(models.TextField(), default=list)

    # Custom headers (each entry is a "Header-Name: value" string) sent alongside
    # every outgoing webhook request. Values may contain secrets (e.g. bearer
    # tokens), so they are masked on read and scrubbed from logs/audit/relocation.
    webhook_headers = ArrayField(EncryptedTextField(), default=list, db_default=[])

    overview = models.TextField(null=True)
    schema = models.JSONField(default=dict)

    date_added = models.DateTimeField(default=timezone.now)
    date_updated = models.DateTimeField(default=timezone.now)
    date_published = models.DateTimeField(null=True, blank=True)

    creator_user = FlexibleForeignKey(
        "sentry.User", null=True, on_delete=models.SET_NULL, db_constraint=False
    )
    creator_label = models.TextField(null=True)

    popularity = models.PositiveSmallIntegerField(null=True, default=1)
    metadata = models.JSONField(default=dict)

    objects: ClassVar[SentryAppManager] = SentryAppManager()

    class Meta:
        app_label = "sentry"
        db_table = "sentry_sentryapp"

    @property
    def is_published(self) -> bool:
        return self.status == SentryAppStatus.PUBLISHED

    @property
    def is_unpublished(self) -> bool:
        return self.status == SentryAppStatus.UNPUBLISHED

    @property
    def is_internal(self) -> bool:
        return self.status == SentryAppStatus.INTERNAL

    @property
    def is_publish_request_inprogress(self) -> bool:
        return self.status == SentryAppStatus.PUBLISH_REQUEST_INPROGRESS

    @property
    def is_sales_only(self) -> bool:
        return bool(self.metadata.get(SALES_ONLY_METADATA_KEY, False))

    @property
    def slug_for_metrics(self) -> str:
        if self.is_internal:
            return "internal"
        if self.is_unpublished:
            return "unpublished"
        return self.slug

    def save(
        self,
        force_insert: bool | tuple[ModelBase, ...] = False,
        force_update: bool = False,
        using: str | None = None,
        update_fields: Iterable[str] | None = None,
    ) -> None:
        self.date_updated = timezone.now()
        with outbox_context(transaction.atomic(using=router.db_for_write(SentryApp)), flush=False):
            result = super().save(
                force_insert=force_insert,
                force_update=force_update,
                using=using,
                update_fields=update_fields,
            )
            for outbox in self.outboxes_for_update():
                outbox.save()
            return result

    def update(self, using: str | None = None, **kwargs: object) -> int:
        with outbox_context(transaction.atomic(using=router.db_for_write(SentryApp)), flush=False):
            result = super().update(using=using, **kwargs)
            for outbox in self.outboxes_for_update():
                outbox.save()
            return result

    def is_installed_on(self, organization: Organization) -> bool:
        from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation

        return SentryAppInstallation.objects.filter(
            organization_id=organization.id,
            sentry_app=self,
        ).exists()

    def build_signature(self, body: str) -> str:
        assert self.application is not None
        secret = self.application.client_secret
        # SentryApps always have a client_secret (they are confidential clients)
        assert secret is not None
        return hmac.new(
            key=secret.encode("utf-8"), msg=body.encode("utf-8"), digestmod=sha256
        ).hexdigest()

    def show_auth_info(self, access: HasScopes) -> bool:
        from sentry.conf.server import SENTRY_TOKEN_ONLY_SCOPES

        encoded_scopes = set({"%s" % scope for scope in list(access.scopes)})
        # Exclude token-only scopes from the check since users don't have them in their roles
        integration_scopes = set(self.scope_list) - SENTRY_TOKEN_ONLY_SCOPES
        return integration_scopes.issubset(encoded_scopes)

    def outboxes_for_update(self) -> list[ControlOutbox]:
        return [
            ControlOutbox(
                shard_scope=OutboxScope.APP_SCOPE,
                shard_identifier=self.id,
                object_identifier=self.id,
                category=OutboxCategory.SENTRY_APP_UPDATE,
                cell_name=cell_name,
            )
            for cell_name in find_all_cell_names()
        ]

    def outboxes_for_delete(self) -> list[ControlOutbox]:
        return [
            ControlOutbox(
                shard_scope=OutboxScope.APP_SCOPE,
                shard_identifier=self.id,
                object_identifier=self.id,
                category=OutboxCategory.SENTRY_APP_DELETE,
                cell_name=cell_name,
                payload={"slug": self.slug},
            )
            for cell_name in find_all_cell_names()
        ]

    def cells_with_installations(self) -> set[str]:
        return find_cells_for_sentry_app(self)

    def delete(
        self, using: str | None = None, keep_parents: bool = False
    ) -> tuple[int, dict[str, int]]:
        from sentry.sentry_apps.models.sentry_app_avatar import SentryAppAvatar

        # Runs in the deletion task and nothing after it reads cell state, so drain async.
        with outbox_context(transaction.atomic(using=router.db_for_write(SentryApp)), flush=False):
            for outbox in self.outboxes_for_update():
                outbox.save()

            for outbox in self.outboxes_for_delete():
                outbox.save()

            SentryAppAvatar.objects.filter(sentry_app=self).delete()

            if options.get("sentry-apps.hard-delete"):
                # actually delete the object. we need to delete all soft-deleted objects before removing ParanoidModel
                return super(Model, self).delete(using=using, keep_parents=keep_parents)

            return super().delete(using=using, keep_parents=keep_parents)

    @classmethod
    def sanitize_relocation_json(
        cls, json: Any, sanitizer: Sanitizer, model_name: NormalizedModelName | None = None
    ) -> None:
        model_name = get_model_name(cls) if model_name is None else model_name
        super().sanitize_relocation_json(json, sanitizer, model_name)

        sanitizer.set_string(json, SanitizableField(model_name, "author"))
        sanitizer.set_string(json, SanitizableField(model_name, "creator_label"))
        sanitizer.set_json(json, SanitizableField(model_name, "metadata"), {})
        sanitizer.set_string(json, SanitizableField(model_name, "overview"))
        sanitizer.set_json(json, SanitizableField(model_name, "schema"), {})
        json["fields"]["events"] = "[]"
        # webhook_headers may contain secrets (auth tokens); never export them.
        json["fields"]["webhook_headers"] = "[]"
