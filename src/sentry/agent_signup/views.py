from __future__ import annotations

import logging
from typing import Any

from django.http import HttpRequest, HttpResponse, HttpResponseBase, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.generic import View

from sentry import options
from sentry.agent_signup import pow
from sentry.agent_signup.authmd import render_auth_md
from sentry.agent_signup.constants import POST_CLAIM_SCOPES, PRE_CLAIM_SCOPES
from sentry.agent_signup.service import (
    AgentSignupError,
    check_registration_rate_limits,
    claim_by_link,
    claim_link_url,
    get_registration_by_claim_token,
    get_sandbox_slug,
    register_anonymous_agent,
    start_code_claim,
)
from sentry.models.agentregistration import AgentRegistrationStatus
from sentry.models.apidevicecode import DEFAULT_EXPIRATION as CLAIM_CODE_LIFETIME
from sentry.models.apidevicecode import DEFAULT_INTERVAL
from sentry.utils import json
from sentry.utils.auth import initiate_login
from sentry.web.decorators import ai_machine_readable
from sentry.web.frontend.base import all_silo_view

logger = logging.getLogger("sentry.agent_signup")


def _json(payload: dict[str, Any], status: int = 200) -> HttpResponse:
    response = HttpResponse(json.dumps(payload), content_type="application/json", status=status)
    response["Cache-Control"] = "no-store"
    return response


def _error(error: str, description: str, status: int = 400) -> HttpResponse:
    return _json({"error": error, "error_description": description}, status=status)


def request_base_url(request: HttpRequest) -> str:
    # POC shortcut: links follow the Host the agent used (validated by
    # ALLOWED_HOSTS). Production would use the canonical URL prefix.
    return request.build_absolute_uri("/").rstrip("/")


def _disabled() -> HttpResponse:
    return _error("anonymous_not_enabled", "Anonymous agent signup is not enabled.", 404)


def _read_json(request: HttpRequest) -> dict[str, Any] | None:
    try:
        body = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


@all_silo_view
@ai_machine_readable
def auth_md(request: HttpRequest) -> HttpResponse:
    if not options.get("agent-signup.enabled"):
        return HttpResponse(status=404)
    response = HttpResponse(
        render_auth_md(request_base_url(request)),
        content_type="text/markdown; charset=utf-8",
    )
    response["Cache-Control"] = "public, max-age=300"
    return response


# POC shortcut: all-silo views so the monolith devserver serves them. In
# production these are control-silo views that provision into a chosen cell.
@all_silo_view
@ai_machine_readable
class AgentIdentityView(View):
    """POST /agent/identity: register an anonymous agent (auth.md identity endpoint)."""

    http_method_names = ["post"]

    @csrf_exempt
    @method_decorator(never_cache)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponseBase:
        return super().dispatch(request, *args, **kwargs)

    def post(self, request: HttpRequest) -> HttpResponse:
        if not options.get("agent-signup.enabled"):
            return _disabled()
        body = _read_json(request)
        if body is None:
            return _error("invalid_request", "Send a JSON object body.")
        identity_type = body.get("type")
        if identity_type in ("identity_assertion", "service_auth"):
            return _error(f"{identity_type}_not_enabled", f"{identity_type} is not supported.")
        if identity_type != "anonymous":
            return _error("invalid_request", 'Set "type" to "anonymous".')

        ip_address = request.META.get("REMOTE_ADDR")
        try:
            pow.verify(body.get("pow"), ip_address)
        except pow.InvalidProofOfWork as exc:
            return _error(
                exc.reason,
                "Get a challenge from POST /api/0/agent/challenge/ and send its solution "
                'as "pow". See /auth.md.',
            )

        try:
            check_registration_rate_limits(ip_address)
        except AgentSignupError as exc:
            return _error(exc.error, exc.description, exc.status)

        issued = register_anonymous_agent(ip_address)
        registration = issued.registration
        return _json(
            {
                "registration_id": registration.registration_id,
                "registration_type": "anonymous",
                # Exchange at token_endpoint (jwt-bearer) for 1-hour access tokens.
                "identity_assertion": issued.identity_assertion,
                "assertion_expires": issued.assertion_expires.isoformat(),
                "token_endpoint": f"{request_base_url(request)}/oauth/token/",
                "pre_claim_scopes": PRE_CLAIM_SCOPES,
                "organization": issued.organization_slug,
                "sandbox_endpoint": f"{request_base_url(request)}/api/0/agent/sandbox/",
                "claim_token": issued.claim_token,
                "claim_token_expires": registration.expires_at.isoformat(),
                "claim_url": claim_link_url(issued.claim_token, request_base_url(request)),
                "claim_endpoint": f"{request_base_url(request)}/agent/identity/claim",
                "post_claim_scopes": POST_CLAIM_SCOPES,
                "expires_at": registration.expires_at.isoformat(),
            },
            status=201,
        )


@all_silo_view
@ai_machine_readable
class AgentIdentityClaimView(View):
    """POST /agent/identity/claim: start an in-session claim with a user code."""

    http_method_names = ["post"]

    @csrf_exempt
    @method_decorator(never_cache)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponseBase:
        return super().dispatch(request, *args, **kwargs)

    def post(self, request: HttpRequest) -> HttpResponse:
        if not options.get("agent-signup.enabled"):
            return _disabled()
        body = _read_json(request)
        if body is None:
            return _error("invalid_request", "Send a JSON object body.")
        try:
            attempt = start_code_claim(body.get("claim_token") or "", request_base_url(request))
        except AgentSignupError as exc:
            return _error(exc.error, exc.description, exc.status)
        return _json(
            {
                "registration_id": attempt.registration.registration_id,
                "claim_attempt_id": attempt.attempt_id,
                "status": "initiated",
                "expires_at": attempt.expires_at.isoformat(),
                # Rotated on every attempt: the old claim_token and claim_url stop working.
                "claim_token": attempt.claim_token,
                "claim_token_expires": attempt.registration.expires_at.isoformat(),
                "claim_url": claim_link_url(attempt.claim_token, request_base_url(request)),
                "claim_attempt": {
                    "user_code": attempt.user_code,
                    "verification_uri": attempt.verification_uri,
                    "expires_in": int(CLAIM_CODE_LIFETIME.total_seconds()),
                    "interval": DEFAULT_INTERVAL,
                },
            }
        )


_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Claim agent sandbox</title>
<style>body{{font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem;
line-height:1.5}}button{{font-size:1rem;padding:.5rem 1rem}}</style></head><body>{}</body></html>"""


@all_silo_view
class AgentClaimLinkView(View):
    """GET/POST /agent/claim/<token>/: claim a sandbox directly from its claim link."""

    http_method_names = ["get", "post"]

    @method_decorator(never_cache)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponseBase:
        response = super().dispatch(request, *args, **kwargs)
        response["Referrer-Policy"] = "no-referrer"
        response["X-Robots-Tag"] = "noindex, nofollow"
        return response

    def _page(self, body: str, status: int = 200) -> HttpResponse:
        return HttpResponse(_PAGE.format(body), status=status)

    def get(self, request: HttpRequest, claim_token: str) -> HttpResponse:
        if not options.get("agent-signup.enabled"):
            return HttpResponse(status=404)
        if not request.user.is_authenticated:
            initiate_login(request, request.path)
            return HttpResponseRedirect("/auth/login/")

        registration = get_registration_by_claim_token(claim_token)
        if registration is None or registration.status != AgentRegistrationStatus.PENDING:
            return self._page(
                "<h1>Link not valid</h1><p>This claim link is unknown or was already used.</p>",
                status=410,
            )
        if registration.is_expired():
            return self._page("<h1>Expired</h1><p>This sandbox has expired.</p>", status=410)

        slug = get_sandbox_slug(registration) or "unknown"
        return self._page(
            format_html(
                "<h1>Claim sandbox {slug}</h1>"
                "<p>An AI agent created this Sentry organization without an account. "
                "Claiming makes <strong>{email}</strong> its owner and <strong>revokes every "
                "credential the agent holds</strong>. The project's DSN keeps working.</p>"
                '<form method="post"><input type="hidden" name="csrfmiddlewaretoken" '
                'value="{csrf}"><button type="submit">Claim sandbox {slug}</button></form>',
                slug=slug,
                email=request.user.email,
                csrf=get_token(request),
            )
        )

    def post(self, request: HttpRequest, claim_token: str) -> HttpResponse:
        if not options.get("agent-signup.enabled"):
            return HttpResponse(status=404)
        if not request.user.is_authenticated:
            return HttpResponse(status=401)
        try:
            registration = claim_by_link(claim_token, request.user.id)
        except AgentSignupError as exc:
            return self._page(
                format_html("<h1>Could not claim</h1><p>{}</p>", exc.description),
                status=exc.status,
            )
        slug = get_sandbox_slug(registration) or ""
        return self._page(
            format_html(
                '<h1>Claimed</h1><p>You now own <a href="{url}">{slug}</a>. The agent\'s '
                "credentials were revoked.</p>",
                url=f"/organizations/{slug}/",
                slug=slug,
            )
        )
