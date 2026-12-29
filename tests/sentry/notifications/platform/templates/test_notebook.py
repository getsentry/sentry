from typing import Any

from sentry.notifications.platform.templates.notebook import (
    NotebookMentioned,
    NotebookMentionedTemplate,
    NotebookParticipantAdded,
    NotebookParticipantAddedTemplate,
)
from sentry.notifications.platform.types import (
    BoldTextBlock,
    MarkdownSection,
    NotificationRenderedAction,
    NotificationRenderedImage,
    NotificationRenderedPush,
    ParagraphSection,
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
        assert rendered.body[0] == MarkdownSection(
            blocks=[PlainTextBlock(text="> first line\n>\n> second line")]
        )
        assert rendered.actions == [NotificationRenderedAction(label="Reply in Sentry", link=URL)]

    def test_team_mention_without_author(self) -> None:
        rendered = NotebookMentionedTemplate().render(_mentioned(team_mention=True))

        assert rendered.subject_text == "Someone mentioned your team in Checkout latency spike"

    def test_long_comment_is_cut_after_a_whole_word(self) -> None:
        # 166 copies of "lines " fill 996 characters, so 500 falls inside the 84th "lines".
        rendered = NotebookMentionedTemplate().render(_mentioned(comment_text="lines " * 166))

        quoted = rendered.body[0].blocks[0].text
        assert quoted == "> " + "lines " * 82 + "lines…"

    def test_long_comment_without_spaces_is_cut_at_the_limit(self) -> None:
        rendered = NotebookMentionedTemplate().render(_mentioned(comment_text="x" * 1000))

        assert rendered.body[0].blocks[0].text == "> " + "x" * 500 + "…"


class NotebookInvestigationTest(TestCase):
    def test_body_shows_the_investigation_after_the_comment(self) -> None:
        rendered = NotebookMentionedTemplate().render(
            _mentioned(
                summary="A slow query blocked checkout.",
                status="Complete",
                participants=["Jane Doe", "Alex Kim"],
                chart_url="https://example.com/chart.png",
                chart_alt_text="Checkout p95 latency",
            )
        )

        assert rendered.body[1:] == [
            ParagraphSection(blocks=[BoldTextBlock(text="Checkout latency spike")]),
            ParagraphSection(blocks=[PlainTextBlock(text="A slow query blocked checkout.")]),
            ParagraphSection(
                blocks=[BoldTextBlock(text="Status:"), PlainTextBlock(text="Complete")]
            ),
            ParagraphSection(
                blocks=[
                    BoldTextBlock(text="Participants:"),
                    PlainTextBlock(text="Jane Doe, Alex Kim"),
                ]
            ),
        ]
        assert rendered.chart == NotificationRenderedImage(
            url="https://example.com/chart.png", alt_text="Checkout p95 latency"
        )

    def test_missing_details_are_left_out(self) -> None:
        rendered = NotebookParticipantAddedTemplate().render(
            NotebookParticipantAdded(
                organization_id=1,
                notebook_title="Checkout latency spike",
                url=URL,
                settings_url=SETTINGS_URL,
            )
        )

        assert rendered.body == [
            ParagraphSection(blocks=[BoldTextBlock(text="Checkout latency spike")])
        ]
        assert rendered.chart is None

    def test_push_shows_the_comment(self) -> None:
        rendered = NotebookMentionedTemplate().render(
            _mentioned(actor_name="Jane Doe", comment_text="  take a look  ")
        )

        assert rendered.push == NotificationRenderedPush(
            title="Jane Doe mentioned you in Checkout latency spike",
            body="take a look",
            url=URL,
        )

    def test_push_with_enhanced_privacy_hides_the_investigation(self) -> None:
        rendered = NotebookMentionedTemplate().render(
            _mentioned(actor_name="Jane Doe", team_mention=True, enhanced_privacy=True)
        )

        assert rendered.push == NotificationRenderedPush(
            title="Jane Doe mentioned your team in an investigation",
            body="Details are hidden because your organization uses enhanced privacy.",
            url=URL,
        )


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

    def test_push_shows_the_summary(self) -> None:
        rendered = NotebookParticipantAddedTemplate().render(
            NotebookParticipantAdded(
                organization_id=1,
                notebook_title="Checkout latency spike",
                url=URL,
                settings_url=SETTINGS_URL,
                summary="A slow query blocked checkout.",
            )
        )

        assert rendered.push == NotificationRenderedPush(
            title="You've been added to Checkout latency spike",
            body="A slow query blocked checkout.",
            url=URL,
        )

    def test_push_with_enhanced_privacy_hides_the_investigation(self) -> None:
        rendered = NotebookParticipantAddedTemplate().render(
            NotebookParticipantAdded(
                organization_id=1,
                notebook_title="Checkout latency spike",
                url=URL,
                settings_url=SETTINGS_URL,
                summary="A slow query blocked checkout.",
                enhanced_privacy=True,
            )
        )

        assert rendered.push == NotificationRenderedPush(
            title="You've been added to an investigation",
            body="Details are hidden because your organization uses enhanced privacy.",
            url=URL,
        )
