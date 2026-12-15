from __future__ import annotations

from typing import TYPE_CHECKING

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from sentry import analytics, features
from sentry.analytics.events.seer_scm_connect_events import SeerScmConnectRequestedEvent
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import cell_silo_endpoint
from sentry.api.bases.organization_request_change import OrganizationRequestChangeEndpoint
from sentry.auth.principal import acting_user_id, is_acting_user
from sentry.integrations.manager import default_manager as integrations
from sentry.notifications.notifications.organization_request.integration_request import (
    CATEGORY_PROVIDER_TYPE,
    REQUESTABLE_CATEGORIES,
    SCM_CATEGORY,
    IntegrationRequestNotification,
)
from sentry.notifications.utils.tasks import async_send_notification
from sentry.seer.agent.tools import get_repo_account_installation_url
from sentry.seer.seer_setup import get_supported_scm_providers
from sentry.sentry_apps.services.app import app_service

if TYPE_CHECKING:
    from django.utils.functional import _StrPromise

    from sentry.models.organization import Organization


def get_provider_name(provider_type: str, provider_slug: str) -> str | _StrPromise | None:
    """
    The things that users think of as "integrations" are actually three
    different things: integrations, plugins, and sentryapps. A user requesting
    than an integration be installed only actually knows the "provider" they
    want and not what type they want. This function looks up the display name
    for the integration they want installed.

    :param provider_type: One of: "first_party", "plugin", "sentry_app", or "category".
    :param provider_slug: The unique identifier for the provider, or for "category", an
                          integrations directory category such as "source code management".
    :return: The display name for the provider or None.
    """
    if provider_type == CATEGORY_PROVIDER_TYPE:
        return provider_slug if provider_slug in REQUESTABLE_CATEGORIES else None
    if provider_type == "first_party":
        if integrations.exists(provider_slug):
            return integrations.get(provider_slug).name
    elif provider_type == "sentry_app":
        sentry_app = app_service.get_sentry_app_by_slug(slug=provider_slug)
        if sentry_app:
            return sentry_app.name
    return None


REPO_NOT_IN_SENTRY = "repo_not_in_sentry"


def get_repo_access_url(organization: Organization, repo_name: str) -> str:
    installation_url = get_repo_account_installation_url(
        organization.id, repo_name, get_supported_scm_providers(organization)
    )
    return installation_url or str(
        organization.absolute_url(
            f"/settings/{organization.slug}/repos/", query="referrer=request_email"
        )
    )


class OrganizationIntegrationRequestSerializer(serializers.Serializer[dict[str, str | None]]):
    # allows null and blank since post() did, so no request that worked starts 400ing
    providerType = serializers.ChoiceField(
        choices=["first_party", "plugin", "sentry_app", CATEGORY_PROVIDER_TYPE],
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="The kind of provider that providerSlug names.",
    )
    providerSlug = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text=(
            "Unique string that identifies the integration, or with providerType category, an "
            "integrations directory category such as source code management. Leave it and "
            "providerType out to request any integration."
        ),
    )
    message = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text="Optional message from the requester to the owners.",
    )
    repoName = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text=(
            "Repo to connect source control for. Only used with the source code management "
            "category."
        ),
    )
    failureReason = serializers.ChoiceField(
        choices=[REPO_NOT_IN_SENTRY],
        required=False,
        allow_null=True,
        help_text=(
            "When a Seer chat's source control popup sends the request, why Seer couldn't open "
            "repoName. With repo_not_in_sentry, source control is connected, so the email asks "
            "for access to the repo instead of an integration."
        ),
    )
    seerInputId = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text=(
            "When a Seer chat's source control popup sends the request, the popup's id, for "
            "analytics."
        ),
    )


@cell_silo_endpoint
class OrganizationIntegrationRequestEndpoint(OrganizationRequestChangeEndpoint):
    owner = ApiOwner.INTEGRATION_PLATFORM
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    @extend_schema(request=OrganizationIntegrationRequestSerializer)
    def post(self, request: Request, organization: Organization) -> Response:
        """
        Email the organization owners asking them to install an integration.
        ````````````````````````````````````````````````````````````````````
        When a non-owner user views integrations in the integrations directory,
        they lack the ability to install them themselves. POSTing to this API
        alerts users with permission that there is demand for this integration.
        """

        requester = request.user
        if any(is_acting_user(requester, user.id) for user in organization.get_owners()):
            return Response({"detail": "User can install integration"}, status=200)

        serializer = OrganizationIntegrationRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        provider_type = serializer.validated_data.get("providerType")
        provider_slug = serializer.validated_data.get("providerSlug")
        message_option = serializer.validated_data.get("message") or ""
        repo_name = serializer.validated_data.get("repoName")
        seer_input_id = serializer.validated_data.get("seerInputId")
        failure_reason = serializer.validated_data.get("failureReason")

        provider_name = None
        if provider_slug is not None or provider_type is not None:
            provider_type = str(provider_type)
            provider_slug = str(provider_slug)
            provider_name = get_provider_name(provider_type, provider_slug)
            if not provider_name:
                return Response({"detail": f"Provider {provider_slug} not found"}, status=400)

        if (
            provider_type != CATEGORY_PROVIDER_TYPE
            or provider_slug != SCM_CATEGORY
            or not features.has(
                "organizations:ask-seer-scm-connect-prompt", organization, actor=request.user
            )
        ):
            repo_name = None
        elif not isinstance(repo_name, str):
            repo_name = ""

        repo_access_url = None
        if repo_name and failure_reason == REPO_NOT_IN_SENTRY:
            repo_access_url = get_repo_access_url(organization, repo_name)

        async_send_notification(
            IntegrationRequestNotification,
            organization,
            requester,
            provider_type,
            provider_slug,
            provider_name,
            message_option,
            **({"repo_name": repo_name} if repo_name is not None else {}),
            **({"repo_access_url": repo_access_url} if repo_access_url is not None else {}),
        )

        if seer_input_id:
            analytics.record(
                SeerScmConnectRequestedEvent(
                    organization_id=organization.id,
                    user_id=acting_user_id(requester),
                    input_id=seer_input_id,
                )
            )

        return Response(status=201)
