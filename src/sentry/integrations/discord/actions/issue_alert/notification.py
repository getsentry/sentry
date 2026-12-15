from collections.abc import Generator, Sequence
from typing import Any

from sentry.integrations.types import IntegrationProviderSlug
from sentry.rules.actions import IntegrationEventAction
from sentry.rules.base import CallbackFuture
from sentry.services.eventstore.models import GroupEvent


class DiscordNotifyServiceAction(IntegrationEventAction):
    id = "sentry.integrations.discord.notify_action.DiscordNotifyServiceAction"
    label = "Send a notification to the {server} Discord server in the channel with ID or URL: {channel_id} and show tags {tags} in the notification."
    prompt = "Send a Discord notification"
    provider = IntegrationProviderSlug.DISCORD.value
    integration_key = "server"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.form_fields = {
            "server": {
                "type": "choice",
                "choices": [(i.id, i.name) for i in self.get_integrations()],
            },
            "channel_id": {"type": "string", "placeholder": "paste channel ID or URL here"},
            "tags": {"type": "string", "placeholder": "e.g., environment,user,my_tag"},
        }

    def after(
        self, event: GroupEvent, notification_uuid: str | None = None
    ) -> Generator[CallbackFuture]:
        # Discord alerts are sent by
        # sentry.notifications.notification_action.platform_dispatch, not by this rule action.
        raise NotImplementedError

    def render_label(self) -> str:
        tags = self.get_tags_list()

        return self.label.format(
            server=self.get_integration_name(),
            channel_id=self.get_option("channel_id"),
            tags="[{}]".format(", ".join(tags)),
        )

    def get_tags_list(self) -> Sequence[str]:
        return [s.strip() for s in self.get_option("tags", "").split(",")]
