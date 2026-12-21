from __future__ import annotations

import logging
from collections.abc import Mapping, MutableMapping
from typing import Any, TypedDict

from django.http.request import HttpRequest
from django.utils.translation import gettext_lazy as _
from rest_framework.fields import CharField

from sentry import features
from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.constants import ObjectStatus
from sentry.integrations.base import (
    FeatureDescription,
    IntegrationData,
    IntegrationFeatures,
    IntegrationInstallation,
    IntegrationMetadata,
    IntegrationProvider,
)
from sentry.integrations.cloudflare.client import (
    CLOUDFLARE_API_URL,
    normalize_account_id,
    validate_cloudflare_connection,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.organization import Organization
from sentry.organizations.services.organization import RpcOrganization
from sentry.pipeline.types import PipelineStepResult
from sentry.pipeline.views.base import ApiPipelineSteps
from sentry.seer.agent.monitoring_providers import (
    OrgMonitoringProvider,
    org_monitoring_provider_registry,
)
from sentry.seer.sentry_data_models import HeaderAuthConnectionData
from sentry.seer.utils import encrypt_access_token_for_seer
from sentry.shared_integrations.exceptions import IntegrationConfigurationError

logger = logging.getLogger(__name__)

metadata = IntegrationMetadata(
    description=(
        "Connect your Cloudflare account so Seer can read the logs, traces, errors and "
        "deployments of your Workers while investigating issues. The connection is read-only "
        "and shared with everyone in your organization."
    ),
    features=[
        FeatureDescription(
            "Give Seer access to Workers logs, traces, errors and deployments.",
            IntegrationFeatures.SEER_CONTEXT,
        ),
    ],
    author="The Sentry Team",
    noun=_("Account"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=Cloudflare%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/cloudflare",
    aspects={},
)


class CloudflareCredentials(TypedDict):
    account_id: str
    token: str


class CloudflareCredentialsSerializer(CamelSnakeSerializer[CloudflareCredentials]):
    account_id = CharField(required=True, max_length=64)
    token = CharField(required=True, max_length=255)


class CloudflareCredentialsApiStep:
    step_name = "cloudflare_credentials"

    def get_step_data(self, pipeline: IntegrationPipeline, request: HttpRequest) -> dict[str, Any]:
        return {}

    def get_serializer_cls(self) -> type[CloudflareCredentialsSerializer]:
        return CloudflareCredentialsSerializer

    def handle_post(
        self,
        validated_data: CloudflareCredentials,
        pipeline: IntegrationPipeline,
        request: HttpRequest,
    ) -> PipelineStepResult:
        # Validate before advancing so connection errors leave this step available for retries.
        try:
            account_id = normalize_account_id(validated_data["account_id"])
            validate_cloudflare_connection(account_id, validated_data["token"])
        except IntegrationConfigurationError as e:
            return PipelineStepResult.error(str(e))

        pipeline.bind_state("config", {**validated_data, "account_id": account_id})
        return PipelineStepResult.advance()


def _display_name(account_id: str) -> str:
    return f"Cloudflare ({account_id})"


class CloudflareIntegration(IntegrationInstallation):
    """The account ID is in the org integration's config, which the API returns to the settings
    page. The token is in the integration's metadata, which it doesn't return."""

    def get_client(self) -> Any:
        raise NotImplementedError

    def get_organization_config(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "account_id",
                "type": "string",
                "label": _("Account ID"),
                "help": _("The ID of the Cloudflare account Seer can read."),
                "required": True,
            },
            {
                "name": "token",
                "type": "secret",
                "label": _("Account API Token"),
                "help": _("Leave blank to keep the current token."),
                "required": False,
                "formatMessageValue": False,
            },
        ]

    def update_organization_config(self, data: MutableMapping[str, Any]) -> None:
        """Save account ID/token edits, or re-test the connection when nothing changed.

        Raises if the connection check fails, even when nothing changed.
        """
        config = self.org_integration.config
        stored_token = (self.model.metadata or {}).get("token")
        if not config.get("account_id") or not stored_token:
            raise IntegrationConfigurationError("Cloudflare integration is not configured.")

        account_id = normalize_account_id(str(data.get("account_id") or config["account_id"]))
        token = str(data.get("token") or "").strip() or stored_token
        validate_cloudflare_connection(account_id, token)

        integration_service.update_integration(
            integration_id=self.model.id,
            name=_display_name(account_id),
            metadata={"token": token},
        )
        self.model.name = _display_name(account_id)
        self.model.metadata = {"token": token}
        integration_service.update_organization_integration(
            org_integration_id=self.org_integration.id, config={"account_id": account_id}
        )

    def uninstall(self) -> None:
        # Uninstalling deletes only the org integration, so the token must be removed here. It
        # stays valid at Cloudflare: this token has no permission to revoke itself.
        integration_service.update_integration(integration_id=self.model.id, metadata={})


class CloudflareIntegrationProvider(IntegrationProvider):
    key = IntegrationProviderSlug.CLOUDFLARE.value
    name = "Cloudflare for Seer"
    metadata = metadata
    integration_cls = CloudflareIntegration
    features = frozenset([IntegrationFeatures.SEER_CONTEXT])
    requires_feature_flag = True
    allow_multiple = False

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline]:
        return [CloudflareCredentialsApiStep()]

    def build_integration(self, state: Mapping[str, Any]) -> IntegrationData:
        config = state.get("config")
        if not config:
            raise IntegrationConfigurationError("Missing configuration data")

        account_id = normalize_account_id(config["account_id"])
        assert self.pipeline.organization is not None
        return {
            # Not the Cloudflare account ID: two Sentry organizations that connect the same
            # account would then share one integration, and so one token.
            "external_id": str(self.pipeline.organization.id),
            "name": _display_name(account_id),
            "metadata": {"token": config["token"]},
            "post_install_data": {"config": {"account_id": account_id}},
        }

    def post_install(
        self,
        integration: Integration,
        organization: RpcOrganization,
        *,
        extra: dict[str, Any],
    ) -> None:
        org_integration = OrganizationIntegration.objects.get(
            organization_id=organization.id,
            integration_id=integration.id,
        )
        org_integration.update(config=extra["config"])


@org_monitoring_provider_registry.register(IntegrationProviderSlug.CLOUDFLARE.value)
class CloudflareOrgMonitoringProvider(OrgMonitoringProvider):
    """Surfaces the org-level Cloudflare integration to Seer as a shared monitoring connection."""

    provider_key = IntegrationProviderSlug.CLOUDFLARE.value

    def build_connection(self, organization: Organization) -> list[HeaderAuthConnectionData] | None:
        if not features.has("organizations:integrations-cloudflare", organization):
            return None
        ctx = integration_service.organization_context(
            organization_id=organization.id, provider=self.provider_key
        )
        integration = ctx.integration
        org_integration = ctx.organization_integration
        if (
            integration is None
            or org_integration is None
            or integration.status != ObjectStatus.ACTIVE
            or org_integration.status != ObjectStatus.ACTIVE
        ):
            return None

        token = (integration.metadata or {}).get("token")
        account_id = (org_integration.config or {}).get("account_id")
        if not (token and account_id):
            logger.error(
                "seer.monitoring_providers.cloudflare_integration_invalid",
                extra={
                    "organization_id": organization.id,
                    "integration_id": integration.id,
                },
            )
            return None

        encrypted_auth_header = encrypt_access_token_for_seer(f"Bearer {token}")
        if not encrypted_auth_header:
            return None

        return [
            self.header_auth_connection(
                url=CLOUDFLARE_API_URL,
                encrypted_auth_headers={"Authorization": encrypted_auth_header},
                integration_id=integration.id,
                auth_method="account_token",
                provider_organizations=[account_id],
            )
        ]
