from __future__ import annotations

import dataclasses
import logging
from collections.abc import Iterable, Mapping
from dataclasses import field
from typing import Any

import sentry_sdk
from django.db import IntegrityError, router, transaction
from django.db.models import Q
from django.http.request import HttpRequest
from django.utils import timezone
from rest_framework.exceptions import ParseError, ValidationError
from sentry_sdk.api import isolation_scope

from sentry import analytics, audit_log
from sentry.analytics.events.internal_integration_created import InternalIntegrationCreatedEvent
from sentry.analytics.events.sentry_app_created import SentryAppCreatedEvent
from sentry.analytics.events.sentry_app_updated import SentryAppUpdatedEvent
from sentry.api.helpers.slugs import sentry_slugify
from sentry.auth.principal import RequestPrincipal, acting_user_id
from sentry.auth.staff import has_staff_option
from sentry.constants import SentryAppStatus
from sentry.db.postgres.transactions import in_test_hide_transaction_boundary
from sentry.hybridcloud.models.outbox import ControlOutbox, outbox_context
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.integrations.models.integration_feature import IntegrationFeature, IntegrationTypes
from sentry.models.apiapplication import ApiApplication
from sentry.models.apiscopes import add_scope_hierarchy
from sentry.models.apitoken import ApiToken
from sentry.models.organizationmapping import OrganizationMapping
from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.sentry_apps.installations import (
    SentryAppInstallationCreator,
    SentryAppInstallationTokenCreator,
)
from sentry.sentry_apps.metrics import (
    SentryAppInteractionEvent,
    SentryAppInteractionType,
)
from sentry.sentry_apps.models.sentry_app import (
    MASKED_VALUE,
    SALES_ONLY_METADATA_KEY,
    UUID_CHARS_IN_SLUG,
    SentryApp,
    default_uuid,
    required_scope_for_subscription,
)
from sentry.sentry_apps.models.sentry_app_component import SentryAppComponent
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.utils.webhooks import EVENT_EXPANSION, SentryAppResourceType
from sentry.users.models.user import User
from sentry.users.services.user.model import RpcUser

Schema = Mapping[str, Any]

logger = logging.getLogger(__name__)


def _get_schema_types(schema: Schema | None) -> set[str]:
    return {element["type"] for element in (schema or {}).get("elements", [])}


def consolidate_events(raw_events: Iterable[str]) -> set[str]:
    """
    Consolidate a list of raw event types ('issue.created', etc) into a list of
    rolled up events ('issue', etc).
    """
    return {
        name
        for (name, rolled_up_events) in EVENT_EXPANSION.items()
        if any(set(raw_events) & set(rolled_up_events))
    }


def expand_events(rolled_up_events: list[str]) -> list[str]:
    """
    Convert a list of rolled up events ('issue', etc) into a list of raw event
    types ('issue.created', etc.)

    Can also be given a list of event types (e.g. ['issue.created', 'issue.resolved'])
    """

    expanded_events: list[str] = []
    for event in rolled_up_events:
        if event in EVENT_EXPANSION:
            expanded_events.extend(EVENT_EXPANSION.get(SentryAppResourceType(event), [event]))
        else:
            expanded_events.append(event)

    return sorted(set(expanded_events))


# TODO(schew2381): Delete this method after staff is GA'd and the options are removed
def _is_elevated_user(user: RequestPrincipal) -> bool:
    """
    This is a temporary helper method that checks if the user can become staff
    if staff mode is enabled. Otherwise, it defaults to checking that the user
    can become a superuser.
    """
    return user.is_staff if has_staff_option(user) else user.is_superuser


@dataclasses.dataclass
class SentryAppUpdater:
    sentry_app: SentryApp
    name: str | None = None
    author: str | None = None
    status: str | None = None
    scopes: list[str] | None = None
    events: list[str] | None = None
    webhook_url: str | None = None
    redirect_url: str | None = None
    is_alertable: bool | None = None
    verify_install: bool | None = None
    schema: Schema | None = None
    overview: str | None = None
    allowed_origins: list[str] | None = None
    webhook_headers: list[str] | None = None
    popularity: int | None = None
    features: list[int] | None = None
    is_disabled: bool | None = None
    sales_only: bool | None = None

    def run(self, user: RequestPrincipal) -> SentryApp:
        with SentryAppInteractionEvent(
            operation_type=SentryAppInteractionType.MANAGEMENT,
            event_type=SentryAppEventType.APP_UPDATE,
        ).capture():
            with transaction.atomic(router.db_for_write(User)):
                self._update_name()
                self._update_author()
                self._update_features(user=user)
                self._update_status(user=user)
                self._update_scopes()
                self._update_events()
                self._update_webhook_url()
                self._update_redirect_url()
                self._update_is_alertable()
                self._update_is_disabled(user=user)
                self._update_verify_install()
                self._update_overview()
                self._update_allowed_origins()
                self._update_webhook_headers()
                new_schema_elements = self._update_schema()
                self._update_popularity(user=user)
                self._update_sales_only(user=user)
                self.sentry_app.save()
            self._update_service_hooks()
            self.record_analytics(user, new_schema_elements)
            return self.sentry_app

    def _update_features(self, user: RequestPrincipal) -> None:
        if self.features is not None:
            if not _is_elevated_user(user) and self.sentry_app.status == SentryAppStatus.PUBLISHED:
                raise ParseError(detail="Cannot update features on a published integration.")

            IntegrationFeature.objects.clean_update(
                incoming_features=self.features,
                target=self.sentry_app,
                target_type=IntegrationTypes.SENTRY_APP,
            )

    def _update_name(self) -> None:
        if self.name is not None:
            self.sentry_app.name = self.name

    def _update_author(self) -> None:
        if self.author is not None:
            self.sentry_app.author = self.author

    def _update_status(self, user: RequestPrincipal) -> None:
        # All status changes require elevated permissions (superuser/staff).
        # The publish request endpoint handles its own status change directly.
        if self.status is not None and _is_elevated_user(user):
            if self.status == SentryAppStatus.PUBLISHED_STR:
                self.sentry_app.status = SentryAppStatus.PUBLISHED
                self.sentry_app.date_published = timezone.now()
            if self.status == SentryAppStatus.UNPUBLISHED_STR:
                self.sentry_app.status = SentryAppStatus.UNPUBLISHED
            if self.status == SentryAppStatus.PUBLISH_REQUEST_INPROGRESS_STR:
                self.sentry_app.status = SentryAppStatus.PUBLISH_REQUEST_INPROGRESS

    def _update_scopes(self) -> None:
        if self.scopes is not None:
            if self.sentry_app.status == SentryAppStatus.PUBLISHED and set(
                self.sentry_app.scope_list
            ) != set(self.scopes):
                raise ParseError(detail="Cannot update permissions on a published integration.")

            # We are using a pre_save signal to enforce scope hierarchy on the ApiToken model.
            # Because we're using bulk_update here to update all the tokens for the SentryApp,
            # we need to manually enforce the hierarchy because the pre_save signal won't be called.
            self.scopes = add_scope_hierarchy(self.scopes)

            self.sentry_app.scope_list = self.scopes

            # Without an application the app has no tokens, and application=None would match
            # every personal token.
            if self.sentry_app.application_id is None:
                return

            # update the scopes of active tokens tokens
            tokens = list(
                ApiToken.objects.filter(
                    Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()),
                    application=self.sentry_app.application,
                )
            )
            for token in tokens:
                token.scope_list = self.scopes
            ApiToken.objects.bulk_update(tokens, ["scope_list"])

    def _update_events(self) -> None:
        if self.events is not None:
            for event in self.events:
                needed_scope = required_scope_for_subscription(event)
                if needed_scope not in self.sentry_app.scope_list:
                    raise ParseError(
                        detail=f"{event} webhooks require the {needed_scope} permission."
                    )

            self.sentry_app.events = expand_events(self.events)

    def _update_service_hooks(self) -> None:
        self._update_service_hooks_via_outbox()

    def _update_service_hooks_via_outbox(self) -> None:
        if installations := SentryAppInstallation.objects.filter(sentry_app_id=self.sentry_app.id):
            org_ids_and_cell_names = OrganizationMapping.objects.filter(
                organization_id__in=installations.values_list("organization_id", flat=True)
            ).values_list("organization_id", "cell_name")

            installation_org_id_to_cell_name = {
                org_id: cell_name for org_id, cell_name in org_ids_and_cell_names
            }

            with outbox_context(
                transaction.atomic(router.db_for_write(ControlOutbox)), flush=False
            ):
                for installation in installations:
                    assert (
                        installation_org_id_to_cell_name.get(installation.organization_id)
                        is not None
                    ), (
                        f"OrganizationMapping must exist for installation {installation.id} and organization {installation.organization_id}"
                    )

                    ControlOutbox(
                        shard_scope=OutboxScope.APP_SCOPE,
                        shard_identifier=self.sentry_app.id,
                        object_identifier=installation.id,
                        category=OutboxCategory.SERVICE_HOOK_UPDATE,
                        cell_name=installation_org_id_to_cell_name[installation.organization_id],
                    ).save()
                    logger.info(
                        "_update_service_hooks_via_outbox.created_outbox_entry",
                        extra={
                            "installation_id": installation.id,
                            "sentry_app_id": self.sentry_app.id,
                            "events": self.sentry_app.events,
                            "application_id": self.sentry_app.application_id,
                            "cell_name": installation_org_id_to_cell_name[
                                installation.organization_id
                            ],
                        },
                    )

    def _update_webhook_url(self) -> None:
        if self.webhook_url is not None:
            self.sentry_app.webhook_url = self.webhook_url

    def _update_redirect_url(self) -> None:
        if self.redirect_url is not None:
            self.sentry_app.redirect_url = self.redirect_url

    def _update_is_alertable(self) -> None:
        if self.is_alertable is not None:
            self.sentry_app.is_alertable = self.is_alertable

    def _update_is_disabled(self, user: RequestPrincipal) -> None:
        if self.is_disabled is not None and _is_elevated_user(user):
            self.sentry_app.is_disabled = self.is_disabled

    def _update_verify_install(self) -> None:
        if self.verify_install is not None:
            if self.sentry_app.is_internal and self.verify_install:
                raise ParseError(detail="Internal integrations cannot have verify_install=True.")
            self.sentry_app.verify_install = self.verify_install

    def _update_overview(self) -> None:
        if self.overview is not None:
            self.sentry_app.overview = self.overview

    def _update_allowed_origins(self) -> None:
        if self.allowed_origins and self.sentry_app.application:
            self.sentry_app.application.allowed_origins = "\n".join(self.allowed_origins)
            self.sentry_app.application.save()

    def _update_webhook_headers(self) -> None:
        # None means "not provided" (leave unchanged); an empty list clears all headers.
        if self.webhook_headers is None:
            return

        # The serializer masks header values on read, so an unchanged entry comes back
        # as "Header-Name: <MASKED_VALUE>". Substitute the stored value for any masked
        # entry (matched by name) so a prefill+resave doesn't overwrite real secrets.
        # Drop masked entries with no stored match.
        #
        # Names are unique (the parser rejects duplicates), so this re-pairing is
        # unambiguous. Known limitation: renaming a header while leaving its value
        # masked can't be matched by the new name and will drop the entry — only
        # reachable by an editor who sees masks (org:write without scope coverage);
        # they should re-enter the value when renaming.
        existing_by_name = {}
        for header in self.sentry_app.webhook_headers:
            if header is None:
                continue
            name, separator, _value = header.partition(":")
            if separator:
                existing_by_name[name.strip().lower()] = header

        resolved: list[str] = []
        for header in self.webhook_headers:
            name, separator, value = header.partition(":")
            if separator and value.strip() == MASKED_VALUE:
                stored = existing_by_name.get(name.strip().lower())
                if stored is not None:
                    resolved.append(stored)
            else:
                resolved.append(header)

        self.sentry_app.webhook_headers = resolved
        # Persisted by the sentry_app.save() call at the end of run().

    def _update_popularity(self, user: RequestPrincipal) -> None:
        if self.popularity is not None:
            if _is_elevated_user(user):
                self.sentry_app.popularity = self.popularity

    def _update_sales_only(self, user: RequestPrincipal) -> None:
        if self.sales_only is None or not _is_elevated_user(user):
            return
        metadata = dict(self.sentry_app.metadata)
        if self.sales_only:
            metadata[SALES_ONLY_METADATA_KEY] = True
        else:
            metadata.pop(SALES_ONLY_METADATA_KEY, None)
        self.sentry_app.metadata = metadata

    def _update_schema(self) -> set[str] | None:
        if self.schema is not None:
            self.sentry_app.schema = self.schema
            new_schema_elements = self._get_new_schema_elements()
            self._delete_old_ui_components()
            self._create_ui_components()
            return new_schema_elements
        return None

    def _get_new_schema_elements(self) -> set[str]:
        current = SentryAppComponent.objects.filter(sentry_app=self.sentry_app).values_list(
            "type", flat=True
        )
        return _get_schema_types(self.schema) - set(current)

    def _delete_old_ui_components(self) -> None:
        SentryAppComponent.objects.filter(sentry_app_id=self.sentry_app.id).delete()

    def _create_ui_components(self) -> None:
        if self.schema is not None:
            for element in self.schema.get("elements", []):
                SentryAppComponent.objects.create(
                    type=element["type"], sentry_app_id=self.sentry_app.id, schema=element
                )

    def record_analytics(
        self, user: RequestPrincipal, new_schema_elements: set[str] | None
    ) -> None:
        created_alert_rule_ui_component = "alert-rule-action" in (new_schema_elements or set())
        analytics.record(
            SentryAppUpdatedEvent(
                user_id=acting_user_id(user),
                organization_id=self.sentry_app.owner_id,
                sentry_app=self.sentry_app.slug,
                created_alert_rule_ui_component=created_alert_rule_ui_component,
            )
        )


@dataclasses.dataclass
class SentryAppCreator:
    name: str
    author: str
    organization_id: int
    is_internal: bool
    scopes: list[str] = dataclasses.field(default_factory=list)
    events: list[str] = dataclasses.field(default_factory=list)
    webhook_url: str | None = None
    redirect_url: str | None = None
    is_alertable: bool = False
    verify_install: bool = True
    schema: Schema = dataclasses.field(default_factory=dict)
    overview: str | None = None
    allowed_origins: list[str] = dataclasses.field(default_factory=list)
    webhook_headers: list[str] = dataclasses.field(default_factory=list)
    popularity: int | None = None
    metadata: dict[str, object] | None = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.is_internal:
            assert not self.verify_install, (
                "Internal apps should not require installation verification"
            )

    def run(
        self,
        *,
        user: User | RpcUser,
        request: HttpRequest | None = None,
        skip_default_auth_token: bool = False,
    ) -> SentryApp:
        with SentryAppInteractionEvent(
            operation_type=SentryAppInteractionType.MANAGEMENT,
            event_type=SentryAppEventType.APP_CREATE,
        ).capture():
            with transaction.atomic(router.db_for_write(User)), in_test_hide_transaction_boundary():
                slug = self._generate_and_validate_slug()
                proxy = self._create_proxy_user(slug=slug)
                api_app = self._create_api_application(proxy=proxy)
                sentry_app = self._create_sentry_app(
                    user=user, slug=slug, proxy=proxy, api_app=api_app
                )
                self._create_ui_components(sentry_app=sentry_app)
                self._create_integration_feature(sentry_app=sentry_app)

                if self.is_internal:
                    install = self._install(slug=slug, user=user, request=request)
                    if not skip_default_auth_token:
                        self._create_access_token(user=user, install=install, request=request)

                self.audit(request=request, sentry_app=sentry_app)
            self.record_analytics(user=user, sentry_app=sentry_app)
            return sentry_app

    def _generate_and_validate_slug(self) -> str:
        # sentry_slugify ensures the slug is not entirely numeric
        slug = sentry_slugify(self.name)
        # for internal, add some uuid to make it unique
        if self.is_internal:
            slug = f"{slug}-{default_uuid()[:UUID_CHARS_IN_SLUG]}"

        # validate globally unique slug
        queryset = SentryApp.with_deleted.filter(slug=slug)

        if queryset.exists():
            # In reality, the slug is taken but it's determined by the name field
            raise ValidationError(
                {"name": [f"Name {self.name} is already taken, please use another."]}
            )

        return slug

    def _create_proxy_user(self, slug: str) -> User:
        # need a proxy user name that will always be unique
        username = f"{slug}-{default_uuid()}"
        proxy_user = User.objects.create(
            username=username, email=f"{username}@proxy-user.sentry.io", is_sentry_app=True
        )
        return proxy_user

    def _create_api_application(self, proxy: User) -> ApiApplication:
        return ApiApplication.objects.create(
            owner_id=proxy.id, allowed_origins="\n".join(self.allowed_origins)
        )

    def _create_sentry_app(
        self, user: User | RpcUser, slug: str, proxy: User, api_app: ApiApplication
    ) -> SentryApp:
        kwargs = {
            "name": self.name,
            "slug": slug,
            "author": self.author,
            "application_id": api_app.id,
            "owner_id": self.organization_id,
            "proxy_user_id": proxy.id,
            "events": expand_events(self.events),
            "schema": self.schema or {},
            "webhook_url": self.webhook_url,
            "webhook_headers": self.webhook_headers,
            "redirect_url": self.redirect_url,
            "is_alertable": self.is_alertable,
            "verify_install": self.verify_install,
            "overview": self.overview,
            "popularity": self.popularity or SentryApp._meta.get_field("popularity").default,
            "creator_user_id": user.id,
            "creator_label": user.email
            or user.username,  # email is not required for some users (sentry apps)
            "metadata": self.metadata if self.metadata else {},
        }
        if self.scopes is not None:
            kwargs["scope_list"] = self.scopes

        if self.is_internal:
            kwargs["status"] = SentryAppStatus.INTERNAL

        return SentryApp.objects.create(**kwargs)

    def _create_ui_components(self, sentry_app: SentryApp) -> None:
        schema = self.schema or {}

        for element in schema.get("elements", []):
            SentryAppComponent.objects.create(
                type=element["type"], sentry_app_id=sentry_app.id, schema=element
            )

    def _create_integration_feature(self, sentry_app: SentryApp) -> None:
        # sentry apps must have at least one feature
        # defaults to 'integrations-api'
        try:
            with transaction.atomic(router.db_for_write(IntegrationFeature)):
                IntegrationFeature.objects.create(
                    target_id=sentry_app.id,
                    target_type=IntegrationTypes.SENTRY_APP.value,
                )
        except IntegrityError:
            with isolation_scope() as scope:
                scope.set_tag("sentry_app", sentry_app.slug)
                sentry_sdk.capture_message("IntegrityError while creating IntegrationFeature")

    def _install(
        self, *, slug: str, user: User | RpcUser, request: HttpRequest | None
    ) -> SentryAppInstallation:
        return SentryAppInstallationCreator(
            organization_id=self.organization_id,
            slug=slug,
            notify=False,
        ).run(user=user, request=request)

    def _create_access_token(
        self, user: User | RpcUser, install: SentryAppInstallation, request: HttpRequest | None
    ) -> None:
        install.api_token = SentryAppInstallationTokenCreator(sentry_app_installation=install).run(
            request=request, user=user
        )
        install.save()

    def audit(self, request: HttpRequest | None, sentry_app: SentryApp) -> None:
        from sentry.utils.audit import create_audit_entry

        if request:
            create_audit_entry(
                request=request,
                organization_id=self.organization_id,
                target_object=self.organization_id,
                event=audit_log.get_event_id("SENTRY_APP_ADD"),
                data={"sentry_app": sentry_app.name},
            )

            if self.is_internal:
                create_audit_entry(
                    request=request,
                    organization_id=self.organization_id,
                    target_object=self.organization_id,
                    event=audit_log.get_event_id("INTERNAL_INTEGRATION_ADD"),
                    data={"name": sentry_app.name},
                )

    def record_analytics(self, user: User | RpcUser, sentry_app: SentryApp) -> None:
        analytics.record(
            SentryAppCreatedEvent(
                user_id=user.id,
                organization_id=self.organization_id,
                sentry_app=sentry_app.slug,
                created_alert_rule_ui_component=(
                    "alert-rule-action" in _get_schema_types(self.schema)
                ),
            )
        )

        if self.is_internal:
            analytics.record(
                InternalIntegrationCreatedEvent(
                    user_id=user.id,
                    organization_id=self.organization_id,
                    sentry_app=sentry_app.slug,
                )
            )
