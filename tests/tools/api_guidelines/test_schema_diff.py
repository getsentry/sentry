from __future__ import annotations

import json  # noqa: S003 - tools tests run without the sentry package
from pathlib import Path
from typing import Any

import pytest

from tools.api_guidelines.rules import ApiRule
from tools.api_guidelines.schema_diff import (
    SPEC_PATH,
    BaselineKind,
    main,
    operations,
    removed_fields,
)
from tools.api_guidelines.signature import BaselineSignature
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


def spec(
    schema: dict[str, Any],
    *,
    path: str = ORG,
    status: str = "200",
    deprecated: bool = False,
) -> dict[str, Any]:
    """A spec with one GET whose `status` response returns `schema`"""
    operation: dict[str, Any] = {
        "responses": {status: {"content": {"application/json": {"schema": schema}}}}
    }
    if deprecated:
        operation["deprecated"] = True
    return {"paths": {path: {"get": operation}}}


def _keys(base: dict[str, Any], head: dict[str, Any]) -> list[str | None]:
    keys: list[str | None] = []
    for row in removed_fields(base, head):
        keys.append(row["key"])
    return keys


TEAM_ROLES = array(obj(teamSlug=string(), role=string()))


@pytest.mark.parametrize(
    ("base", "head", "expected"),
    [
        pytest.param(
            spec(obj(teamRoles=TEAM_ROLES)),
            spec(obj(teamRoles=array(obj(teamSlug=string())))),
            ["200:teamRoles/items/role"],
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
            ["200:role"],
            id="top_level_removal_fires",
        ),
        pytest.param(
            spec(any_of(obj(id=string(), role=string()), obj(id=string(), role=string()))),
            spec(any_of(obj(id=string()), obj(id=string()))),
            ["200:role"],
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
            ["200:role"],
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
            ["200:role"],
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
            ["200:projects/*/slug"],
            id="removed_under_additional_properties_fires",
        ),
        pytest.param(
            spec(obj(id=string(), owner=obj(name=string(), email=string()))),
            spec(obj(id=string())),
            ["200:owner"],
            id="removing_an_object_reports_only_the_object",
        ),
        pytest.param(
            spec(obj(id=string(), role=string())),
            {"paths": {}},
            [],
            id="removed_endpoint_passes",
        ),
    ],
)
def test_removed_fields(base: dict[str, Any], head: dict[str, Any], expected: list[str]) -> None:
    assert _keys(base, head) == expected


def test_a_leftover_ref_is_a_leaf() -> None:
    leftover = spec(obj(id=string(), parent={"$ref": "#/components/schemas/Node"}))

    fields = operations(leftover)[("GET", "/api/0/organizations/{}/")].fields

    assert sorted(fields) == ["id", "parent"]


def test_a_row_names_the_base_operation_and_its_lowest_2xx() -> None:
    base = spec(obj(id=string(), role=string()), path="/api/0/organizations/{org}/")
    base["paths"]["/api/0/organizations/{org}/"]["get"]["responses"]["201"] = {
        "content": {"application/json": {"schema": obj(role=string())}}
    }

    rows = removed_fields(base, spec(obj(id=string())))

    signature = BaselineSignature(
        rule=ApiRule.S039,
        path=SPEC_PATH,
        scope="GET /api/0/organizations/{org}/",
        key="200:role",
    )
    assert len(rows) == 1
    assert rows[0]["signature"] == signature.encoded()
    assert rows[0]["scope"] == "GET /api/0/organizations/{org}/"
    assert rows[0]["key"] == "200:role"
    assert rows[0]["line"] is None
    assert rows[0]["path"] == SPEC_PATH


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

    rows = removed_fields(base, spec(obj(id=string())))

    assert len(rows) == 1
    assert rows[0]["publish_status"] == PublishStatus.PUBLIC_EXPERIMENTAL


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

    assert main(_main_args(tmp_path, BaselineKind.ARTIFACT)) == 0

    rows = json.loads(out.read_text())
    assert len(rows) == 1
    assert rows[0]["key"] == "200:role"


def test_main_fails_without_the_merge_base_spec(tmp_path: Path) -> None:
    out = tmp_path / "out" / "findings.json"

    assert main(_main_args(tmp_path, BaselineKind.RELEASE)) == 1
    assert not out.exists()
