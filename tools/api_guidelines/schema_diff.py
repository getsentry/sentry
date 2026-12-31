"""S039-S040: response fields and shapes a PR removes from the public spec without deprecating
them first.

Compares the property paths each operation's 2xx JSON responses can return in the spec at the
merge base and at the head, i.e tests/apidocs/openapi-derefed.json. oasdiff can't do this: a field
removed from every branch of an anyOf shows up there as the branches changing, never as the field.
A whole branch of a union removed is one S040 instead of an S039 per field
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any, ClassVar

from tools.api_guidelines.api_enforcement_tool import ApiEnforcementTool
from tools.api_guidelines.deleted_lines import DeletedLine, match_deleted_line, parse_deleted_lines
from tools.api_guidelines.findings import (
    ApiEnforcementFinding,
    ApiEnforcementToolName,
    write_findings,
)
from tools.api_guidelines.rules import ApiRule
from tools.flake8_plugin import PublishStatus

# the generated spec both sides are read from, which rows name as their path
SPEC_PATH = "tests/apidocs/openapi-derefed.json"

_HTTP_METHODS = ("get", "put", "post", "delete", "patch", "options", "head", "trace")
_PATH_PARAM = re.compile(r"\{[^}]+\}")

# the property names of one object schema
type _Shape = frozenset[str]


class BaselineKind(StrEnum):
    """Where openapi-diff.sh baseline got the base spec, which it writes to DIR/kind"""

    # built from the merge base's code
    BUILD = "build"
    # the openapi workflow's artifact for the merge base or a master commit before it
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
    `shapes` {path: the property names of each object schema there}, i.e {"": {{"id", "slug"}}}
    `request_fields` {query param or JSON body property path: whether it's deprecated}, i.e
    {"query:cursor": False, "body:teamRoles/items/role": True}
    `publish_status` public, or public experimental when the spec marks it x-sentry-experimental
    """

    scope: str
    fields: Mapping[str, _Field]
    shapes: Mapping[str, frozenset[_Shape]]
    request_fields: Mapping[str, bool]
    publish_status: PublishStatus


def _join(path: str, segment: str) -> str:
    return f"{path}/{segment}" if path else segment


def _walk(
    schema: Any,
    path: str,
    deprecated: bool,
    into: dict[str, list[bool]],
    shapes: dict[str, set[_Shape]],
) -> None:
    """Adds every property path under a schema, once per branch that has it, and the shape of
    every object schema
    `schema` a response schema, or part of one
    `path` where it sits, i.e "teamRoles/items"
    `deprecated` whether something above it is deprecated
    `into` {property path: whether each branch that has it is deprecated}
    `shapes` {path: the property names of each object schema there}
    """
    # a $ref json-refs couldn't resolve is a leaf, since there's nothing to walk into
    if not isinstance(schema, dict) or "$ref" in schema:
        return
    deprecated = deprecated or schema.get("deprecated") is True
    properties = schema.get("properties") or {}
    # an object with no properties, i.e dict[str, X], would be a subset of every shape there
    if properties:
        shapes.setdefault(path, set()).add(frozenset(properties))
    # a union's branches all describe the same field, so they share one path
    for union in ("anyOf", "oneOf", "allOf"):
        for branch in schema.get(union) or []:
            _walk(branch, path, deprecated, into, shapes)
    for name, child in properties.items():
        child_path = _join(path, name)
        child_deprecated = deprecated or (
            isinstance(child, dict) and child.get("deprecated") is True
        )
        into.setdefault(child_path, []).append(child_deprecated)
        _walk(child, child_path, child_deprecated, into, shapes)
    _walk(schema.get("items"), _join(path, "items"), deprecated, into, shapes)
    # dict[str, X] has no property names, so its values sit under *
    _walk(schema.get("additionalProperties"), _join(path, "*"), deprecated, into, shapes)


def _success_status(code: str) -> int | None:
    """The status of a responses key when it's a 2xx
    `code` a responses key, i.e "200" or "default"
    """
    if not code.isdigit() or not 200 <= int(code) < 300:
        return None
    return int(code)


def _fields_and_shapes(
    operation: Mapping[str, Any],
) -> tuple[dict[str, _Field], dict[str, frozenset[_Shape]]]:
    """Every property path and object shape the operation's 2xx JSON responses can return
    `operation` one operation of the spec
    Returns {property path: field} and {path: shapes}. The 2xx responses are merged, so moving a
    field from 200 to 201 doesn't look like a removal
    """
    flags: dict[str, list[bool]] = {}
    statuses: dict[str, int] = {}
    shapes: dict[str, set[_Shape]] = {}
    for code, response in (operation.get("responses") or {}).items():
        status = _success_status(str(code))
        if status is None:
            continue
        content = response.get("content") or {}
        schema = (content.get("application/json") or {}).get("schema")
        found: dict[str, list[bool]] = {}
        _walk(schema, "", operation.get("deprecated") is True, found, shapes)
        for path, path_flags in found.items():
            flags.setdefault(path, []).extend(path_flags)
            statuses[path] = min(statuses.get(path, status), status)

    fields: dict[str, _Field] = {}
    for path, path_flags in flags.items():
        fields[path] = _Field(status=statuses[path], deprecated=all(path_flags))
    frozen_shapes: dict[str, frozenset[_Shape]] = {}
    for path, path_shapes in shapes.items():
        frozen_shapes[path] = frozenset(path_shapes)
    return fields, frozen_shapes


def _request_fields(operation: Mapping[str, Any]) -> dict[str, bool]:
    """Every query param and JSON body property path the operation accepts
    `operation` one operation of the spec
    Returns {"query:<name>" or "body:<property path>": whether it's deprecated}. A body path is
    deprecated when every branch that accepts it marks it or a parent deprecated
    """
    fields: dict[str, bool] = {}
    for parameter in operation.get("parameters") or []:
        if isinstance(parameter, dict) and parameter.get("in") == "query":
            fields[f"query:{parameter.get('name')}"] = parameter.get("deprecated") is True
    content = (operation.get("requestBody") or {}).get("content") or {}
    schema = (content.get("application/json") or {}).get("schema")
    flags: dict[str, list[bool]] = {}
    # a request's shapes don't matter, only which of its fields are deprecated
    _walk(schema, "", False, flags, {})
    for path, path_flags in flags.items():
        fields[f"body:{path}"] = all(path_flags)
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

            fields, shapes = _fields_and_shapes(operation)
            found[key] = _Operation(
                scope=f"{method.upper()} {path}",
                fields=fields,
                shapes=shapes,
                request_fields=_request_fields(operation),
                publish_status=status,
            )
    return found


@dataclass(frozen=True)
class _RemovedShape:
    """A union branch head removes
    `path` where the union sits, i.e "teams/items", or "" for the response itself
    `fields` the shape's property paths head removes that base didn't deprecate, sorted
    """

    path: str
    fields: tuple[str, ...]


def _could_be_an_edit(removed: _Shape, remaining: frozenset[_Shape]) -> bool:
    """Whether a remaining shape could be the removed one with fields dropped
    `removed` the removed shape's property names
    `remaining` head's shapes at the same path
    """
    for shape in remaining:
        if shape <= removed:
            return True
    return False


def _removed_shapes(
    base_operation: _Operation, head_operation: _Operation, removed: list[str]
) -> list[_RemovedShape]:
    """The union branches head removes from an operation's responses
    `base_operation` the operation at the merge base
    `head_operation` the same operation at the head
    `removed` the property paths head removes that base didn't deprecate
    Returns one per removed shape that has a field in `removed`, in path then field order. A shape
    is removed when head's shapes at its path are some of base's and not all of them. Otherwise it's
    unclear what changed, so its fields are left to S039
    """
    found: list[_RemovedShape] = []
    for path, base_shapes in base_operation.shapes.items():
        head_shapes = head_operation.shapes.get(path, frozenset())
        if not head_shapes or not head_shapes < base_shapes:
            continue
        for shape in base_shapes - head_shapes:
            if _could_be_an_edit(shape, head_shapes):
                continue
            fields: list[str] = []
            for name in sorted(shape):
                if _join(path, name) in removed:
                    fields.append(_join(path, name))
            if fields:
                found.append(_RemovedShape(path=path, fields=tuple(fields)))
    found.sort(key=lambda shape: (shape.path, shape.fields))
    return found


def _removes_a_deprecated_request_field(
    base_operation: _Operation, head_operation: _Operation
) -> bool:
    """Whether head removes a request field base deprecates. The spec doesn't say which shape
    a request field returns, so any deprecated one counts
    `base_operation` the operation at the merge base
    `head_operation` the same operation at the head
    """
    for name, deprecated in base_operation.request_fields.items():
        if deprecated and name not in head_operation.request_fields:
            return True
    return False


def _shape_key(shape: _RemovedShape, operation: _Operation) -> str:
    """The key of a removed shape's finding
    `shape` the removed shape
    `operation` the operation at the merge base, for the fields' statuses
    Returns the lowest 2xx that returns one of its fields, its path and its fields' names, i.e
    "200:teams/items(members, name)", or "200:(members, name)" for the response itself
    """
    statuses: list[int] = []
    names: list[str] = []
    for field in shape.fields:
        statuses.append(operation.fields[field].status)
        names.append(field.rsplit("/", 1)[-1])
    status = min(statuses)
    return f"{status}:{shape.path}({', '.join(names)})"


def removed_fields(base: Mapping[str, Any], head: Mapping[str, Any]) -> list[ApiEnforcementFinding]:
    """The response fields and shapes head removes that base didn't deprecate
    `base` the spec at the merge base
    `head` the spec at the PR's head
    Returns one S040 per removed union branch and one S039 per other removed field, in scope then
    key order. Only operations in both specs are compared, since removing an endpoint is a
    different change. Removing an object reports only the object, not each field under it, and a
    removed branch's fields aren't reported again as S039. An operation that also removes a
    deprecated request field reports no S040
    """
    head_operations = operations(head)
    findings: list[ApiEnforcementFinding] = []
    for key, base_operation in operations(base).items():
        head_operation = head_operations.get(key)
        if head_operation is None:
            continue
        removed: list[str] = []
        for path, field in base_operation.fields.items():
            if path not in head_operation.fields and not field.deprecated:
                removed.append(path)
        covered: set[str] = set()
        for shape in _removed_shapes(base_operation, head_operation, removed):
            # covered even when skipped, or its fields would come back as S039
            covered.update(shape.fields)
            if _removes_a_deprecated_request_field(base_operation, head_operation):
                continue
            findings.append(
                ApiEnforcementFinding(
                    rule=ApiRule.S040,
                    path=SPEC_PATH,
                    line=None,
                    scope=base_operation.scope,
                    key=_shape_key(shape, base_operation),
                    publish_status=base_operation.publish_status,
                )
            )
        for path in removed:
            # anything under a covered field is under a removed one too
            if path in covered or _under_any(path, removed):
                continue
            findings.append(
                ApiEnforcementFinding(
                    rule=ApiRule.S039,
                    path=SPEC_PATH,
                    line=None,
                    scope=base_operation.scope,
                    key=f"{base_operation.fields[path].status}:{path}",
                    publish_status=base_operation.publish_status,
                )
            )
    findings.sort(key=lambda finding: (finding.scope, finding.key or ""))
    return findings


def _field_name(key: str) -> str:
    """The field's own name, from the key removed_fields builds
    `key` i.e "200:teamRoles/items/role"
    Returns the property path's last segment, i.e "role"
    """
    path = key.split(":", 1)[1]
    return path.rsplit("/", 1)[-1]


def _under_any(path: str, others: list[str]) -> bool:
    """Whether `path` sits under one of `others`"""
    for other in others:
        if path.startswith(f"{other}/"):
            return True
    return False


def link_deleted_lines(
    findings: list[ApiEnforcementFinding], deleted: list[DeletedLine]
) -> list[ApiEnforcementFinding]:
    """Points each removed field at the line the PR deleted it on
    `findings` the findings from removed_fields
    `deleted` the lines the PR deletes
    Returns the findings in the same order, each with the deleted line match_deleted_line finds
    for its field, i.e "teamRole" for the key "200:teamRole"
    """
    linked: list[ApiEnforcementFinding] = []
    for finding in findings:
        if finding.key is None:
            linked.append(finding)
            continue
        match = match_deleted_line(_field_name(finding.key), deleted)
        linked.append(replace(finding, deleted=match))
    return linked


@dataclass(frozen=True)
class SchemaDiffApiEnforcementTool(ApiEnforcementTool):
    """The response fields and shapes a PR removes from the public spec without deprecating them
    first
    `base` the spec at the merge base
    `head` the spec at the PR's head
    `pr_diff` the PR's .py diff from openapi-diff.sh pr-diff, or None when there isn't one, i.e
    run locally
    """

    name: ClassVar[ApiEnforcementToolName] = ApiEnforcementToolName.SCHEMA_DIFF
    rules: ClassVar[frozenset[ApiRule]] = frozenset({ApiRule.S039, ApiRule.S040})

    base: Path
    head: Path
    pr_diff: Path | None = None

    def pr_findings(self) -> list[ApiEnforcementFinding]:
        """One finding per removed field or shape, linked to its deleted line when there's a diff"""
        findings = removed_fields(
            json.loads(self.base.read_text()), json.loads(self.head.read_text())
        )
        if self.pr_diff is None or not self.pr_diff.exists():
            return findings
        return link_deleted_lines(findings, parse_deleted_lines(self.pr_diff.read_text()))


def main(argv: Sequence[str] | None = None) -> int:
    """Diffs the base spec against the head spec and writes the removed fields for the comment step
    `argv` the base spec, the head spec, the file to write the rows to, --kind-file, and
    optionally --pr-diff
    Returns 1 when the base spec wasn't built from the merge base, so the comment shows the check
    as failed.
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
        help="the baseline's kind, i.e build, artifact or release, from openapi-diff.sh baseline",
    )
    parser.add_argument(
        "--pr-diff",
        type=Path,
        help="the PR's .py diff, from openapi-diff.sh pr-diff",
    )
    args = parser.parse_args(argv)

    # a release can be newer than the merge base, so fields master added since would read as
    # removed by this PR. An artifact can be from below a stack this PR sits on, which would
    # blame this PR for what the stack removed
    if BaselineKind(args.kind_file.read_text().strip()) is not BaselineKind.BUILD:
        print("::error::No merge-base spec to compare with, so no response fields were checked")
        return 1

    tool = SchemaDiffApiEnforcementTool(base=args.base, head=args.head, pr_diff=args.pr_diff)
    findings = tool.pr_findings()
    tool.print_findings(findings)
    print(f"{len(findings)} response fields or shapes removed without a deprecation")
    write_findings(args.out, findings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
