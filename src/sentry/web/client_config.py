from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import cached_property
from typing import Any

import sentry_sdk
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages import get_messages
from django.contrib.messages.storage.base import Message
from django.contrib.sessions.backends.base import SessionBase
from django.core.cache import cache
from django.http import HttpRequest
from packaging.version import parse as parse_version

import sentry
from sentry import features, options
from sentry.api.utils import generate_locality_url
from sentry.auth import superuser
from sentry.auth.services.auth import AuthenticationContext
from sentry.auth.staff import is_active_staff
from sentry.auth.superuser import is_active_superuser
from sentry.demo_mode.utils import is_demo_mode_enabled, is_demo_user
from sentry.models.organizationmapping import OrganizationMapping
from sentry.organizations.absolute_url import generate_organization_url
from sentry.organizations.services.organization import (
    RpcOrganization,
    RpcUserOrganizationContext,
    organization_service,
)
from sentry.projects.services.project_key import ProjectKeyRole, project_key_service
from sentry.silo.base import SiloMode
from sentry.types.cell import (
    Cell,
    Locality,
    find_all_cell_names,
    find_all_multitenant_locality_names,
    find_all_signup_locality_names,
    get_cell_by_name,
    get_locality_by_name,
    get_locality_name_for_cell,
)
from sentry.users.api.parsers.display_preference import (
    Theme,
    ThemeVariantDark,
    coerce_theme,
    coerce_theme_variant_dark,
)
from sentry.users.models.user import User
from sentry.users.services.user import UserSerializeType
from sentry.users.services.user.serial import serialize_generic_user
from sentry.users.services.user.service import user_service
from sentry.utils import auth, json
from sentry.utils.assets import get_frontend_dist_prefix
from sentry.utils.email import is_smtp_enabled
from sentry.utils.http import is_using_customer_domain
from sentry.utils.settings import (
    is_self_hosted,
    is_self_hosted_errors_only,
    should_show_beacon_consent_prompt,
)

AUTH_LOGIN_URL_NAMES = frozenset({"sentry-login", "sentry-auth-organization"})


def _get_support_mail() -> str | None:
    """Returns the most appropriate support email address"""

    return options.get("system.support-email") or options.get("system.admin-email") or None


def _get_version_info() -> dict[str, str | bool]:
    current = sentry.VERSION

    latest = current
    if settings.SENTRY_SELF_HOSTED:
        latest = options.get("sentry:latest_version") or current
    upgrade_available = parse_version(latest) > parse_version(current)
    build = sentry.__build__ or current

    return {
        "current": current,
        "latest": latest,
        "build": build,
        "upgradeAvailable": upgrade_available,
    }


def _needs_upgrade() -> bool:
    if not settings.SENTRY_SELF_HOSTED:
        return False

    version_configured = options.get("sentry:version-configured")
    if not version_configured:
        # If we were never previously upgraded (being a new install)
        # we want to force an upgrade, even if the values are set.
        return True

    smtp_disabled = not is_smtp_enabled()

    # Check all required options to see if they've been set
    for key in options.filter(flag=options.FLAG_REQUIRED):
        # ignore required flags which can be empty
        if key.flags & options.FLAG_ALLOW_EMPTY:
            continue
        # Ignore mail.* keys if smtp is disabled
        if smtp_disabled and key.name[:5] == "mail.":
            continue
        if not options.isset(key.name):
            return True

    if version_configured != sentry.get_version():
        # Everything looks good, but version changed, so let's bump it
        options.set("sentry:version-configured", sentry.get_version())

    return False


def _get_statuspage() -> dict[str, str] | None:
    page_id: str | None = settings.STATUS_PAGE_ID
    if page_id is None:
        return None
    return {"id": page_id, "api_host": settings.STATUS_PAGE_API_HOST}


def _get_public_dsn() -> str | None:
    if settings.SENTRY_FRONTEND_DSN:
        return settings.SENTRY_FRONTEND_DSN

    if settings.IS_DEV and not settings.SENTRY_USE_RELAY:
        return ""

    project_id: int | None = settings.SENTRY_FRONTEND_PROJECT or settings.SENTRY_PROJECT
    if project_id is None:
        return None

    cache_key = f"dsn:{project_id}"

    result = cache.get(cache_key)
    if result is None:
        key = project_key_service.get_project_key_by_cell(
            cell_name=settings.SENTRY_FALLBACK_CELL,
            project_id=project_id,
            role=ProjectKeyRole.store,
        )
        if key:
            result = key.dsn_public
        else:
            result = ""
        cache.set(cache_key, result, 60)
    return result


def _delete_activeorg(session: SessionBase | None) -> None:
    if session and "activeorg" in session:
        del session["activeorg"]


def _resolve_last_org(
    request: HttpRequest | None,
    session: SessionBase | None,
    user: AnonymousUser | User | None,
    org_context: RpcUserOrganizationContext | None = None,
) -> RpcOrganization | None:
    user_is_authenticated = (
        user is not None and not isinstance(user, AnonymousUser) and user.is_authenticated
    )

    if org_context is None:
        last_org_slug = session["activeorg"] if session and "activeorg" in session else None
        if not last_org_slug:
            return None

        if user_is_authenticated and user is not None:
            org_context = organization_service.get_access_context_by_slug(
                slug=last_org_slug,
                only_visible=False,
                user_id=user.id,
                include_resource_ids=False,
            )

    has_org_access = bool(org_context and org_context.member)

    if not has_org_access and user_is_authenticated:
        has_org_access = request is not None and superuser.is_active_superuser(request)

    if org_context and has_org_access:
        return org_context.organization

    return None


class _ClientConfig:
    def __init__(
        self,
        request: HttpRequest | None = None,
        org_context: RpcUserOrganizationContext | None = None,
    ) -> None:
        self.request = request
        if request is not None:
            self.user: User | AnonymousUser | None = request.user
            self.session: SessionBase | None = request.session
        else:
            self.user = None
            self.session = None

        self.org_context = org_context
        self.last_org = _resolve_last_org(request, self.session, self.user, org_context)

    @property
    def last_org_slug(self) -> str | None:
        if self.last_org is None:
            return None
        return self.last_org.slug

    @cached_property
    def _theme_variants_enabled(self) -> bool:
        """Whether the page's organization has theme variants, as ThemeAndStyleProvider checks.

        Django pages use the organization they render for, and the SPA's
        `/api/client-config/` uses the last active one, which is the organization the SPA
        preloads.
        """
        organization = self.org_context.organization if self.org_context else self.last_org
        if organization is None:
            return False
        return features.has("organizations:theme-variants", organization, actor=self.user)

    @cached_property
    def color_scheme(self) -> Theme | None:
        """The color scheme for `data-color-scheme` on <html>, or None to render no attribute."""
        if not self._theme_variants_enabled:
            return None
        options = self.user_details["options"] if self.user_details else {}
        return coerce_theme(options.get("theme"))

    @cached_property
    def theme_dark(self) -> ThemeVariantDark | None:
        """The dark palette for `data-theme-dark` on <html>, or None for the default dark theme."""
        if not self.user_details or not self._theme_variants_enabled:
            return None
        variant = coerce_theme_variant_dark(self.user_details["options"].get("themeVariantDark"))
        if variant == "default":
            return None
        return variant

    @cached_property
    def customer_domain(self) -> Mapping[str, str] | None:
        if self.request is None or not is_using_customer_domain(self.request):
            return None
        return {
            "subdomain": self.request.subdomain,
            "organizationUrl": generate_organization_url(self.request.subdomain),
            "sentryUrl": options.get("system.url-prefix"),
        }

    @cached_property
    def tracing_data(self) -> Mapping[str, str]:
        return {
            "sentry_trace": sentry_sdk.get_traceparent() or "",
            "baggage": sentry_sdk.get_baggage() or "",
        }

    @property
    def enabled_features(self) -> Iterable[str]:
        if features.has("organizations:create", actor=self.user):
            yield "organizations:create"
        if auth.has_user_registration():
            yield "auth:register"
        if features.has("relocation:enabled", actor=self.user):
            yield "relocation:enabled"
        if features.has("system:multi-region"):
            yield "system:multi-region"
        if options.get("api.token-organizations.enabled"):
            yield "api:token-organizations"

    @property
    def needs_upgrade(self) -> bool:
        return self.request is not None and is_active_superuser(self.request) and _needs_upgrade()

    @cached_property
    def public_dsn(self) -> str | None:
        return _get_public_dsn()

    @property
    def messages(self) -> Iterable[Message]:
        if self.request is None:
            return []
        return get_messages(self.request)

    @property
    def language_code(self) -> str:
        default_language_code = "en"
        if self.request is None:
            return default_language_code
        return getattr(self.request, "LANGUAGE_CODE", default_language_code)

    @property
    def user_identity(self) -> Iterable[tuple[str, Any]]:
        if self.request is None:
            return
        yield "ip_address", self.request.META["REMOTE_ADDR"]
        if self.user and self.user.is_authenticated:
            yield "email", self.user.email
            yield "id", self.user.id
            yield "isStaff", self.user.is_staff
            if self.user.name:
                yield "name", self.user.name

    @cached_property
    def allow_list(self) -> list[str]:
        if settings.SENTRY_FRONTEND_WHITELIST_URLS:
            return settings.SENTRY_FRONTEND_WHITELIST_URLS
        if settings.ALLOWED_HOSTS == ["*"]:
            return []
        return list(settings.ALLOWED_HOSTS)

    def _is_superuser(self) -> bool:
        # Note: This intentionally does not use the "active" superuser flag as
        # the frontend should only ever use this flag as a hint that the user can be a superuser
        # the API will always need to check for active superuser.
        #
        # This is needed in the case where you access a different org and get denied, but the UI
        # can open the sudo dialog if you are an "inactive" superuser
        return self.request is not None and self.user is not None and self.user.is_superuser

    @property
    def links(self) -> Iterable[tuple[str, str | None]]:
        organization_url = (
            generate_organization_url(self.last_org_slug) if self.last_org_slug else None
        )
        region_url = None
        if self.last_org:
            if SiloMode.get_current_mode() == SiloMode.CONTROL:
                organization_mapping = OrganizationMapping.objects.get_from_cache(
                    organization_id=self.last_org.id, use_replica=True
                )
                region_url = generate_locality_url(
                    get_locality_name_for_cell(organization_mapping.cell_name)
                )
            else:
                region_url = generate_locality_url()

        yield "organizationUrl", organization_url
        yield "regionUrl", region_url
        yield "sentryUrl", options.get("system.url-prefix")

        if self._is_superuser() and superuser.SUPERUSER_ORG_ID is not None:
            organization = organization_service.get_org_by_id(id=superuser.SUPERUSER_ORG_ID)
            if organization:
                yield "superuserUrl", generate_organization_url(organization.slug)

    @cached_property
    def user_details(self) -> Mapping[str, Any] | None:
        if self.user is None or not self.user.is_authenticated:
            return None

        query_result = user_service.serialize_many(
            filter={"user_ids": [self.user.id]},
            serializer=UserSerializeType.SELF_DETAILED,
            auth_context=AuthenticationContext(
                auth=getattr(self.request, "auth", None) if self.request is not None else None,
                user=serialize_generic_user(self.user),
            ),
        )
        if not query_result:
            # this could be an empty result as the user could be deleted
            return None

        (user_details,) = query_result
        user_details = json.loads(json.dumps(user_details))
        if self._is_superuser():
            user_details["isSuperuser"] = self.user.is_superuser
        return user_details

    @property
    def localities(self) -> list[Mapping[str, Any]]:
        """
        The localities (formerly regions) that are visible to customers
        """
        locality_names = find_all_multitenant_locality_names()

        if not locality_names:
            return [{"name": "default", "url": options.get("system.url-prefix")}]

        monolith_locality = get_locality_name_for_cell(settings.SENTRY_FALLBACK_CELL)

        def region_display_order(region: Locality) -> tuple[bool, str]:
            return (
                region.name != monolith_locality,  # default locality comes first
                region.name,  # then sort alphabetically
            )

        localities = [get_locality_by_name(name) for name in locality_names]
        localities.sort(key=region_display_order)

        return [locality.api_serialize() for locality in localities]

    @property
    def signup_localities(self) -> list[str]:
        """
        The locality names that are available to new orgs
        """
        localities = find_all_signup_locality_names()
        if not localities:
            monolith_locality = get_locality_name_for_cell(settings.SENTRY_FALLBACK_CELL)
            return [monolith_locality]
        return localities

    @property
    def cells(self) -> list[Mapping[str, Any]]:
        """
        The list of cells available.

        The cell list is only available with a staff/superuser session.
        """
        if not self.request or not (
            is_active_staff(self.request) or is_active_superuser(self.request)
        ):
            return []

        def cell_display_order(cell: Cell) -> tuple[bool, bool, str]:
            return (
                cell.name != settings.SENTRY_FALLBACK_CELL,  # default historical cell comes first
                not cell.visible,  # visible cells first
                cell.name,  # then sort alphabetically
            )

        cell_names = find_all_cell_names()
        cells = [get_cell_by_name(name) for name in cell_names]
        cells.sort(key=cell_display_order)

        return [cell.api_serialize() for cell in cells]

    @property
    def should_preload_data(self) -> bool:
        """
        Indicates if the preload-data functionality is enabled when rendering
        the preload-data.html template. This is only used when layout.html is
        rendered.
        """
        # Don't send requests if there is no logged in user.
        if not self.user_details:
            return False

        # If the user is viewing the accept invitation user interface,
        # we should avoid preloading the data as they might not yet have access to it,
        # which could cause an error notification (403) to pop up in the user interface.
        if (
            self.request
            and self.request.resolver_match
            and self.request.resolver_match.url_name == "sentry-organization-accept-invite"
        ):
            return False

        # The login pages never consume the preloaded organization data, and
        # users are often sent there because they lack access to it (e.g. SSO
        # re-authentication), so the requests would only fail.
        if (
            self.request
            and self.request.resolver_match
            and self.request.resolver_match.url_name in AUTH_LOGIN_URL_NAMES
        ):
            return False

        return True

    def get_context(self) -> Mapping[str, Any]:
        return {
            "initialTrace": self.tracing_data,
            "customerDomain": self.customer_domain,
            "singleOrganization": settings.SENTRY_SINGLE_ORGANIZATION,
            "supportEmail": _get_support_mail(),
            "urlPrefix": options.get("system.url-prefix"),
            "version": _get_version_info(),
            "features": list(self.enabled_features),
            "distPrefix": get_frontend_dist_prefix(),
            "needsUpgrade": self.needs_upgrade,
            "dsn": self.public_dsn,
            "statuspage": _get_statuspage(),
            "messages": [{"message": msg.message, "level": msg.tags} for msg in self.messages],
            "apmSampling": float(settings.SENTRY_FRONTEND_APM_SAMPLING or 0),
            # Maintain isOnPremise key for backcompat (plugins?).
            "isOnPremise": is_self_hosted(),
            "isSelfHosted": is_self_hosted(),
            "isSelfHostedErrorsOnly": is_self_hosted_errors_only(),
            # sentryMode intends to supersede isSelfHosted,
            # so we can differentiate between "SELF_HOSTED", "SINGLE_TENANT", and "SAAS".
            "sentryMode": settings.SENTRY_MODE.name,
            "shouldPreloadData": self.should_preload_data,
            "shouldShowBeaconConsentPrompt": not self.needs_upgrade
            and should_show_beacon_consent_prompt(),
            "invitesEnabled": settings.SENTRY_ENABLE_INVITES,
            "gravatarBaseUrl": settings.SENTRY_GRAVATAR_BASE_URL,
            "termsUrl": settings.TERMS_URL,
            "privacyUrl": settings.PRIVACY_URL,
            # Note `lastOrganization` should not be expected to update throughout frontend app lifecycle
            # It should only be used on a fresh browser nav to a path where an
            # organization is not in context
            "lastOrganization": self.last_org_slug,
            "colorScheme": self.color_scheme,
            "themeDark": self.theme_dark,
            "languageCode": self.language_code,
            "cells": self.cells,
            "localities": self.localities,
            "signupLocalities": self.signup_localities,
            "userIdentity": dict(self.user_identity),
            "csrfCookieName": settings.CSRF_COOKIE_NAME,
            "superUserCookieName": superuser.COOKIE_NAME,
            "superUserCookieDomain": superuser.COOKIE_DOMAIN,
            "sentryConfig": {
                "dsn": self.public_dsn,
                # XXX: In the world of frontend / backend deploys being separated,
                # this is likely incorrect, since the backend version may not
                # match the frontend build version.
                #
                # This is likely to be removed sometime in the future.
                "release": f"frontend@{settings.SENTRY_SDK_CONFIG['release']}",
                "environment": settings.SENTRY_SDK_CONFIG["environment"],
                # By default `ALLOWED_HOSTS` is [*], however the JS SDK does not support globbing
                "whitelistUrls": self.allow_list,
                "allowUrls": self.allow_list,
                "tracePropagationTargets": settings.SENTRY_FRONTEND_TRACE_PROPAGATION_TARGETS or [],
            },
            "demoMode": is_demo_mode_enabled() and is_demo_user(self.user),
            "enableAnalytics": settings.ENABLE_ANALYTICS,
            "validateSUForm": getattr(
                settings, "VALIDATE_SUPERUSER_ACCESS_CATEGORY_AND_REASON", False
            ),
            "disableU2FForSUForm": getattr(settings, "DISABLE_SU_FORM_U2F_CHECK_FOR_LOCAL", False),
            "links": dict(self.links),
            "user": self.user_details,
            "isAuthenticated": self.user_details is not None,
        }


def get_client_config(
    request: HttpRequest | None = None, org_context: RpcUserOrganizationContext | None = None
) -> Mapping[str, Any]:
    """
    Provides initial bootstrap data needed to boot the frontend application.
    """

    config = _ClientConfig(request, org_context)
    if request is not None and config.last_org is None:
        _delete_activeorg(config.session)
    return config.get_context()
