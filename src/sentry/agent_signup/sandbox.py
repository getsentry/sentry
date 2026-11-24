"""
Restrictions for unclaimed agent sandbox organizations.

POC shortcut: the sandbox marker is an organization option instead of an
Organization flag, so no migration on Organization is needed. Checks cover the
main API write paths and event-driven actions, not every side effect.
"""

from __future__ import annotations

from django.urls import resolve
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request

from sentry.models.options.organization_option import OrganizationOption

SANDBOX_OPTION = "sentry:agent_sandbox"

# Writes an agent may make inside its own sandbox. Everything else (member
# invites, alert rules and workflows, integrations, org settings, ...) is blocked
# until a human claims the organization.
SANDBOX_WRITE_ALLOWLIST = frozenset(
    {
        "sentry-api-0-agent-sandbox",
        "sentry-api-0-project-details",
        "sentry-api-0-organization-group-index",
        "sentry-api-0-organization-group-group-details",
    }
)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class SandboxRestricted(PermissionDenied):
    default_detail = (
        "This organization is an unclaimed agent sandbox. A human must claim it "
        "before this action is available."
    )
    default_code = "agent_sandbox_restricted"


def is_agent_sandbox(organization_id: int) -> bool:
    return bool(OrganizationOption.objects.get_value(organization_id, SANDBOX_OPTION, False))


def enforce_sandbox_api_restrictions(request: Request, organization_id: int) -> None:
    if request.method in SAFE_METHODS:
        return
    if not is_agent_sandbox(organization_id):
        return
    if resolve(request.path_info).url_name in SANDBOX_WRITE_ALLOWLIST:
        return
    raise SandboxRestricted()
