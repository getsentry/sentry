import re
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qsl

import meteorjson as orjson
import pytest
import responses
from slack_sdk.web import SlackResponse

from sentry.integrations.slack.message_builder.prompt import LINK_IDENTITY_MESSAGE
from sentry.integrations.slack.unfurl.types import Handler, LinkType, make_type_coercer

from . import LINK_SHARED_EVENT, BaseEventTest

LINK_SHARED_EVENT_NO_CHANNEL_NAME: dict[str, Any] = {
    "type": "link_shared",
    "channel": "Cxxxxxx",
    "user": "Uxxxxxxx",
    "message_ts": "123456789.9875",
    "team_id": "TXXXXXXX1",
    "links": [
        {"domain": "example.com", "url": "http://testserver/organizations/test-org/issues/foo/"},
        {
            "domain": "example.com",
            "url": "http://testserver/organizations/test-org/issues/bar/baz/",
        },
        {
            "domain": "example.com",
            "url": "http://testserver/organizations/test-org/issues/bar/baz/",
        },
    ],
}


class DiscoverLinkSharedEvent(BaseEventTest):
    @pytest.fixture(autouse=True)
    def mock_chat_postEphemeral(self) -> Iterator[None]:
        with patch(
            "slack_sdk.web.client.WebClient.chat_postEphemeral",
            return_value=SlackResponse(
                client=None,
                http_verb="POST",
                api_url="https://slack.com/api/chat.postEphemeral",
                req_args={},
                data={"ok": True},
                headers={},
                status_code=200,
            ),
        ) as self.mock_post:
            yield

    @pytest.fixture(autouse=True)
    def mock_chat_unfurl(self) -> Iterator[None]:
        with patch(
            "slack_sdk.web.client.WebClient.chat_unfurl",
            return_value=SlackResponse(
                client=None,
                http_verb="POST",
                api_url="https://slack.com/api/chat.unfurl",
                req_args={},
                data={"ok": True},
                headers={},
                status_code=200,
            ),
        ) as self.mock_unfurl:
            yield

    @responses.activate
    @patch(
        "sentry.integrations.slack.webhooks.event.match_link",
        # match_link will be called twice, for each our links. Resolve into
        # two unique links and one duplicate.
        side_effect=[
            (LinkType.DISCOVER, {"arg1": "value1"}),
            (LinkType.DISCOVER, {"arg2": "value2"}),
            (LinkType.DISCOVER, {"arg1": "value1"}),
        ],
    )
    @patch("sentry.integrations.slack.requests.event.has_discover_links", return_value=True)
    @patch(
        "sentry.integrations.slack.webhooks.event.link_handlers",
        {
            LinkType.DISCOVER: Handler(
                matcher=[re.compile(r"test")],
                arg_mapper=make_type_coercer({}),
                fn=Mock(return_value={"link1": "unfurl", "link2": "unfurl"}),
            )
        },
    )
    def share_discover_links(self, mock_match_link: MagicMock, mock_: MagicMock) -> dict[str, Any]:
        responses.add(responses.POST, "https://slack.com/api/chat.postEphemeral", json={"ok": True})
        responses.add(responses.POST, "https://slack.com/api/chat.unfurl", json={"ok": True})

        resp = self.post_webhook(event_data=LINK_SHARED_EVENT)
        assert resp.status_code == 200, resp.content

        data = responses.calls[0].request.body
        return dict(parse_qsl(data))

    @patch(
        "sentry.integrations.slack.webhooks.event.match_link",
        # match_link will be called twice, for each our links. Resolve into
        # two unique links and one duplicate.
        side_effect=[
            (LinkType.DISCOVER, {"arg1": "value1"}),
            (LinkType.DISCOVER, {"arg2": "value2"}),
            (LinkType.DISCOVER, {"arg1": "value1"}),
        ],
    )
    @patch("sentry.integrations.slack.requests.event.has_discover_links", return_value=True)
    @patch(
        "sentry.integrations.slack.webhooks.event.link_handlers",
        {
            LinkType.DISCOVER: Handler(
                matcher=[re.compile(r"test")],
                arg_mapper=make_type_coercer({}),
                fn=Mock(return_value={"link1": "unfurl", "link2": "unfurl"}),
            )
        },
    )
    def share_discover_links_sdk(
        self, mock_match_link: MagicMock, mock_: MagicMock
    ) -> dict[str, Any]:
        resp = self.post_webhook(event_data=LINK_SHARED_EVENT)
        assert resp.status_code == 200, resp.content

        return self.mock_unfurl.call_args[1]

    @patch(
        "sentry.integrations.slack.webhooks.event.match_link",
        # match_link will be called twice, for each our links. Resolve into
        # two unique links and one duplicate.
        side_effect=[
            (LinkType.DISCOVER, {"arg1": "value1"}),
            (LinkType.DISCOVER, {"arg2": "value2"}),
            (LinkType.DISCOVER, {"arg1": "value1"}),
        ],
    )
    @patch("sentry.integrations.slack.requests.event.has_discover_links", return_value=True)
    @patch(
        "sentry.integrations.slack.webhooks.event.link_handlers",
        {
            LinkType.DISCOVER: Handler(
                matcher=[re.compile(r"test")],
                arg_mapper=make_type_coercer({}),
                fn=Mock(return_value={"link1": "unfurl", "link2": "unfurl"}),
            )
        },
    )
    def share_discover_links_ephermeral_sdk(
        self, mock_match_link: MagicMock, mock_: MagicMock
    ) -> dict[str, Any]:
        resp = self.post_webhook(event_data=LINK_SHARED_EVENT)
        assert resp.status_code == 200, resp.content

        return self.mock_post.call_args[1]

    def test_share_discover_links_unlinked_user_sdk(self) -> None:
        with self.feature("organizations:discover-basic"):
            data = self.share_discover_links_ephermeral_sdk()

        blocks = orjson.loads(data["blocks"])

        assert blocks[0]["type"] == "section"
        assert blocks[0]["text"]["text"] == LINK_IDENTITY_MESSAGE

        assert blocks[1]["type"] == "actions"
        assert len(blocks[1]["elements"]) == 2
        assert [button["text"]["text"] for button in blocks[1]["elements"]] == ["Link", "Cancel"]

    @patch(
        "sentry.integrations.slack.webhooks.event.match_link",
        return_value=(LinkType.DISCOVER, {"arg1": "value1"}),
    )
    @patch("sentry.integrations.slack.requests.event.has_discover_links", return_value=True)
    def test_share_discover_links_unlinked_user_composer(self, *mocks: MagicMock) -> None:
        with self.feature("organizations:discover-basic"):
            self.post_webhook(event_data={**LINK_SHARED_EVENT, "source": "composer"})

        # Composer previews can't take an ephemeral; we prompt once the message is posted.
        assert self.mock_post.call_count == 0

    @patch(
        "sentry.integrations.slack.webhooks.event.match_link",
        side_effect=[
            (LinkType.DISCOVER, {"arg1": "value1"}),
            (LinkType.METRIC_ALERT, {"alert_rule_id": 1}),
            (LinkType.DISCOVER, {"arg2": "value2"}),
        ],
    )
    @patch("sentry.integrations.slack.requests.event.has_discover_links", return_value=True)
    @patch(
        "sentry.integrations.slack.webhooks.event.link_handlers",
        {
            LinkType.METRIC_ALERT: Handler(
                [], make_type_coercer({}), Mock(return_value={"alert": "u"})
            )
        },
    )
    def test_share_mixed_links_unlinked_user(self, *mocks: MagicMock) -> None:
        with self.feature("organizations:discover-basic"):
            self.post_webhook(event_data=LINK_SHARED_EVENT)

        # One prompt for both discover links, and the metric alert link still unfurls.
        assert self.mock_post.call_count == 1
        assert self.mock_unfurl.call_args[1]["unfurls"] == {"alert": "u"}

    @responses.activate
    def test_share_discover_links_unlinked_user_no_channel(self) -> None:
        with self.feature("organizations:discover-basic"):
            responses.add(
                responses.POST, "https://slack.com/api/chat.postEphemeral", json={"ok": True}
            )
            responses.add(responses.POST, "https://slack.com/api/chat.unfurl", json={"ok": True})

            resp = self.post_webhook(event_data=LINK_SHARED_EVENT_NO_CHANNEL_NAME)
            assert resp.status_code == 200, resp.content
            assert len(responses.calls) == 0

    def test_share_discover_links_unlinked_user_no_channel_sdk(self) -> None:
        with self.feature("organizations:discover-basic"):
            resp = self.post_webhook(event_data=LINK_SHARED_EVENT_NO_CHANNEL_NAME)
            assert resp.status_code == 200, resp.content
            assert len(self.mock_post.mock_calls) == 0

    def test_share_discover_links_linked_user_sdk(self) -> None:
        self.link_identity(slack_user_id=LINK_SHARED_EVENT_NO_CHANNEL_NAME["user"])
        data = self.share_discover_links_sdk()

        unfurls = data["unfurls"]

        # We only have two unfurls since one link was duplicated
        assert len(unfurls) == 2
        assert unfurls["link1"] == "unfurl"
        assert unfurls["link2"] == "unfurl"
