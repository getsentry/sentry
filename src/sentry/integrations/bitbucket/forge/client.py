from __future__ import annotations

from typing import Any

from sentry.integrations.atlassian_forge.client import ForgeTokenClient


class BitbucketForgeClient(ForgeTokenClient):
    """
    Calls the Bitbucket API with a Forge OAuth token: the installation's system token, or
    the user token of a call from a Forge page.
    """

    integration_name = "bitbucket"

    def get_workspace(self, workspace_uuid: str) -> dict[str, Any]:
        return self.get(f"/2.0/workspaces/{workspace_uuid}")
