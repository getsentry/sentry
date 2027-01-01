from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import router, transaction
from rest_framework import serializers

from sentry.api.serializers.models.organization import SlackDefaultChannelResponse
from sentry.integrations.services.integration import integration_service
from sentry.integrations.slack.utils.channel import (
    get_slack_entity_info,
    get_slack_entity_name,
    is_input_a_user_id,
)
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.options.project_option import ProjectOption
from sentry.shared_integrations.exceptions import IntegrationError

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project

SLACK_DEFAULT_CHANNEL_OPTION = "sentry:default_channel:slack"
# Default channels are only shown and editable with first-class Slack.
SLACK_DEFAULT_CHANNEL_FEATURE = "organizations:investigations-first-class-slack"


class SlackDefaultChannel(TypedDict):
    integration_id: int
    channel_id: str
    channel_name: str


class SlackDefaultChannelSerializer(serializers.Serializer):
    integrationId = serializers.IntegerField(help_text="ID of the Slack integration.")
    channelId = serializers.CharField(max_length=255, help_text="ID of the Slack channel.")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # Partial updates skip the required check on nested fields.
        missing = {
            field: "This field is required."
            for field in ("integrationId", "channelId")
            if field not in attrs
        }
        if missing:
            raise serializers.ValidationError(missing)
        return attrs


def get_default_channel(
    *, organization: Organization, project: Project | None = None
) -> SlackDefaultChannel | None:
    if project is not None and (channel := project.get_option(SLACK_DEFAULT_CHANNEL_OPTION)):
        return channel
    return organization.get_option(SLACK_DEFAULT_CHANNEL_OPTION)


def build_default_channel(
    *, organization_id: int, integration_id: int, channel_id: str, project_id: int | None = None
) -> SlackDefaultChannel:
    """
    Checks the channel belongs to an active Slack install of the organization and names it.
    Pass project_id when setting a project's channel, or None for the organization's.
    """
    active = integration_service.organization_context(
        organization_id=organization_id, integration_id=integration_id
    ).active()
    if active is None or active[0].provider not in (
        IntegrationProviderSlug.SLACK,
        IntegrationProviderSlug.SLACK_STAGING,
    ):
        raise serializers.ValidationError({"integrationId": "Slack integration not found."})
    # One workspace holds all of an organization's default channels, so the project fallback
    # always posts through the same install.
    other_defaults = ProjectOption.objects.filter(
        project__organization_id=organization_id, key=SLACK_DEFAULT_CHANNEL_OPTION
    )
    values = []
    if project_id is not None:
        other_defaults = other_defaults.exclude(project_id=project_id)
        values.append(
            OrganizationOption.objects.get_value(organization_id, SLACK_DEFAULT_CHANNEL_OPTION)
        )
    values += [option.value for option in other_defaults]
    if any(value and value.get("integration_id") != integration_id for value in values):
        raise serializers.ValidationError(
            {
                "integrationId": "Another Slack workspace has this organization's default "
                "channels. Remove them from that workspace before setting them here."
            }
        )
    if is_input_a_user_id(channel_id):
        raise serializers.ValidationError({"channelId": "Choose a channel, not a user."})
    try:
        channel_name = get_slack_entity_name(
            get_slack_entity_info(integration_id=integration_id, input_id=channel_id)
        )
    except DjangoValidationError as e:
        raise serializers.ValidationError({"channelId": e.messages[0]})
    except IntegrationError:
        raise serializers.ValidationError({"channelId": "Could not look up the Slack channel."})
    return {
        "integration_id": integration_id,
        "channel_id": channel_id,
        "channel_name": channel_name,
    }


def serialize_default_channel(
    channel: SlackDefaultChannel | None,
) -> SlackDefaultChannelResponse | None:
    if not channel:
        return None
    return {
        "integrationId": str(channel["integration_id"]),
        "channelId": channel["channel_id"],
        "channelName": channel["channel_name"],
    }


def clear_default_channels(*, organization_id: int, integration_id: int) -> None:
    # Lock the rows so a channel switched to another integration meanwhile isn't deleted.
    with transaction.atomic(router.db_for_write(ProjectOption)):
        options: list[OrganizationOption | ProjectOption] = [
            *OrganizationOption.objects.select_for_update().filter(
                organization_id=organization_id, key=SLACK_DEFAULT_CHANNEL_OPTION
            ),
            *ProjectOption.objects.select_for_update(of=("self",)).filter(
                project__organization_id=organization_id, key=SLACK_DEFAULT_CHANNEL_OPTION
            ),
        ]
        for option in options:
            if (option.value or {}).get("integration_id") == integration_id:
                option.delete()
