from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.types import IntegrationProviderSlug
from sentry.rules.actions import IntegrationEventAction
from sentry.rules.base import CallbackFuture
from sentry.services.eventstore.models import GroupEvent


class MsTeamsNotifyServiceAction(IntegrationEventAction):
    id = "sentry.integrations.msteams.notify_action.MsTeamsNotifyServiceAction"
    label = "Send a notification to the {team} Team to {channel}"
    prompt = "Send a Microsoft Teams notification"
    provider = IntegrationProviderSlug.MSTEAMS.value
    integration_key = "team"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.form_fields = {
            "team": {
                "type": "choice",
                "choices": [(i.id, i.name) for i in self.get_integrations()],
            },
            "channel": {"type": "string", "placeholder": "i.e. General, Jane Schmidt"},
        }

    def get_integrations(self) -> list[RpcIntegration]:
        # NOTE: We exclude installations of `tenant` type to NOT show up in the team choices dropdown in alert rule actions
        # as currently, there is no way to query the API for users or channels within a `tenant` to send alerts to.
        return [
            a for a in super().get_integrations() if a.metadata.get("installation_type") != "tenant"
        ]

    def after(
        self, event: GroupEvent, notification_uuid: str | None = None
    ) -> Generator[CallbackFuture]:
        # Microsoft Teams alerts are sent by
        # sentry.notifications.notification_action.platform_dispatch, not by this rule action.
        raise NotImplementedError

    def render_label(self) -> str:
        return self.label.format(
            team=self.get_integration_name(), channel=self.get_option("channel")
        )
