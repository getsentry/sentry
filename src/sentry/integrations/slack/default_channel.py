from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from django.db import router, transaction

from sentry.models.options.organization_option import OrganizationOption
from sentry.models.options.project_option import ProjectOption

if TYPE_CHECKING:
    from sentry.models.organization import Organization
    from sentry.models.project import Project

SLACK_DEFAULT_CHANNEL_OPTION = "sentry:default_channel:slack"


class SlackDefaultChannel(TypedDict):
    integration_id: int
    channel_id: str
    channel_name: str


def get_default_channel(
    *, organization: Organization, project: Project | None = None
) -> SlackDefaultChannel | None:
    if project is not None and (channel := project.get_option(SLACK_DEFAULT_CHANNEL_OPTION)):
        return channel
    return organization.get_option(SLACK_DEFAULT_CHANNEL_OPTION)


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
