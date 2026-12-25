from __future__ import annotations

import uuid
from collections.abc import Mapping, MutableMapping
from typing import Any

from django.http.request import HttpRequest
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from sentry import features
from sentry.auth.principal import require_user
from sentry.auth.superuser import superuser_has_permission
from sentry.integrations.base import (
    FeatureDescription,
    IntegrationData,
    IntegrationFeatures,
    IntegrationInstallation,
    IntegrationMetadata,
    IntegrationProvider,
)
from sentry.integrations.custom_mcp.client import (
    FLAG,
    encrypted_headers,
    installations,
    require_https,
    verify,
)
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.organization import Organization
from sentry.organizations.services.organization import organization_service
from sentry.pipeline.types import PipelineStepResult
from sentry.pipeline.views.base import ApiPipelineSteps
from sentry.seer.agent.monitoring_providers import (
    OrgMonitoringProvider,
    org_monitoring_provider_registry,
)
from sentry.seer.sentry_data_models import (
    CustomMcpConnectionData,
    RefreshMonitoringProviderTokenErrorResponse,
    RefreshMonitoringProviderTokenSuccessResponse,
)
from sentry.shared_integrations.exceptions import IntegrationConfigurationError


class Header(serializers.Serializer):
    key = serializers.RegexField(r"^[a-zA-Z0-9_-]+$", max_length=128)
    value = serializers.CharField(allow_blank=True, max_length=16384, trim_whitespace=False)


class Credentials(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=500, allow_blank=True, default="")
    url = serializers.CharField(max_length=2048)
    auth = serializers.ChoiceField(choices=["auto", "none", "bearer", "basic"], default="auto")
    integrationId = serializers.IntegerField(min_value=1, required=False)
    token = serializers.CharField(max_length=16384, allow_blank=True, default="")
    username = serializers.CharField(max_length=256, allow_blank=True, default="")
    password = serializers.CharField(
        max_length=4096, allow_blank=True, default="", trim_whitespace=False
    )
    headers = serializers.ListField(child=Header(), max_length=32, default=list)


def prepare(data: dict[str, Any], org_id: int, integration_id: int | None) -> dict[str, Any]:
    require_https(data["url"])
    if "?" in data["url"]:
        raise IntegrationConfigurationError("Use headers for credentials and remove the URL query.")
    old = {}
    external_id = uuid.uuid4().hex
    if data.pop("integrationId", integration_id) != integration_id:
        raise IntegrationConfigurationError(
            "The selected installation changed. Reopen the settings."
        )
    if integration_id is not None:
        installed = installations(org_id, integration_id)
        if not installed:
            raise IntegrationConfigurationError("This installation no longer exists.")
        external_id = installed[0].external_id
        config = installed[0].metadata
        if config.get("url") == data["url"]:
            old = config
        # Keep the Code Mode namespace stable even if the display name changes.
        data["initial_name"] = config.get("initial_name", installed[0].name)
    headers: dict[str, str] = {}
    for entry in data.pop("headers"):
        key = entry["key"].lower()
        value = entry["value"] or old.get("headers", {}).get(key)
        if not value or key in headers or (key == "authorization" and data["auth"] != "none"):
            raise IntegrationConfigurationError(
                "Use distinct headers with values. For an Authorization header select no authentication."
            )
        headers[key] = value
    if data["auth"] == old.get("auth"):
        data["token"] = data["token"] or old.get("token")
        if data["username"] == old.get("username"):
            data["password"] = data["password"] or old.get("password")
    if data["auth"] != "basic":
        data.pop("password")
        data.pop("username")
    elif not data["username"] or not data["password"]:
        raise IntegrationConfigurationError("Enter a username and password for this server.")
    if data["auth"] != "bearer":
        data.pop("token")
    elif not data["token"]:
        raise IntegrationConfigurationError("Enter a bearer token for this server.")
    return {**data, "external_id": external_id, "headers": headers, "revision": uuid.uuid4().hex}


class InitialData(serializers.Serializer):
    integrationId = serializers.IntegerField(required=False, min_value=1)


class CredentialsStep:
    step_name = "custom_mcp_credentials"

    def get_step_data(self, pipeline: IntegrationPipeline, request: HttpRequest) -> dict[str, Any]:
        if ident := pipeline.fetch_state("integrationId"):
            installed = installations(pipeline.organization.id, ident)
            if installed:
                installation = installed[0].get_installation(
                    organization_id=pipeline.organization.id
                )
                return {"initial": {**installation.get_config_data(), "integrationId": str(ident)}}
        return {}

    def get_serializer_cls(self) -> type:
        return Credentials

    def handle_post(
        self, validated_data: Any, pipeline: IntegrationPipeline, request: HttpRequest
    ) -> PipelineStepResult:
        try:
            if not features.has(FLAG, pipeline.organization, actor=request.user):
                return PipelineStepResult.error("Custom MCP servers are not enabled.")
            ctx = organization_service.get_organization_by_id(
                id=pipeline.organization.id, user_id=require_user(request).id
            )
            if not ctx or (
                (not ctx.member or "org:integrations" not in ctx.member.scopes)
                and not superuser_has_permission(request, ["org:integrations"])
            ):
                return PipelineStepResult.error("You need permission to manage integrations.")
            config = prepare(
                validated_data, pipeline.organization.id, pipeline.fetch_state("integrationId")
            )
            result = verify(config)
            if result.get("error") == "auth":
                raise IntegrationConfigurationError(
                    "Authentication failed. Check your credentials and try again."
                )
        except IntegrationConfigurationError as exc:
            return PipelineStepResult.error(str(exc))
        pipeline.bind_state("config", {**config, "toolCount": result["tool_count"]})
        return PipelineStepResult.advance()


class CustomMcpIntegration(IntegrationInstallation):
    def get_client(self) -> Any:
        raise NotImplementedError

    def get_organization_config(self) -> list[dict[str, Any]]:
        return [{"name": "url", "type": "string", "label": _("Server URL")}]

    def get_config_data(self) -> Mapping[str, Any]:
        config = self.model.metadata
        return {
            **{
                k: config[k]
                for k in ("name", "url", "description", "auth", "toolCount", "username")
                if k in config
            },
            "headerKeys": list(config.get("headers", {})),
        }

    def update_organization_config(self, data: MutableMapping[str, Any]) -> None:
        raise IntegrationConfigurationError("Edit and test this server in the installation dialog.")

    def uninstall(self) -> None:
        # Each installation owns its credentials, even if two URLs match.
        integration_service.update_integration(integration_id=self.model.id, metadata={})


class CustomMcpIntegrationProvider(IntegrationProvider):
    key = IntegrationProviderSlug.CUSTOM_MCP.value
    name = "Custom MCP Server for Seer"
    metadata = IntegrationMetadata(
        description="Connect a public Streamable HTTP MCP server to share its tools with Seer across your organization.",
        features=[
            FeatureDescription(
                "Give Seer access to the tools your server exposes.",
                IntegrationFeatures.SEER_CONTEXT,
            )
        ],
        author="The Sentry Team",
        noun=_("MCP Server"),
        issue_url="https://github.com/getsentry/sentry/issues/new",
        source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/custom_mcp",
        aspects={},
    )
    integration_cls = CustomMcpIntegration
    features = frozenset([IntegrationFeatures.SEER_CONTEXT])
    requires_feature_flag = True

    def get_initial_data_serializer_cls(self) -> type:
        return InitialData

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline]:
        return [CredentialsStep()]

    def build_integration(self, state: Mapping[str, Any]) -> IntegrationData:
        config = dict(state["config"])
        return {
            "external_id": config.pop("external_id"),
            "name": config["name"],
            "metadata": config,
        }


@org_monitoring_provider_registry.register(IntegrationProviderSlug.CUSTOM_MCP.value)
class CustomMcpOrgMonitoringProvider(OrgMonitoringProvider):
    provider_key = IntegrationProviderSlug.CUSTOM_MCP.value
    supports_refresh = True

    def refresh_credentials(
        self,
        organization_id: int,
        integration_id: int,
        *,
        request_data: Mapping[str, object] | None = None,
    ) -> (
        RefreshMonitoringProviderTokenSuccessResponse | RefreshMonitoringProviderTokenErrorResponse
    ):
        missing = RefreshMonitoringProviderTokenErrorResponse(error="integration_not_found")
        if not request_data:
            return missing
        revision = request_data.get("revision")
        url = request_data.get("url")
        if not isinstance(revision, str) or not revision or not isinstance(url, str):
            return missing
        try:
            organization = Organization.objects.get_from_cache(id=organization_id)
        except Organization.DoesNotExist:
            return missing
        if not features.has(FLAG, organization):
            return missing
        active = installations(organization_id, integration_id)
        if not active:
            return missing
        config = active[0].metadata
        if config.get("revision") != revision or config.get("url") != url:
            return missing
        try:
            headers = encrypted_headers(config)
        except IntegrationConfigurationError:
            return RefreshMonitoringProviderTokenErrorResponse(error="refresh_failed")
        return RefreshMonitoringProviderTokenSuccessResponse(
            encrypted_auth_headers=headers, expires=None
        )

    def build_connection(self, organization: Organization) -> list[CustomMcpConnectionData]:
        if not features.has(FLAG, organization):
            return []
        return [
            CustomMcpConnectionData(
                provider_key=self.provider_key,
                integration_id=integration.id,
                url=config["url"],
                auth_method=config["auth"],
                refreshable=False,
                custom_mcp={
                    "organization_id": organization.id,
                    "name": integration.name,
                    "initial_name": config.get("initial_name", integration.name),
                    "description": config["description"],
                    "revision": config["revision"],
                },
            )
            for integration in installations(organization.id)
            if (config := integration.metadata) and config.get("revision")
        ]
