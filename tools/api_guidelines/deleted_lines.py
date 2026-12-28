"""The .py lines a PR deletes, so spec-level findings can point at one.
A name match, not a real mapping, so it only links when every match is in one file
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# @@ -12,3 +12,0 @@, where a count of 1 can be left out
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@")


@dataclass(frozen=True)
class DeletedLine:
    """One line the PR deletes
    `path` the file the PR's Files changed tab shows it under, i.e its new name when renamed
    `line` its number at the merge base
    `text` the line without the leading -
    """

    path: str
    line: int
    text: str


@dataclass(frozen=True)
class DeletedLineMatch:
    """A deleted line that names a field
    `path` the file the PR's Files changed tab shows it under
    `line` its number at the merge base
    `field` the name it matched, i.e "teamRole"
    """

    path: str
    line: int
    field: str


def _strip_prefix(path: str, prefix: str) -> str | None:
    """A path from a ---/+++ line without git's a/ or b/
    `path` what follows "--- " or "+++ "
    `prefix` "a/" or "b/"
    Returns None for /dev/null, i.e the side of an added or deleted file that doesn't exist
    """
    if path == "/dev/null":
        return None
    return path.removeprefix(prefix)


def parse_deleted_lines(diff: str) -> list[DeletedLine]:
    """The lines a unified diff deletes
    `diff` the output of `git diff --unified=0`
    Returns them in diff order. A deleted line that starts with -- looks like a --- header, so the
    hunk's counts tell the two apart
    """
    deleted: list[DeletedLine] = []
    old_path: str | None = None
    path: str | None = None
    old_line = 0
    old_left = 0
    new_left = 0
    for raw in diff.splitlines():
        if old_left > 0 or new_left > 0:
            if raw.startswith("-"):
                if path is not None:
                    deleted.append(DeletedLine(path=path, line=old_line, text=raw[1:]))
                old_line += 1
                old_left -= 1
            elif raw.startswith("+"):
                new_left -= 1
            continue
        if raw.startswith("--- "):
            old_path = _strip_prefix(raw[4:], "a/")
        elif raw.startswith("+++ "):
            # a deleted file has no new name, so it shows under its old one
            path = _strip_prefix(raw[4:], "b/") or old_path
        else:
            hunk = _HUNK.match(raw)
            if hunk is None:
                continue
            old_line = int(hunk.group(1))
            old_left = int(hunk.group(2) or "1")
            new_left = int(hunk.group(3) or "1")
    return deleted


def match_deleted_line(name: str, deleted: list[DeletedLine]) -> DeletedLineMatch | None:
    """First deleted line naming the field as a whole word
    `name` the field's name, i.e "teamRole"
    `deleted` the lines the PR deletes
    Returns None when no line does, or matches are in different files
    """
    word = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
    matches: list[DeletedLine] = []
    paths: set[str] = set()
    for line in deleted:
        if word.search(line.text):
            matches.append(line)
            paths.add(line.path)
    if len(paths) != 1:
        return None
    return DeletedLineMatch(path=matches[0].path, line=matches[0].line, field=name)
