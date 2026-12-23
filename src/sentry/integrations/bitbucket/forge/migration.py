"""Moving Bitbucket workspaces from the Connect app to the Forge app.

A workspace that installs the Forge app gets a Forge integration keyed by its workspace
UUID. Its Connect integration is keyed by the Connect clientKey and records the same
UUID in its metadata, which is how the two are matched.
"""

from __future__ import annotations

from sentry.constants import ObjectStatus
from sentry.integrations.bitbucket.forge.invocation import braced_uuid
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug

PROVIDER = IntegrationProviderSlug.BITBUCKET.value


def is_linked_through_forge(workspace_uuid: object, organization_id: int) -> bool:
    """Whether the organization already has the workspace through the Forge app.

    Such an organization must not link the workspace through Connect as well, which
    would move it back. This holds after the Forge app is uninstalled too: the
    organization's link stays until it's removed.
    """
    external_id = braced_uuid(workspace_uuid)
    if external_id is None:
        return False
    integration = integration_service.get_integration(provider=PROVIDER, external_id=external_id)
    if integration is None:
        return False
    org_integration = integration_service.get_organization_integration(
        integration_id=integration.id, organization_id=organization_id
    )
    return org_integration is not None and org_integration.status in (
        ObjectStatus.ACTIVE,
        ObjectStatus.DISABLED,
    )
