"""Linking a Forge-installed Bitbucket workspace to a Sentry organization.

In the Forge app's settings page, a workspace admin chooses the Sentry organization to
connect, and gets a signed link naming the workspace's integration and that
organization. The link opens the install pipeline in the organization, which asks the
user to confirm the workspace and organization, then adds the organization to the
integration the Forge installation already created. The link only works in the
organization it names, and the user still needs permission to add integrations there.
"""

from __future__ import annotations

from typing import Any, TypedDict

from django.core.signing import BadSignature, SignatureExpired
from django.http.request import HttpRequest
from rest_framework import serializers
from rest_framework.fields import CharField

from sentry.api.serializers.rest_framework.base import CamelSnakeSerializer
from sentry.constants import ObjectStatus
from sentry.integrations.bitbucket.forge.configure_link_endpoint import FORGE_CONFIGURE_LINK_SALT
from sentry.integrations.bitbucket.forge.invocation import forge_installation_id
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.pipeline.types import PipelineStepResult
from sentry.utils.signing import unsign

# 24 hours to finish linking.
FORGE_LINK_EXPIRATION_TIME = 60 * 60 * 24
# Pipeline state marking a link from the Forge app, rather than a Connect install.
FORGE_LINK_STATE_KEY = "forge_link"
# Pipeline state holding the organization the link was made for.
FORGE_LINK_ORGANIZATION_STATE_KEY = "forge_link_organization_id"


class BitbucketForgeLinkParams(TypedDict, total=False):
    external_id: str
    metadata: dict[str, Any]
    forge_link: bool
    forge_link_organization_id: int


class BitbucketInitialDataSerializer(CamelSnakeSerializer[BitbucketForgeLinkParams]):
    """
    Initial pipeline data. A link from the Forge app carries `signed_params` naming the
    workspace's integration and the organization it was made for; a Connect install
    sends none.
    """

    signed_params = CharField(required=False)

    def validate(self, attrs: dict[str, Any]) -> BitbucketForgeLinkParams:
        if not attrs.get("signed_params"):
            return {}
        try:
            decoded = unsign(
                attrs["signed_params"],
                max_age=FORGE_LINK_EXPIRATION_TIME,
                salt=FORGE_CONFIGURE_LINK_SALT,
            )
        except SignatureExpired:
            raise serializers.ValidationError("Installation link expired")
        except BadSignature:
            raise serializers.ValidationError("Invalid installation link")

        external_id = decoded.get("external_id")
        organization_id = decoded.get("organization_id")
        if not isinstance(external_id, str) or not isinstance(organization_id, int):
            raise serializers.ValidationError("Invalid installation link")

        integration = integration_service.get_integration(
            provider=IntegrationProviderSlug.BITBUCKET.value,
            external_id=external_id,
            status=ObjectStatus.ACTIVE,
        )
        if integration is None or forge_installation_id(integration) is None:
            raise serializers.ValidationError("Invalid installation link")
        return {
            "external_id": integration.external_id,
            # Only what the confirm step shows. The integration already exists, so the
            # pipeline doesn't write metadata back.
            "metadata": {"domain_name": integration.metadata.get("domain_name", "")},
            "forge_link": True,
            "forge_link_organization_id": organization_id,
        }


class BitbucketForgeConfirmSerializer(CamelSnakeSerializer[dict[str, Any]]):
    state = CharField(required=True)


class BitbucketForgeConfirmInstallStep:
    """
    Asks the user to confirm the workspace and organization before linking them. A
    copied link could otherwise connect someone else's workspace to the user's org.
    The link names the organization the workspace admin chose, and only links that one.

    A workspace can be linked to several organizations, and an organization to several
    workspaces. Linking only adds the user's organization; it never removes another one.
    """

    step_name = "bitbucket_forge_confirm_install"

    def get_step_data(self, pipeline: IntegrationPipeline, request: HttpRequest) -> dict[str, Any]:
        metadata = pipeline.fetch_state("metadata") or {}
        return {
            "workspace": metadata.get("domain_name", ""),
            "organization": pipeline.organization.name if pipeline.organization else "",
            "state": pipeline.signature,
        }

    def get_serializer_cls(self) -> type:
        return BitbucketForgeConfirmSerializer

    def handle_post(
        self,
        validated_data: dict[str, str],
        pipeline: IntegrationPipeline,
        request: HttpRequest,
    ) -> PipelineStepResult:
        if validated_data["state"] != pipeline.signature:
            return PipelineStepResult.error("An error occurred while validating your request.")
        if not is_link_for_pipeline_organization(pipeline):
            return PipelineStepResult.error("This link is for a different Sentry organization.")
        # The app may have been uninstalled since the link was opened.
        if pipeline.organization is None or not _is_active_forge_integration(
            pipeline.fetch_state("external_id")
        ):
            return PipelineStepResult.error(
                "This installation no longer exists. Reinstall the app and try again."
            )
        return PipelineStepResult.advance()


def is_link_for_pipeline_organization(pipeline: IntegrationPipeline) -> bool:
    """Whether the pipeline runs in the organization the Forge link was made for."""
    organization_id = pipeline.fetch_state(FORGE_LINK_ORGANIZATION_STATE_KEY)
    return (
        pipeline.organization is not None
        and isinstance(organization_id, int)
        and pipeline.organization.id == organization_id
    )


def _is_active_forge_integration(external_id: str | None) -> bool:
    if external_id is None:
        return False
    integration = integration_service.get_integration(
        provider=IntegrationProviderSlug.BITBUCKET.value,
        external_id=external_id,
        status=ObjectStatus.ACTIVE,
    )
    return integration is not None and forge_installation_id(integration) is not None
