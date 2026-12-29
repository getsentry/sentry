from collections.abc import Callable

import pytest

from sentry.notifications.platform.discord.provider import DiscordRenderer
from sentry.notifications.platform.email.provider import EmailRenderer
from sentry.notifications.platform.msteams.provider import MSTeamsRenderer
from sentry.notifications.platform.slack.provider import SlackRenderer
from sentry.notifications.platform.types import (
    BoldTextBlock,
    LineBreakTextBlock,
    LinkTextBlock,
    NotificationRenderedTemplate,
    NotificationTextBlock,
    PlainTextBlock,
    join_rendered_text,
)


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["Release", "`v1`", "deployed"], "Release `v1` deployed"),
        (["first", "\n", "second"], "first\nsecond"),
        (["\n", "first", "\n"], "\nfirst\n"),
        (["first", "\nsecond"], "first\nsecond"),
    ],
)
def test_join_rendered_text(texts: list[str], expected: str) -> None:
    assert join_rendered_text(texts) == expected


def test_join_rendered_text_with_html_line_breaks() -> None:
    assert join_rendered_text(["first", "<br>", "second"], line_break="<br>") == "first<br>second"


BLOCKS: list[NotificationTextBlock] = [
    PlainTextBlock(text="Fix a bug"),
    LinkTextBlock(text="#1", url="https://example.com/1", prefix="(", suffix=")"),
    BoldTextBlock(text="done", suffix="."),
    LineBreakTextBlock(),
    PlainTextBlock(text="<next>", prefix="<"),
]


@pytest.mark.parametrize(
    ("render", "expected"),
    [
        (
            SlackRenderer._render_text_blocks,
            "Fix a bug (<https://example.com/1|#1>) *done*.\n<<next>",
        ),
        (
            DiscordRenderer.render_text_blocks,
            "Fix a bug ([#1](https://example.com/1)) **done**.\n<<next>",
        ),
        (
            MSTeamsRenderer.render_text_blocks,
            "Fix a bug ([#1](https://example.com/1)) **done**.\n<<next>",
        ),
        (
            EmailRenderer.render_text_blocks_to_txt_string,
            "Fix a bug (#1 (https://example.com/1)) **done**.\n<<next>",
        ),
        (
            EmailRenderer.render_text_blocks_to_html_string,
            'Fix a bug (<a href="https://example.com/1">#1</a>) <strong>done</strong>.'
            "<br>&lt;&lt;next&gt;",
        ),
        (
            NotificationRenderedTemplate.render_text_blocks,
            "Fix a bug (#1 (https://example.com/1)) done.\n<<next>",
        ),
    ],
)
def test_render_text_blocks_with_affixes(
    render: Callable[[list[NotificationTextBlock]], str], expected: str
) -> None:
    assert render(BLOCKS) == expected
