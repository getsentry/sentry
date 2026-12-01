import re

from sentry.notifications.platform.registry import template_registry
from sentry.notifications.platform.templates.activity.base import (
    ActivityNotificationData,
    build_footer,
    build_issue_link,
    create_activity_notification_example,
    get_issue_description,
)
from sentry.notifications.platform.types import (
    BlockQuoteSection,
    BoldTextBlock,
    CodeTextBlock,
    NotificationCategory,
    NotificationRenderedTemplate,
    NotificationSection,
    NotificationSource,
    NotificationTemplate,
    NotificationTextBlock,
    ParagraphSection,
    PlainTextBlock,
)
from sentry.types.activity import ActivityType

# The comment composer saves each mention as `**@Name**` or `**#team**`.
BOLD_PATTERN = re.compile(r"\*\*(.+?)\*\*")


def get_note_subject(data: ActivityNotificationData) -> list[NotificationTextBlock]:
    blocks: list[NotificationTextBlock] = []
    blocks.append(PlainTextBlock(text="New comment on"))
    if data.issue_short_id:
        blocks.append(CodeTextBlock(text=data.issue_short_id))
    else:
        blocks.append(PlainTextBlock(text="a Sentry Issue"))
    if data.activity_user_name:
        blocks.append(PlainTextBlock(text=f"by {data.activity_user_name}"))
    return blocks


def get_comment_text_blocks(text: str) -> list[NotificationTextBlock]:
    # Renderers join blocks with a space, so spaces at the edges of a segment are dropped.
    # Newlines are kept so a multiline comment keeps its line breaks.
    blocks: list[NotificationTextBlock] = []
    for index, segment in enumerate(BOLD_PATTERN.split(text)):
        segment = segment.strip(" ")
        if not segment:
            continue
        is_bold = index % 2 == 1
        blocks.append(BoldTextBlock(text=segment) if is_bold else PlainTextBlock(text=segment))
    return blocks


def get_note_body(data: ActivityNotificationData) -> list[NotificationSection]:
    if not data.activity_data:
        return []
    text = data.activity_data.get("text")
    if not text:
        return []
    return [BlockQuoteSection(blocks=get_comment_text_blocks(str(text)))]


@template_registry.register(NotificationSource.ACTIVITY_NOTE)
class NoteActivityTemplate(NotificationTemplate[ActivityNotificationData]):
    category = NotificationCategory.ACTIVITY
    example_data = create_activity_notification_example(
        ActivityType.NOTE,
        activity_data={"text": "This looks like it might be related to the auth migration."},
    )

    def render(self, data: ActivityNotificationData) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=get_note_subject(data),
            email_headers=data.email_headers,
            email_subject_prefix=data.email_subject_prefix,
            body=[
                ParagraphSection(
                    blocks=[
                        build_issue_link(data.issue_short_id, data.issue_url),
                        PlainTextBlock(text="has a new comment."),
                    ]
                ),
                *get_note_body(data),
                *get_issue_description(data=data),
            ],
            footer=build_footer(data=data),
        )
