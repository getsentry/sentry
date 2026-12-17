from typing import Any

from slack_sdk.models.metadata import EventAndEntityMetadata

from sentry.notifications.platform.slack.provider import SlackRenderable
from sentry.notifications.platform.slack.renderers.notebook import NotebookSlackRenderer
from sentry.notifications.platform.templates.notebook import (
    NotebookMentioned,
    NotebookMentionedTemplate,
    NotebookNotificationData,
    NotebookParticipantAdded,
    NotebookParticipantAddedTemplate,
)
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import NotificationProviderKey
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options

URL = "http://testserver/organizations/baz/inbox/notebook/1/"
PERMALINK = "https://example.slack.com/archives/CXXXXXXXXX3/p1712345678111111"
WORK_OBJECT = {
    "entity_type": "slack#/entities/incident",
    "url": URL,
    "external_ref": {"id": "1:1"},
    "entity_payload": {"attributes": {"title": {"text": "Checkout is slow"}}},
}


def _fields(**kwargs: Any) -> dict[str, Any]:
    return {
        "organization_id": 1,
        "notebook_title": "Checkout is slow",
        "url": URL,
        "settings_url": "https://example.sentry.io/settings/account/notifications/inbox/",
        **kwargs,
    }


class NotebookSlackRendererTest(TestCase):
    def render(self, data: NotebookNotificationData) -> SlackRenderable:
        if isinstance(data, NotebookMentioned):
            rendered_template = NotebookMentionedTemplate().render(data)
        else:
            assert isinstance(data, NotebookParticipantAdded)
            rendered_template = NotebookParticipantAddedTemplate().render(data)
        return NotebookSlackRenderer.render(
            data=data,
            rendered_template=rendered_template,
            link_decorator=NotificationLinkDecorator(
                data=data, provider=NotificationProviderKey.SLACK
            ),
        )

    def text(self, renderable: SlackRenderable) -> str:
        (block,) = renderable["blocks"]
        return block.to_dict()["text"]["text"]

    @override_options({"notifications.tracking.sources": ["notebook-mentioned"]})
    def test_mention_quotes_the_comment_and_shows_the_card(self) -> None:
        renderable = self.render(
            NotebookMentioned(
                **_fields(
                    actor_name="Jane Doe",
                    comment_text="is it <the> deploy?",
                    slack_work_object=WORK_OBJECT,
                )
            )
        )

        assert self.text(renderable) == "*Jane Doe mentioned you:* “is it &lt;the&gt; deploy?”"
        assert renderable["text"] == "Jane Doe mentioned you in Checkout is slow"
        metadata = renderable["metadata"]
        assert isinstance(metadata, EventAndEntityMetadata)
        (entity,) = metadata.to_dict()["entities"]
        assert entity["entity_payload"] == WORK_OBJECT["entity_payload"]
        # The card links to the inbox event, with this notification's tracking.
        assert entity["url"].startswith(f"{URL}?")
        assert "referrer=notebook-mentioned-slack" in entity["url"]

    def test_visible_channel_announcement_is_previewed_without_its_link(self) -> None:
        renderable = self.render(
            NotebookParticipantAdded(**_fields(slack_announcement_url=PERMALINK))
        )

        assert self.text(renderable) == (
            f"*You've been added as a participant to an investigation.*\n<{PERMALINK}|​>"
        )
        assert renderable["unfurl_links"] is True
        assert "metadata" not in renderable

    def test_later_message_in_the_thread_is_copy_and_link_only(self) -> None:
        renderable = self.render(
            NotebookMentioned(
                **_fields(
                    actor_name="Jane Doe",
                    comment_text="take a look",
                    slack_in_thread=True,
                    slack_work_object=WORK_OBJECT,
                )
            )
        )

        text = self.text(renderable)
        assert text.startswith(f"*Jane Doe mentioned you:* “take a look” <{URL}")
        assert text.endswith("|Reply in Sentry>")
        assert "metadata" not in renderable

    def test_without_a_card_or_announcement_the_investigation_is_linked(self) -> None:
        renderable = self.render(NotebookParticipantAdded(**_fields()))

        text = self.text(renderable)
        assert text.startswith(f"*You've been added as a participant to an investigation.*\n<{URL}")
        assert text.endswith("|Checkout is slow>")
        assert "metadata" not in renderable
