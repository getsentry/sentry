from typing import Any

from sentry.notifications.platform.templates.notebook import (
    NotebookMentioned,
    NotebookMentionedTemplate,
    NotebookParticipantAdded,
    NotebookParticipantAddedTemplate,
)
from sentry.notifications.platform.types import (
    MarkdownSection,
    NotificationRenderedAction,
    PlainTextBlock,
)
from sentry.testutils.cases import TestCase

URL = "https://example.sentry.io/inbox/notebook/1/"
SETTINGS_URL = "https://example.sentry.io/settings/account/notifications/inbox/"


def _mentioned(**kwargs: Any) -> NotebookMentioned:
    return NotebookMentioned(
        **{
            "organization_id": 1,
            "notebook_title": "Checkout latency spike",
            "url": URL,
            "settings_url": SETTINGS_URL,
            "comment_text": "take a look",
            **kwargs,
        }
    )


class NotebookMentionedTemplateTest(TestCase):
    def test_user_mention_quotes_comment(self) -> None:
        rendered = NotebookMentionedTemplate().render(
            _mentioned(actor_name="Jane Doe", comment_text="first line\n\nsecond line")
        )

        assert rendered.subject_text == "Jane Doe mentioned you in Checkout latency spike"
        assert rendered.email_subject == "Investigation: Checkout latency spike"
        assert rendered.body[1] == MarkdownSection(
            blocks=[PlainTextBlock(text="> first line\n>\n> second line")]
        )
        assert rendered.actions == [NotificationRenderedAction(label="Reply in Sentry", link=URL)]

    def test_team_mention_without_author(self) -> None:
        rendered = NotebookMentionedTemplate().render(_mentioned(team_mention=True))

        assert rendered.subject_text == "Someone mentioned your team in Checkout latency spike"

    def test_long_comment_is_truncated(self) -> None:
        rendered = NotebookMentionedTemplate().render(_mentioned(comment_text="x" * 1000))

        quoted = rendered.body[1].blocks[0].text
        assert len(quoted) == len("> ") + 500
        assert quoted.endswith("…")


class NotebookParticipantAddedTemplateTest(TestCase):
    def test_render(self) -> None:
        rendered = NotebookParticipantAddedTemplate().render(
            NotebookParticipantAdded(
                organization_id=1,
                notebook_title="Checkout latency spike",
                url=URL,
                settings_url=SETTINGS_URL,
            )
        )

        assert rendered.subject_text == (
            "You've been added as a participant to Checkout latency spike"
        )
        assert rendered.actions == [NotificationRenderedAction(label="Open in Sentry", link=URL)]
        assert rendered.footer_text == f"Manage Preferences ({SETTINGS_URL})"
        # Matches the mention email's subject, so mail clients thread them together.
        assert rendered.email_subject == "Investigation: Checkout latency spike"
