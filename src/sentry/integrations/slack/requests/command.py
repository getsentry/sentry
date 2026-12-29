from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs

from rest_framework import status

from sentry.integrations.slack.requests.base import SlackDMRequest, SlackRequestError
from sentry.integrations.slack.requests.event import (
    SeerResolutionResult,
    resolve_seer_organization,
)


class SlackCommandRequest(SlackDMRequest):
    """
    A Command request sent from Slack.

    Slack sends the command payload as `application/x-www-form-urlencoded`
    instead of JSON. This is slightly annoying because the values in the key-
    value pairs are all automatically wrapped in arrays.
    """

    @property
    def dm_data(self) -> Mapping[str, Any]:
        return self.data

    def _validate_data(self) -> None:
        try:
            qs_data = parse_qs(self.request.body.decode("utf-8"), strict_parsing=True)
        except ValueError:
            raise SlackRequestError(status=status.HTTP_400_BAD_REQUEST)

        # Flatten the values.
        self._data = {key: value_array[0] for key, value_array in qs_data.items()}

        if not self._data.get("team_id"):
            raise SlackRequestError(status=status.HTTP_400_BAD_REQUEST)

    def validate_integration(self) -> None:
        super().validate_integration()
        self._validate_identity()

    def resolve_seer_organization(self) -> SeerResolutionResult:
        """The organization a Seer conversation this user starts in Slack runs in, when nothing in
        the thread names one."""
        return resolve_seer_organization(
            integration=self.integration,
            slack_user_id=self.user_id or "",
            channel_id=self.channel_id or "",
            # Without a thread, we skip reading its history.
            thread_ts="",
            message_ts="",
            event_type="slash_command",
            message_text="",
        )
