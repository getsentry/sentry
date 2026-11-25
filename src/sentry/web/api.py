from typing import Any

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_cache_control
from django.views.decorators.cache import cache_control
from django.views.generic.base import View as BaseView
from rest_framework.request import Request

from sentry import options
from sentry.agent_signup.constants import CLAIM_GRANT_TYPES, JWT_BEARER_GRANT_TYPE
from sentry.conf.types.sentry_config import SentryMode
from sentry.utils import json
from sentry.web.client_config import get_client_config
from sentry.web.decorators import ai_machine_readable
from sentry.web.frontend.base import all_silo_view, control_silo_view

# Paths to pages should not be added here, otherwise crawlers will
# not be able to access the metadata with the 'none' directive
# and the URL of these pages may still appear in search results
ROBOTS_SENTRY_IO = """\
User-agent: *
Content-Signal: search=yes, ai-input=yes, ai-train=yes
Disallow: /api/
Allow: /

Sitemap: https://sentry.io/sitemap-index.xml
"""

# For customer domains, like acme.us.sentry.io,
# we want to disallow honest crawlers from accessing any page on a customer domain.
# This should prevent a customer domain from showing up in search engine results.
ROBOTS_DISALLOW_ALL = """\
User-agent: *
Disallow: /
"""

SECURITY = """-----BEGIN PGP SIGNED MESSAGE-----
Hash: SHA256

# Sentry runs a private bug bounty program using HackerOne.
# We are not currently providing invitations for new users.
# Please submit your report to our mailbox and we will triage it.
# If your report is valid we may then invite you to our program.
Contact: security@sentry.io
Policy: https://sentry.io/security/#vulnerability-disclosure
Encryption: https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x641d2f6c230dbe3b
# Please refer to https://sentry.io/cookiebounty/ for details on Cookie Bounty
-----BEGIN PGP SIGNATURE-----

iQIzBAEBCAAdFiEE5AbCeulxZRWhse2GZB0vbCMNvjsFAmfPA7EACgkQZB0vbCMN
vjt10hAAt7DYhdgnm03+VtrBfGD5ZGzdyVslkjhGSLmW0G8wy7krU/V6R3GcTy7V
89DHrSBbf74KeA4XgzJdQvFtY+pxnWa/MGTP42YOyO0oVhU/gL4cTuqjgr70+XbA
eoCWmqObLpbnInIEifw4/6fOHV9UJwbQ8l5RAn3jQiVy2SLPx4l2jdHef01SO/Xe
T/S6ISTgB0nnxLVL/YfgIv/zt1n3nKiauaHYgv/wAbZX+9oSOtmGhWQnzVBb9dV+
8nBaw2wgAOibpva62doSdEBioSa4BW/NwTV/Ie1/nYVUZfqsj3Kuz2Uk150woqca
GkqleGeXOK2ge5Gij0UEytSrHjJjAJP1VsSJrDSPyFMv+/kywc7xFCYFLfNuGCQJ
cc8Vibz+2++LEjjWegdfBoOLOJ6LjlMjRkHTdhvT3ktq1fMrVzeK6ISabomhvA1U
oA2Qhm5f0NulzgFq0Rv3Fm/Btqcmfq0C0U5WMYhl7A93wRS1Jne5vLCELdKr6oFi
9KhGUh/0wgxa5ym06OUDeUnafbW0DrGCevTvlA9aL0sylGi5VRzflkh/A/ZqqWxl
qqhu0ruhXhdAnV0UJXDQ/kTkyQm0gfevrZe13Fk3zYvRXGPwaIt3qnCkUPhFEOuq
O0niYEXndk4N2xsvaENku+59+201icBV2XKCtfCcPXWI1oRQrPc=
=+eVN
-----END PGP SIGNATURE-----
"""

MCP_CONFIG = {
    "name": "Sentry",
    "description": "Connect to Sentry, debug faster.",
    "endpoint": "https://mcp.sentry.dev/mcp",
}


@all_silo_view
class ClientConfigView(BaseView):
    def get(self, request: Request) -> HttpResponse:
        return HttpResponse(json.dumps(get_client_config(request)), content_type="application/json")


@all_silo_view
@cache_control(max_age=3600, public=True)
@ai_machine_readable
def robots_txt(request: HttpRequest) -> HttpResponse:
    if settings.SENTRY_MODE == SentryMode.SAAS and not request.subdomain:
        return HttpResponse(ROBOTS_SENTRY_IO, content_type="text/plain")

    return HttpResponse(ROBOTS_DISALLOW_ALL, content_type="text/plain")


@all_silo_view
@cache_control(max_age=3600, public=True)
@ai_machine_readable
def security_txt(request: HttpRequest) -> HttpResponse:
    if settings.SENTRY_MODE == SentryMode.SELF_HOSTED:
        return HttpResponse(status=404)

    return HttpResponse(SECURITY, content_type="text/plain")


@control_silo_view
@cache_control(max_age=3600, public=True)
@ai_machine_readable
def mcp_json(request: HttpRequest) -> HttpResponse:
    if settings.SENTRY_MODE == SentryMode.SELF_HOSTED:
        return HttpResponse(status=404)

    return HttpResponse(json.dumps(MCP_CONFIG), content_type="application/json")


API_CATALOG = {
    "linkset": [
        {
            "anchor": "https://sentry.io",
            "item": [
                {"href": "https://sentry.io/api/0/", "type": "application/json"},
                {"href": "https://mcp.sentry.dev/mcp", "type": "application/json"},
            ],
        }
    ]
}

OAUTH_AUTHORIZATION_SERVER: dict[str, Any] = {
    "issuer": "https://sentry.io",
    "authorization_endpoint": "https://sentry.io/oauth/authorize/",
    "token_endpoint": "https://sentry.io/oauth/token/",
    "response_types_supported": ["code"],
    "grant_types_supported": ["authorization_code", "refresh_token"],
    "code_challenge_methods_supported": ["S256"],
}

OAUTH_PROTECTED_RESOURCE = {
    "resource": "https://sentry.io",
    "authorization_servers": ["https://sentry.io"],
    "bearer_methods_supported": ["header"],
    "resource_documentation": "https://docs.sentry.io/api/",
}

MCP_SERVER_CARD = {
    "name": "Sentry",
    "description": "Connect to Sentry, debug faster.",
    "url": "https://mcp.sentry.dev/mcp",
    "provider": {
        "name": "Sentry",
        "url": "https://sentry.io",
    },
    "authentication": {
        "type": "oauth2",
        "authorization_server": "https://sentry.io",
    },
}

AGENT_SKILLS_INDEX: dict[str, list[object]] = {"skills": []}


def _saas_only_json_response(
    request: HttpRequest, payload: object, content_type: str = "application/json"
) -> HttpResponse:
    if settings.SENTRY_MODE != SentryMode.SAAS or request.subdomain:
        response = HttpResponse(status=404)
        patch_cache_control(response, no_store=True)
        return response
    response = HttpResponse(json.dumps(payload), content_type=content_type)
    response["Access-Control-Allow-Origin"] = "*"
    patch_cache_control(response, max_age=3600, public=True)
    return response


@control_silo_view
@ai_machine_readable
def api_catalog(request: HttpRequest) -> HttpResponse:
    return _saas_only_json_response(request, API_CATALOG, "application/linkset+json")


@control_silo_view
@ai_machine_readable
def oauth_authorization_server(request: HttpRequest) -> HttpResponse:
    payload: dict[str, object] = {
        **OAUTH_AUTHORIZATION_SERVER,
        "scopes_supported": sorted(settings.SENTRY_SCOPES),
    }
    if options.get("agent-signup.enabled"):
        # POC: auth.md agent signup. URLs follow the request host so a local
        # agent can follow them; production would use the canonical issuer.
        base = request.build_absolute_uri("/").rstrip("/")
        payload["grant_types_supported"] = [
            *OAUTH_AUTHORIZATION_SERVER["grant_types_supported"],
            JWT_BEARER_GRANT_TYPE,
            *CLAIM_GRANT_TYPES,
        ]
        payload["agent_auth"] = {
            "skill": f"{base}/auth.md",
            "identity_endpoint": f"{base}/agent/identity",
            "claim_endpoint": f"{base}/agent/identity/claim",
            "challenge_endpoint": f"{base}/api/0/agent/challenge/",
            "token_endpoint": f"{base}/oauth/token/",
            "identity_types_supported": ["anonymous"],
        }
    return _saas_only_json_response(request, payload)


@control_silo_view
@ai_machine_readable
def oauth_protected_resource(request: HttpRequest) -> HttpResponse:
    payload = {
        **OAUTH_PROTECTED_RESOURCE,
        "scopes_supported": sorted(settings.SENTRY_SCOPES),
    }
    return _saas_only_json_response(request, payload)


@control_silo_view
@ai_machine_readable
def mcp_server_card(request: HttpRequest) -> HttpResponse:
    return _saas_only_json_response(request, MCP_SERVER_CARD)


@control_silo_view
@ai_machine_readable
def agent_skills_index(request: HttpRequest) -> HttpResponse:
    return _saas_only_json_response(request, AGENT_SKILLS_INDEX)


@all_silo_view
@cache_control(max_age=3600, public=True)
def not_found(request: HttpRequest) -> HttpResponse:
    return HttpResponse(status=404)
