from __future__ import annotations

import re

from django.conf import settings
from django.conf.urls import include
from django.urls import URLPattern, URLResolver, re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from django.views.generic import RedirectView

from sentry.agent_handoff.views import AgentHandoffView
from sentry.agent_signup import views as agent_signup_views
from sentry.api.endpoints.oauth_userinfo import OAuthUserInfoEndpoint
from sentry.api.endpoints.warmup import WarmupEndpoint
from sentry.auth.providers.saml2.provider import SAML2AcceptACSView, SAML2MetadataView, SAML2SLSView
from sentry.charts.endpoints import serve_chartcuterie_config
from sentry.conf.api_base_path import API_BASE_PATH
from sentry.conf.types.sentry_config import SentryMode
from sentry.feedback.endpoints.error_page_embed import ErrorPageEmbedView
from sentry.integrations.web.doc_integration_avatar import DocIntegrationAvatarPhotoView
from sentry.sentry_apps.web.sentryapp_avatar import SentryAppAvatarPhotoView
from sentry.toolbar.views.iframe_view import IframeView
from sentry.toolbar.views.login_success_view import LoginSuccessView
from sentry.users.web import accounts
from sentry.users.web.account_identity import AccountIdentityAssociateView
from sentry.users.web.user_avatar import UserAvatarPhotoView
from sentry.web import api
from sentry.web.frontend import csrf_failure, generic
from sentry.web.frontend.auth_channel_login import AuthChannelLoginView
from sentry.web.frontend.auth_close import AuthCloseView
from sentry.web.frontend.auth_login import AuthPageView
from sentry.web.frontend.auth_logout import AuthLogoutView
from sentry.web.frontend.auth_organization_login import AuthOrganizationLoginView
from sentry.web.frontend.auth_provider_login import AuthProviderLoginView
from sentry.web.frontend.cli import get_cli, get_cli_download_url
from sentry.web.frontend.disabled_member_view import DisabledMemberView
from sentry.web.frontend.error_404 import Error404View
from sentry.web.frontend.error_500 import Error500View
from sentry.web.frontend.group_event_json import GroupEventJsonView
from sentry.web.frontend.group_tag_export import GroupTagExportView
from sentry.web.frontend.home import HomeView
from sentry.web.frontend.idp_email_verification import AccountConfirmationView
from sentry.web.frontend.js_sdk_loader import JavaScriptSdkLoader
from sentry.web.frontend.mailgun_inbound_webhook import MailgunInboundWebhookView
from sentry.web.frontend.oauth_device_authorization import OAuthDeviceAuthorizationView
from sentry.web.frontend.oauth_token import OAuthTokenView
from sentry.web.frontend.organization_auth_settings import OrganizationAuthSettingsView
from sentry.web.frontend.organization_avatar import OrganizationAvatarPhotoView
from sentry.web.frontend.out import OutView
from sentry.web.frontend.pipeline_advancer import PipelineAdvancerView
from sentry.web.frontend.project_event import ProjectEventRedirect
from sentry.web.frontend.react_page import GenericReactPageView, ReactPageView
from sentry.web.frontend.reactivate_account import ReactivateAccountView
from sentry.web.frontend.release_webhook import ReleaseWebhookView
from sentry.web.frontend.shared_group_details import SharedGroupDetailsView
from sentry.web.frontend.signup_verification_pending import SignupVerificationPendingView
from sentry.web.frontend.sso_signup_verification import SSOSignupVerificationView
from sentry.web.frontend.team_avatar import TeamAvatarPhotoView
from sentry.web.frontend.twofactor import TwoFactorAuthView, u2f_appid

__all__ = ("urlpatterns",)

from social_auth.views import complete

# Only create one instance of the ReactPageView since it's duplicated everywhere
generic_react_page_view = GenericReactPageView.as_view()
public_oauth_react_page_view = never_cache(
    require_safe(GenericReactPageView.as_view(auth_required=False))
)
react_page_view = ReactPageView.as_view()

urlpatterns: list[URLResolver | URLPattern] = [
    re_path(
        r"^500/",
        Error500View.as_view(),
        name="error-500",
    ),
    re_path(
        r"^404/",
        Error404View.as_view(),
        name="error-404",
    ),
    re_path(
        r"^403-csrf-failure/",
        csrf_failure.view,
        name="error-403-csrf-failure",
    ),
]

if getattr(settings, "DEBUG_VIEWS", settings.DEBUG):
    from sentry.web.debug_urls import urlpatterns as debug_urls

    urlpatterns += debug_urls

if getattr(settings, "SERVE_UPLOADED_FILES", settings.DEBUG):
    from django.views.static import serve

    # Serve FileSystemStorage files in development. In production this
    # would typically be handled by some static server.
    urlpatterns += [
        re_path(
            rf"^{re.escape(settings.MEDIA_URL.lstrip('/'))}(?P<path>.*)$",
            serve,
            {"document_root": settings.MEDIA_ROOT},
            name="sentry-serve-media",
        )
    ]

if settings.DEBUG:
    # Special favicon in debug mode
    urlpatterns += [
        re_path(
            r"^_static/[^/]+/[^/]+/images/favicon\.(ico|png)$",
            generic.dev_favicon,
            name="sentry-dev-favicon",
        ),
    ]

if settings.SENTRY_MODE != SentryMode.SAAS:
    # Admin endpoint only available in self-hosted mode
    urlpatterns += [
        re_path(
            r"^manage/",
            react_page_view,
            name="sentry-admin-overview",
        ),
    ]

urlpatterns += [
    # warmup, used to initialize any connections / pre-load
    # the application so that user initiated requests are faster
    re_path(
        r"^_warmup/$",
        WarmupEndpoint.as_view(),
        name="sentry-warmup",
    ),
    # Frontend client config
    re_path(
        r"^api/client-config/?$",
        api.ClientConfigView.as_view(),
        name="sentry-api-client-config",
    ),
    # Forbidden Relay endpoint
    re_path(
        r"^api/relay/.*$",
        api.not_found,
        name="sentry-api-internal-relay",
    ),
    # We do not want to have webpack assets served under a versioned URL, as these assets have
    # a filecontent-based hash in its filenames so that it can be cached long term
    re_path(
        r"^_static/dist/(?P<module>[^/]+)/(?P<path>.*)$",
        generic.frontend_app_static_media,
        name="sentry-frontend-app-media",
    ),
    # The static version is either a 10 digit timestamp, a sha1, or md5 hash
    re_path(
        r"^_static/(?:(?P<version>\d{10}|[a-f0-9]{32,40})/)?(?P<module>[^/]+)/(?P<path>.*)$",
        generic.static_media,
        name="sentry-media",
    ),
    # Service worker, proxied from the frontend app dist so it can be served
    # from our own origin and register with a root scope.
    re_path(
        r"^service-worker\.js$",
        generic.service_worker,
        name="sentry-service-worker",
    ),
    # Javascript SDK Loader
    re_path(
        r"^js-sdk-loader/(?P<public_key>[^/\.]+)(?:(?P<minified>\.min))?\.js$",
        JavaScriptSdkLoader.as_view(),
        name="sentry-js-sdk-loader",
    ),
    re_path(r"^agent-handoff\.md$", AgentHandoffView.as_view(), name="sentry-agent-handoff"),
    # POC: anonymous agent signup (auth.md)
    re_path(r"^auth\.md$", agent_signup_views.auth_md, name="sentry-agent-auth-md"),
    re_path(
        r"^agent/identity/?$",
        agent_signup_views.AgentIdentityView.as_view(),
        name="sentry-agent-identity",
    ),
    re_path(
        r"^agent/identity/claim/?$",
        agent_signup_views.AgentIdentityClaimView.as_view(),
        name="sentry-agent-identity-claim",
    ),
    re_path(
        r"^agent/claim/(?P<claim_token>clm_[A-Za-z0-9_-]+)/$",
        agent_signup_views.AgentClaimLinkView.as_view(),
        name="sentry-agent-claim-link",
    ),
    # docs reference this for acquiring the sentry cli
    re_path(r"^get-cli/$", get_cli, name="get_cli_script"),
    re_path(
        r"^get-cli/(?P<platform>[^/]+)/(?P<arch>[^/]+)/?$",
        get_cli_download_url,
        name="get_cli_download_url",
    ),
    # Versioned API
    # A regex route, not path(): route strings such as "^api/0/users/$" feed analytics and
    # generated silo URL lists.
    re_path(
        rf"^{re.escape(API_BASE_PATH.removeprefix('/'))}/",
        include("sentry.api.urls"),
    ),
    # Legacy unversioned endpoints
    re_path(
        r"^api/hooks/mailgun/inbound/",
        MailgunInboundWebhookView.as_view(),
        name="sentry-mailgun-inbound-hook",
    ),
    re_path(
        r"^api/hooks/release/(?P<plugin_id>[^/]+)/(?P<project_id>[^/]+)/(?P<signature>[^/]+)/",
        ReleaseWebhookView.as_view(),
        name="sentry-release-hook",
    ),
    re_path(
        r"^api/embed/error-page/$",
        ErrorPageEmbedView.as_view(),
        name="sentry-error-page-embed",
    ),
    # OAuth
    re_path(
        r"^oauth/",
        include(
            [
                re_path(
                    r"^authorize/$",
                    public_oauth_react_page_view,
                    name="sentry-oauth-authorize",
                ),
                re_path(
                    r"^token/$",
                    OAuthTokenView.as_view(),
                    name="sentry-oauth-token",
                ),
                re_path(
                    r"^userinfo/$",
                    OAuthUserInfoEndpoint.as_view(),
                    name="sentry-api-0-oauth-userinfo",
                ),
                # Device Authorization Flow (RFC 8628)
                re_path(
                    r"^device/code/$",
                    OAuthDeviceAuthorizationView.as_view(),
                    name="sentry-oauth-device-code",
                ),
                re_path(
                    r"^device/$",
                    public_oauth_react_page_view,
                    name="sentry-oauth-device",
                ),
            ]
        ),
    ),
    # SAML
    re_path(
        r"^saml/",
        include(
            [
                re_path(
                    r"^acs/(?P<organization_slug>[^/]+)/$",
                    SAML2AcceptACSView.as_view(),
                    name="sentry-auth-organization-saml-acs",
                ),
                re_path(
                    r"^sls/(?P<organization_slug>[^/]+)/$",
                    SAML2SLSView.as_view(),
                    name="sentry-auth-organization-saml-sls",
                ),
                re_path(
                    r"^metadata/(?P<organization_slug>[^/]+)/$",
                    SAML2MetadataView.as_view(),
                    name="sentry-auth-organization-saml-metadata",
                ),
            ]
        ),
    ),
    # Auth
    re_path(
        r"^auth/",
        include(
            [
                re_path(
                    r"^login/$",
                    AuthPageView.as_view(),
                    name="sentry-login",
                ),
                re_path(
                    r"^login/(?P<organization_slug>[^/]+)/$",
                    AuthOrganizationLoginView.as_view(),
                    name="sentry-auth-organization",
                ),
                re_path(
                    r"^channel/(?P<channel>[^/]+)/(?P<resource_id>[^/]+)/$",
                    AuthChannelLoginView.as_view(),
                    name="sentry-auth-channel",
                ),
                re_path(
                    r"^link/(?P<organization_slug>[^/]+)/$",
                    AuthOrganizationLoginView.as_view(),
                    name="sentry-auth-link-identity",
                ),
                re_path(
                    r"^2fa/$",
                    TwoFactorAuthView.as_view(),
                    name="sentry-2fa-dialog",
                ),
                re_path(
                    r"^2fa/u2fappid\.json$",
                    u2f_appid,
                    name="sentry-u2f-app-id",
                ),
                re_path(
                    r"^sso/$",
                    AuthProviderLoginView.as_view(),
                    name="sentry-auth-sso",
                ),  # OAuth Pipeline for SSO redirect URI
                re_path(
                    r"^logout/$",
                    AuthLogoutView.as_view(),
                    name="sentry-logout",
                ),
                re_path(
                    r"^reactivate/$",
                    ReactivateAccountView.as_view(),
                    name="sentry-reactivate-account",
                ),
                re_path(
                    r"^register/$",
                    AuthPageView.as_view(),
                    name="sentry-register",
                ),
                re_path(
                    r"^signup/verify-email/$",
                    SignupVerificationPendingView.as_view(),
                    name="sentry-signup-verify-email-pending",
                ),
                re_path(
                    r"^signup/verify-email/sso/(?P<signed_data>[-A-Za-z0-9_]+)/$",
                    SSOSignupVerificationView.as_view(),
                    name="sentry-signup-verify-email-sso",
                ),
                re_path(
                    r"^close/$",
                    AuthCloseView.as_view(),
                    name="sentry-auth-close",
                ),
            ]
        ),
    ),
    re_path(
        r"^login-redirect/$",
        accounts.login_redirect,
        name="sentry-login-redirect",
    ),
    # Account
    re_path(
        r"^account/",
        include(
            [
                re_path(
                    r"^confirm-email/$",
                    accounts.start_confirm_email,
                    name="sentry-account-confirm-email-send",
                ),
                re_path(
                    r"^authorizations/$",
                    RedirectView.as_view(
                        pattern_name="sentry-account-settings-authorizations", permanent=False
                    ),
                    name="sentry-account-authorizations-redirect",
                ),
                re_path(
                    r"^confirm-email/(?P<user_id>[^/]+)/(?P<hash>[0-9a-zA-Z]+)/$",
                    accounts.confirm_email,
                    name="sentry-account-confirm-email",
                ),
                re_path(
                    r"^confirm-signed-email/(?P<signed_data>[-A-Za-z0-9_]+)/$",
                    accounts.confirm_signed_email,
                    name="sentry-account-confirm-signed-email",
                ),
                re_path(
                    r"^user-confirm/(?P<key>[^/]+)/$",
                    AccountConfirmationView.as_view(),
                    name="sentry-idp-email-verification",
                ),
                re_path(
                    r"^recover/$",
                    accounts.recover,
                    name="sentry-account-recover",
                ),
                re_path(
                    r"^recover/confirm/(?P<user_id>[^/]+)/(?P<hash>[0-9a-zA-Z]+)/$",
                    accounts.recover_confirm,
                    name="sentry-account-recover-confirm",
                ),
                re_path(
                    r"^relocation/reclaim/(?P<user_id>[^/]+)/$",
                    accounts.relocate_reclaim,
                    name="sentry-account-relocate-reclaim",
                ),
                re_path(
                    r"^password/confirm/(?P<user_id>[^/]+)/(?P<hash>[0-9a-zA-Z]+)/$",
                    accounts.set_password_confirm,
                    name="sentry-account-set-password-confirm",
                ),
                re_path(
                    r"^relocation/confirm/(?P<user_id>[^/]+)/(?P<hash>[0-9a-zA-Z]+)/$",
                    accounts.relocate_confirm,
                    name="sentry-account-relocate-confirm",
                ),
                re_path(
                    r"^settings/$",
                    RedirectView.as_view(pattern_name="sentry-account-settings", permanent=False),
                    name="sentry-account-settings-redirect",
                ),
                re_path(
                    r"^settings/2fa/",
                    RedirectView.as_view(
                        pattern_name="sentry-account-settings-security", permanent=False
                    ),
                    name="sentry-account-settings-2fa-redirect",
                ),
                re_path(
                    r"^settings/avatar/$",
                    RedirectView.as_view(
                        pattern_name="sentry-account-settings-avatar", permanent=False
                    ),
                    name="sentry-account-settings-avatar-redirect",
                ),
                re_path(
                    r"^settings/appearance/$",
                    RedirectView.as_view(pattern_name="sentry-account-settings", permanent=False),
                    name="sentry-account-settings-appearance-redirect",
                ),
                re_path(
                    r"^settings/identities/$",
                    RedirectView.as_view(
                        pattern_name="sentry-account-settings-identities", permanent=False
                    ),
                    name="sentry-account-settings-identities-redirect",
                ),
                re_path(
                    r"^settings/subscriptions/$",
                    RedirectView.as_view(
                        pattern_name="sentry-account-settings-subscriptions", permanent=False
                    ),
                    name="sentry-account-settings-subscriptions-redirect",
                ),
                re_path(
                    r"^settings/identities/associate/(?P<organization_slug>[^/]+)/(?P<provider_key>[^/]+)/(?P<external_id>[^/]+)/$",
                    AccountIdentityAssociateView.as_view(),
                    name="sentry-account-associate-identity",
                ),
                re_path(
                    r"^settings/security/",
                    RedirectView.as_view(
                        pattern_name="sentry-account-settings-security", permanent=False
                    ),
                    name="sentry-account-settings-security-redirect",
                ),
                re_path(
                    r"^settings/emails/$",
                    RedirectView.as_view(
                        pattern_name="sentry-account-settings-emails", permanent=False
                    ),
                    name="sentry-account-settings-security-emails-redirect",
                ),
                # Project Wizard
                re_path(
                    r"^settings/wizard/(?P<wizard_hash>[^/]+)/$",
                    GenericReactPageView.as_view(auth_required=False),
                    name="sentry-project-wizard-fetch",
                ),
                # Compatibility
                re_path(
                    r"^settings/notifications/",
                    RedirectView.as_view(
                        pattern_name="sentry-account-settings-notifications", permanent=False
                    ),
                    name="sentry-account-settings-notifications-redirect",
                ),
                re_path(
                    r"^remove/$",
                    RedirectView.as_view(
                        pattern_name="sentry-account-close-account", permanent=False
                    ),
                    name="sentry-account-remove-redirect",
                ),
                re_path(
                    r"^settings/social/",
                    include("social_auth.urls"),
                ),
                re_path(
                    r"^",
                    generic_react_page_view,
                    name="sentry-account-index",
                ),
            ]
        ),
    ),
    # GitHub social auth requires the prefix auth/sso
    re_path(
        r"^auth/sso/account/settings/social/associate/complete/(?P<backend>[^/]+)/$",
        complete,
        name="socialauth_associate_complete_auth_sso",
    ),
    # Onboarding
    re_path(
        r"^onboarding/",
        generic_react_page_view,
        name="sentry-onboarding",
    ),
    # Relocation
    re_path(r"^relocation/", generic_react_page_view, name="sentry-relocation"),
    # Admin UI (for local dev)
    re_path(
        r"^_admin/",
        react_page_view,
        name="sentry-admin-ui",
    ),
    # Story book
    re_path(
        r"^scraps/",
        react_page_view,
        name="scraps",
    ),
    re_path(
        r"^stories/",
        react_page_view,
        name="stories",
    ),
    # Notification Debugger
    re_path(
        r"^debug/notifications/",
        react_page_view,
        name="debug-notifications",
    ),
    # Rollback
    re_path(
        r"^rollback/",
        react_page_view,
        name="rollback",
    ),
    # Legacy Redirects
    re_path(
        r"^docs/?$",
        RedirectView.as_view(url="https://docs.sentry.io/", permanent=False),
        name="sentry-docs-redirect",
    ),
    re_path(
        r"^docs/api/?$",
        RedirectView.as_view(url="https://docs.sentry.io/api/", permanent=False),
        name="sentry-api-docs-redirect",
    ),
    re_path(
        r"^api/$",
        RedirectView.as_view(pattern_name="sentry-api", permanent=False),
        name="sentry-api-redirect",
    ),
    re_path(
        r"^api/applications/$",
        RedirectView.as_view(pattern_name="sentry-account-api-applications", permanent=False),
        name="sentry-api-applications-redirect",
    ),
    re_path(
        r"^api/new-token/$",
        RedirectView.as_view(pattern_name="sentry-account-api-new-auth-token", permanent=False),
        name="sentry-api-new-token-redirect",
    ),
    re_path(
        r"^api/[^0]+/",
        RedirectView.as_view(pattern_name="sentry-api", permanent=False),
        name="sentry-api-nonzero-redirect",
    ),
    re_path(
        r"^out/$",
        OutView.as_view(),
        name="sentry-out",
    ),
    re_path(
        r"^accept-transfer/$",
        react_page_view,
        name="sentry-accept-project-transfer",
    ),
    re_path(
        r"^accept/(?P<organization_slug>[^/]+)/(?P<member_id>\d+)/(?P<token>\w+)/$",
        GenericReactPageView.as_view(auth_required=False),
        name="sentry-organization-accept-invite",
    ),
    # User settings use generic_react_page_view, while any view acting on
    # behalf of an organization should use react_page_view
    re_path(
        r"^settings/",
        include(
            [
                re_path(
                    r"^account/$",
                    generic_react_page_view,
                    name="sentry-account-settings",
                ),
                re_path(
                    r"^account/authorizations/$",
                    generic_react_page_view,
                    name="sentry-account-settings-authorizations",
                ),
                re_path(
                    r"^account/security/",
                    generic_react_page_view,
                    name="sentry-account-settings-security",
                ),
                re_path(
                    r"^account/avatar/$",
                    generic_react_page_view,
                    name="sentry-account-settings-avatar",
                ),
                re_path(
                    r"^account/identities/$",
                    generic_react_page_view,
                    name="sentry-account-settings-identities",
                ),
                re_path(
                    r"^account/subscriptions/$",
                    generic_react_page_view,
                    name="sentry-account-settings-subscriptions",
                ),
                re_path(
                    r"^account/notifications/",
                    generic_react_page_view,
                    name="sentry-account-settings-notifications",
                ),
                re_path(
                    r"^account/emails/$",
                    generic_react_page_view,
                    name="sentry-account-settings-emails",
                ),
                re_path(
                    r"^account/api/applications/$",
                    generic_react_page_view,
                    name="sentry-account-api-applications",
                ),
                re_path(
                    r"^account/api/auth-tokens/new-token/$",
                    generic_react_page_view,
                    name="sentry-account-api-new-auth-token",
                ),
                re_path(
                    r"^account/api/",
                    generic_react_page_view,
                    name="sentry-api",
                ),
                re_path(
                    r"^account/close-account/$",
                    generic_react_page_view,
                    name="sentry-account-close-account",
                ),
                re_path(
                    r"^account/",
                    generic_react_page_view,
                    name="sentry-account-settings-generic",
                ),
                re_path(
                    r"^organization/auth/configure/$",
                    OrganizationAuthSettingsView.as_view(),
                    name="sentry-customer-domain-organization-auth-provider-settings",
                ),
                re_path(
                    r"^organization/",
                    react_page_view,
                    name="sentry-customer-domain-organization-settings",
                ),
                re_path(
                    r"^plugins/",
                    react_page_view,
                    name="sentry-customer-domain-plugins-settings",
                ),
                re_path(
                    r"^projects/",
                    react_page_view,
                    name="sentry-customer-domain-projects-settings",
                ),
                re_path(
                    r"^teams/",
                    react_page_view,
                    name="sentry-customer-domain-teams-settings",
                ),
                re_path(
                    r"^members/",
                    react_page_view,
                    name="sentry-customer-domain-members-settings",
                ),
                re_path(
                    r"^security-and-privacy/",
                    react_page_view,
                    name="sentry-customer-domain-security-and-privacy-settings",
                ),
                re_path(
                    r"^auth/",
                    react_page_view,
                    name="sentry-customer-domain-auth-settings",
                ),
                re_path(
                    r"^audit-log/",
                    react_page_view,
                    name="sentry-customer-domain-audit-log-settings",
                ),
                re_path(
                    r"^rate-limits/",
                    react_page_view,
                    name="sentry-customer-domain-rate-limits-settings",
                ),
                re_path(
                    r"^relay/",
                    react_page_view,
                    name="sentry-customer-domain-relay-settings",
                ),
                re_path(
                    r"^repos/",
                    react_page_view,
                    name="sentry-customer-domain-repos-settings",
                ),
                re_path(
                    r"^integrations/",
                    react_page_view,
                    name="sentry-customer-domain-integrations-settings",
                ),
                re_path(
                    r"^dynamic-sampling/",
                    react_page_view,
                    name="sentry-customer-domain-dynamic-sampling-settings",
                ),
                re_path(
                    r"^feature-flags/",
                    react_page_view,
                    name="sentry-customer-domain-feature-flags-settings",
                ),
                re_path(
                    r"^stats/",
                    react_page_view,
                    name="sentry-customer-domain-stats-settings",
                ),
                re_path(
                    r"^developer-settings/",
                    react_page_view,
                    name="sentry-customer-domain-developer-settings-settings",
                ),
                re_path(
                    r"^auth-tokens/",
                    react_page_view,
                    name="sentry-customer-domain-auth-token-settings",
                ),
                re_path(
                    r"^document-integrations/",
                    react_page_view,
                    name="sentry-customer-domain-document-integrations-settings",
                ),
                re_path(
                    r"^sentry-apps/",
                    react_page_view,
                    name="sentry-customer-domain-sentry-apps-settings",
                ),
                re_path(
                    r"^billing/",
                    react_page_view,
                    name="sentry-customer-domain-billing-settings",
                ),
                re_path(
                    r"^subscription/",
                    react_page_view,
                    name="sentry-customer-domain-subscription-settings",
                ),
                re_path(
                    r"^spike-protection/",
                    react_page_view,
                    name="sentry-customer-domain-spike-protection-settings",
                ),
                re_path(
                    r"^legal/",
                    react_page_view,
                    name="sentry-customer-domain-legal-settings",
                ),
                re_path(
                    r"^seer/",
                    react_page_view,
                    name="sentry-customer-domain-seer-settings",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/$",
                    react_page_view,
                    name="sentry-organization-settings",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/teams/$",
                    react_page_view,
                    name="sentry-organization-teams",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/members/$",
                    react_page_view,
                    name="sentry-organization-members",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/members/(?P<member_id>\d+)/$",
                    react_page_view,
                    name="sentry-organization-member-settings",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/auth/$",
                    react_page_view,
                    name="sentry-organization-auth-settings",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/seer/",
                    react_page_view,
                    name="sentry-organization-seer-settings",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/(?P<sub_page>[\w_-]+)/$",
                    react_page_view,
                    name="sentry-organization-sub-page-settings",
                ),
                re_path(
                    r"^",
                    react_page_view,
                    name="sentry-settings-index",
                ),
            ]
        ),
    ),
    re_path(
        r"^extensions/(?P<integration_slug>[^/]+)/link/$",
        react_page_view,
        name="sentry-integration-installation-link",
    ),
    re_path(
        r"^unsubscribe/(?P<organization_slug>[^/]+)/project/(?P<project_id>\d+)/$",
        GenericReactPageView.as_view(auth_required=False),
        name="sentry-organization-unsubscribe-project",
    ),
    re_path(
        r"^unsubscribe/project/(?P<project_id>\d+)/$",
        GenericReactPageView.as_view(auth_required=False),
        name="sentry-customer-domain-unsubscribe-project",
    ),
    re_path(
        r"^unsubscribe/(?P<organization_slug>[^/]+)/issue/(?P<issue_id>\d+)/$",
        GenericReactPageView.as_view(auth_required=False),
        name="sentry-organization-unsubscribe-issue",
    ),
    re_path(
        r"^unsubscribe/issue/(?P<issue_id>\d+)/$",
        GenericReactPageView.as_view(auth_required=False),
        name="sentry-customer-domain-unsubscribe-issue",
    ),
    # Issues
    re_path(
        r"^issues/(?P<project_id_or_slug>[^/]+)/(?P<group_id>\d+)/tags/(?P<key>[^/]+)/export/$",
        GroupTagExportView.as_view(),
        name="sentry-customer-domain-sentry-group-tag-export",
    ),
    re_path(
        r"^issues/",
        react_page_view,
        name="issues",
    ),
    # Inbox
    re_path(
        r"^inbox/",
        react_page_view,
        name="inbox",
    ),
    # Alerts
    re_path(
        r"^alerts/",
        react_page_view,
        name="alerts",
    ),
    # AI Monitoring
    re_path(
        r"^llm-monitoring/",
        react_page_view,
        name="llm-monitoring",
    ),
    # Performance
    re_path(
        r"^performance/",
        react_page_view,
        name="performance",
    ),
    # Insights
    re_path(
        r"^insights/",
        react_page_view,
        name="insights",
    ),
    # Explore
    re_path(
        r"^explore/",
        react_page_view,
        name="explore",
    ),
    # Seer
    re_path(
        r"^seer/",
        react_page_view,
        name="seer",
    ),
    # Traces
    re_path(
        r"^traces/",
        react_page_view,
        name="traces",
    ),
    # Profiling
    re_path(
        r"^profiling/",
        react_page_view,
        name="profiling",
    ),
    # Projects
    re_path(
        r"^projects/",
        react_page_view,
        name="projects",
    ),
    re_path(
        r"^projects/(?P<project_slug>[^/]+)/",
        react_page_view,
        name="project-details",
    ),
    # Dashboards
    re_path(
        r"^dashboard/",
        react_page_view,
        name="dashboard",
    ),
    re_path(
        r"^dashboards/",
        react_page_view,
        name="dashboards",
    ),
    # Discover
    re_path(
        r"^discover/",
        react_page_view,
        name="discover",
    ),
    # Request to join an organization
    re_path(
        r"^join-request/",
        GenericReactPageView.as_view(auth_required=False),
        name="join-request",
    ),
    # Activity
    re_path(
        r"^activity/",
        react_page_view,
        name="activity",
    ),
    # Stats
    re_path(
        r"^stats/",
        react_page_view,
        name="stats",
    ),
    # Replays
    re_path(
        r"^replays/",
        react_page_view,
        name="replays",
    ),
    re_path(
        r"^replays/selectors/",
        react_page_view,
        name="replays-selectors",
    ),
    # Dev toolbar
    re_path(
        r"^toolbar/",
        include(
            [
                # Although the pattern looks project-scoped, these are OrganizationViews (auth and perms are org-scoped).
                re_path(
                    r"^(?P<organization_slug>[^/\.]+)/(?P<project_id_or_slug>[^/\.]+)/iframe/$",
                    IframeView.as_view(),
                    name="sentry-toolbar-iframe",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/\.]+)/(?P<project_id_or_slug>[^/\.]+)/login-success/$",
                    LoginSuccessView.as_view(),
                    name="sentry-toolbar-login-success",
                ),
            ]
        ),
    ),
    # Crons
    re_path(
        r"^crons/",
        react_page_view,
        name="crons",
    ),
    # Releases
    re_path(
        r"^releases/",
        react_page_view,
        name="releases",
    ),
    # User Feedback
    re_path(
        r"^user-feedback/",
        react_page_view,
        name="user-feedback",
    ),
    # User Feedback v2
    re_path(
        r"^feedback/",
        react_page_view,
        name="feedback-list",
    ),
    re_path(
        r"^feedback/(?P<feedback_id>\d+)/",
        react_page_view,
        name="feedback-details",
    ),
    # Monitors
    re_path(
        r"^monitors/",
        react_page_view,
        name="monitors",
    ),
    # Data Export
    re_path(
        r"^data-export/",
        react_page_view,
        name="data-export",
    ),
    # Disabled Member
    re_path(
        r"^disabled-member/",
        DisabledMemberView.as_view(),
        name="sentry-customer-domain-organization-disabled-member",
    ),
    # Restore organization
    re_path(
        r"^restore/",
        generic_react_page_view,
        name="sentry-customer-domain-restore-organization",
    ),
    # Project on-boarding
    # We map /:orgid/:projectid/getting-started/* to /getting-started/:projectid/*
    re_path(
        r"^getting-started/(?P<project_slug>[^/]+)/",
        react_page_view,
        name="project-getting-started",
    ),
    # Organizations
    re_path(
        r"^(?P<organization_slug>[^/]+)/$",
        react_page_view,
        name="sentry-organization-home",
    ),
    re_path(
        r"^organizations/",
        include(
            [
                re_path(
                    r"^new/$",
                    generic_react_page_view,
                    name="sentry-organization-create",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/$",
                    react_page_view,
                    name="sentry-organization-index",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/stories/$",
                    react_page_view,
                    name="sentry-organization-stories",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/issues/$",
                    react_page_view,
                    name="sentry-organization-issue-list",
                ),
                re_path(
                    # See src.sentry.models.group.Group.get_absolute_url if this changes
                    r"^(?P<organization_slug>[^/]+)/issues/(?P<group_id>\d+)/$",
                    react_page_view,
                    name="sentry-organization-issue",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/issues/(?P<issue_id>\d+)/$",
                    react_page_view,
                    name="sentry-organization-issue-detail",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/issues/(?P<group_id>\d+)/events/(?P<event_id_or_latest>[\w-]+)/$",
                    react_page_view,
                    name="sentry-organization-event-detail",
                ),
                # User Feedback
                re_path(
                    r"^(?P<organization_slug>[^/]+)/user-feedback/$",
                    react_page_view,
                    name="sentry-organization-user-feedback",
                ),
                # User Feedback v2
                re_path(
                    r"^(?P<organization_slug>[^/]+)/feedback/$",
                    react_page_view,
                    name="sentry-organization-feedback-list",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/data-export/(?P<data_export_id>\d+)/$",
                    react_page_view,
                    name="sentry-data-export-details",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/issues/(?P<group_id>\d+)/events/(?P<event_id_or_latest>[\w-]+)/json/$",
                    GroupEventJsonView.as_view(),
                    name="sentry-group-event-json",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/projects/(?P<project_slug>[^/]+)/$",
                    react_page_view,
                    name="sentry-organization-project-details",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/projects/(?P<project_id_or_slug>[^/]+)/events/(?P<client_event_id>[^/]+)/$",
                    ProjectEventRedirect.as_view(),
                    name="sentry-organization-project-event-redirect",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/projects/(?P<project_id_or_slug>[^/]+)/issues/(?P<group_id>\d+)/tags/(?P<key>[^/]+)/export/$",
                    GroupTagExportView.as_view(),
                    name="sentry-organization-group-tag-export",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/api-keys/$",
                    react_page_view,
                    name="sentry-organization-api-keys",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/api-keys/(?P<key_id>[^/]+)/$",
                    react_page_view,
                    name="sentry-organization-api-key-settings",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/auth/configure/$",
                    OrganizationAuthSettingsView.as_view(),
                    name="sentry-organization-auth-provider-settings",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/members/$",
                    RedirectView.as_view(
                        pattern_name="sentry-organization-members", permanent=False
                    ),
                    name="sentry-organization-members-old",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/members/(?P<member_id>\d+)/$",
                    RedirectView.as_view(
                        pattern_name="sentry-organization-member-settings", permanent=False
                    ),
                    name="sentry-organization-member-settings-old",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/performance/$",
                    react_page_view,
                    name="sentry-organization-performance",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/performance/summary/$",
                    react_page_view,
                    name="sentry-organization-performance-summary",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/stats/$",
                    react_page_view,
                    name="sentry-organization-stats",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/replays/$",
                    react_page_view,
                    name="sentry-organization-replays",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/replays/(?P<replay_id>[^/]+)/$",
                    react_page_view,
                    name="sentry-organization-replay-details",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/replays/dead-clicks/$",
                    react_page_view,
                    name="sentry-organization-replay-dead-clicks",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/replays/rage-clicks/$",
                    react_page_view,
                    name="sentry-organization-replay-rage-clicks",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/insights/crons/$",
                    react_page_view,
                    name="sentry-organization-crons",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/issues/alerts/rules/crons/(?P<project_slug>[^/]+)/(?P<monitor_slug>[^/]+)/details/$",
                    react_page_view,
                    name="sentry-organization-cron-monitor-details",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/restore/$",
                    generic_react_page_view,
                    name="sentry-restore-organization",
                ),
                re_path(
                    r"^(?P<organization_slug>[^/]+)/disabled-member/$",
                    DisabledMemberView.as_view(),
                    name="sentry-organization-disabled-member",
                ),
                # Need to serve the org-slug-prefixed share route for self-hosted
                re_path(
                    r"^(?P<organization_slug>[^/]+)/share/(?:group|issue)/(?P<share_id>[^/]+)/$",
                    SharedGroupDetailsView.as_view(auth_required=False),
                    name="sentry-customer-domain-group-shared",
                ),
                # need to force these to React and ensure organization_slug is captured
                re_path(
                    r"^(?P<organization_slug>[^/]+)/(?P<sub_page>[\w_-]+)/",
                    react_page_view,
                    name="sentry-organization-sub-page",
                ),
            ]
        ),
    ),
    # Settings - Projects
    re_path(
        r"^(?P<organization_slug>[^/]+)/(?P<project_slug>[^/]+)/settings/$",
        RedirectView.as_view(pattern_name="sentry-manage-project", permanent=False),
        name="sentry-organization-settings-redirect",
    ),
    re_path(
        r"^settings/(?P<organization_slug>[^/]+)/projects/(?P<project_slug>[^/]+)/$",
        react_page_view,
        name="sentry-manage-project",
    ),
    # Avatars
    re_path(
        r"^avatar/(?P<avatar_id>[^/]+)/$",
        UserAvatarPhotoView.as_view(),
        name="sentry-user-avatar-url",
    ),
    re_path(
        r"^organization-avatar/(?P<organization_slug>[^/]+)/(?P<avatar_id>[^/]+)/$",
        OrganizationAvatarPhotoView.as_view(),
        name="sentry-organization-avatar-url",
    ),
    re_path(
        r"^team-avatar/(?P<organization_slug>[^/]+)/(?P<avatar_id>[^/]+)/$",
        TeamAvatarPhotoView.as_view(),
        name="sentry-team-avatar-url",
    ),
    re_path(
        r"^sentry-app-avatar/(?P<avatar_id>[^/]+)/$",
        SentryAppAvatarPhotoView.as_view(),
        name="sentry-app-avatar-url",
    ),
    re_path(
        r"^doc-integration-avatar/(?P<avatar_id>[^/]+)/$",
        DocIntegrationAvatarPhotoView.as_view(),
        name="sentry-doc-integration-avatar-url",
    ),
    # Serve chartcuterie configuration module
    re_path(
        r"^_chartcuterie-config\.js$",
        serve_chartcuterie_config,
        name="sentry-chartcuterie-config",
    ),
    # Generic
    re_path(
        r"^$",
        HomeView.as_view(),
        name="sentry",
    ),
    re_path(
        r"^robots\.txt$",
        api.robots_txt,
        name="sentry-robots-txt",
    ),
    re_path(
        r"^\.well-known/change-password$",
        RedirectView.as_view(pattern_name="sentry-account-settings-security", permanent=False),
        name="sentry-change-password-redirect",
    ),
    re_path(
        r"^\.well-known/security\.txt$",
        api.security_txt,
        name="sentry-security-txt",
    ),
    re_path(
        r"^\.well-known/mcp\.json$",
        api.mcp_json,
        name="sentry-mcp-json",
    ),
    re_path(
        r"^\.well-known/api-catalog$",
        api.api_catalog,
        name="sentry-api-catalog",
    ),
    re_path(
        r"^\.well-known/oauth-authorization-server$",
        api.oauth_authorization_server,
        name="sentry-oauth-authorization-server",
    ),
    re_path(
        r"^\.well-known/oauth-protected-resource$",
        api.oauth_protected_resource,
        name="sentry-oauth-protected-resource",
    ),
    re_path(
        r"^\.well-known/mcp/server-card\.json$",
        api.mcp_server_card,
        name="sentry-mcp-server-card",
    ),
    re_path(
        r"^\.well-known/agent-skills/index\.json$",
        api.agent_skills_index,
        name="sentry-agent-skills-index",
    ),
    # Force a 404 of favicon.ico.
    # This url is commonly requested by browsers, and without
    # blocking this, it was treated as a 200 OK for a react page view.
    # A side effect of this is it may cause a bad redirect when logging in
    # since this gets stored in session as the last viewed page.
    # See: https://github.com/getsentry/sentry/issues/2195
    re_path(
        r"^favicon\.ico$",
        api.not_found,
        name="sentry-favicon-404",
    ),
    # plugins
    # XXX(dcramer): preferably we'd be able to use 'integrations' as the URL
    # prefix here, but unfortunately sentry.io has that mapped to marketing
    # assets for the time being
    re_path(
        r"^extensions/",
        include(
            [
                re_path(
                    r"^(?P<provider_id>[^/]+)/setup/$",
                    PipelineAdvancerView.as_view(),
                    name="sentry-extension-setup",
                ),  # OAuth Pipeline for integration redirect URI
                re_path(
                    r"^jira/",
                    include("sentry.integrations.jira.urls"),
                ),
                re_path(
                    r"^jira-server/",
                    include("sentry.integrations.jira_server.urls"),
                ),
                re_path(
                    r"^slack/",
                    include("sentry.integrations.slack.urls"),
                ),
                re_path(
                    r"^slack-staging/",
                    include("sentry.integrations.slack.staging.urls"),
                ),
                re_path(
                    r"^cursor_origin/",
                    include("sentry.integrations.cursor_origin.urls"),
                ),
                re_path(
                    r"^github/",
                    include("sentry.integrations.github.urls"),
                ),
                re_path(
                    r"^github-enterprise/",
                    include("sentry.integrations.github_enterprise.urls"),
                ),
                re_path(
                    r"^gitlab/",
                    include("sentry.integrations.gitlab.urls"),
                ),
                re_path(
                    r"^vsts/",
                    include("sentry.integrations.vsts.urls"),
                ),
                re_path(
                    r"^bitbucket/",
                    include("sentry.integrations.bitbucket.urls"),
                ),
                re_path(
                    r"^bitbucket-server/",
                    include("sentry.integrations.bitbucket_server.urls"),
                ),
                re_path(
                    r"^msteams/",
                    include("sentry.integrations.msteams.urls"),
                ),
                re_path(
                    r"^discord/",
                    include("sentry.integrations.discord.urls"),
                ),
                re_path(
                    r"^cursor/",
                    include("sentry.integrations.cursor.urls"),
                ),
            ]
        ),
    ),
    # Generic API
    re_path(
        r"^share/(?:group|issue)/(?P<share_id>[^/]+)/$",
        SharedGroupDetailsView.as_view(auth_required=False),
        name="sentry-group-shared",
    ),
    re_path(
        r"^join-request/(?P<organization_slug>[^/]+)/$",
        GenericReactPageView.as_view(auth_required=False),
        name="sentry-join-request",
    ),
    # Keep named URL for things using reverse
    re_path(
        r"^(?P<organization_slug>[^/]+)/issues/(?P<short_id>[^/]+)/$",
        react_page_view,
        name="sentry-short-id",
    ),
    re_path(
        r"^(?P<organization_slug>[^/]+)/(?P<project_id>[^/]+)/issues/(?P<group_id>\d+)/$",
        react_page_view,
        name="sentry-group",
    ),
    re_path(
        r"^(?P<organization_slug>[^/]+)/(?P<project_slug>[^/]+)/issues/(?P<group_id>\d+)/events/(?P<event_id>[^/]+)/$",
        react_page_view,
        name="sentry-group-event",
    ),
    re_path(
        r"^(?P<organization_slug>[^/]+)/(?P<project_id>[^/]+)/$",
        react_page_view,
        name="sentry-stream",
    ),
    re_path(
        r"^organizations/(?P<organization_slug>[^/]+)/alerts/(?P<incident_id>\d+)/$",
        react_page_view,
        name="sentry-metric-alert",
    ),
    re_path(
        r"^organizations/(?P<organization_slug>[^/]+)/alerts/rules/details/(?P<alert_rule_id>\d+)/$",
        react_page_view,
        name="sentry-metric-alert-details",
    ),
    re_path(
        r"^settings/(?P<organization_slug>[^/]+)/projects/(?P<project_slug>[^/]+)/alerts/metric-rules/(?P<alert_rule_id>\d+)/$",
        react_page_view,
        name="sentry-alert-rule",
    ),
    re_path(
        r"^(?P<organization_slug>[^/]+)/(?P<project_id_or_slug>[^/]+)/issues/(?P<group_id>\d+)/tags/(?P<key>[^/]+)/export/$",
        GroupTagExportView.as_view(),
        name="sentry-group-tag-export",
    ),
    re_path(
        r"^(?P<organization_slug>[^/]+)/(?P<project_id_or_slug>[^/]+)/events/(?P<client_event_id>[^/]+)/$",
        ProjectEventRedirect.as_view(),
        name="sentry-project-event-redirect",
    ),
    # Legacy
    # This triggers a false positive for the urls.W002 Django warning
    re_path(
        r"^.*/$",
        react_page_view,
        name="sentry-catchall",
    ),
]

handler500 = Error500View.as_view()
