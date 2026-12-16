"""
Notifications about notebooks (investigations).

The templates give every provider the short copy and a link. Slack and email draw the
investigation itself with their own renderers (see `slack/renderers/notebook.py` and
`email/renderers/notebook.py`), since there's no generic card yet.
"""

from django.utils.text import Truncator

from sentry.notifications.platform.registry import template_registry
from sentry.notifications.platform.types import (
    BoldTextBlock,
    LinkTextBlock,
    MarkdownSection,
    NotificationCategory,
    NotificationData,
    NotificationRenderedAction,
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
    notebook_id: int | None = None
    """None in examples, which have no investigation to draw."""
    notebook_title: str
    url: str
    """Where the notification's action links to."""
    settings_url: str
    """The notification settings that control this notification."""
    slack_integration_id: int | None = None
    slack_user_id: str | None = None
    """
    For a Slack direct message, the workspace and recipient: enough to link the investigation's
    channel thread if they can see it, or to post the investigation's card.
    """


class NotebookMentioned(NotebookNotificationData):
    source: NotificationSource = NotificationSource.NOTEBOOK_MENTIONED
    actor_name: str | None = None
    """The comment author, or None if they're gone."""
    team_mention: bool = False
    comment_text: str | None = None


class NotebookParticipantAdded(NotebookNotificationData):
    source: NotificationSource = NotificationSource.NOTEBOOK_PARTICIPANT_ADDED


PARTICIPANT_ADDED_TEXT = "You've been added as a participant to an investigation."


def get_mention_lead(data: NotebookMentioned) -> str:
    """'Jane Doe mentioned you', without punctuation, so callers can add the comment."""
    actor = data.actor_name or "Someone"
    recipient = "your team" if data.team_mention else "you"
    return f"{actor} mentioned {recipient}"


def get_comment_excerpt(data: NotebookMentioned) -> str | None:
    if not data.comment_text:
        return None
    return Truncator(data.comment_text.strip()).chars(COMMENT_EXCERPT_LENGTH)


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


@template_registry.register(NotificationSource.NOTEBOOK_MENTIONED)
class NotebookMentionedTemplate(NotificationTemplate[NotebookMentioned]):
    category = NotificationCategory.NOTEBOOK
    example_data = NotebookMentioned(
        organization_id=1,
        notebook_title="Checkout latency spike",
        url=EXAMPLE_URL,
        settings_url=EXAMPLE_SETTINGS_URL,
        actor_name="Jane Doe",
        comment_text="Can you check whether the proxy timeout changed in yesterday's deploy?",
    )

    def render(self, data: NotebookMentioned) -> NotificationRenderedTemplate:
        excerpt = get_comment_excerpt(data)
        return NotificationRenderedTemplate(
            subject=f"{get_mention_lead(data)} in {data.notebook_title}",
            body=[
                ParagraphSection(
                    blocks=[
                        PlainTextBlock(text=f"{get_mention_lead(data)} in"),
                        BoldTextBlock(text=data.notebook_title),
                    ]
                ),
                *([_quote(excerpt)] if excerpt else []),
            ],
            actions=[NotificationRenderedAction(label=REPLY_LABEL, link=data.url)],
            footer=_build_footer(data),
            email_subject=get_email_subject(data),
        )


@template_registry.register(NotificationSource.NOTEBOOK_PARTICIPANT_ADDED)
class NotebookParticipantAddedTemplate(NotificationTemplate[NotebookParticipantAdded]):
    category = NotificationCategory.NOTEBOOK
    example_data = NotebookParticipantAdded(
        organization_id=1,
        notebook_title="Checkout latency spike",
        url=EXAMPLE_URL,
        settings_url=EXAMPLE_SETTINGS_URL,
    )

    def render(self, data: NotebookParticipantAdded) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=f"You've been added as a participant to {data.notebook_title}",
            body=[
                ParagraphSection(
                    blocks=[
                        PlainTextBlock(text="You've been added as a participant to"),
                        BoldTextBlock(text=data.notebook_title),
                    ]
                )
            ],
            actions=[NotificationRenderedAction(label=OPEN_LABEL, link=data.url)],
            footer=_build_footer(data),
            email_subject=get_email_subject(data),
        )
