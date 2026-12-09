"""Authentication and identity for calls from the Sentry for Bitbucket Forge app.

Forge calls Sentry's remote with a Forge Invocation Token (FIT) in the Authorization
header. Tokens are verified the same way as the Jira Forge app's, against the Bitbucket
app IDs we trust.

https://developer.atlassian.com/platform/forge/remote/essentials/
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from django.http import HttpRequest

from sentry import options
from sentry.integrations.atlassian_forge.invocation_token import (
    BITBUCKET_WORKSPACE_ARI_PREFIX,
    ForgeInvocation,
    authenticate_forge_invocation,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import RpcIntegration

# The manifest's `avi:bitbucket:push:repository` trigger. Only it may send pushes.
FORGE_PUSH_MODULE_KEY = "repository-push"
# The manifest's install and upgrade trigger and hourly scheduled trigger, which bring a
# fresh system token.
FORGE_INSTALLATION_TRIGGER_MODULE_KEY = "installation"
FORGE_TOKEN_REFRESH_MODULE_KEY = "token-refresh"
# The manifest's `preUninstall` module, which Forge calls as the app is uninstalled.
FORGE_PRE_UNINSTALL_MODULE_KEY = "pre-uninstall"
FORGE_INSTALLATION_MODULE_KEYS = frozenset(
    {
        FORGE_INSTALLATION_TRIGGER_MODULE_KEY,
        FORGE_TOKEN_REFRESH_MODULE_KEY,
        FORGE_PRE_UNINSTALL_MODULE_KEY,
    }
)
# The manifest's workspace settings page, which asks for the link to a Sentry org.
FORGE_SETTINGS_PAGE_MODULE_KEY = "sentry-settings"

# Where Forge sends a Bitbucket installation's API calls. The system and user tokens are
# only ever sent to one of these.
BITBUCKET_API_BASE_URL = "https://api.bitbucket.org"
ATLASSIAN_BITBUCKET_API_BASE_URL = "https://api.atlassian.com/ex/bitbucket/"


def authenticate_bitbucket_forge_request(
    request: HttpRequest, *, module_key: str | None = None
) -> ForgeInvocation:
    """Verifies a Forge Remote call from one of our Bitbucket Forge apps. Raises
    ForgeRequestError if it can't be trusted. Pass `module_key` for endpoints that only
    one manifest module may call.
    """
    return authenticate_forge_invocation(
        request, app_ids=options.get("bitbucket.forge.app-ids"), module_key=module_key
    )


def is_bitbucket_api_base_url(api_base_url: str) -> bool:
    """Whether a FIT's apiBaseUrl is Bitbucket's API, so tokens may be sent to it."""
    if api_base_url == BITBUCKET_API_BASE_URL:
        return True
    rest = api_base_url.removeprefix(ATLASSIAN_BITBUCKET_API_BASE_URL)
    return rest != api_base_url and bool(rest) and "/" not in rest and "?" not in rest


def installation_workspace_uuid(invocation: ForgeInvocation, body: Mapping[str, Any]) -> str | None:
    """The braced UUID of the workspace a Forge installation call was made for, or None.

    The signed context names it as the workspace's ARI,
    `ari:cloud:bitbucket::workspace/<uuid>`. Lifecycle events also carry that ARI as the
    body's `context`, which is the fallback for a call without a signed context. A body
    that disagrees with the signed context is rejected.
    """
    signed = braced_uuid(invocation.workspace_id) if invocation.workspace_id else None
    from_body = _body_workspace_uuid(body)
    if signed is not None and from_body not in (None, signed):
        return None
    return signed or from_body


def _body_workspace_uuid(body: Mapping[str, Any]) -> str | None:
    context = body.get("context")
    if isinstance(context, str) and context.startswith(BITBUCKET_WORKSPACE_ARI_PREFIX):
        return braced_uuid(context.removeprefix(BITBUCKET_WORKSPACE_ARI_PREFIX))
    return None


def forge_installation_id(integration: Integration | RpcIntegration) -> str | None:
    """The Forge installation that owns a Bitbucket integration, if it has one.

    Forge-backed integrations are keyed by their workspace UUID. Checking the
    installation as well stops another app installed on the same workspace, or a
    removed and reinstalled one, from acting for the integration.
    """
    forge = integration.metadata.get("forge")
    if not isinstance(forge, Mapping):
        return None
    installation_id = forge.get("installation_id")
    return installation_id if isinstance(installation_id, str) else None


def braced_uuid(value: object) -> str | None:
    """A Bitbucket UUID in the braced form Sentry stores, e.g. `{1b2c...}`, or None.

    Bitbucket writes workspace and repository UUIDs with braces, and Sentry stores them
    that way, so they're normalized in case a Forge payload leaves them off.
    """
    if not isinstance(value, str):
        return None
    try:
        return f"{{{UUID(value.strip().strip('{}'))}}}"
    except ValueError:
        return None


def push_workspace_uuid(event: Mapping[str, Any]) -> str | None:
    """The braced UUID of the workspace a Forge push event came from, or None."""
    workspace = event.get("workspace")
    return braced_uuid(workspace.get("uuid")) if isinstance(workspace, Mapping) else None
