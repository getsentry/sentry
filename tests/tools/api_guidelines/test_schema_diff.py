from __future__ import annotations

import json  # noqa: S003 - tools tests run without the sentry package
from pathlib import Path
from typing import Any

import pytest

from tools.api_guidelines.deleted_lines import DeletedLine, DeletedLineMatch
from tools.api_guidelines.rules import ApiRule
from tools.api_guidelines.schema_diff import (
    SPEC_PATH,
    BaselineKind,
    link_deleted_lines,
    main,
    operations,
    removed_fields,
)
from tools.flake8_plugin import PublishStatus

ORG = "/api/0/organizations/{organization_id_or_slug}/"


def string(*, deprecated: bool = False) -> dict[str, Any]:
    return {"type": "string", "deprecated": True} if deprecated else {"type": "string"}


def obj(*, deprecated: bool = False, **properties: dict[str, Any]) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if deprecated:
        schema["deprecated"] = True
    return schema


def array(items: dict[str, Any], *, deprecated: bool = False) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "array", "items": items}
    if deprecated:
        schema["deprecated"] = True
    return schema


def any_of(*branches: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": list(branches)}


def mapping(values: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": values}


def query(name: str, *, deprecated: bool = False) -> dict[str, Any]:
    parameter: dict[str, Any] = {"in": "query", "name": name, "schema": string()}
    if deprecated:
        parameter["deprecated"] = True
    return parameter


def spec(
    schema: dict[str, Any],
    *,
    path: str = ORG,
    status: str = "200",
    deprecated: bool = False,
    parameters: list[dict[str, Any]] | None = None,
    request: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A spec with one GET whose `status` response returns `schema`, taking `parameters` and a
    `request` JSON body
    """
    operation: dict[str, Any] = {
        "responses": {status: {"content": {"application/json": {"schema": schema}}}},
        "parameters": parameters or [],
    }
    if request is not None:
        operation["requestBody"] = {"content": {"application/json": {"schema": request}}}
    if deprecated:
        operation["deprecated"] = True
    return {"paths": {path: {"get": operation}}}


def _keys(base: dict[str, Any], head: dict[str, Any]) -> list[str]:
    """Each finding's rule and key, i.e "S039 200:role" """
    keys: list[str] = []
    for finding in removed_fields(base, head):
        keys.append(f"{finding.rule} {finding.key}")
    return keys


TEAM_ROLES = array(obj(teamSlug=string(), role=string()))


@pytest.mark.parametrize(
    ("base", "head", "expected"),
    [
        pytest.param(
            spec(obj(teamRoles=TEAM_ROLES)),
            spec(obj(teamRoles=array(obj(teamSlug=string())))),
            ["S039 200:teamRoles/items/role"],
            id="nested_removal_fires",
        ),
        pytest.param(
            spec(obj(id=string(), role=string(deprecated=True))),
            spec(obj(id=string())),
            [],
            id="deprecated_field_passes",
        ),
        pytest.param(
            spec(obj(id=string(), role=string())),
            spec(obj(id=string())),
            ["S039 200:role"],
            id="top_level_removal_fires",
        ),
        pytest.param(
            spec(any_of(obj(id=string(), role=string()), obj(id=string(), role=string()))),
            spec(any_of(obj(id=string()), obj(id=string()))),
            ["S039 200:role"],
            id="removed_from_every_anyof_branch_fires",
        ),
        pytest.param(
            spec(any_of(obj(id=string(), role=string()), obj(id=string(), role=string()))),
            spec(any_of(obj(id=string()), obj(id=string(), role=string()))),
            [],
            id="removed_from_one_branch_passes",
        ),
        pytest.param(
            spec(
                any_of(
                    obj(id=string(), role=string(deprecated=True)),
                    obj(id=string(), role=string(deprecated=True)),
                )
            ),
            spec(any_of(obj(id=string()), obj(id=string()))),
            [],
            id="deprecated_in_every_branch_passes",
        ),
        pytest.param(
            spec(
                any_of(
                    obj(id=string(), role=string(deprecated=True)),
                    obj(id=string(), role=string()),
                )
            ),
            spec(any_of(obj(id=string()), obj(id=string()))),
            ["S039 200:role"],
            id="deprecated_in_one_branch_fires",
        ),
        pytest.param(
            spec(obj(teamRoles=array(obj(teamSlug=string(), role=string()), deprecated=True))),
            spec(obj(teamRoles=array(obj(teamSlug=string()), deprecated=True))),
            [],
            id="field_under_a_deprecated_parent_passes",
        ),
        pytest.param(
            spec(obj(id=string(), role=string()), deprecated=True),
            spec(obj(id=string()), deprecated=True),
            [],
            id="field_of_a_deprecated_operation_passes",
        ),
        pytest.param(
            spec(obj(id=string(), role=string()), path="/api/0/organizations/{org}/"),
            spec(obj(id=string())),
            ["S039 200:role"],
            id="renamed_path_param_that_drops_a_field_fires",
        ),
        pytest.param(
            spec(obj(id=string(), role=string())),
            spec(obj(id=string(), role=string()), status="201"),
            [],
            id="moved_to_another_2xx_passes",
        ),
        pytest.param(
            spec(obj(projects=mapping(obj(id=string(), slug=string())))),
            spec(obj(projects=mapping(obj(id=string())))),
            ["S039 200:projects/*/slug"],
            id="removed_under_additional_properties_fires",
        ),
        pytest.param(
            spec(obj(id=string(), owner=obj(name=string(), email=string()))),
            spec(obj(id=string())),
            ["S039 200:owner"],
            id="removing_an_object_reports_only_the_object",
        ),
        pytest.param(
            spec(obj(id=string(), role=string())),
            {"paths": {}},
            [],
            id="removed_endpoint_passes",
        ),
        pytest.param(
            spec(
                any_of(obj(slug=string()), obj(name=string(), members=array(obj(email=string()))))
            ),
            spec(obj(slug=string())),
            ["S040 200:(members, name)"],
            id="removed_shape_is_one_finding",
        ),
        pytest.param(
            spec(any_of(obj(id=string(), slug=string()), obj(id=string(), name=string()))),
            spec(obj(id=string(), slug=string())),
            ["S040 200:(name)"],
            id="removed_shape_leaves_out_a_field_another_shape_shares",
        ),
        pytest.param(
            spec(obj(teams=array(any_of(obj(slug=string()), obj(name=string(), role=string()))))),
            spec(obj(teams=array(obj(slug=string())))),
            ["S040 200:teams/items(name, role)"],
            id="removed_shape_in_a_nested_union",
        ),
        pytest.param(
            spec(any_of(obj(slug=string()), obj(name=string(), role=string()))),
            spec(any_of(obj(slug=string()), obj(name=string()))),
            ["S039 200:role"],
            id="edited_shape_stays_s039",
        ),
        pytest.param(
            spec(
                any_of(
                    obj(id=string(), name=string()), obj(id=string(), name=string(), role=string())
                )
            ),
            spec(obj(id=string(), name=string())),
            ["S039 200:role"],
            id="remaining_shape_inside_the_removed_one_stays_s039",
        ),
        pytest.param(
            spec(
                any_of(
                    obj(slug=string()),
                    obj(name=string(deprecated=True), role=string(deprecated=True)),
                )
            ),
            spec(obj(slug=string())),
            [],
            id="removed_shape_of_deprecated_fields_passes",
        ),
        pytest.param(
            spec(any_of(obj(slug=string()), obj(name=string(deprecated=True), role=string()))),
            spec(obj(slug=string())),
            ["S040 200:(role)"],
            id="removed_shape_lists_only_its_fields_not_deprecated",
        ),
        pytest.param(
            spec(any_of(obj(slug=string()), obj(name=string()), mapping(string()))),
            spec(any_of(obj(slug=string()), mapping(string()))),
            ["S040 200:(name)"],
            id="object_with_no_properties_isnt_a_shape",
        ),
        pytest.param(
            spec(
                any_of(obj(slug=string()), obj(name=string())),
                parameters=[query("expand", deprecated=True)],
            ),
            spec(obj(slug=string())),
            [],
            id="removing_a_deprecated_query_param_and_its_shape_passes",
        ),
        pytest.param(
            spec(
                any_of(obj(slug=string()), obj(name=string())),
                request=obj(dataset=string(deprecated=True)),
            ),
            spec(obj(slug=string()), request=obj()),
            [],
            id="removing_a_deprecated_body_field_and_its_shape_passes",
        ),
        pytest.param(
            spec(any_of(obj(slug=string()), obj(name=string())), request=obj(dataset=string())),
            spec(obj(slug=string()), request=obj()),
            ["S040 200:(name)"],
            id="removing_a_body_field_not_deprecated_and_its_shape_fires",
        ),
        pytest.param(
            spec(
                any_of(obj(slug=string()), obj(name=string())),
                request=obj(dataset=string(deprecated=True)),
            ),
            spec(obj(slug=string()), request=obj(dataset=string(deprecated=True))),
            ["S040 200:(name)"],
            id="removing_a_shape_while_keeping_its_deprecated_body_field_fires",
        ),
        pytest.param(
            spec(
                obj(role=string(), teams=array(any_of(obj(slug=string()), obj(name=string())))),
                parameters=[query("expand", deprecated=True)],
            ),
            spec(obj(teams=array(obj(slug=string())))),
            ["S039 200:role"],
            id="removing_a_deprecated_query_param_still_reports_other_fields",
        ),
    ],
)
def test_removed_fields(base: dict[str, Any], head: dict[str, Any], expected: list[str]) -> None:
    assert _keys(base, head) == expected


def test_a_leftover_ref_is_a_leaf() -> None:
    leftover = spec(obj(id=string(), parent={"$ref": "#/components/schemas/Node"}))

    fields = operations(leftover)[("GET", "/api/0/organizations/{}/")].fields

    assert sorted(fields) == ["id", "parent"]


def test_a_finding_names_the_base_operation_and_its_lowest_2xx() -> None:
    base = spec(obj(id=string(), role=string()), path="/api/0/organizations/{org}/")
    base["paths"]["/api/0/organizations/{org}/"]["get"]["responses"]["201"] = {
        "content": {"application/json": {"schema": obj(role=string())}}
    }

    findings = removed_fields(base, spec(obj(id=string())))

    assert len(findings) == 1
    assert findings[0].rule == ApiRule.S039
    assert findings[0].scope == "GET /api/0/organizations/{org}/"
    assert findings[0].key == "200:role"
    assert findings[0].line is None
    assert findings[0].path == SPEC_PATH


def test_only_2xx_json_responses_are_compared() -> None:
    base = spec(obj(id=string()))
    responses = base["paths"][ORG]["get"]["responses"]
    responses["200"]["content"]["text/csv"] = {"schema": obj(id=string(), row=string())}
    responses["400"] = {"content": {"application/json": {"schema": obj(detail=string())}}}
    responses["default"] = {"content": {"application/json": {"schema": obj(detail=string())}}}

    assert removed_fields(base, spec(obj(id=string()))) == []


def test_an_experimental_operation_reports_as_experimental() -> None:
    base = spec(obj(id=string(), role=string()))
    base["paths"][ORG]["get"]["x-sentry-experimental"] = True

    findings = removed_fields(base, spec(obj(id=string())))

    assert len(findings) == 1
    assert findings[0].publish_status == PublishStatus.PUBLIC_EXPERIMENTAL


TEAM = "src/sentry/api/serializers/models/team.py"


def test_a_removed_field_links_to_the_line_the_pr_deleted_it_on() -> None:
    findings = removed_fields(
        spec(obj(teamRoles=TEAM_ROLES)), spec(obj(teamRoles=array(obj(teamSlug=string()))))
    )
    deleted = [
        DeletedLine(path=TEAM, line=42, text="    teamRole: str | None"),
        DeletedLine(path=TEAM, line=43, text="    role: str"),
    ]

    linked = link_deleted_lines(findings, deleted)

    assert len(linked) == 1
    assert linked[0].key == "200:teamRoles/items/role"
    assert linked[0].deleted == DeletedLineMatch(path=TEAM, line=43, field="role")


def test_linking_a_deleted_line_keeps_the_signature() -> None:
    findings = removed_fields(spec(obj(id=string(), role=string())), spec(obj(id=string())))
    deleted = [DeletedLine(path=TEAM, line=43, text="    role: str")]

    linked = link_deleted_lines(findings, deleted)

    assert linked[0].to_row()["signature"] == findings[0].to_row()["signature"]


def _main_args(tmp_path: Path, kind: BaselineKind) -> list[str]:
    base = tmp_path / "base.json"
    head = tmp_path / "head.json"
    kind_file = tmp_path / "kind"
    base.write_text(json.dumps(spec(obj(id=string(), role=string()))))
    head.write_text(json.dumps(spec(obj(id=string()))))
    kind_file.write_text(f"{kind}\n")
    return [
        str(base),
        str(head),
        str(tmp_path / "out" / "findings.json"),
        "--kind-file",
        str(kind_file),
    ]


def test_main_writes_the_rows_for_the_comment_step(tmp_path: Path) -> None:
    out = tmp_path / "out" / "findings.json"

    assert main(_main_args(tmp_path, BaselineKind.BUILD)) == 0

    rows = json.loads(out.read_text())
    assert len(rows) == 1
    assert rows[0]["key"] == "200:role"


def test_main_links_the_rows_to_the_deleted_lines(tmp_path: Path) -> None:
    out = tmp_path / "out" / "findings.json"
    diff = tmp_path / "pr_py.diff"
    diff.write_text(
        f"""\
--- a/{TEAM}
+++ b/{TEAM}
@@ -43 +42,0 @@ class TeamSerializerResponse(TypedDict):
-    role: str
"""
    )

    assert main([*_main_args(tmp_path, BaselineKind.BUILD), "--pr-diff", str(diff)]) == 0

    rows = json.loads(out.read_text())
    assert rows[0]["deleted"] == {"path": TEAM, "line": 43, "field": "role"}


def test_main_writes_unlinked_rows_when_the_diff_step_wrote_nothing(tmp_path: Path) -> None:
    out = tmp_path / "out" / "findings.json"
    missing = tmp_path / "pr_py.diff"

    assert main([*_main_args(tmp_path, BaselineKind.BUILD), "--pr-diff", str(missing)]) == 0

    rows = json.loads(out.read_text())
    assert rows[0]["deleted"] is None


@pytest.mark.parametrize("kind", [BaselineKind.ARTIFACT, BaselineKind.RELEASE])
def test_main_fails_without_a_built_merge_base_spec(tmp_path: Path, kind: BaselineKind) -> None:
    out = tmp_path / "out" / "findings.json"

    assert main(_main_args(tmp_path, kind)) == 1
    assert not out.exists()
