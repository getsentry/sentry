"""
The browser side of a GitHub install session: a person signed in to Sentry approves the request,
proves who they are on GitHub, and installs the GitHub App on the requested account if needed.

Nothing here accepts API credentials. After approval, every step has to come from the user and the
browser that approved, and permission is checked again at each one.
"""

from __future__ import annotations

import logging
import re
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any
from urllib.parse import urlencode, urlparse

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, QueryDict
from django.http.response import HttpResponseBase
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from pydantic import SecretStr

from sentry import features
from sentry.auth import access
from sentry.auth.principal import acting_user, has_user, is_acting_user
from sentry.constants import ObjectStatus
from sentry.identity.github.provider import GitHubIdentityProvider
from sentry.integrations.base import IntegrationData, IntegrationDomain, is_provider_enabled
from sentry.integrations.github.install_session import (
    InstallSession,
    InstallSessionStatus,
    InstallSessionStep,
    finish,
    get_connected_account,
    get_install_session,
    issue_state,
    match_state,
    transition,
)
from sentry.integrations.github.integration import (
    GitHubIntegrationProvider,
    GitHubPipelineError,
    get_install_app_url,
    look_up_github_account,
    record_event,
    user_controls_installation,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import get_enabled_features, install_integration
from sentry.integrations.utils.metrics import (
    IntegrationPipelineViewEvent,
    IntegrationPipelineViewType,
)
from sentry.models.organization import OrganizationStatus
from sentry.models.organizationmapping import OrganizationMapping
from sentry.models.organizationmembermapping import OrganizationMemberMapping
from sentry.organizations.services.organization import (
    RpcOrganization,
    RpcUserOrganizationContext,
    organization_service,
)
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.users.services.user.service import user_service
from sentry.utils import auth, metrics
from sentry.utils.hashlib import sha256_text
from sentry.utils.http import absolute_uri, is_using_customer_domain
from sentry.web.frontend.base import BaseView, control_silo_view
from sentry.web.helpers import render_to_response

logger = logging.getLogger(__name__)

FEATURE_FLAG = "organizations:github-headless-install"
REQUIRED_SCOPE = "org:integrations"

BROWSER_NONCES_KEY = "github_install_sessions"
# The browser's Sentry session is a cookie, so it can't hold many of these.
MAX_BROWSER_NONCES = 5

# The one way GitHub writes an installation id. Other spellings of the same number, such as one with
# a leading zero, would pass GitHub's checks but miss our records of where it's already in use.
INSTALLATION_ID_PATTERN = re.compile(r"[1-9][0-9]{0,19}")

GENERIC_FAILURE = "Something went wrong while connecting GitHub. Start again to retry."
LOST_PERMISSION = (
    "The person who approved this request can't manage integrations for this Sentry organization."
)
CREATOR_LOST_PERMISSION = (
    "The person who started this request can't manage integrations for this Sentry organization."
)
NOT_AVAILABLE = "Connecting GitHub this way isn't available for this Sentry organization."
NOT_CONTROLLED = (
    "Sentry couldn't confirm that your GitHub account controls this installation. "
    "It has to be on your own account, or on an organization that you own."
)
NOT_AN_OWNER = (
    "The Sentry app is already installed on this GitHub account, but the person who approved this "
    "request doesn't own the account. An owner of the GitHub account has to approve the request "
    "in Sentry. Start again and share the new link with them."
)
WRONG_ACCOUNT = (
    "The Sentry app was installed on a different GitHub account than the one that was approved, "
    "so it wasn't connected. Start again and pick the approved account on GitHub."
)
# Failures that signing in to GitHub as someone else may solve.
GITHUB_LOGIN_FAILURES = frozenset({NOT_CONTROLLED, NOT_AN_OWNER, WRONG_ACCOUNT})


@dataclass(frozen=True)
class CallbackParams:
    error: str | None
    setup_action: str | None
    installation_id: str
    code: str = field(repr=False)


class ApproverProblem(Enum):
    NOT_ALLOWED = auto()
    DISABLED_MEMBER = auto()
    NEEDS_SSO = auto()
    NEEDS_2FA = auto()


class LinkRefused(Exception):
    """An installation that can't be connected. The message is also returned by the API, so it
    must not name GitHub accounts or other Sentry organizations, or quote errors."""


def _page_path(session_id: str) -> str:
    return reverse("sentry-github-install-session", kwargs={"session_id": session_id})


def _redirect_to_page(session: InstallSession) -> HttpResponseRedirect:
    return HttpResponseRedirect(_page_path(session.id))


def _secure(response: HttpResponseBase) -> HttpResponseBase:
    response["Cache-Control"] = "no-store"
    response["X-Frame-Options"] = "DENY"
    # Not "no-referrer": browsers then send "Origin: null" with form posts, which fails the CSRF
    # origin check. Other sites don't get a referrer either way.
    response["Referrer-Policy"] = "same-origin"
    if getattr(settings, "CSP_REPORT_ONLY", False):
        response["Content-Security-Policy"] = "frame-ancestors 'none'"
    else:
        # Setting the header here would replace the site's whole policy.
        setattr(response, "_csp_replace", {"frame-ancestors": ["'none'"]})
    return response


def _has_api_credentials(request: HttpRequest) -> bool:
    return (
        "HTTP_AUTHORIZATION" in request.META
        or getattr(request, "auth", None) is not None
        or auth.is_user_from_viewer_context(request)
    )


def _is_impersonating(request: HttpRequest) -> bool:
    return getattr(request, "actual_user", None) is not None


def _render_message(
    request: HttpRequest,
    heading: str,
    body: str,
    *,
    status: int = 200,
    resume_session: InstallSession | None = None,
    github_login: str | None = None,
    github_account: str | None = None,
    organization: RpcOrganization | None = None,
) -> HttpResponse:
    return render_to_response(
        "sentry/integrations/github-install-session-message.html",
        {
            "heading": heading,
            "body": body,
            "resume_session": resume_session,
            "github_login": github_login,
            "github_account": github_account,
            "organization": organization,
        },
        request,
        status=status,
    )


def _render_credentials_refused(request: HttpRequest) -> HttpResponse:
    return _render_message(
        request,
        "Use your browser",
        "Connecting GitHub has to be approved by a person who is signed in to Sentry.",
        status=403,
    )


def _render_not_found(request: HttpRequest) -> HttpResponse:
    return _render_message(
        request,
        "Request not found",
        "This link isn't valid, or it's too old. Start again to get a new one.",
        status=404,
    )


def _get_org_context(organization_id: int, user_id: int) -> RpcUserOrganizationContext | None:
    return organization_service.get_organization_by_id(
        id=organization_id, user_id=user_id, include_projects=False, include_teams=False
    )


def _get_approver_context(
    request: HttpRequest, session: InstallSession
) -> RpcUserOrganizationContext | None:
    # Approval happens in a signed-in browser, so only a person can approve.
    user = acting_user(request.user) if has_user(request.user) else None
    if user is None:
        return None
    return _get_org_context(session.organization_id, user.id)


# Enough to make the notice stand out without turning it into a list.
MAX_CONNECTED_ORGANIZATIONS_SHOWN = 3


def _get_approvers_connected_organizations(
    request: HttpRequest, session: InstallSession
) -> list[OrganizationMapping]:
    """
    Other Sentry organizations of the approver that the GitHub account is already connected to.

    A lookalike organization could ask them to connect an account their own organization uses, and
    with the app installed GitHub asks nothing more. Only organizations the approver belongs to
    count: the page comes before GitHub sign-in, so it mustn't reveal where an account is used.
    """
    user = acting_user(request.user) if has_user(request.user) else None
    if user is None:
        return []
    connected_organization_ids = (
        OrganizationIntegration.objects.filter(
            # A GitHub integration is named after the account it's installed on.
            integration__provider=GitHubIntegrationProvider.key,
            integration__name__iexact=session.github_org,
            integration__status=ObjectStatus.ACTIVE,
            status=ObjectStatus.ACTIVE,
        )
        .exclude(organization_id=session.organization_id)
        .values_list("organization_id", flat=True)
    )
    member_organization_ids = OrganizationMemberMapping.objects.filter(
        user_id=user.id, organization_id__in=list(connected_organization_ids)
    ).values_list("organization_id", flat=True)
    return list(
        OrganizationMapping.objects.filter(
            organization_id__in=list(member_organization_ids),
            status=OrganizationStatus.ACTIVE,
        ).order_by("name", "organization_id")[:MAX_CONNECTED_ORGANIZATIONS_SHOWN]
    )


def _has_creator_permission(session: InstallSession) -> bool:
    """Whether the creator could still start this, so that removing them also stops the request."""
    org_context = _get_org_context(session.organization_id, session.creator_id)
    return (
        org_context is not None
        and org_context.member is not None
        and not org_context.member.flags.member_limit__restricted
        and REQUIRED_SCOPE in org_context.member.scopes
    )


def _find_approver_problem(
    request: HttpRequest, org_context: RpcUserOrganizationContext | None
) -> ApproverProblem | None:
    """
    Why the signed-in user can't approve for this organization, if they can't.

    Deliberately ignores superuser and staff access: only what the user can do as a member counts.
    Membership comes first, since the other problems send the user to pages that name the
    organization.
    """
    if (
        org_context is None
        or org_context.member is None
        or org_context.organization.status != OrganizationStatus.ACTIVE
        or not has_user(request.user)
    ):
        return ApproverProblem.NOT_ALLOWED

    organization = org_context.organization
    if org_context.member.flags.member_limit__restricted:
        return ApproverProblem.DISABLED_MEMBER

    member_access = access.from_rpc_member(org_context)
    if member_access.requires_sso and not (
        member_access.sso_is_valid and auth.has_completed_sso(request, organization.id)
    ):
        return ApproverProblem.NEEDS_SSO

    if organization.flags.require_2fa and not request.user.has_2fa():
        return ApproverProblem.NEEDS_2FA

    if REQUIRED_SCOPE not in org_context.member.scopes:
        return ApproverProblem.NOT_ALLOWED
    return None


def _is_available(request: HttpRequest, organization: RpcOrganization) -> bool:
    """Whether the organization has this flow, and may use the GitHub integration at all."""
    if not features.has(FEATURE_FLAG, organization, actor=request.user):
        return False

    provider = GitHubIntegrationProvider()
    return is_provider_enabled(provider, organization) and any(
        get_enabled_features(provider, organization).values()
    )


def _get_browser_nonces(request: HttpRequest) -> dict[str, tuple[str, int]]:
    """The unexpired nonces of the install sessions this browser approved, oldest first."""
    stored = request.session.get(BROWSER_NONCES_KEY) or {}
    now = time.time()
    return {
        session_id: (nonce, expires_at)
        for session_id, (nonce, expires_at) in stored.items()
        if expires_at > now
    }


def _store_browser_nonce(request: HttpRequest, session: InstallSession, nonce: str) -> None:
    nonces = _get_browser_nonces(request)
    nonces[session.id] = (nonce, int(session.expires_at.timestamp()))
    request.session[BROWSER_NONCES_KEY] = dict(list(nonces.items())[-MAX_BROWSER_NONCES:])


def _forget_browser_nonce(request: HttpRequest, session: InstallSession) -> None:
    nonces = _get_browser_nonces(request)
    if nonces.pop(session.id, None) is not None:
        request.session[BROWSER_NONCES_KEY] = nonces


def _is_approver(request: HttpRequest, session: InstallSession) -> bool:
    """Whether the request comes from both the user and the browser that approved the session."""
    if session.browser_nonce_hash is None or not is_acting_user(request.user, session.approver_id):
        return False
    nonce, _expires_at = _get_browser_nonces(request).get(session.id, (None, None))
    return nonce is not None and constant_time_compare(
        sha256_text(nonce).hexdigest(), session.browser_nonce_hash
    )


def _finish(
    request: HttpRequest,
    session: InstallSession,
    status: InstallSessionStatus,
    detail: str | None = None,
    *,
    integration_id: int | None = None,
) -> None:
    finished = finish(session, status, integration_id=integration_id, detail=detail)
    if finished is None:
        # The nonce stays: another tab of this browser may have moved the session on.
        logger.warning(
            "github.install-session.finish-lost",
            extra={"organization_id": session.organization_id, "status": str(status)},
        )
        return
    _forget_browser_nonce(request, session)
    metrics.incr(
        "integrations.github.install_session.finished",
        tags={"status": str(status)},
        sample_rate=1.0,
    )


def _redirect_to_github_oauth(
    request: HttpRequest, session: InstallSession, *, approver_id: int
) -> HttpResponseBase:
    # The nonce and state are wrapped to stay out of error reports, which include local variables.
    nonce: SecretStr | None = None
    if session.step is not InstallSessionStep.CONFIRM:
        # A GitHub account from an earlier attempt must not carry over into this one.
        issued = issue_state(session, to=InstallSessionStep.OAUTH, github_login=None)
    else:
        nonce = SecretStr(secrets.token_urlsafe(32))
        issued = issue_state(
            session,
            to=InstallSessionStep.OAUTH,
            approver_id=approver_id,
            browser_nonce_hash=sha256_text(nonce.get_secret_value()).hexdigest(),
        )
    if issued is None:
        return _redirect_to_page(session)

    _, state = issued
    if nonce is not None:
        _store_browser_nonce(request, session, nonce.get_secret_value())

    identity_provider = GitHubIdentityProvider()
    params = {
        "client_id": identity_provider.get_oauth_client_id(),
        "redirect_uri": absolute_uri(
            reverse("sentry-extension-setup", kwargs={"provider_id": GitHubIntegrationProvider.key})
        ),
    }
    url = identity_provider.get_oauth_authorize_url()
    return HttpResponseRedirect(f"{url}?{urlencode({**params, 'state': state.get_secret_value()})}")


def _redirect_to_github_install(
    session: InstallSession, *, github_login: str, account_id: int | None
) -> HttpResponseBase:
    issued = issue_state(session, to=InstallSessionStep.INSTALL, github_login=github_login)
    if issued is None:
        return _redirect_to_page(session)
    _, state = issued
    url = get_install_app_url()
    params = {}
    if account_id is not None:
        # Skips GitHub's list of accounts. The person can still change it, so it proves nothing.
        url += "/permissions"
        params["suggested_target_id"] = str(account_id)
    return HttpResponseRedirect(f"{url}?{urlencode({**params, 'state': state.get_secret_value()})}")


class GithubInstallSessionBaseView(BaseView):
    # Exempt here so that BaseView does the check: failing it has to set our headers too.
    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        if _has_api_credentials(request):
            return _secure(_render_credentials_refused(request))

        if request.method == "GET" and is_using_customer_domain(request):
            # The organization comes from the session, not from the domain. Signing in on another
            # organization's domain would lead back to that organization instead.
            canonical_url = absolute_uri(request.path)
            if urlparse(canonical_url).netloc != request.get_host():
                return _secure(HttpResponseRedirect(canonical_url))

        return _secure(super().dispatch(request, *args, **kwargs))

    def handle_auth_required(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        auth.initiate_login(request, next_url=_page_path(kwargs["session_id"]))
        return self.redirect(auth.get_login_url(), headers={"X-Robots-Tag": "noindex, nofollow"})

    def handle(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        session = get_install_session(kwargs["session_id"])
        if session is None:
            return _render_not_found(request)

        if _is_impersonating(request):
            return _render_message(
                request,
                "You can't do this while impersonating",
                "Only the person who owns the account can approve connecting GitHub.",
                status=403,
            )

        org_context = _get_approver_context(request, session)
        problem = _find_approver_problem(request, org_context)
        if org_context is None or problem is ApproverProblem.NOT_ALLOWED:
            return _render_message(
                request,
                "You can't approve this request",
                "Your account doesn't have permission. Make sure you're signed in to the right "
                "Sentry account, or ask someone who can manage integrations to open this link.",
                status=403,
            )

        organization = org_context.organization
        if problem is ApproverProblem.DISABLED_MEMBER:
            return self.redirect(
                reverse("sentry-organization-disabled-member", args=[organization.slug])
            )
        if problem is ApproverProblem.NEEDS_SSO:
            next_path = _page_path(session.id)
            auth.initiate_login(request, next_url=next_path)
            return self.redirect(
                auth.construct_link_with_query(
                    path=reverse("sentry-auth-organization", args=[organization.slug]),
                    query_params={"next": next_path},
                )
            )
        if problem is ApproverProblem.NEEDS_2FA:
            return self.handle_not_2fa_compliant(request)

        if session.status is InstallSessionStatus.PENDING and not _is_available(
            request, organization
        ):
            return _render_not_found(request)

        return super().handle(request, session=session, organization=organization)


@control_silo_view
class GithubInstallSessionView(GithubInstallSessionBaseView):
    def get(
        self, request: HttpRequest, session: InstallSession, organization: RpcOrganization
    ) -> HttpResponseBase:
        if session.status is not InstallSessionStatus.PENDING:
            return self.render_result(request, session, organization)

        if session.step is InstallSessionStep.CONFIRM:
            if not _has_creator_permission(session):
                return _render_message(
                    request, "This request can't be approved", CREATOR_LOST_PERMISSION
                )
            return render_to_response(
                "sentry/integrations/github-install-session-confirm.html",
                {
                    "install_session": session,
                    "organization": organization,
                    "creator": user_service.get_user(user_id=session.creator_id),
                    "connected_organizations": _get_approvers_connected_organizations(
                        request, session
                    ),
                },
                request,
            )

        if not _is_approver(request, session):
            return _render_message(
                request,
                "This request is already in progress",
                "It was approved by someone else or in another browser, and has to be finished "
                "there. Start again if you want to do it here.",
            )

        if session.step is InstallSessionStep.LINKING:
            return _render_message(
                request, "Connecting GitHub", "This takes a few seconds. Refresh to see the result."
            )

        return _render_message(
            request,
            "Finish on GitHub",
            "Continue in the GitHub tab. If you closed it, you can go back to GitHub from here.",
            resume_session=session,
            github_account=session.github_org,
            organization=organization,
        )

    def render_result(
        self, request: HttpRequest, session: InstallSession, organization: RpcOrganization
    ) -> HttpResponse:
        github_account = session.github_org
        github_login = None
        match session.status:
            case InstallSessionStatus.COMPLETED:
                github_account = get_connected_account(session) or github_account
                heading = "GitHub is connected"
                body = (
                    f"The GitHub account {github_account} is now connected to the Sentry "
                    f"organization {organization.name}. "
                    "You can close this tab and go back to where you started."
                )
            case InstallSessionStatus.NEEDS_OWNER_APPROVAL:
                heading = "Waiting for a GitHub owner"
                body = session.detail or ""
            case InstallSessionStatus.DENIED:
                heading = "Request canceled"
                body = session.detail or "GitHub wasn't connected."
            case InstallSessionStatus.EXPIRED:
                heading = "This request expired"
                body = session.detail or "GitHub wasn't connected. Start again to get a new link."
            case _:
                # Set on a failure only if what failed came after linking.
                heading = (
                    "GitHub wasn't connected"
                    if session.integration_id is None
                    else "GitHub setup didn't finish"
                )
                body = session.detail or GENERIC_FAILURE
                # Other members don't need to know who the approver is on GitHub.
                if session.detail in GITHUB_LOGIN_FAILURES and is_acting_user(
                    request.user, session.approver_id
                ):
                    github_login = session.github_login
        return _render_message(
            request,
            heading,
            body,
            github_login=github_login,
            github_account=github_account,
            organization=organization,
        )


@control_silo_view
class GithubInstallSessionConfirmView(GithubInstallSessionBaseView):
    def post(
        self, request: HttpRequest, session: InstallSession, organization: RpcOrganization
    ) -> HttpResponseBase:
        user = acting_user(request.user)
        if (
            user is None
            or session.status is not InstallSessionStatus.PENDING
            or session.step is InstallSessionStep.LINKING
        ):
            return _redirect_to_page(session)

        # Once approved, only the approver can cancel, or restart after leaving GitHub.
        is_first_decision = session.step is InstallSessionStep.CONFIRM
        if not is_first_decision and not _is_approver(request, session):
            return _redirect_to_page(session)

        decision = request.POST.get("decision")
        if decision == "deny":
            _finish(
                request,
                session,
                InstallSessionStatus.DENIED,
                "The request was canceled in Sentry.",
            )
            return _redirect_to_page(session)
        if decision != "approve":
            return _redirect_to_page(session)
        if not _has_creator_permission(session):
            _finish(request, session, InstallSessionStatus.FAILED, CREATOR_LOST_PERMISSION)
            return _redirect_to_page(session)

        if is_first_decision:
            logger.info(
                "github.install-session.approved",
                extra={
                    "organization_id": organization.id,
                    "user_id": user.id,
                    "creator_id": session.creator_id,
                    "created_by_agent": session.created_by_agent,
                },
            )
            metrics.incr(
                "sentry.integrations.installation_attempt",
                tags={"integration_name": GitHubIntegrationProvider.key},
                sample_rate=1.0,
            )
        return _redirect_to_github_oauth(request, session, approver_id=user.id)


def handle_install_session_callback(request: HttpRequest) -> HttpResponseBase | None:
    """
    Handles GitHub sending the browser back from a redirect that an install session made.

    Returns None only if the callback belongs to something else. Any ``state`` that a session sent
    keeps the callback away from the regular install pipeline, even if it was already used or
    replaced, or if a check fails.
    """
    if not request.GET.get("state"):
        if _get_browser_nonces(request):
            # GitHub may have dropped our state, which leaves that session waiting until it expires.
            metrics.incr(
                "integrations.github.install_session.callback_without_state", sample_rate=1.0
            )
        return None

    try:
        match = match_state(request.GET["state"])
    except Exception:
        # Without the session store, leave the callback to the regular install pipeline, which
        # refuses a session's state on its own.
        metrics.incr("integrations.github.install_session.match_state_failed", sample_rate=1.0)
        return None
    if match is None:
        return None

    params = _take_callback_params(request)
    if _has_api_credentials(request):
        return _secure(_render_credentials_refused(request))
    if match.session is None:
        return _secure(HttpResponseRedirect(_page_path(match.session_id)))
    return _secure(_handle_callback(request, match.session, params))


def _take_callback_params(request: HttpRequest) -> CallbackParams:
    """
    Removes the code and state from the request, so that an error report that describes it doesn't
    contain them.
    """
    params = CallbackParams(
        error=request.GET.get("error"),
        setup_action=request.GET.get("setup_action"),
        installation_id=request.GET.get("installation_id", ""),
        code=request.GET.get("code", ""),
    )
    request.META["QUERY_STRING"] = ""
    # Where WSGI servers put the whole URL.
    for key in ("REQUEST_URI", "RAW_URI"):
        if key in request.META:
            request.META[key] = request.path
    request.GET = QueryDict()
    return params


def _handle_callback(
    request: HttpRequest, session: InstallSession, params: CallbackParams
) -> HttpResponseBase:
    """
    Always answers with a redirect to the session page, or on to GitHub, so that the code and
    state leave the address bar. The session page explains whatever went wrong.
    """
    if request.method != "GET" or session.status is not InstallSessionStatus.PENDING:
        return _redirect_to_page(session)

    # The session page sends signed out users to log in. The state stays unused in all of these
    # cases, so that only the approver's browser can end the session.
    if (
        not request.user.is_authenticated
        or not request.user.is_active
        or _is_impersonating(request)
        or not _is_approver(request, session)
    ):
        metrics.incr("integrations.github.install_session.wrong_browser", sample_rate=1.0)
        return _redirect_to_page(session)

    org_context = _get_approver_context(request, session)
    problem = _find_approver_problem(request, org_context)
    if problem in (ApproverProblem.NEEDS_SSO, ApproverProblem.NEEDS_2FA):
        return _redirect_to_page(session)
    if org_context is None or problem is not None:
        _finish(request, session, InstallSessionStatus.FAILED, LOST_PERMISSION)
        return _redirect_to_page(session)
    if not _is_available(request, org_context.organization):
        _finish(request, session, InstallSessionStatus.FAILED, NOT_AVAILABLE)
        return _redirect_to_page(session)

    if params.error:
        if params.error == "access_denied":
            _finish(
                request,
                session,
                InstallSessionStatus.DENIED,
                "The request was canceled on GitHub.",
            )
        else:
            _finish(
                request,
                session,
                InstallSessionStatus.FAILED,
                "GitHub reported an error. Start again to retry.",
            )
        return _redirect_to_page(session)

    if session.step is InstallSessionStep.OAUTH:
        return _handle_oauth_callback(request, session, params)
    if session.step is InstallSessionStep.INSTALL:
        return _handle_install_callback(request, session, params)
    return _redirect_to_page(session)


def _handle_oauth_callback(
    request: HttpRequest, session: InstallSession, params: CallbackParams
) -> HttpResponseBase:
    # Uses up the state before the code goes to GitHub. Staying on this step lets the approver
    # go back to GitHub if this request dies.
    claimed = transition(session, to=InstallSessionStep.OAUTH)
    if claimed is None:
        return _redirect_to_page(session)

    with record_event(IntegrationPipelineViewType.OAUTH_LOGIN).capture() as lifecycle:
        lifecycle.add_extra("organization_id", session.organization_id)
        try:
            account = look_up_github_account(params.code, session.github_org)
        except Exception as e:
            # Only the type of error: the traceback's local variables include the user's token.
            if isinstance(e, GitHubPipelineError):
                lifecycle.record_halt(str(e.message))
            else:
                lifecycle.record_failure(f"GitHub OAuth exchange failed: {type(e).__name__}")
            _finish(
                request,
                claimed,
                InstallSessionStatus.FAILED,
                "Sentry couldn't verify your GitHub account. Start again to retry.",
            )
            return _redirect_to_page(session)

    if account.installation_id is None:
        return _redirect_to_github_install(
            claimed, github_login=account.authenticated_user, account_id=account.account_id
        )

    linking = transition(
        claimed, to=InstallSessionStep.LINKING, github_login=account.authenticated_user
    )
    if linking is None:
        return _redirect_to_page(session)

    if not account.is_controlled:
        _finish(request, linking, InstallSessionStatus.FAILED, NOT_AN_OWNER)
    elif account.is_suspended:
        _finish(
            request,
            linking,
            InstallSessionStatus.FAILED,
            "The Sentry app is suspended on this GitHub account. Unsuspend it in the account's "
            "settings on GitHub, then start again.",
        )
    else:
        _link_installation(request, linking, account.installation_id)
    return _redirect_to_page(session)


def _handle_install_callback(
    request: HttpRequest, session: InstallSession, params: CallbackParams
) -> HttpResponseBase:
    if params.setup_action == "request":
        _finish(
            request,
            session,
            InstallSessionStatus.NEEDS_OWNER_APPROVAL,
            "An owner of the GitHub account has to approve the Sentry app. "
            "Start again once they have.",
        )
        return _redirect_to_page(session)

    claimed = transition(session, to=InstallSessionStep.LINKING)
    if claimed is not None:
        _link_installation(request, claimed, params.installation_id)
    return _redirect_to_page(session)


def _link_installation(request: HttpRequest, session: InstallSession, installation_id: str) -> None:
    """
    Connects the installation and ends the session, whatever happens. The session must have been
    claimed for linking, so that nothing else can be connecting it.
    """
    integration: Integration | None = None
    detail = GENERIC_FAILURE
    with IntegrationPipelineViewEvent(
        interaction_type=IntegrationPipelineViewType.FINISH_PIPELINE,
        domain=IntegrationDomain.GENERAL,
        provider_key=GitHubIntegrationProvider.key,
    ).capture() as lifecycle:
        lifecycle.add_extra("organization_id", session.organization_id)
        try:
            provider = GitHubIntegrationProvider()
            data = _get_installation_data(provider, session, installation_id)
            # GitHub can take a while to answer, so everything on our side is checked last.
            organization = _check_can_link(request, session, data)

            user = acting_user(request.user)
            assert user is not None
            integration, _org_integration = install_integration(
                provider=provider, data=data, organization=organization, user=user
            )

            extra = data.get("post_install_data", {})
            provider.create_audit_log_entry(
                integration,
                organization,
                request,
                "install",
                extra=extra,
                extra_data={
                    "install_session_id": sha256_text(session.id).hexdigest()[:16],
                    "creator_id": session.creator_id,
                    "created_by_agent": session.created_by_agent,
                },
            )
            provider.post_install(integration, organization, extra=extra)
        except LinkRefused as e:
            lifecycle.record_halt(str(e))
            detail = str(e)
        except Exception as e:
            lifecycle.record_failure(e)
            if integration is not None:
                detail = (
                    "GitHub was connected, but setting it up didn't finish. "
                    "Check the integration's settings in Sentry."
                )
        else:
            metrics.incr(
                "sentry.integrations.installation_finished",
                tags={"integration_name": provider.key},
                sample_rate=1.0,
            )
            _finish(
                request,
                session,
                InstallSessionStatus.COMPLETED,
                integration_id=integration.id,
            )
            return

    _finish(
        request,
        session,
        InstallSessionStatus.FAILED,
        detail,
        integration_id=integration.id if integration is not None else None,
    )


def _get_installation_data(
    provider: GitHubIntegrationProvider, session: InstallSession, installation_id: str
) -> IntegrationData:
    """Checks with GitHub that the approver controls the installation, and describes it."""
    if not INSTALLATION_ID_PATTERN.fullmatch(installation_id):
        raise LinkRefused("GitHub didn't send back a valid installation. Start again to retry.")

    if not user_controls_installation(session.github_login, installation_id):
        raise LinkRefused(NOT_CONTROLLED)

    try:
        data = provider.build_integration({"installation_id": installation_id})
    except IntegrationError as e:
        raise LinkRefused("The GitHub installation could not be found.") from e
    if str(data["external_id"]) != installation_id:
        raise LinkRefused("GitHub answered for a different installation. Start again to retry.")
    return data


def _check_can_link(
    request: HttpRequest, session: InstallSession, data: IntegrationData
) -> RpcOrganization:
    # A GitHub integration is named after the account it's installed on, as GitHub reports it.
    if data["name"].lower() != session.github_org.lower():
        raise LinkRefused(WRONG_ACCOUNT)

    org_context = _get_approver_context(request, session)
    if org_context is None or _find_approver_problem(request, org_context) is not None:
        raise LinkRefused(LOST_PERMISSION)
    if not _has_creator_permission(session):
        raise LinkRefused(CREATOR_LOST_PERMISSION)

    organization = org_context.organization
    if not _is_available(request, organization):
        raise LinkRefused(NOT_AVAILABLE)

    if OrganizationIntegration.objects.filter(
        integration__provider=GitHubIntegrationProvider.key,
        integration__external_id=str(data["external_id"]),
        organization_id=organization.id,
        status=ObjectStatus.PENDING_DELETION,
    ).exists():
        raise LinkRefused(
            "This GitHub account is still being removed from this Sentry organization. "
            "Try again in a few minutes."
        )

    if session.expires_at <= timezone.now():
        raise LinkRefused("The request expired.")
    return organization
