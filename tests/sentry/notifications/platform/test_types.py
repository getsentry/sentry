from sentry.notifications.platform.email.provider import EmailRenderer
from sentry.notifications.platform.slack.provider import SlackRenderer
from sentry.notifications.platform.types import (
    BoldTextBlock,
    PlainTextBlock,
    join_rendered_text_blocks,
)


def test_join_rendered_text_blocks_separates_words() -> None:
    assert join_rendered_text_blocks(["Hi", "*@Jane Doe*", "take a look"]) == (
        "Hi *@Jane Doe* take a look"
    )


def test_join_rendered_text_blocks_attaches_closing_punctuation() -> None:
    assert join_rendered_text_blocks(["Hi", "*@Jane Doe*", ", thoughts?"]) == (
        "Hi *@Jane Doe*, thoughts?"
    )
    assert join_rendered_text_blocks(["(see", "`PROJ-1`", ")."]) == "(see `PROJ-1`)."


def test_join_rendered_text_blocks_skips_space_next_to_whitespace() -> None:
    assert join_rendered_text_blocks(["First\n\n", "*@Jane Doe*", "\n\nSecond"]) == (
        "First\n\n*@Jane Doe*\n\nSecond"
    )


def test_renderers_attach_punctuation_after_bold() -> None:
    blocks = [BoldTextBlock(text="@Jane Doe"), PlainTextBlock(text=", thoughts?")]

    assert SlackRenderer._render_text_blocks(blocks) == "*@Jane Doe*, thoughts?"
    assert EmailRenderer.render_text_blocks_to_html_string(blocks) == (
        "<strong>@Jane Doe</strong>, thoughts?"
    )
    assert EmailRenderer.render_text_blocks_to_txt_string(blocks) == "**@Jane Doe**, thoughts?"
