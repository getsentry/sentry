from __future__ import annotations

from collections.abc import Generator, Sequence
from typing import Any

from sentry.integrations.types import IntegrationProviderSlug
from sentry.rules.actions import IntegrationEventAction
from sentry.rules.base import CallbackFuture
from sentry.services.eventstore.models import GroupEvent


class SlackNotifyServiceAction(IntegrationEventAction):
    id = "sentry.integrations.slack.notify_action.SlackNotifyServiceAction"
    prompt = "Send a Slack notification"
    provider = IntegrationProviderSlug.SLACK.value
    integration_key = "workspace"
    label = "Send a notification to the {workspace} Slack workspace to {channel} (optionally, an ID: {channel_id}) and show tags {tags} and notes {notes} in notification"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.form_fields = {
            "workspace": {
                "type": "choice",
                "choices": [(i.id, i.name) for i in self.get_integrations()],
            },
            "channel": {"type": "string", "placeholder": "e.g., #critical, Jane Schmidt"},
            "channel_id": {"type": "string", "placeholder": "e.g., CA2FRA079 or UA1J9RTE1"},
            "tags": {"type": "string", "placeholder": "e.g., environment,user,my_tag"},
            "notes": {"type": "string", "placeholder": "e.g., @jane, @on-call-team"},
        }

    def after(
        self, event: GroupEvent, notification_uuid: str | None = None
    ) -> Generator[CallbackFuture]:
        # Slack alerts are sent by
        # sentry.notifications.notification_action.platform_dispatch, not by this rule action.
        raise NotImplementedError

    def render_label(self) -> str:
        tags = self.get_tags_list()
        channel = self.get_option("channel").lstrip("#")
        workspace = self.get_integration_name()
        notes = self.get_option("notes")

        label = f"Send a notification to the {workspace} Slack workspace to #{channel}"
        has_tags = True if tags and tags != [""] else False
        # by default we have a list of empty single quotes if no tags are entered

        if has_tags:
            formatted_tags = "[{}]".format(", ".join(tags))
            label += f" and show tags {formatted_tags}"

        if notes:
            if has_tags:
                label += f' and notes "{notes}"'
            else:
                label += f' and show notes "{notes}"'

        if notes or has_tags:
            label += " in notification"

        return label

    def get_tags_list(self) -> Sequence[str]:
        return [s.strip() for s in self.get_option("tags", "").split(",")]
