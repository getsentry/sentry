import re
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import meteorjson as orjson
import pytest
import responses
from slack_sdk.web import SlackResponse

from sentry.integrations.slack.message_builder.prompt import LINK_IDENTITY_MESSAGE
from sentry.integrations.slack.unfurl.types import Handler, make_type_coercer
from sentry.integrations.slack.utils.errors import TypedSlackApiError
from sentry.integrations.types import EventLifecycleOutcome
from sentry.testutils.asserts import assert_slo_metric_calls
from sentry.testutils.helpers.features import with_feature

from . import LINK_SHARED_EVENT, BaseEventTest, build_test_block


@patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
class LinkSharedEventTest(BaseEventTest):
    @pytest.fixture(autouse=True)
    def mock_chat_unfurlMessage(self) -> Iterator[None]:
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

    def issue_link_event(self) -> dict[str, Any]:
        group = self.create_group(project=self.project)
        url = f"http://testserver/organizations/{self.organization.slug}/issues/{group.id}/"
        return {**LINK_SHARED_EVENT, "links": [{"domain": "testserver", "url": url}]}

    def test_share_issue_link_unlinked_user(self, mock_record: MagicMock) -> None:
        with patch("slack_sdk.web.client.WebClient.chat_postEphemeral") as mock_post:
            resp = self.post_webhook(event_data=self.issue_link_event())

        assert resp.status_code == 200, resp.content
        assert not self.mock_unfurl.called
        assert mock_post.call_count == 1
        kwargs = mock_post.call_args[1]
        assert kwargs["channel"] == LINK_SHARED_EVENT["channel"]
        assert kwargs["user"] == LINK_SHARED_EVENT["user"]
        assert kwargs["text"] == LINK_IDENTITY_MESSAGE
        blocks = orjson.loads(kwargs["blocks"])
        assert blocks[0]["text"]["text"] == LINK_IDENTITY_MESSAGE
        assert [button["text"]["text"] for button in blocks[1]["elements"]] == ["Link", "Cancel"]

    @patch(
        "sentry.integrations.slack.unfurl.issues.SlackIssuesMessageBuilder.build",
        return_value={"blocks": []},
    )
    def test_share_issue_link_linked_user(
        self, mock_build: MagicMock, mock_record: MagicMock
    ) -> None:
        self.link_identity(slack_user_id=LINK_SHARED_EVENT["user"])
        event = self.issue_link_event()

        resp = self.post_webhook(event_data=event)

        assert resp.status_code == 200, resp.content
        assert self.mock_unfurl.call_args[1]["unfurls"] == {
            event["links"][0]["url"]: {"blocks": []}
        }

    @responses.activate
    @patch(
        "sentry.integrations.slack.webhooks.event.match_link",
        # match_link will be called twice, for each our links. Resolve into
        # two unique links and one duplicate.
        side_effect=[
            ("mock_link", {"arg1": "value1"}),
            ("mock_link", {"arg2": "value2"}),
            ("mock_link", {"arg1": "value1"}),
        ],
    )
    @patch(
        "sentry.integrations.slack.webhooks.event.link_handlers",
        {
            "mock_link": Handler(
                matcher=[re.compile(r"test")],
                arg_mapper=make_type_coercer({}),
                fn=Mock(return_value={"link1": "unfurl", "link2": "unfurl"}),
            )
        },
    )
    def test_share_links_sdk(self, mock_match_link: MagicMock, mock_record: MagicMock) -> None:
        resp = self.post_webhook(event_data=LINK_SHARED_EVENT)
        assert resp.status_code == 200, resp.content
        assert len(mock_match_link.mock_calls) == 3

        data = self.mock_unfurl.call_args[1]
        unfurls = data["unfurls"]

        # We only have two unfurls since one link was duplicated
        assert len(unfurls) == 2
        assert unfurls["link1"] == "unfurl"
        assert unfurls["link2"] == "unfurl"

    @patch(
        "sentry.integrations.slack.webhooks.event.match_link",
        # match_link will be called twice, for each our links. Resolve into
        # two unique links and one duplicate.
        side_effect=[
            ("mock_link", {"arg1": "value1"}),
            ("mock_link", {"arg2": "value2"}),
            ("mock_link", {"arg1": "value1"}),
        ],
    )
    @patch(
        "sentry.integrations.slack.webhooks.event.link_handlers",
        {
            "mock_link": Handler(
                matcher=[re.compile(r"test")],
                arg_mapper=make_type_coercer({}),
                fn=Mock(
                    return_value={
                        "link1": build_test_block(LINK_SHARED_EVENT["links"][0]["url"]),
                        "link2": build_test_block(LINK_SHARED_EVENT["links"][1]["url"]),
                    }
                ),
            )
        },
    )
    def test_share_links_block_kit_sdk(
        self, mock_match_link: MagicMock, mock_record: MagicMock
    ) -> None:
        resp = self.post_webhook(event_data=LINK_SHARED_EVENT)
        assert resp.status_code == 200, resp.content
        assert len(mock_match_link.mock_calls) == 3

        data = self.mock_unfurl.call_args[1]
        unfurls = data["unfurls"]

        # We only have two unfurls since one link was duplicated
        assert len(unfurls) == 2
        result1 = build_test_block(LINK_SHARED_EVENT["links"][0]["url"])
        del result1["text"]
        result2 = build_test_block(LINK_SHARED_EVENT["links"][1]["url"])
        del result2["text"]
        assert unfurls["link1"] == result1
        assert unfurls["link2"] == result2

        assert_slo_metric_calls(mock_record.mock_calls[-2:], EventLifecycleOutcome.SUCCESS)

    @patch(
        "sentry.integrations.slack.webhooks.event.match_link",
        # match_link will be called twice, for each our links. Resolve into
        # two unique links and one duplicate.
        side_effect=[
            ("mock_link", {"arg1": "value1"}),
            ("mock_link", {"arg2": "value2"}),
            ("mock_link", {"arg1": "value1"}),
        ],
    )
    @patch(
        "sentry.integrations.slack.webhooks.event.link_handlers",
        {
            "mock_link": Handler(
                matcher=[re.compile(r"test")],
                arg_mapper=make_type_coercer({}),
                fn=Mock(
                    return_value={
                        "link1": build_test_block(LINK_SHARED_EVENT["links"][0]["url"]),
                        "link2": build_test_block(LINK_SHARED_EVENT["links"][1]["url"]),
                    }
                ),
            )
        },
    )
    def test_share_links_failure(self, mock_match_link: MagicMock, mock_record: MagicMock) -> None:
        with patch("slack_sdk.web.client.WebClient.chat_unfurl") as custom_mock:
            # Your custom behavior
            custom_mock.side_effect = TypedSlackApiError(
                message="beep boop",
                response=SlackResponse(
                    client=None,
                    http_verb="POST",
                    api_url="https://slack.com/api/chat.unfurl",
                    req_args={},
                    data={"ok": False, "error": "invalid_blocks"},
                    headers={},
                    status_code=200,
                ),
            )
            resp = self.post_webhook(event_data=LINK_SHARED_EVENT)

        assert resp.status_code == 200, resp.content

        assert_slo_metric_calls(mock_record.mock_calls[-2:], EventLifecycleOutcome.FAILURE)

    def test_share_links_no_matches(self, mock_record: MagicMock) -> None:
        event_data = {**LINK_SHARED_EVENT}
        event_data["links"] = [{}]
        resp = self.post_webhook(event_data=event_data)
        assert resp.status_code == 200, resp.content

        assert_slo_metric_calls(mock_record.mock_calls[-2:], EventLifecycleOutcome.FAILURE)


@patch(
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
)
class WorkObjectLinkSharedEventTest(BaseEventTest):
    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.investigation = self.create_notebook(organization=self.organization, title="Spike")
        self.investigation_url = (
            f"http://testserver/organizations/{self.organization.slug}"
            f"/seer/investigations/{self.investigation.id}/"
        )

    def share(self, *urls: str) -> None:
        resp = self.post_webhook(
            event_data={
                **LINK_SHARED_EVENT,
                "links": [{"domain": "testserver", "url": url} for url in urls],
            }
        )
        assert resp.status_code == 200, resp.content

    @with_feature(
        ["organizations:investigations-first-class-slack", "organizations:investigations"]
    )
    def test_investigation_link(self, mock_unfurl: MagicMock) -> None:
        self.share(self.investigation_url, self.investigation_url)

        kwargs = mock_unfurl.call_args.kwargs
        assert kwargs["unfurls"] is None
        (entity,) = kwargs["metadata"].to_dict()["entities"]
        assert entity["app_unfurl_url"] == self.investigation_url
        assert entity["entity_type"] == "slack#/entities/incident"
        assert entity["entity_payload"]["attributes"]["title"] == {"text": "Spike"}

    @with_feature(
        ["organizations:investigations-first-class-slack", "organizations:investigations"]
    )
    def test_investigation_and_issue_links(self, mock_unfurl: MagicMock) -> None:
        # Issue links only unfurl for users who've linked their Slack identity.
        self.link_identity(slack_user_id=LINK_SHARED_EVENT["user"])
        group = self.create_group(project=self.project)
        issue_url = f"http://testserver/organizations/{self.organization.slug}/issues/{group.id}/"

        self.share(self.investigation_url, issue_url)

        kwargs = mock_unfurl.call_args.kwargs
        assert list(kwargs["unfurls"]) == [issue_url]
        assert [
            entity["app_unfurl_url"] for entity in kwargs["metadata"].to_dict()["entities"]
        ] == [self.investigation_url]

    @with_feature(
        ["organizations:investigations-first-class-slack", "organizations:investigations"]
    )
    def test_issue_link_for_other_cell_org_skipped(self, mock_unfurl: MagicMock) -> None:
        # The group id exists locally, but the link is for an org in another cell.
        group = self.create_group(project=self.project)
        issue_url = f"http://testserver/organizations/other-cell-org/issues/{group.id}/"

        self.share(self.investigation_url, issue_url)

        kwargs = mock_unfurl.call_args.kwargs
        assert kwargs["unfurls"] is None
        assert [
            entity["app_unfurl_url"] for entity in kwargs["metadata"].to_dict()["entities"]
        ] == [self.investigation_url]

    @with_feature(
        ["organizations:investigations-first-class-slack", "organizations:investigations"]
    )
    def test_rejected_work_object_keeps_issue_unfurls(self, mock_unfurl: MagicMock) -> None:
        # Issue links only unfurl for users who've linked their Slack identity.
        self.link_identity(slack_user_id=LINK_SHARED_EVENT["user"])
        group = self.create_group(project=self.project)
        issue_url = f"http://testserver/organizations/{self.organization.slug}/issues/{group.id}/"
        ok = mock_unfurl.return_value
        mock_unfurl.side_effect = [
            TypedSlackApiError(
                message="beep boop",
                response=SlackResponse(
                    client=None,
                    http_verb="POST",
                    api_url="https://slack.com/api/chat.unfurl",
                    req_args={},
                    data={"ok": False, "error": "invalid_metadata"},
                    headers={},
                    status_code=200,
                ),
            ),
            ok,
        ]

        self.share(self.investigation_url, issue_url)

        assert mock_unfurl.call_count == 2
        retry = mock_unfurl.call_args.kwargs
        assert list(retry["unfurls"]) == [issue_url]
        assert "metadata" not in retry

    @with_feature("organizations:investigations")
    def test_investigation_link_without_flag(self, mock_unfurl: MagicMock) -> None:
        self.share(self.investigation_url)

        assert not mock_unfurl.called
