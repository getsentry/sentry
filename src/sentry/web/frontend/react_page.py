from __future__ import annotations

import logging
from collections.abc import Mapping
from fnmatch import fnmatch
from typing import Any

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.middleware.csrf import get_token as get_csrf_token
from django.urls import resolve

from sentry import features, options
from sentry.api.utils import generate_locality_url
from sentry.models.organization import Organization
from sentry.organizations.absolute_url import customer_domain_path, generate_organization_url
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcUserOrganizationContext
from sentry.types.cell import (
    find_all_multitenant_locality_names,
    subdomain_is_locality,
)
from sentry.users.api.parsers.display_preference import (
    ThemeVariantDark,
    coerce_theme_variant_dark,
)
from sentry.utils.http import is_using_customer_domain, query_string
from sentry.web.client_config import get_client_config
from sentry.web.frontend.base import BaseView, ControlSiloOrganizationView, control_silo_view
from sentry.web.helpers import render_to_response

logger = logging.getLogger(__name__)

COLOR_SCHEMES = frozenset({"light", "dark", "system"})

# url names that should only be accessible from a non-customer domain hostname.
NON_CUSTOMER_DOMAIN_URL_NAMES = [
    "sentry-organization-create",
    "sentry-admin-overview",
    "sentry-account-*",
]

# Organization subdomains also host auth flows outside multi-region, so these routes are
# primary-domain-only when customer domains are enabled.
MULTI_REGION_NON_CUSTOMER_DOMAIN_URL_NAMES = [
    "sentry-login",
    "sentry-auth-organization",
    "sentry-oauth-authorize",
    "sentry-oauth-device",
    "sentry-project-wizard-fetch",
]


def resolve_redirect_url(
    request: HttpRequest, org_slug: str, user_id: int | None = None
) -> str | None:
    org_context = organization_service.get_organization_by_slug(
        slug=org_slug,
        only_visible=False,
        user_id=user_id,
        include_projects=False,
        include_teams=False,
    )
    if org_context and features.has("system:multi-region"):
        url_base = generate_organization_url(org_context.organization.slug)
        path = customer_domain_path(request.path)
        qs = query_string(request)
        return f"{url_base}{path}{qs}"
    return None


def resolve_theme_dark(
    request: HttpRequest,
    org_context: RpcUserOrganizationContext | None,
    react_config: Mapping[str, Any],
) -> ThemeVariantDark | None:
    """Return the dark palette for `data-theme-dark`, or None to use the default dark theme.

    Mirrors ThemeAndStyleProvider, which applies the palette only when the page's
    organization has theme variants enabled.
    """
    user_options = (react_config.get("user") or {}).get("options", {})
    variant = coerce_theme_variant_dark(user_options.get("themeVariantDark"))
    if variant == "default" or org_context is None:
        return None
    if not features.has(
        "organizations:theme-variants", org_context.organization, actor=request.user
    ):
        return None
    return variant


def resolve_activeorg_redirect_url(request: HttpRequest) -> str | None:
    user = request.user
    if not user or isinstance(user, AnonymousUser):
        return None
    session = request.session
    if not session:
        return None
    last_active_org = session.get("activeorg", None)
    if not last_active_org:
        return None
    return resolve_redirect_url(request=request, org_slug=last_active_org, user_id=user.id)


class ReactMixin:
    def meta_tags(self, request: HttpRequest, **kwargs: Any) -> dict[str, str]:
        return {}

    def preconnect(self) -> list[str]:
        preconnects = []
        if settings.STATIC_ORIGIN is not None:
            preconnects.append(settings.STATIC_ORIGIN)
        return preconnects

    def dns_prefetch(self) -> list[str]:
        localities = find_all_multitenant_locality_names()
        if len(localities) < 2:
            return []
        return [generate_locality_url(locality_name) for locality_name in localities]

    def handle_react(
        self,
        request: HttpRequest,
        *,
        organization: Organization | None = None,
        **kwargs: Any,
    ) -> HttpResponse:
        org_context = getattr(self, "active_organization", None)
        react_config = get_client_config(request, org_context)

        user_theme = ""
        if react_config.get("user", None) and react_config["user"].get("options", {}).get(
            "theme", None
        ):
            user_theme = f"theme-{react_config['user']['options']['theme']}"

        color_scheme = None
        if org_context is not None and features.has(
            "organizations:theme-variants", org_context.organization, actor=request.user
        ):
            theme = (react_config.get("user") or {}).get("options", {}).get("theme")
            color_scheme = theme if theme in COLOR_SCHEMES else "system"

        context = {
            "CSRF_COOKIE_NAME": settings.CSRF_COOKIE_NAME,
            "meta_tags": [
                {"property": key, "content": value}
                for key, value in self.meta_tags(request, **kwargs).items()
            ],
            "dns_prefetch": self.dns_prefetch(),
            "preconnect": self.preconnect(),
            # Rendering the layout requires serializing the active organization.
            # Since we already have it here from the OrganizationMixin, we can
            # save some work and render it faster.
            "org_context": org_context,
            "react_config": react_config,
            "user_theme": user_theme,
            "color_scheme": color_scheme,
            "theme_dark": resolve_theme_dark(request, org_context, react_config),
        }

        # Force a new CSRF token to be generated and set in user's
        # Cookie. Alternatively, we could use context_processor +
        # template tag, but in this case, we don't need a form on the
        # page. So there's no point in rendering a random `<input>` field.
        get_csrf_token(request)

        assert request.resolver_match is not None
        url_name = request.resolver_match.url_name
        url_is_non_customer_domain = (
            any(fnmatch(url_name, p) for p in NON_CUSTOMER_DOMAIN_URL_NAMES) if url_name else False
        )
        if url_name and features.has("system:multi-region"):
            url_is_non_customer_domain = url_is_non_customer_domain or any(
                fnmatch(url_name, pattern) for pattern in MULTI_REGION_NON_CUSTOMER_DOMAIN_URL_NAMES
            )

        # If a customer domain is being used, and if a non-customer domain url_name is
        # encountered, we redirect the user to sentryUrl.
        if is_using_customer_domain(request) and url_is_non_customer_domain:
            redirect_url = options.get("system.url-prefix")
            qs = query_string(request)
            redirect_url = f"{redirect_url}{request.path}{qs}"
            logger.info(
                "react_page.redirect.to_sentry_url",
                extra={"path": request.path, "location": redirect_url},
            )
            return HttpResponseRedirect(redirect_url)

        # We don't allow HTML pages to be served from region domains.
        if request.subdomain and subdomain_is_locality(request):
            redirect_url = resolve_activeorg_redirect_url(request)
            if redirect_url:
                logger.info(
                    "react_page.redirect.regiondomain",
                    extra={"path": request.path, "location": redirect_url},
                )
                return HttpResponseRedirect(redirect_url)
            else:
                raise Http404()

        # If a request doesn't have a subdomain, but is expected to be
        # on a customer domain, and the route parameters include an organization slug
        # redirect to that organization domain.
        if request.subdomain is None and not url_is_non_customer_domain:
            matched_url = resolve(request.path)
            if "organization_slug" in matched_url.kwargs:
                org_slug = matched_url.kwargs["organization_slug"]
                redirect_url = resolve_redirect_url(
                    request=request, org_slug=org_slug, user_id=None
                )
                if redirect_url:
                    logger.info(
                        "react_page.redirect.orgdomain",
                        extra={"path": request.path, "location": redirect_url},
                    )
                    return HttpResponseRedirect(redirect_url)
            else:
                redirect_url = resolve_activeorg_redirect_url(request)
                if redirect_url:
                    logger.info(
                        "react_page.redirect.activeorg",
                        extra={"path": request.path, "location": redirect_url},
                    )
                    return HttpResponseRedirect(redirect_url)

        response = render_to_response("sentry/base-react.html", context=context, request=request)

        response["Document-Policy"] = "js-profiling"

        return response


# While most of our HTML views are rendered in control silo,
# our tests frequently redirect to HTML views
@control_silo_view
class ReactPageView(ControlSiloOrganizationView, ReactMixin):
    def handle_auth_required(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        # If user is a superuser (but not active, because otherwise this method would never be called)
        # Then allow client to handle the route and respond to any API request errors
        if request.user.is_superuser:
            return self.handle_react(request)

        # For normal users, let parent class handle (e.g. redirect to login page)
        return super().handle_auth_required(request, *args, **kwargs)

    def handle(
        self,
        request: HttpRequest,
        organization: Organization,
        **kwargs: Any,
    ) -> HttpResponse:
        return self.handle_react(request, organization=organization)


@control_silo_view
class GenericReactPageView(BaseView, ReactMixin):
    def handle(self, request: HttpRequest, **kwargs: Any) -> HttpResponse:
        return self.handle_react(request, **kwargs)
