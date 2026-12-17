from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from sentry.models.options.organization_option import OrganizationOption
from sentry.models.options.project_option import ProjectOption

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project

# Organization and project option holding a SlackDefaultChannel.
SLACK_DEFAULT_CHANNEL_OPTION = "sentry:slack_default_channel"


class SlackDefaultChannel(TypedDict):
    integration_id: int
    channel_id: str
    # Shown in the UI, so it doesn't need a call to Slack.
    channel_name: str


def get_slack_default_channel(
    *, organization: Organization, project: Project | None = None
) -> SlackDefaultChannel | None:
    """The project's default Slack channel, falling back to the organization's."""
    if project is not None and (channel := project.get_option(SLACK_DEFAULT_CHANNEL_OPTION)):
        return channel
    return organization.get_option(SLACK_DEFAULT_CHANNEL_OPTION)


def clear_slack_default_channels(*, organization_id: int, integration_id: int) -> None:
    """Unsets every organization and project default Slack channel that uses the integration."""
    options: list[OrganizationOption | ProjectOption] = [
        *OrganizationOption.objects.filter(
            organization_id=organization_id, key=SLACK_DEFAULT_CHANNEL_OPTION
        ),
        *ProjectOption.objects.filter(
            project__organization_id=organization_id, key=SLACK_DEFAULT_CHANNEL_OPTION
        ),
    ]
    for option in options:
        if (option.value or {}).get("integration_id") == integration_id:
            # Deleting each row sends post_delete, which evicts the cached options.
            option.delete()
