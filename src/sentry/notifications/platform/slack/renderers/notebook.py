from __future__ import annotations

from slack_sdk.models.blocks import MarkdownTextObject, SectionBlock
from slack_sdk.models.metadata import EventAndEntityMetadata

from sentry.integrations.slack.utils.escape import escape_slack_text
from sentry.notifications.platform.registry import renderer_registry
from sentry.notifications.platform.renderer import NotificationRenderer
from sentry.notifications.platform.slack.provider import SlackRenderable
from sentry.notifications.platform.templates.notebook import (
    OPEN_LABEL,
    REPLY_LABEL,
    NotebookMentioned,
    NotebookNotificationData,
    NotebookParticipantAdded,
    get_comment_excerpt,
    get_mention_lead,
)
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)

# A zero-width space: Slack still previews a link labelled with it, but shows no link text.
INVISIBLE_LABEL = "\u200b"

# The default template's subject names the investigation ("...as a participant to <title>").
# In Slack, the preview, card or link under this line already shows the title, so this
# text doesn't repeat it.
PARTICIPANT_ADDED_TEXT = "You've been added as a participant to an investigation."


@renderer_registry.register(
    NotificationProviderKey.SLACK,
    sources=[NotificationSource.NOTEBOOK_MENTIONED, NotificationSource.NOTEBOOK_PARTICIPANT_ADDED],
)
class NotebookSlackRenderer(NotificationRenderer[SlackRenderable]):
    """
    A short line of copy, then the investigation as the notifier chose to show it: nothing more
    in a DM thread whose first message already shows it, a preview of its channel announcement,
    or its Work Object card. Without any of those, a link to it.
    """

    @classmethod
    def render[DataT: NotificationData](
        cls,
        *,
        data: DataT,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> SlackRenderable:
        if not isinstance(data, NotebookNotificationData):
            raise ValueError(f"NotebookSlackRenderer does not support {data.__class__.__name__}")

        url = link_decorator.decorate_url(data.url)
        lead, label = cls._render_lead(data)
        fallback = rendered_template.subject_text

        if data.slack_in_thread:
            return cls._message(f"{lead} <{url}|{label}>", fallback)

        if data.slack_announcement_url is not None:
            # Slack previews the link as the channel's message, for people who can see it. The
            # invisible label hides the link itself, so only the preview shows.
            return {
                **cls._message(
                    f"{lead}\n<{data.slack_announcement_url}|{INVISIBLE_LABEL}>", fallback
                ),
                "unfurl_links": True,
            }

        if data.slack_work_object is not None:
            # The card links to the inbox event, with this notification's tracking.
            entity = {**data.slack_work_object, "url": url}
            return {
                **cls._message(lead, fallback),
                "metadata": EventAndEntityMetadata(entities=[entity]),
            }

        return cls._message(f"{lead}\n<{url}|{escape_slack_text(data.notebook_title)}>", fallback)

    @classmethod
    def _render_lead(cls, data: NotebookNotificationData) -> tuple[str, str]:
        """The message's first line, and the label for a link to the investigation."""
        match data:
            case NotebookMentioned():
                mention = escape_slack_text(get_mention_lead(data))
                comment = escape_slack_text(get_comment_excerpt(data))
                return f"*{mention}:* “{comment}”", REPLY_LABEL
            case NotebookParticipantAdded():
                return f"*{PARTICIPANT_ADDED_TEXT}*", OPEN_LABEL
        raise ValueError(f"NotebookSlackRenderer does not support {data.__class__.__name__}")

    @classmethod
    def _message(cls, text: str, fallback: str) -> SlackRenderable:
        return {
            "blocks": [SectionBlock(text=MarkdownTextObject(text=text))],
            # Push notifications and screen readers show this instead of the blocks.
            "text": fallback,
        }
