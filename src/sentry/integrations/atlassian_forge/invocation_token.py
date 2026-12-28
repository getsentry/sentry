"""Verification of Forge Invocation Tokens (FITs).

Every request a Forge app sends to a remote backend carries a FIT in its
`Authorization: Bearer` header: an RS256 JWT signed by Atlassian that names the
app, the installation and the site or workspace it was sent for. Every Forge app's
tokens are signed with the same keys, so Jira and Bitbucket verify them the same way.

https://developer.atlassian.com/platform/forge/remote/essentials/
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import meteorjson
from django.core.cache import cache
from django.http import HttpRequest
from jwt import ExpiredSignatureError, PyJWTError

from sentry.integrations.client import ApiClient
from sentry.utils import jwt

logger = logging.getLogger("sentry.integrations.atlassian_forge")

FORGE_INVOCATION_TOKEN_ISSUER = "forge/invocation-token"

# Atlassian signs the FITs of every Forge app with one shared key set, published as a
# JWKS. The key alone doesn't prove a token is for us; the audience check does.
_SIGNING_KEYS_CACHE_KEY = "atlassian-forge:signing-keys"
_SIGNING_KEYS_CACHE_SECONDS = 60 * 60
_SIGNING_KEYS_REFRESH_LOCK_KEY = "atlassian-forge:signing-keys:refreshed"
# Tokens name their key, so this stops tokens with made-up key ids from forcing a
# fetch on every request.
_SIGNING_KEYS_MIN_REFRESH_SECONDS = 60


class ForgeInvocationTokenError(Exception):
    pass


class ForgeSigningKeysUnavailableError(ForgeInvocationTokenError):
    """The token couldn't be checked, rather than being invalid."""


@dataclass(frozen=True)
class ForgeInvocation:
    """The verified claims of a FIT that we act on."""

    app_id: str
    # Stable across app upgrades, but changes if the app is uninstalled and reinstalled.
    installation_id: str
    # Where Atlassian API calls for this installation go, e.g.
    # `https://api.atlassian.com/ex/jira/<cloudId>`. Not the site URL. Check it before
    # sending a token there.
    api_base_url: str
    # The Atlassian site the call was made for. Not set on every invocation.
    cloud_id: str | None
    # PRODUCTION, STAGING or DEVELOPMENT; tells a dev install apart from the real app.
    environment_type: str | None
    # The manifest module that made the call, e.g. the event trigger or UI module key.
    module_key: str | None
    # The invoking user's account ID. Only present for calls from UI modules.
    principal: str | None
    # The issue a Jira issue module was rendered on, from the signed module context, so a
    # caller can only ask about the issue they're viewing.
    issue_key: str | None = None
    # The UUID of the Bitbucket workspace the call was made for, or else the one the app is
    # installed in. Not set for other Atlassian apps.
    workspace_id: str | None = None


class ForgeSigningKeysClient(ApiClient):
    integration_name = "atlassian_forge"
    base_url = "https://forge.cdn.prod.atlassian-dev.net"
    timeout = 5

    def get_jwks(self) -> Mapping[str, Any]:
        return self.get("/.well-known/jwks.json")


def _fetch_forge_signing_keys() -> dict[str, str]:
    """Fetch the Forge JWKS and return its RSA public keys (PEM) by key id."""
    keys: dict[str, str] = {}
    for jwk in ForgeSigningKeysClient().get_jwks().get("keys", []):
        if jwk.get("kty") == "RSA" and isinstance(jwk.get("kid"), str):
            keys[jwk["kid"]] = jwt.rsa_key_from_jwk(meteorjson.dumps(jwk).decode())
    return keys


def _get_forge_signing_key(kid: str) -> str:
    """Return the public key a FIT names in its header, from the cached Forge key set."""
    keys: dict[str, str] | None = cache.get(_SIGNING_KEYS_CACHE_KEY)
    # Atlassian rotates keys, so an unknown kid triggers a refresh, at most once a minute.
    if keys is None or (
        kid not in keys
        and cache.add(_SIGNING_KEYS_REFRESH_LOCK_KEY, True, _SIGNING_KEYS_MIN_REFRESH_SECONDS)
    ):
        try:
            keys = _fetch_forge_signing_keys()
        except Exception as e:
            logger.warning("atlassian_forge.signing_keys_fetch_failed", exc_info=True)
            raise ForgeSigningKeysUnavailableError("Unable to fetch Forge signing keys") from e
        cache.set(_SIGNING_KEYS_CACHE_KEY, keys, _SIGNING_KEYS_CACHE_SECONDS)

    key = keys.get(kid)
    if key is None:
        raise ForgeInvocationTokenError("Unknown signing key")
    return key


def verify_forge_invocation_token(token: str, *, app_ids: Sequence[str]) -> ForgeInvocation:
    """Verify a FIT and return its claims, or raise ForgeInvocationTokenError.

    `app_ids` are the Forge apps to trust. Tokens for any other app are rejected.
    """
    # 1. Read the unverified header and claims to decide whether to trust the token at all.
    try:
        header = jwt.peek_header(token)
        unverified = jwt.peek_claims(token)
    except PyJWTError as e:
        raise ForgeInvocationTokenError("Malformed token") from e

    if unverified.get("icLabel"):
        # Isolated Cloud tokens are signed by a different, per-tenant key set.
        raise ForgeInvocationTokenError("Isolated Cloud is not supported")

    # The audience is checked against our own list before trusting anything else.
    audience = unverified.get("aud")
    if not isinstance(audience, str) or audience not in app_ids:
        raise ForgeInvocationTokenError("Token is not for a trusted app")

    kid = header.get("kid")
    if not isinstance(kid, str):
        raise ForgeInvocationTokenError("Missing key id")

    # 2. Verify the signature with the Forge signing key the header names.
    try:
        claims = jwt.decode(
            token, _get_forge_signing_key(kid), audience=audience, algorithms=["RS256"]
        )
    except ExpiredSignatureError as e:
        raise ForgeInvocationTokenError("Token is expired") from e
    except PyJWTError as e:
        raise ForgeInvocationTokenError("Invalid token") from e

    # 3. Check the now-verified claims.
    if claims.get("iss") != FORGE_INVOCATION_TOKEN_ISSUER:
        raise ForgeInvocationTokenError("Invalid issuer")

    app = claims.get("app") or {}
    if app.get("id") != audience or not app.get("installationId") or not app.get("apiBaseUrl"):
        raise ForgeInvocationTokenError("Missing app claims")

    return ForgeInvocation(
        app_id=app["id"],
        installation_id=app["installationId"],
        api_base_url=app["apiBaseUrl"],
        cloud_id=(claims.get("context") or {}).get("cloudId"),
        environment_type=(app.get("environment") or {}).get("type"),
        module_key=(app.get("module") or {}).get("key"),
        principal=claims.get("principal"),
        issue_key=_issue_key(claims.get("context")),
        workspace_id=workspace_id_from_claims(claims),
    )


def _issue_key(context: object) -> str | None:
    extension = context.get("extension") if isinstance(context, Mapping) else None
    issue = extension.get("issue") if isinstance(extension, Mapping) else None
    key = issue.get("key") if isinstance(issue, Mapping) else None
    return key if isinstance(key, str) and key else None


BITBUCKET_WORKSPACE_ARI_PREFIX = "ari:cloud:bitbucket::workspace/"


def workspace_id_from_claims(claims: Mapping[str, Any]) -> str | None:
    """The UUID of the Bitbucket workspace a FIT's call was made for, or else the one the
    app is installed in. Only use it on claims that have been verified.
    """
    app = claims.get("app") or {}
    return _workspace_id(claims.get("context")) or _installation_workspace_id(
        app.get("installation")
    )


def _workspace_id(context: object) -> str | None:
    """The Bitbucket workspace UUID from a FIT's context or one of its installation's
    contexts, as `workspaceId` or the ARI `ari:cloud:bitbucket::workspace/<uuid>`.
    """
    if not isinstance(context, Mapping):
        return None
    workspace_id = context.get("workspaceId")
    if isinstance(workspace_id, str) and workspace_id:
        return workspace_id
    ari = context.get("id")
    if isinstance(ari, str) and ari.startswith(BITBUCKET_WORKSPACE_ARI_PREFIX):
        return ari.removeprefix(BITBUCKET_WORKSPACE_ARI_PREFIX) or None
    return None


def _installation_workspace_id(installation: object) -> str | None:
    """The workspace an app is installed in, from a FIT's `app.installation.contexts`.
    Unlike the top-level `context`, Forge also fills these in on backend calls such as
    triggers. None if they name several workspaces, as the call could be for any of them.
    """
    contexts = installation.get("contexts") if isinstance(installation, Mapping) else None
    if not isinstance(contexts, list):
        return None
    workspace_ids = {workspace_id for c in contexts if (workspace_id := _workspace_id(c))}
    return workspace_ids.pop() if len(workspace_ids) == 1 else None


def verify_forge_request(request: HttpRequest, *, app_ids: Sequence[str]) -> ForgeInvocation:
    """Verify the FIT in a request's `Authorization: Bearer` header."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ForgeInvocationTokenError("Missing Forge invocation token")
    return verify_forge_invocation_token(token, app_ids=app_ids)


class ForgeRequestError(Exception):
    """A Forge Remote call that failed authentication, with the response to send."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def authenticate_forge_invocation(
    request: HttpRequest, *, app_ids: Sequence[str], module_key: str | None = None
) -> ForgeInvocation:
    """
    Verifies a Forge Remote call from one of `app_ids` and returns its invocation. Raises
    ForgeRequestError, with the status to respond with, if it can't be trusted. Pass
    `module_key` for endpoints that only one manifest module may call.
    """
    try:
        invocation = verify_forge_request(request, app_ids=app_ids)
    except ForgeSigningKeysUnavailableError:
        raise ForgeRequestError(503, "Unable to verify Forge invocation token")
    except ForgeInvocationTokenError:
        raise ForgeRequestError(401, "Invalid Forge invocation token")
    if module_key is not None and invocation.module_key != module_key:
        raise ForgeRequestError(403, "Invalid Forge module")
    return invocation
