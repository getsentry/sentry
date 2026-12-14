from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import TypedDict

from tools.api_guidelines.rules import ApiRule
from tools.flake8_plugin import PublishStatus


class ApiEnforcementToolName(StrEnum):
    """The tools whose findings the PR comment posts, one section each. Keep in sync with Tool in
    new-api-findings-comment.ts
    """

    FLAKE8 = "flake8"
    SCHEMA_DIFF = "schema-diff"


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
