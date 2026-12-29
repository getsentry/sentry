"""Derive *who* called the API, as opposed to *what code path served it*.

``client_kind`` is derived at the edge from the credential, the transport and the
user agent -- never from a client-declared query param -- so it stays meaningful
for clients that lie and for clients that never upgrade. It is deliberately not
the same thing as ``referrer``, which names the code path that served a request.

See https://linear.app/getsentry/document/how-to-track-api-usage-df929656b848
"""

from __future__ import annotations

import contextlib
import contextvars
import re
from collections.abc import Generator
from enum import StrEnum

import sentry_sdk
from rest_framework.request import Request
from sentry_conventions.attributes import ATTRIBUTE
from sentry_sdk import traces

from sentry.api.caller_scopes import has_deprecated_scopes, has_granular_scopes
from sentry.auth.principal import resolve_actor
from sentry.auth.services.auth import AuthenticatedToken
from sentry.auth.system import is_system_auth
from sentry.middleware import is_frontend_request
from sentry.seer.agent_token import is_agent_auth
from sentry.utils import metrics
from sentry.utils.auth import is_user_from_viewer_context
from sentry.utils.http import SEER_REFERRER_HEADER, get_mcp_client_family, is_mcp_request
from sentry.utils.sdk import SENTRY_CLI_USER_AGENT, get_transaction_name_from_request
from sentry.viewer_context import ActorType, get_viewer_context

ATTRIBUTION_SPAN_OP = "api.attribution"


class ClientKind(StrEnum):
    FRONTEND = "frontend"
    SEER = "seer"
    INTERNAL_SERVICE = "internal_service"
    MCP = "mcp"
    INTEGRATION = "integration"
    CLI = "cli"
    SDK = "sdk"
    SCRIPT = "script"
    UNKNOWN = "unknown"


_client_kind_override: contextvars.ContextVar[ClientKind | None] = contextvars.ContextVar(
    "client_kind_override", default=None
)


@contextlib.contextmanager
def client_kind_scope(kind: ClientKind) -> Generator[None]:
    """Declare the caller for every request dispatched inside this block.

    Server-side only -- it bypasses the derivation in ``get_client_kind``.
    """
    token = _client_kind_override.set(kind)
    try:
        yield
    finally:
        _client_kind_override.reset(token)


# `sentry.python/2.19.0`, `sentry-ruby/5.22.1`, ... SDKs calling the web API,
# which is a different thing from an SDK submitting events to ingest.
_SDK_USER_AGENT = re.compile(r"^sentry[.-][a-z0-9_.-]+/", re.IGNORECASE)

# Generic HTTP clients: someone's automation, not a Sentry-authored client. A
# coding agent hitting the API directly lands here too -- nothing in the request
# separates it from any other script, so we don't pretend to detect `agent`.
#
# Split by how safe a name is to look for mid-string. A user agent is a sequence of
# `product/version (comment)` tokens and real clients bury the telling one behind a
# prefix -- `python-httpx/0.28.1`, `Python/3.10 aiohttp/3.13.5`,
# `Symfony HttpClient (Curl)`, `Apache-HttpClient/5.5.2 (Java/21.0.10)`. Requiring
# every name to lead the string (as this once did) read all of those as UNKNOWN.
_SCRIPT_USER_AGENT_ANYWHERE = re.compile(
    r"(?:"
    r"curl|wget|urllib3|httpx|aiohttp|node-fetch|axios|undici|okhttp"
    r"|go-http-client|apache-httpclient|libwww-perl|postmanruntime|insomnia"
    r"|guzzlehttp|httparty|faraday|reqwest|scrapy|deno|powershell"
    r"|google-apps-script"
    r")\b",
    re.IGNORECASE,
)

# Names too generic to look for mid-string: `java` is a substring of every
# JavaScript runtime's user agent, and `got`/`requests` are ordinary English words
# that appear in comment tokens. These only count when the caller leads with them.
# `python` covers `python-requests`, `python-urllib` and `python-httpx` alike.
_SCRIPT_USER_AGENT_PREFIX = re.compile(
    r"^(?:node|java|ruby|php|python|requests|got)\b",
    re.IGNORECASE,
)


def get_client_kind(request: Request) -> ClientKind:
    """Classify the caller of an API request.

    Never raises; unrecognized callers fall back to ``UNKNOWN``.
    """
    declared = _client_kind_override.get()
    if declared is not None:
        return declared

    auth = getattr(request, "auth", None)
    user = getattr(request, "user", None)
    user_agent = request.META.get("HTTP_USER_AGENT", "")

    # First-party callers first: several of them ride on credentials that would
    # otherwise be classified as an ordinary customer token below.
    if is_system_auth(auth):
        return ClientKind.INTERNAL_SERVICE

    # The first-party MCP server is only identifiable by its user agent today.
    # Checked ahead of Seer, mirroring `resolve_action_source`: an MCP call that also
    # carries a Seer signal is still an MCP call.
    # TODO: derive from the OAuth client_id of the MCP app instead, once MCP
    # traffic reliably carries one -- a user agent is strippable.
    if is_mcp_request(request):
        return ClientKind.MCP

    # Seer reaches us four ways: its own capability token, the viewer context Sentry
    # signed for it (which leaves `request.auth` unset), the referrer header it sets on
    # API calls it makes for a user, or its RPC signature. Keep this list in step with
    # `resolve_action_source` -- the two drifting is what let Seer read as UNKNOWN.
    if (
        is_agent_auth(auth)
        or request.META.get("HTTP_X_VIEWER_CONTEXT")
        or request.META.get(SEER_REFERRER_HEADER)
    ):
        return ClientKind.SEER

    # Imported here, not at module load, to avoid a circular import.
    from sentry.seer.endpoints.seer_rpc import SeerRpcSignatureAuthentication

    if isinstance(
        getattr(request, "successful_authenticator", None), SeerRpcSignatureAuthentication
    ):
        return ClientKind.SEER

    if auth is None:
        # Cookies and no token is the web UI. Share `is_frontend_request` with the
        # `ui_request` tag on `view.response` so the two reconcile; the extra
        # authentication check keeps anonymous cookie-bearing requests out of the bucket.
        if is_frontend_request(request) and getattr(user, "is_authenticated", False):
            return ClientKind.FRONTEND
        return ClientKind.UNKNOWN

    # client_kind names the software, not the credential. sentry-cli can carry an
    # OAuth or internal integration token, so check its user agent before the
    # credential-based INTEGRATION branches, as MCP is above. Also checked before the
    # SDK pattern, which matches the CLI too.
    if SENTRY_CLI_USER_AGENT.match(user_agent):
        return ClientKind.CLI

    # A SentryApp installation token authenticates as the app's proxy user.
    if getattr(user, "is_sentry_app", False):
        return ClientKind.INTEGRATION
    # A bare OAuth token is *probably* a third-party integration, but a first-party
    # OAuth client acting for a user looks identical here -- the MCP is one, and only
    # avoids this branch because its user agent is checked above. Separating them needs
    # the first-party client_id allowlist this POC does not have yet.
    if isinstance(auth, AuthenticatedToken) and auth.application_id is not None:
        return ClientKind.INTEGRATION

    # What's left is a user token, org auth token or API key. Only the user
    # agent tells those apart, and it can be stripped or forged -- so everything
    # below this line is a medium-confidence guess.
    if _SDK_USER_AGENT.match(user_agent):
        return ClientKind.SDK
    if _SCRIPT_USER_AGENT_PREFIX.match(user_agent) or _SCRIPT_USER_AGENT_ANYWHERE.search(
        user_agent
    ):
        return ClientKind.SCRIPT

    return ClientKind.UNKNOWN


def get_actor_type(request: Request) -> ActorType:
    """Classify who the request acts as: a user, a service account, an agent acting
    for a user, ...

    A separate axis from ``client_kind``, which names the software that sent the
    request: a service account token sent by sentry-cli is a ``service_account``
    actor and a ``cli`` client.
    """
    # A user loaded from a signed viewer context keeps that context's actor, e.g. an
    # agent acting for the user, as `sentry.auth.principal._authenticate` does.
    if is_user_from_viewer_context(request) and (ctx := get_viewer_context()) is not None:
        return ctx.actor.type
    actor = resolve_actor(getattr(request, "user", None), getattr(request, "auth", None))
    return actor.type if actor is not None else ActorType.UNKNOWN


def set_client_kind_attributes(request: Request) -> None:
    """Record who called the endpoint, on a span and on the enclosing transaction.

    Called once from ``Endpoint.dispatch`` for every endpoint that resolves an
    organization, so each one reports the same set of attributes without
    hand-wiring them per handler.
    """
    client_kind = get_client_kind(request)
    actor_type = get_actor_type(request)

    client_host = get_client_host(request)
    user_agent = get_user_agent(request)

    # Stored to be available for the access log.
    request._request.client_kind = client_kind
    request._request.client_host = client_host

    _record_attribution_span(request, client_kind, actor_type, client_host, user_agent)

    sentry_sdk.set_tag("client_kind", client_kind.value)
    sentry_sdk.set_attribute("client_kind", client_kind.value)
    sentry_sdk.set_tag("actor_type", actor_type.value)
    sentry_sdk.set_attribute("actor_type", actor_type.value)

    if client_host is not None:
        sentry_sdk.set_tag("client_host", client_host)
        sentry_sdk.set_attribute("client_host", client_host)

    if user_agent is not None:
        sentry_sdk.set_attribute(ATTRIBUTE.USER_AGENT_ORIGINAL, user_agent)


def _record_attribution_span(
    request: Request,
    client_kind: ClientKind,
    actor_type: ActorType,
    client_host: str | None,
    user_agent: str | None,
) -> None:
    """Emit a span pairing the route served with the caller that asked for it.

    Scoped to the dispatch, unlike the isolation-scoped attributes above, so an
    endpoint reached in-process through `sentry.api.client.ApiClient` reports the
    route it served rather than its caller's.
    """
    route = get_transaction_name_from_request(request)

    # A token's stored (untranslated) scopes. Not every `request.auth` is a token:
    # HMAC signature authentication sets it to a string, and the internal API client
    # can pass a raw token model.
    get_token_scopes = getattr(request.auth, "get_stored_scopes", None) or getattr(
        request.auth, "get_scopes", None
    )
    token_scopes = sorted(get_token_scopes()) if get_token_scopes else None

    with traces.start_span(
        name=route,
        attributes=(
            {
                "sentry.op": ATTRIBUTION_SPAN_OP,
                ATTRIBUTE.HTTP_ROUTE: route,
                "client_kind": client_kind.value,
                "actor_type": actor_type.value,
            }
        ),
    ) as span:
        if client_host is not None:
            span.set_attribute("client_host", client_host)
        if user_agent is not None:
            span.set_attribute(ATTRIBUTE.USER_AGENT_ORIGINAL, user_agent)
        # Shows which scopes callers hold on each route, to plan moving endpoints off
        # deprecated scopes. Session requests have no token, so they omit it. Keep "token"
        # and "auth" out of the name: data scrubbing drops attributes whose key has them.
        if token_scopes is not None:
            span.set_attribute("permission_scopes", token_scopes)

    # Without a token, fall back to the access resolved for the request.
    scopes = token_scopes if token_scopes is not None else request.access.scopes
    tags = {ATTRIBUTE.HTTP_ROUTE: route, "client_kind": client_kind.value}
    if has_deprecated_scopes(scopes):
        metrics.incr("api.has_deprecated_scopes", tags=tags)
    if has_granular_scopes(scopes):
        metrics.incr("api.has_granular_scopes", tags=tags)


def get_user_agent(request: Request) -> str | None:
    """The raw user agent the caller sent, or None when it sent none.

    Recorded alongside `client_kind` so a bucket can be explained without guessing:
    `unknown` and `script` are only actionable next to the string that produced them.
    Attacker-controlled, like every user agent here -- read it as a hint, not a fact.
    """
    return request.META.get("HTTP_USER_AGENT") or None


def get_client_host(request: Request) -> str | None:
    """The agent host behind an MCP call (`claude-code`, `cursor`, ...), when it declares one.

    Declared rather than derived, so untrusted -- see the doc's trust column. Only the
    first-party MCP server sends it; every other caller yields None.
    """
    return get_mcp_client_family(request)
