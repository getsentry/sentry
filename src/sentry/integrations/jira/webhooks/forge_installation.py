from __future__ import annotations

from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.integrations.atlassian_forge.installation import (
    encrypt_installation_payload,
    system_token_expiry,
)
from sentry.integrations.jira.forge.invocation_token import authenticate_forge_request
from sentry.integrations.jira.tasks import record_forge_uninstall, sync_forge_installation

from .base import JiraForgeWebhookBase

# The manifest's `preUninstall` module, which Forge calls as the app is uninstalled.
FORGE_PRE_UNINSTALL_MODULE_KEY = "pre-uninstall"


@control_silo_endpoint
class JiraForgeInstallationWebhook(JiraForgeWebhookBase):
    owner = ApiOwner.PROJECT_MANAGEMENT_INTEGRATIONS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    """
    Called by Forge's install and upgrade lifecycle events, including when a Connect
    install upgrades to Forge, and by the hourly scheduled trigger. Every call carries
    a fresh system token, which is the only way a Forge remote receives one.

    Also called by the `preUninstall` module as the app is uninstalled.
    """

    def post(self, request: Request, *args: object, **kwargs: object) -> Response:
        # The system token is sent to apiBaseUrl, which this checks is Atlassian's API for
        # a single Jira site.
        invocation, cloud_id = authenticate_forge_request(request)

        if invocation.module_key == FORGE_PRE_UNINSTALL_MODULE_KEY:
            record_forge_uninstall(cloud_id=cloud_id, installation_id=invocation.installation_id)
            return self.respond(status=202)

        system_token = request.headers.get("X-Forge-OAuth-System")
        if not system_token:
            return self.respond({"detail": "Missing Forge system token"}, status=400)
        key_id, encrypted_payload = encrypt_installation_payload(
            {
                "app_id": invocation.app_id,
                "installation_id": invocation.installation_id,
                "cloud_id": cloud_id,
                "api_base_url": invocation.api_base_url,
                "system_token": system_token,
                "system_token_expires_at": system_token_expiry(),
            }
        )
        sync_forge_installation.delay(key_id=key_id, encrypted_payload=encrypted_payload)
        return self.respond(status=202)
