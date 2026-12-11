"""Linking a Forge-installed Bitbucket workspace to a Sentry organization.

The Forge app's settings page gives a workspace admin a signed link naming the
workspace's integration. The link opens the install pipeline, which asks the user to
confirm the workspace and organization, then adds the organization to the integration
the Forge installation already created.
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


class BitbucketForgeLinkParams(TypedDict, total=False):
    external_id: str
    metadata: dict[str, Any]
    forge_link: bool


class BitbucketInitialDataSerializer(CamelSnakeSerializer[BitbucketForgeLinkParams]):
    """
    Initial pipeline data. A link from the Forge app carries `signed_params` naming the
    workspace's integration; a Connect install sends none.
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

        integration = integration_service.get_integration(
            provider=IntegrationProviderSlug.BITBUCKET.value,
            external_id=decoded["external_id"],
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
        }


class BitbucketForgeConfirmSerializer(CamelSnakeSerializer[dict[str, Any]]):
    state = CharField(required=True)


class BitbucketForgeConfirmInstallStep:
    """
    Asks the user to confirm the workspace and organization before linking them. A
    copied link could otherwise connect someone else's workspace to the user's org.

    A workspace is linked to one organization. The link can't move it to another one, so
    whoever gets hold of a link can't take over a workspace that's already connected.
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
        if pipeline.organization is None or _linked_to_other_organization(
            pipeline.fetch_state("external_id"), pipeline.organization.id
        ):
            return PipelineStepResult.error(
                "This Bitbucket workspace is already connected to another Sentry organization."
            )
        return PipelineStepResult.advance()


def _linked_to_other_organization(external_id: str | None, organization_id: int) -> bool:
    """Whether the workspace's integration belongs to an organization other than this one.
    A missing integration counts, so the link fails closed.
    """
    integration = integration_service.get_integration(
        provider=IntegrationProviderSlug.BITBUCKET.value,
        external_id=external_id,
        status=ObjectStatus.ACTIVE,
    )
    if integration is None:
        return True
    org_integrations = integration_service.get_organization_integrations(
        integration_id=integration.id
    )
    return any(
        oi.organization_id != organization_id
        and oi.status in (ObjectStatus.ACTIVE, ObjectStatus.DISABLED)
        for oi in org_integrations
    )
