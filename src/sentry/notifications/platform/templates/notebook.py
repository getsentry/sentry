"""
Notifications about notebooks (investigations).

The templates show the investigation in the platform's default layout, which email uses as
is. The notifier gathers everything they show, so rendering needs no lookups.
"""

from typing import Any

from sentry.notifications.platform.registry import template_registry
from sentry.notifications.platform.templates.activity.base import ENHANCED_PRIVACY_PUSH_BODY
from sentry.notifications.platform.types import (
    BoldTextBlock,
    LinkTextBlock,
    MarkdownSection,
    NotificationCategory,
    NotificationData,
    NotificationRenderedAction,
    NotificationRenderedImage,
    NotificationRenderedPush,
    NotificationRenderedTemplate,
    NotificationSection,
    NotificationSource,
    NotificationTemplate,
    NotificationTextBlock,
    ParagraphSection,
    PlainTextBlock,
)

OPEN_LABEL = "Open in Sentry"
REPLY_LABEL = "Reply in Sentry"
COMMENT_EXCERPT_LENGTH = 500
EXAMPLE_URL = "https://example.sentry.io/inbox/notebook/1/"
EXAMPLE_SETTINGS_URL = "https://example.sentry.io/settings/account/notifications/inbox/"


class NotebookNotificationData(NotificationData):
    notebook_title: str
    url: str
    """Where the notification's action links to."""
    settings_url: str
    """The notification settings that control this notification."""
    summary: str | None = None
    status: str | None = None
    participants: list[str] = []
    chart_url: str | None = None
    chart_alt_text: str | None = None
    """What the investigation's card shows, gathered when the notification is built."""
    enhanced_privacy: bool = False
    """Whether the organization hides details from notifications shown outside Sentry."""


class NotebookMentioned(NotebookNotificationData):
    source: NotificationSource = NotificationSource.NOTEBOOK_MENTIONED
    actor_name: str | None = None
    """The comment author, or None if they're gone."""
    team_mention: bool = False
    comment_text: str


class NotebookParticipantAdded(NotebookNotificationData):
    source: NotificationSource = NotificationSource.NOTEBOOK_PARTICIPANT_ADDED


def get_mention_lead(data: NotebookMentioned) -> str:
    """'Jane Doe mentioned you', without punctuation, so callers can add the comment."""
    actor = data.actor_name or "Someone"
    recipient = "your team" if data.team_mention else "you"
    return f"{actor} mentioned {recipient}"


def get_comment_excerpt(data: NotebookMentioned) -> str:
    """The comment, cut after the last whole word that fits in COMMENT_EXCERPT_LENGTH."""
    text = data.comment_text.strip()
    if len(text) <= COMMENT_EXCERPT_LENGTH:
        return text
    excerpt = text[:COMMENT_EXCERPT_LENGTH]
    if not text[COMMENT_EXCERPT_LENGTH].isspace():
        # The cut falls inside a word. A comment without spaces keeps the hard cut.
        excerpt = excerpt.rsplit(maxsplit=1)[0]
    return f"{excerpt.rstrip()}…"


def _quote(text: str) -> NotificationSection:
    # Quoting every line keeps the comment visually apart from the rest of the notification.
    quoted = "\n".join(f"> {line}" if line else ">" for line in text.splitlines())
    return MarkdownSection(blocks=[PlainTextBlock(text=quoted)])


def get_email_subject(data: NotebookNotificationData) -> str:
    """
    Every email about an investigation gets the same subject, because mail clients such as Gmail
    only thread emails whose subjects match. The body says what happened.
    """
    return f"Investigation: {data.notebook_title}"


def _build_footer(data: NotebookNotificationData) -> list[NotificationTextBlock]:
    return [LinkTextBlock(text="Manage Preferences", url=data.settings_url)]


def _build_investigation(data: NotebookNotificationData) -> list[NotificationSection]:
    """The investigation, as its card shows it: title, summary, status and participants."""
    sections: list[NotificationSection] = [
        ParagraphSection(blocks=[BoldTextBlock(text=data.notebook_title)])
    ]
    if data.summary:
        sections.append(ParagraphSection(blocks=[PlainTextBlock(text=data.summary)]))
    if data.status:
        sections.append(
            ParagraphSection(
                blocks=[BoldTextBlock(text="Status:"), PlainTextBlock(text=data.status)]
            )
        )
    if data.participants:
        sections.append(
            ParagraphSection(
                blocks=[
                    BoldTextBlock(text="Participants:"),
                    PlainTextBlock(text=", ".join(data.participants)),
                ]
            )
        )
    return sections


def _build_push(
    data: NotebookNotificationData, *, title: str, private_title: str, body: str
) -> NotificationRenderedPush:
    """
    Anyone nearby can read a push on the lock screen, so with enhanced privacy it leaves out the
    investigation's title and contents.
    """
    if data.enhanced_privacy:
        return NotificationRenderedPush(
            title=private_title, body=ENHANCED_PRIVACY_PUSH_BODY, url=data.url
        )
    return NotificationRenderedPush(title=title, body=body, url=data.url)


def _build_chart(data: NotebookNotificationData) -> NotificationRenderedImage | None:
    if not data.chart_url:
        return None
    return NotificationRenderedImage(url=data.chart_url, alt_text=data.chart_alt_text or "Chart")


EXAMPLE_INVESTIGATION: dict[str, Any] = {
    "organization_id": 1,
    "notebook_title": "Checkout latency spike",
    "url": EXAMPLE_URL,
    "settings_url": EXAMPLE_SETTINGS_URL,
    "summary": "Checkout p95 latency doubled after the 14:00 deploy.",
    "status": "Complete",
    "participants": ["Jane Doe", "Alex Kim"],
}


@template_registry.register(NotificationSource.NOTEBOOK_MENTIONED)
class NotebookMentionedTemplate(NotificationTemplate[NotebookMentioned]):
    category = NotificationCategory.NOTEBOOK
    example_data = NotebookMentioned(
        **EXAMPLE_INVESTIGATION,
        actor_name="Jane Doe",
        comment_text="Can you check whether the proxy timeout changed in yesterday's deploy?",
    )

    def render(self, data: NotebookMentioned) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=f"{get_mention_lead(data)} in {data.notebook_title}",
            body=[_quote(get_comment_excerpt(data)), *_build_investigation(data)],
            actions=[NotificationRenderedAction(label=REPLY_LABEL, link=data.url)],
            push=_build_push(
                data,
                title=f"{get_mention_lead(data)} in {data.notebook_title}",
                private_title=f"{get_mention_lead(data)} in an investigation",
                body=get_comment_excerpt(data),
            ),
            chart=_build_chart(data),
            footer=_build_footer(data),
            email_subject=get_email_subject(data),
        )


@template_registry.register(NotificationSource.NOTEBOOK_PARTICIPANT_ADDED)
class NotebookParticipantAddedTemplate(NotificationTemplate[NotebookParticipantAdded]):
    category = NotificationCategory.NOTEBOOK
    example_data = NotebookParticipantAdded(**EXAMPLE_INVESTIGATION)

    def render(self, data: NotebookParticipantAdded) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=f"You've been added as a participant to {data.notebook_title}",
            body=_build_investigation(data),
            actions=[NotificationRenderedAction(label=OPEN_LABEL, link=data.url)],
            push=_build_push(
                data,
                title=f"You've been added to {data.notebook_title}",
                private_title="You've been added to an investigation",
                body=data.summary or "",
            ),
            chart=_build_chart(data),
            footer=_build_footer(data),
            email_subject=get_email_subject(data),
        )
