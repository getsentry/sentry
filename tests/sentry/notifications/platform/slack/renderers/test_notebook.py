from typing import Any
from unittest.mock import patch

from slack_sdk.models.metadata import EntityMetadata

from sentry.inbox.notebook import NOTEBOOK
from sentry.notifications.platform.slack.provider import SlackRenderable
from sentry.notifications.platform.slack.renderers.notebook import NotebookSlackRenderer
from sentry.notifications.platform.templates.notebook import (
    NotebookMentioned,
    NotebookMentionedTemplate,
    NotebookNotificationData,
    NotebookParticipantAdded,
    NotebookParticipantAddedTemplate,
)
from sentry.notifications.platform.threading import ThreadingService
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import NotificationProviderKey
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options

SLACK_USER_ID = "UXXXXXXXXX1"
PERMALINK = "https://example.slack.com/archives/CXXXXXXXXX3/p1712345678111111"
VISIBLE_URL = "sentry.notifications.platform.slack.renderers.notebook.get_visible_announcement_url"


class NotebookSlackRendererTest(TestCase):
    def setUp(self) -> None:
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXXXX",
            provider="slack_staging",
            metadata={"access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"},
        )
        self.notebook = self.create_notebook(
            organization=self.organization, title="Checkout is slow", summary="A slow query"
        )
        self.url = f"http://testserver/organizations/{self.organization.slug}/inbox/notebook/{self.notebook.id}/"
        self.enterContext(self.feature("organizations:investigations-first-class-slack"))

    def fields(self, **kwargs: Any) -> dict[str, Any]:
        return {
            "organization_id": self.organization.id,
            "notebook_id": self.notebook.id,
            "notebook_title": self.notebook.title,
            "url": self.url,
            "settings_url": "http://testserver/settings/account/notifications/inbox/",
            "slack_integration_id": self.integration.id,
            "slack_user_id": SLACK_USER_ID,
            **kwargs,
        }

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
        with patch(VISIBLE_URL, return_value=None):
            renderable = self.render(
                NotebookMentioned(
                    **self.fields(actor_name="Jane Doe", comment_text="is it <the> deploy?")
                )
            )

        assert self.text(renderable) == "*Jane Doe mentioned you:* “is it &lt;the&gt; deploy?”"
        assert renderable["text"] == "Jane Doe mentioned you in Checkout is slow"
        entities = renderable["metadata"].entities
        assert entities is not None
        (entity,) = entities
        assert isinstance(entity, EntityMetadata)
        assert entity.to_dict()["entity_payload"]["attributes"]["title"]["text"] == (
            "Checkout is slow"
        )
        # The card links to the inbox event, with tracking.
        assert entity.url.startswith(f"{self.url}?")
        assert "referrer=notebook-mentioned-slack" in entity.url

    def test_visible_channel_thread_is_linked_instead_of_the_card(self) -> None:
        with patch(VISIBLE_URL, return_value=PERMALINK):
            renderable = self.render(NotebookParticipantAdded(**self.fields()))

        assert self.text(renderable) == (
            f"*You've been added as a participant to an investigation.*\n<{PERMALINK}|\u200b>"
        )
        assert renderable["unfurl_links"] is True
        assert "metadata" not in renderable

    def test_later_message_in_the_thread_is_copy_and_link_only(self) -> None:
        thread_key = NOTEBOOK.get_thread_key(subject=self.notebook)
        ThreadingService.store_new_thread(
            threading_config={
                "key_type": thread_key.key_type,
                "key_data": thread_key.key_data,
                "provider_key": NotificationProviderKey.SLACK_STAGING,
                "target_id": SLACK_USER_ID,
                "thread_identifier": "1712346000.333333",
                "provider_data": None,
            },
            external_message_id="1712346000.333333",
        )

        with patch(VISIBLE_URL) as visible_url:
            renderable = self.render(
                NotebookMentioned(**self.fields(actor_name="Jane Doe", comment_text="take a look"))
            )

        visible_url.assert_not_called()
        text = self.text(renderable)
        assert text.startswith("*Jane Doe mentioned you:* “take a look” <http://testserver/")
        assert text.endswith("|Reply in Sentry>")
        assert "metadata" not in renderable

    def test_app_without_work_objects_links_the_investigation(self) -> None:
        with (
            patch(VISIBLE_URL, return_value=None),
            self.feature({"organizations:investigations-first-class-slack": False}),
        ):
            renderable = self.render(NotebookParticipantAdded(**self.fields()))

        text = self.text(renderable)
        assert text.startswith("*You've been added as a participant to an investigation.*\n<")
        assert text.endswith("|Checkout is slow>")
        assert "metadata" not in renderable

    def test_example_data_renders_without_an_investigation(self) -> None:
        data = NotebookMentionedTemplate.example_data

        renderable = self.render(data)

        assert self.text(renderable).startswith("*Jane Doe mentioned you:*")
        assert "metadata" not in renderable
