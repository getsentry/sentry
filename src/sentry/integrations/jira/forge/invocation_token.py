"""Jira-specific checks on Forge Invocation Tokens.

Verification itself is shared with other Atlassian products; see
`sentry.integrations.atlassian_forge.invocation_token`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from django.http import HttpRequest

from sentry import options
from sentry.integrations.atlassian_forge.invocation_token import (
    ForgeInvocation,
    ForgeRequestError,
    authenticate_forge_invocation,
)

JIRA_API_BASE_URL = "https://api.atlassian.com/ex/jira/"


def authenticate_forge_request(
    request: HttpRequest, *, module_key: str | None = None
) -> tuple[ForgeInvocation, str]:
    """
    Verifies a Forge Remote call from a Jira app and returns its invocation and the cloud
    ID of the Jira site it was made for. Raises ForgeRequestError if it can't be trusted.
    Pass `module_key` for endpoints that only one manifest module may call.
    """
    invocation = authenticate_forge_invocation(
        request, app_ids=options.get("jira.forge.app-ids"), module_key=module_key
    )
    cloud_id = jira_cloud_id(invocation)
    if cloud_id is None:
        raise ForgeRequestError(400, "Invalid Forge installation context")
    return invocation, cloud_id


def jira_cloud_id(invocation: ForgeInvocation) -> str | None:
    """The cloudId of the single Jira site a FIT was sent for, or None.

    Backend invocations such as lifecycle events and scheduled triggers can have an
    empty `context`, so the site comes from apiBaseUrl, which every FIT carries. A
    `context.cloudId` that disagrees with it is rejected.
    """
    return _cloud_id(invocation.api_base_url, invocation.cloud_id)


def jira_cloud_id_from_claims(claims: Mapping[str, Any]) -> str | None:
    """`jira_cloud_id` for the claims of a FIT that was already verified elsewhere."""
    api_base_url = (claims.get("app") or {}).get("apiBaseUrl")
    if not isinstance(api_base_url, str):
        return None
    return _cloud_id(api_base_url, (claims.get("context") or {}).get("cloudId"))


def _cloud_id(api_base_url: str, context_cloud_id: str | None) -> str | None:
    try:
        cloud_id = str(UUID(api_base_url.removeprefix(JIRA_API_BASE_URL)))
    except ValueError:
        return None
    if api_base_url != f"{JIRA_API_BASE_URL}{cloud_id}":
        return None
    if context_cloud_id not in (None, cloud_id):
        return None
    return cloud_id
