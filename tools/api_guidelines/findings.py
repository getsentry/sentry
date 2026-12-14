from __future__ import annotations

import json
from pathlib import Path
from typing import TypedDict

from tools.api_guidelines.rules import ApiRule
from tools.flake8_plugin import PublishStatus


class ApiEnforcementFindingRow(TypedDict):
    """A row the comment step reads. Same shape for every tool, keep in sync with Finding in
    new-api-findings-comment.ts
    """

    # the comment step compares these as opaque strings, so it never rebuilds one
    signature: str
    # the spec file for a tool without source lines
    path: str
    # None when the tool has no source line, i.e the schema diff
    line: int | None
    scope: str
    key: str | None
    rule: ApiRule
    title: str
    fix: str
    docs_url: str
    publish_status: PublishStatus


def write_rows(file: Path, rows: list[ApiEnforcementFindingRow]) -> None:
    """Writes findings rows as JSON for the step that comments them on the PR
    `file` where to write them
    `rows` the rows, from any tool
    """
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(rows))
