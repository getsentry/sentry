# ruff: noqa: INP001 -- Standalone spike script.
"""Scratch tokenizer for Seer's current Marked tag dialect."""

import json
import re

from markdown_it import MarkdownIt
from markdown_it.rules_block import StateBlock
from markdown_it.rules_inline import StateInline

NAME = r"[a-zA-Z0-9_-]+"
ATTRS = rf'(?P<attrs>(?:\s+{NAME}="[^"]*")*)'
SELF_CLOSING = re.compile(rf"\{{%\s+(?P<name>{NAME}){ATTRS}\s+/%\}}")
PAIRED = re.compile(
    rf"\{{%\s+(?P<name>{NAME}){ATTRS}\s+%\}}(?P<body>[\s\S]*?)\{{%\s+/(?P=name)\s+%\}}"
)
ATTRIBUTE = re.compile(rf'({NAME})="([^"]*)"')


def match_tag(source, pos=0):
    if source.startswith("{%", pos):
        return PAIRED.match(source, pos) or SELF_CLOSING.match(source, pos)
    return None


def reject_json_constant(value):
    raise ValueError(value)


def tag_metadata(match, level):
    meta = {
        "raw": match[0],
        "level": level,
        "name": match["name"],
        "attrs": dict(ATTRIBUTE.findall(match["attrs"])),
    }
    if "body" in match.groupdict():
        try:
            meta["data"] = json.loads(match["body"], parse_constant=reject_json_constant)
        except ValueError:
            pass
    return meta


def block_tag(state: StateBlock, start_line: int, end_line: int, silent: bool) -> bool:
    start = state.bMarks[start_line] + state.tShift[start_line]
    if not state.src.startswith("{%", start):
        return False

    # Read in the current Markdown container, with list/quote prefixes removed.
    source = state.getLines(start_line, end_line, state.blkIndent, False).lstrip(" \t")
    match = match_tag(source)
    if match is None or source[match.end() :].partition("\n")[0].strip():
        return False
    if silent:
        return True

    state.line = start_line + match[0].count("\n") + 1
    token = state.push("seer_tag", "", 0)
    token.block = True
    token.map = [start_line, state.line]
    token.meta = tag_metadata(match, "block")
    return True


def inline_tag(state: StateInline, silent: bool) -> bool:
    match = match_tag(state.src, state.pos)
    if match is None or match.end() > state.posMax:
        return False
    if not silent:
        token = state.push("seer_tag", "", 0)
        token.meta = tag_metadata(match, "inline")
    state.pos = match.end()
    return True


def seer_tags(md: MarkdownIt):
    md.block.ruler.before("paragraph", "seer_tag", block_tag, {"alt": ["paragraph", "blockquote"]})
    md.inline.ruler.push("seer_tag", inline_tag)


def extract_tags(source):
    def visit(tokens):
        for token in tokens:
            if token.type == "seer_tag":
                yield token.meta
            yield from visit(token.children or [])

    return list(visit(parser.parse(source)))


parser = MarkdownIt("commonmark", {"html": False}).enable("table").use(seer_tags)


if __name__ == "__main__":
    import sys

    sys.stdout.write(json.dumps([extract_tags(source) for source in json.load(sys.stdin)]))
