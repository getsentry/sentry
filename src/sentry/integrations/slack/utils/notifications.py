from __future__ import annotations

import logging
from dataclasses import dataclass

from slack_sdk.errors import SlackApiError, SlackRequestError
from slack_sdk.webhook import WebhookClient

from sentry.integrations.models.integration import Integration
from sentry.integrations.slack.sdk_client import SlackSdkClient

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, eq=True)
class SlackCommandResponse:
    command: str
    message: str
    log_key: str


def respond_to_slack_command(
    command_response: SlackCommandResponse,
    integration: Integration,
    slack_id: str,
    response_url: str | None,
    replace_original: bool = False,
) -> None:
    def log_msg(tag: str) -> str:
        return f"{command_response.log_key}.{tag}"

    if response_url:
        _logger.info(log_msg("respond-webhook"), extra={"response_url": response_url})
        try:
            webhook_client = WebhookClient(response_url)
            webhook_client.send(
                text=command_response.message,
                replace_original=replace_original,
                response_type="ephemeral",
            )
        except (SlackApiError, SlackRequestError) as e:
            _logger.info(log_msg("error"), extra={"error": str(e)})
    else:
        try:
            client = SlackSdkClient(integration_id=integration.id)
            client.chat_postMessage(
                text=command_response.message,
                channel=slack_id,
                replace_original=False,
                response_type="ephemeral",
            )
        except SlackApiError as e:
            _logger.info(log_msg("error"), extra={"error": str(e)})
