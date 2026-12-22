from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TypedDict

from tools.api_guidelines.rules import RULES, ApiRule
from tools.api_guidelines.signature import BaselineSignature
from tools.flake8_plugin import PublishStatus


class ApiEnforcementToolName(StrEnum):
    """The tools whose findings the PR comment posts, one section each. Keep in sync with Tool in
    new-api-findings-comment.ts
    """

    FLAKE8 = "flake8"
    SCHEMA_DIFF = "schema-diff"
    OPENAPI_RESPONSE = "openapi-response"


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


@dataclass(frozen=True)
class ApiEnforcementFinding:
    """What a tool found. to_row adds the signature and the rule's text, so tools don't build them
    `rule` the rule it breaks
    `path` the file it's in, or the spec file for a tool without source lines
    `line` None when the tool has no source line, i.e the schema diff
    `scope` where in the file, i.e "ExampleEndpoint.get" or "GET /api/0/organizations/{org}/"
    `key` what it's about within the scope, i.e "query:id", or None when the scope is enough
    `publish_status` the endpoint's publish status
    """

    rule: ApiRule
    path: str
    line: int | None
    scope: str
    key: str | None
    publish_status: PublishStatus

    def to_row(self) -> ApiEnforcementFindingRow:
        """Returns the row the comment step reads, with the signature and the rule's title, fix
        and docs link
        """
        signature = BaselineSignature(
            rule=self.rule, path=self.path, scope=self.scope, key=self.key
        )
        config = RULES[self.rule]
        return {
            "signature": signature.encoded(),
            # from the signature, so the text the comment shows matches what it compares
            "path": signature.path,
            "line": self.line,
            "scope": signature.scope,
            "key": signature.key,
            "rule": self.rule,
            "title": config.title,
            "fix": config.fix,
            "docs_url": config.docs_url,
            "publish_status": self.publish_status,
        }


def write_findings(file: Path, findings: list[ApiEnforcementFinding]) -> None:
    """Writes each finding's row as JSON for the step that comments them on the PR
    `file` where to write them
    `findings` the findings, from any tool
    """
    rows: list[ApiEnforcementFindingRow] = []
    for finding in findings:
        rows.append(finding.to_row())
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(rows))
