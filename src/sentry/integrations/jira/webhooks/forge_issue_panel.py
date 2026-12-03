from __future__ import annotations

from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import control_silo_endpoint
from sentry.constants import ObjectStatus
from sentry.integrations.jira.forge.invocation_token import authenticate_forge_request
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.issues.services.issue import issue_service
from sentry.ratelimits.config import RateLimitConfig
from sentry.types.cell import find_cells_for_orgs
from sentry.types.ratelimit import RateLimit, RateLimitCategory

from .base import JiraForgeWebhookBase

# The manifest's `jira:issuePanel` module. Only it renders on an issue, so only its
# invocations carry the issue in their signed context.
FORGE_ISSUE_PANEL_MODULE_KEY = "sentry-issue-panel"


@control_silo_endpoint
class JiraForgeIssuePanelWebhook(JiraForgeWebhookBase):
    """
    Called by the Forge Linked Issues panel for the Sentry issues linked to the Jira issue
    it's rendered on. The issue comes from the invocation token's signed context, never
    from the request, so a Jira user can only see what's linked to an issue they're viewing.
    """

    owner = ApiOwner.PROJECT_MANAGEMENT_INTEGRATIONS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    # Forge calls arrive from Atlassian's shared IPs, not each viewer's browser.
    rate_limits = RateLimitConfig(
        limit_overrides={
            "POST": {
                RateLimitCategory.IP: RateLimit(limit=100, window=1),
                RateLimitCategory.USER: RateLimit(limit=100, window=1),
                RateLimitCategory.ORGANIZATION: RateLimit(limit=100, window=1),
            },
        }
    )

    def post(self, request: Request, *args: object, **kwargs: object) -> Response:
        invocation, cloud_id = authenticate_forge_request(
            request, module_key=FORGE_ISSUE_PANEL_MODULE_KEY
        )
        if invocation.principal is None or invocation.issue_key is None:
            return self.respond({"detail": "Not called from the issue panel"}, status=403)

        integration = self.get_forge_integration(invocation, cloud_id)

        organization_ids = list(
            OrganizationIntegration.objects.filter(
                integration_id=integration.id, status=ObjectStatus.ACTIVE
            ).values_list("organization_id", flat=True)
        )
        groups = []
        for cell_name in find_cells_for_orgs(organization_ids):
            groups.extend(
                issue_service.get_external_issue_groups(
                    cell_name=cell_name,
                    external_issue_key=invocation.issue_key,
                    integration_id=integration.id,
                )
                or []
            )

        return self.respond(
            {
                "groups": [
                    {"title": g.title, "url": g.title_url, "linkDate": g.link_date.isoformat()}
                    for g in groups
                ]
            }
        )
