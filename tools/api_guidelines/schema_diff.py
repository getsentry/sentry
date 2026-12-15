"""S039: response fields a PR removes from the public spec without deprecating them first.

Compares the property paths each operation's 2xx JSON responses can return in the spec at the
merge base and at the head, i.e tests/apidocs/openapi-derefed.json. oasdiff can't do this: a field
removed from every branch of an anyOf shows up there as the branches changing, never as the field
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar

from tools.api_guidelines.api_enforcement_tool import ApiEnforcementTool
from tools.api_guidelines.findings import (
    ApiEnforcementFindingRow,
    ApiEnforcementToolName,
    write_rows,
)
from tools.api_guidelines.rules import RULES, ApiRule
from tools.api_guidelines.signature import BaselineSignature
from tools.flake8_plugin import PublishStatus

# the generated spec both sides are read from, which rows name as their path
SPEC_PATH = "tests/apidocs/openapi-derefed.json"

_HTTP_METHODS = ("get", "put", "post", "delete", "patch", "options", "head", "trace")
_PATH_PARAM = re.compile(r"\{[^}]+\}")


class BaselineKind(StrEnum):
    """Where openapi-diff.sh baseline got the base spec, which it writes to DIR/kind"""

    # the openapi workflow's artifact for the merge base
    ARTIFACT = "artifact"
    # the newest api@ release, which can be newer than the merge base
    RELEASE = "release"


@dataclass(frozen=True)
class _Field:
    """What one property path of an operation's responses looks like
    `status` the lowest 2xx status that returns it, so its key doesn't depend on dict order
    `deprecated` whether every branch that returns it marks it, a parent, or the operation deprecated
    """

    status: int
    deprecated: bool


@dataclass(frozen=True)
class _Operation:
    """One operation of a spec
    `scope` the method and path as the spec writes them, i.e "GET /api/0/organizations/{org}/"
    `fields` {property path: field}
    `publish_status` public, or public experimental when the spec marks it x-sentry-experimental
    """

    scope: str
    fields: Mapping[str, _Field]
    publish_status: PublishStatus


def _join(path: str, segment: str) -> str:
    return f"{path}/{segment}" if path else segment


def _walk(schema: Any, path: str, deprecated: bool, into: dict[str, list[bool]]) -> None:
    """Adds every property path under a schema, once per branch that has it
    `schema` a response schema, or part of one
    `path` where it sits, i.e "teamRoles/items"
    `deprecated` whether something above it is deprecated
    `into` {property path: whether each branch that has it is deprecated}
    """
    # a $ref json-refs couldn't resolve is a leaf, since there's nothing to walk into
    if not isinstance(schema, dict) or "$ref" in schema:
        return
    deprecated = deprecated or schema.get("deprecated") is True
    # a union's branches all describe the same field, so they share one path
    for union in ("anyOf", "oneOf", "allOf"):
        for branch in schema.get(union) or []:
            _walk(branch, path, deprecated, into)
    for name, child in (schema.get("properties") or {}).items():
        child_path = _join(path, name)
        child_deprecated = deprecated or (
            isinstance(child, dict) and child.get("deprecated") is True
        )
        into.setdefault(child_path, []).append(child_deprecated)
        _walk(child, child_path, child_deprecated, into)
    _walk(schema.get("items"), _join(path, "items"), deprecated, into)
    # dict[str, X] has no property names, so its values sit under *
    _walk(schema.get("additionalProperties"), _join(path, "*"), deprecated, into)


def _success_status(code: str) -> int | None:
    """The status of a responses key when it's a 2xx
    `code` a responses key, i.e "200" or "default"
    """
    if not code.isdigit() or not 200 <= int(code) < 300:
        return None
    return int(code)


def _fields(operation: Mapping[str, Any]) -> dict[str, _Field]:
    """Every property path the operation's 2xx JSON responses can return
    `operation` one operation of the spec
    Returns {property path: field}. The 2xx responses are merged, so moving a field from 200 to 201
    doesn't look like a removal
    """
    flags: dict[str, list[bool]] = {}
    statuses: dict[str, int] = {}
    for code, response in (operation.get("responses") or {}).items():
        status = _success_status(str(code))
        if status is None:
            continue
        content = response.get("content") or {}
        schema = (content.get("application/json") or {}).get("schema")
        found: dict[str, list[bool]] = {}
        _walk(schema, "", operation.get("deprecated") is True, found)
        for path, path_flags in found.items():
            flags.setdefault(path, []).extend(path_flags)
            statuses[path] = min(statuses.get(path, status), status)

    fields: dict[str, _Field] = {}
    for path, path_flags in flags.items():
        fields[path] = _Field(status=statuses[path], deprecated=all(path_flags))
    return fields


def operations(spec: Mapping[str, Any]) -> dict[tuple[str, str], _Operation]:
    """The operations of a spec, keyed so a renamed path param still matches
    `spec` a parsed OpenAPI spec
    Returns {(method, path with every param as {}): operation}
    """
    found: dict[tuple[str, str], _Operation] = {}
    for path, item in (spec.get("paths") or {}).items():
        for method in _HTTP_METHODS:
            operation = item.get(method)
            if not isinstance(operation, dict):
                continue
            key = (method.upper(), _PATH_PARAM.sub("{}", path))
            # the spec only has public operations, some of them experimental
            if operation.get("x-sentry-experimental") is True:
                status = PublishStatus.PUBLIC_EXPERIMENTAL
            else:
                status = PublishStatus.PUBLIC

            found[key] = _Operation(
                scope=f"{method.upper()} {path}",
                fields=_fields(operation),
                publish_status=status,
            )
    return found


def removed_fields(
    base: Mapping[str, Any], head: Mapping[str, Any]
) -> list[ApiEnforcementFindingRow]:
    """The response fields head removes that base didn't deprecate
    `base` the spec at the merge base
    `head` the spec at the PR's head
    Returns one row per removed field, in scope then key order. Only operations in both specs
    are compared, since removing an endpoint is a different change. Removing an object reports only
    the object, not each field under it
    """
    head_operations = operations(head)
    config = RULES[ApiRule.S039]
    rows: list[ApiEnforcementFindingRow] = []
    for key, base_operation in operations(base).items():
        head_operation = head_operations.get(key)
        if head_operation is None:
            continue
        removed: list[str] = []
        for path, field in base_operation.fields.items():
            if path not in head_operation.fields and not field.deprecated:
                removed.append(path)
        for path in removed:
            if _under_any(path, removed):
                continue
            signature = BaselineSignature(
                rule=ApiRule.S039,
                path=SPEC_PATH,
                scope=base_operation.scope,
                key=f"{base_operation.fields[path].status}:{path}",
            )
            rows.append(
                {
                    "signature": signature.encoded(),
                    "path": signature.path,
                    "line": None,
                    "scope": signature.scope,
                    "key": signature.key,
                    "rule": ApiRule.S039,
                    "title": config.title,
                    "fix": config.fix,
                    "docs_url": config.docs_url,
                    "publish_status": base_operation.publish_status,
                }
            )
    rows.sort(key=lambda row: (row["scope"], row["key"] or ""))
    return rows


def _under_any(path: str, others: list[str]) -> bool:
    """Whether `path` sits under one of `others`"""
    for other in others:
        if path.startswith(f"{other}/"):
            return True
    return False


@dataclass(frozen=True)
class SchemaDiffApiEnforcementTool(ApiEnforcementTool):
    """The response fields a PR removes from the public spec without deprecating them first
    `base` the spec at the merge base
    `head` the spec at the PR's head
    """

    name: ClassVar[ApiEnforcementToolName] = ApiEnforcementToolName.SCHEMA_DIFF
    rules: ClassVar[frozenset[ApiRule]] = frozenset({ApiRule.S039})

    base: Path
    head: Path

    def pr_findings(self) -> list[ApiEnforcementFindingRow]:
        """Returns one row per removed field, from removed_fields. A spec that can't be read
        raises
        """
        return removed_fields(json.loads(self.base.read_text()), json.loads(self.head.read_text()))


def main(argv: Sequence[str] | None = None) -> int:
    """Diffs the base spec against the head spec and writes the removed fields for the comment step
    `argv` the base spec, the head spec, the file to write the rows to, and --kind-file
    Returns 1 when the base spec isn't the merge base's, so the comment shows the check as failed.
    A spec that can't be read raises, which fails the step the same way
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="the spec at the merge base")
    parser.add_argument("head", type=Path, help="the spec at the PR's head")
    parser.add_argument("out", type=Path, help="where to write the findings rows")
    parser.add_argument(
        "--kind-file",
        type=Path,
        required=True,
        help="the baseline's kind, i.e artifact or release, from openapi-diff.sh baseline",
    )
    args = parser.parse_args(argv)

    # a release can be newer than the merge base, so fields master added since would read as
    # removed by this PR
    if BaselineKind(args.kind_file.read_text().strip()) is not BaselineKind.ARTIFACT:
        print("::error::No merge-base spec to compare with, so no response fields were checked")
        return 1

    rows = SchemaDiffApiEnforcementTool(base=args.base, head=args.head).pr_findings()
    for row in rows:
        print(f"{row['rule']} {row['scope']} {row['key']}")
    print(f"{len(rows)} response fields removed without a deprecation")
    write_rows(args.out, rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
