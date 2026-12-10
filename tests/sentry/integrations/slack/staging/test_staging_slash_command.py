from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
from django.test import override_settings
from slack_sdk.web import SlackResponse

from sentry.integrations.models.integration import Integration
from sentry.integrations.slack.webhooks.command import (
    LINK_USER_FIRST_MESSAGE,
    SET_DEFAULT_ORG_MISSING_SLUG_MESSAGE,
)
from sentry.integrations.types import EventLifecycleOutcome
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_slo_metric
from sentry.testutils.helpers import get_response_text
from sentry.testutils.silo import assume_test_silo_mode
from sentry.users.models.identity import IdentityProvider
from tests.sentry.integrations.slack.webhooks.commands import SlackCommandsTest
from tests.sentry.integrations.slack.webhooks.events import BaseEventTest

SIGNING_SECRET = "staging-signing-secret"


def make_staging(integration: Integration, idp: IdentityProvider | None = None) -> None:
    with assume_test_silo_mode(SiloMode.CONTROL):
        Integration.objects.filter(id=integration.id).update(provider="slack_staging")
        if idp is not None:
            IdentityProvider.objects.filter(id=idp.id).update(type="slack_staging")


@override_settings(
    SENTRY_SLACK_SIGNING_SECRET=SIGNING_SECRET,
    SENTRY_SLACK_STAGING_SIGNING_SECRET=SIGNING_SECRET,
)
class SlackStagingCommandsTest(SlackCommandsTest):
    endpoint = "sentry-integration-slack-staging-commands"

    def setUp(self) -> None:
        super().setUp()
        make_staging(self.integration, self.idp)

    def test_help(self) -> None:
        text = get_response_text(self.send_slack_message("help"))
        assert "`/sentry-staging link team <organization_slug>`:" in text
        assert "`/sentry-staging help`:" in text
        assert "`/sentry " not in text

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_link_team_without_identity(self, mock_record: MagicMock) -> None:
        data = self.send_slack_message("link team")
        expected = LINK_USER_FIRST_MESSAGE.format(slash_command="/sentry-staging")
        text = get_response_text(data)
        assert expected in text
        assert "typing /sentry-staging link." in text
        assert_slo_metric(mock_record, EventLifecycleOutcome.HALTED)

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_set_org_without_slug(self, mock_record: MagicMock) -> None:
        self.link_user()
        data = self.send_slack_message("set org")
        expected = SET_DEFAULT_ORG_MISSING_SLUG_MESSAGE.format(slash_command="/sentry-staging")
        text = get_response_text(data)
        assert expected in text
        assert "`/sentry-staging set org <slug>`" in text
        assert_slo_metric(mock_record, EventLifecycleOutcome.HALTED)

    def test_unlink(self) -> None:
        self.link_user()
        text = get_response_text(self.send_slack_message("unlink"))
        assert "please use the /sentry-staging link command" in text


@override_settings(SENTRY_SLACK_STAGING_SIGNING_SECRET=SIGNING_SECRET)
class SlackStagingMessageIMTest(BaseEventTest):
    def setUp(self) -> None:
        super().setUp()
        make_staging(self.integration, self.idp)

    @pytest.fixture(autouse=True)
    def mock_chat_postMessage(self) -> Iterator[None]:
        with patch(
            "slack_sdk.web.client.WebClient.chat_postMessage",
            return_value=SlackResponse(
                client=None,
                http_verb="POST",
                api_url="https://slack.com/api/chat.postMessage",
                req_args={},
                data={"ok": True},
                headers={},
                status_code=200,
            ),
        ) as self.mock_post:
            yield

    @patch(
        "sentry.integrations.slack.requests.SlackRequest._check_signing_secret", return_value=True
    )
    def test_dm_help(self, mock_check_signing_secret: MagicMock) -> None:
        payload = {
            "team_id": self.integration.external_id,
            "api_app_id": "AXXXXXXXX1",
            "type": "event_callback",
            "authed_users": [],
            "event_id": "Ev08MFMKH6",
            "event_time": 123456789,
            "event": {
                "type": "message",
                "channel": "DOxxxxxx",
                "user": "Uxxxxxxx",
                "text": "help",
                "message_ts": "123456789.9875",
            },
        }
        resp = self.client.post("/extensions/slack-staging/event/", payload)
        assert resp.status_code == 200, resp.content

        blocks = orjson.dumps(self.mock_post.call_args[1]["blocks"]).decode()
        assert "`/sentry-staging help`" in blocks
        assert "`/sentry " not in blocks
