from typing import Any

import mistune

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
    CodeSection,
    CodeTextBlock,
    ItalicTextBlock,
    LinkTextBlock,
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

# Comments are Markdown. The comment composer saves each mention as `**@Name**` or `**#team**`.
parse_markdown = mistune.create_markdown(renderer=None)

LINK_SCHEMES = ("http://", "https://", "mailto:")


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


def get_plain_text(node: dict[str, Any]) -> str:
    if "raw" in node:
        return node["raw"]
    return "".join(get_plain_text(child) for child in node.get("children", []))


def get_inline_blocks(nodes: list[dict[str, Any]]) -> list[NotificationTextBlock]:
    blocks: list[NotificationTextBlock] = []
    for node in nodes:
        text = get_plain_text(node)
        match node["type"]:
            case "strong":
                blocks.append(BoldTextBlock(text=text))
            case "emphasis":
                blocks.append(ItalicTextBlock(text=text))
            case "codespan":
                blocks.append(CodeTextBlock(text=text))
            case "link" if node["attrs"]["url"].startswith(LINK_SCHEMES):
                blocks.append(LinkTextBlock(text=text, url=node["attrs"]["url"]))
            case "softbreak" | "linebreak":
                blocks.append(PlainTextBlock(text="\n"))
            case _:
                # Renderers join blocks with a space, so spaces at the edges are dropped.
                if text := text.strip(" "):
                    blocks.append(PlainTextBlock(text=text))
    return blocks


def get_comment_sections(nodes: list[dict[str, Any]]) -> list[NotificationSection]:
    sections: list[NotificationSection] = []
    for node in nodes:
        match node["type"]:
            case "blank_line":
                pass
            case "block_code":
                sections.append(CodeSection(blocks=[PlainTextBlock(text=node["raw"].rstrip("\n"))]))
            case "block_quote":
                sections.extend(get_comment_sections(node["children"]))
            case "list":
                ordered = node["attrs"]["ordered"]
                start = node["attrs"].get("start", 1)
                for index, item in enumerate(node["children"]):
                    item_sections = get_comment_sections(item["children"])
                    if item_sections:
                        marker = f"{start + index}." if ordered else "•"
                        item_sections[0].blocks.insert(0, PlainTextBlock(text=marker))
                    sections.extend(item_sections)
            case _:
                if blocks := get_inline_blocks(node.get("children", [])):
                    sections.append(BlockQuoteSection(blocks=blocks))
    return sections


def get_note_body(data: ActivityNotificationData) -> list[NotificationSection]:
    if not data.activity_data:
        return []
    text = data.activity_data.get("text")
    if not text:
        return []
    nodes = parse_markdown(str(text))
    if not isinstance(nodes, list):
        return []
    return get_comment_sections(nodes)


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
