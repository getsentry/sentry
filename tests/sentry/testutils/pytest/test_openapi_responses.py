from pathlib import Path
from typing import Any
from unittest import mock

import meteorjson as orjson
import pytest
from django.http import HttpResponse
from django.urls import resolve

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint
from sentry.testutils.pytest import openapi_responses
from sentry.testutils.pytest.openapi_responses import (
    BODY_MISMATCH,
    REPO_ROOT,
    UNDOCUMENTED_STATUS,
    Checker,
    bundle_deprecated_docs,
    read_baseline,
)
from tools.api_guidelines import openapi_response
from tools.api_guidelines.rules import ApiRule

ISSUE = "/organizations/{organization_id_or_slug}/issues/{issue_id}/"
ISSUE_ROUTE = "^api/0/organizations/(?P<organization_id_or_slug>[^/]+)/issues/(?P<issue_id>[^/]+)/$"
SPEC: dict[str, Any] = {
    "servers": [{"url": "https://{region}.sentry.io/api/0"}],
    "paths": {
        ISSUE: {
            "get": {
                "operationId": "getIssue",
                "responses": {
                    "200": {
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Issue"}}
                        }
                    },
                    "404": {"description": "Not found"},
                },
            }
        },
        "/organizations/{organization_id_or_slug}/issues/autofix/": {
            "get": {"operationId": "literal", "responses": {"200": {"description": "ok"}}}
        },
    },
    "components": {
        "schemas": {
            "Issue": {
                "type": "object",
                "required": ["id"],
                "properties": {"id": {"type": "string"}},
            }
        }
    },
}


class IssueEndpoint(Endpoint):
    owner = ApiOwner.ISSUES
    publish_status = {"GET": ApiPublishStatus.PUBLIC}


SCOPE = (str(Path(__file__).relative_to(REPO_ROOT)), "IssueEndpoint.get")


def response(
    status: int, body: object, view_class: type | None = IssueEndpoint, route: str = ISSUE_ROUTE
) -> HttpResponse:
    resp = HttpResponse(orjson.dumps(body), status=status, content_type="application/json")
    resp.resolver_match = mock.Mock(func=mock.Mock(view_class=view_class), route=route)  # type: ignore[attr-defined]
    return resp


def get(checker: Checker, resp: HttpResponse) -> None:
    checker.check("GET", resp)


# a literal route next to ISSUE_ROUTE, whose path ISSUE's {issue_id} would also match
AUTOFIX_ROUTE = "^api/0/organizations/(?P<organization_id_or_slug>[^/]+)/issues/autofix/$"
STATS_ROUTE = "^api/0/organizations/(?P<organization_id_or_slug>[^/]+)/issues/stats/$"


def test_a_literal_route_is_checked_against_its_own_operation() -> None:
    checker = Checker(SPEC, set())
    get(checker, response(402, {}, route=AUTOFIX_ROUTE))

    assert [f.operation_id for f in checker.findings.values()] == ["literal"]


def test_an_undocumented_literal_route_is_skipped() -> None:
    checker = Checker(SPEC, set())
    get(checker, response(402, {}, route=STATS_ROUTE))

    assert (checker.checked, checker.skipped, checker.findings) == (0, 1, {})


# api-docs/openapi.json documents this route by hand, with issues in place of (?:issues|groups)
PROJECT_ISSUES = "/projects/{organization_id_or_slug}/{project_id_or_slug}/issues/"
PROJECT_ISSUES_ROUTE = "^api/0/projects/(?P<organization_id_or_slug>[^/]+)/(?P<project_id_or_slug>[^/]+)/(?:issues|groups)/$"


def test_a_route_with_a_group_is_checked_against_the_hand_written_path() -> None:
    operation = {"operationId": "listProjectIssues", "responses": {"200": {"description": "ok"}}}
    checker = Checker(SPEC | {"paths": {PROJECT_ISSUES: {"get": operation}}}, set())
    get(checker, response(402, {}, route=PROJECT_ISSUES_ROUTE))

    assert [f.operation_id for f in checker.findings.values()] == ["listProjectIssues"]


def test_a_route_outside_the_api_is_skipped() -> None:
    checker = Checker(SPEC | {"paths": {"/": {"get": {"responses": {}}}}}, set())
    get(checker, response(402, {}, route="^$"))

    assert (checker.checked, checker.skipped, checker.findings) == (0, 1, {})


def test_paths_and_methods_outside_the_schema_are_skipped() -> None:
    checker = Checker(SPEC, set())
    checker.check("POST", response(200, {}, route="^api/0/internal/rpc/user/get_many/$"))
    checker.check("DELETE", response(204, {}))
    get(checker, response(500, {}, view_class=None))
    unresolved = response(402, {})
    unresolved.resolver_match = None  # type: ignore[attr-defined]
    get(checker, unresolved)
    assert (checker.checked, checker.skipped, checker.findings) == (0, 4, {})


@pytest.mark.parametrize(
    "path", ["/api/0/organizations/acme/groups/1/", "/api/0/groups/1/", "/api/0/issues/1/"]
)
def test_alias_paths_are_checked_against_the_documented_operation(path: str) -> None:
    checker = Checker(SPEC, set())
    get(checker, response(402, {}, route=resolve(path).route))

    assert (checker.checked, checker.skipped) == (1, 0)
    finding = checker.findings[("S036", *SCOPE, "status:402")]
    assert finding.operation_id == "getIssue"


def test_routes_the_schema_doesnt_document_are_still_skipped() -> None:
    path = "/api/0/organizations/acme/issues/1/hashes/"
    checker = Checker(SPEC, set())
    get(checker, response(200, {}, route=resolve(path).route))

    assert (checker.checked, checker.skipped, checker.findings) == (0, 1, {})


def test_reports_undocumented_status_and_body_drift_keyed_by_endpoint_method() -> None:
    checker = Checker(SPEC, set())
    get(checker, response(200, {"id": "1"}))
    get(checker, response(404, {"detail": "nope"}))
    get(checker, response(402, {"code": "no_budget"}))
    get(checker, response(200, {"id": 1}))

    assert sorted(checker.findings) == [
        ("S036", *SCOPE, "status:402"),
        ("S037", *SCOPE, "status:200"),
    ]
    drift = checker.findings[("S037", *SCOPE, "status:200")]
    assert drift.owner == "issues-feed"
    assert drift.publish_status == "public"
    assert drift.new
    assert drift.message.endswith("at id: 1 is not of type 'string'")
    assert checker.exercised == {SCOPE}


def test_unpublished_operations_only_check_successful_responses() -> None:
    spec = orjson.loads(orjson.dumps(SPEC))
    spec["paths"][ISSUE]["get"]["x-sentry-publish-status"] = "private"
    checker = Checker(spec, set())
    get(checker, response(402, {"code": "no_budget"}))
    get(checker, response(201, {"id": "1"}))
    get(checker, response(200, {"id": 1}))

    assert sorted(checker.findings) == [
        ("S036", *SCOPE, "status:201"),
        ("S037", *SCOPE, "status:200"),
    ]


class PlainView:
    """A view that isn't an Endpoint, like HomeView, so it has no publish_status"""


def test_a_view_that_doesnt_declare_the_method_is_skipped() -> None:
    checker = Checker(SPEC, set())
    get(checker, response(402, {}, view_class=PlainView))

    assert (checker.checked, checker.skipped, checker.findings) == (0, 1, {})


def test_unchecked_statuses() -> None:
    checker = Checker(SPEC, set())
    for status in (304, 429, 500, 504):
        get(checker, response(status, {}))
    assert checker.findings == {}
    assert checker.exercised == {SCOPE}


def test_baselined_findings_are_not_new() -> None:
    checker = Checker(SPEC, {("S036", *SCOPE, "status:402")})
    get(checker, response(402, {}))
    get(checker, response(409, {}))

    assert [f.key for f in checker.new_in_test] == ["status:409"]


def test_read_baseline_keeps_only_runtime_rules(tmp_path: Path) -> None:
    entries = [
        {"rule": "S036", "path": "a.py", "scope": "A.get", "key": "status:402"},
        {"rule": "S026", "path": "a.py", "scope": "A.get", "key": "query:id"},
    ]
    path = tmp_path / "baseline.json"
    path.write_bytes(orjson.dumps({"entries": entries}))

    assert read_baseline(path) == {("S036", "a.py", "A.get", "status:402")}
    assert read_baseline(tmp_path / "missing.json") == set()


def test_bundle_deprecated_docs_inlines_relative_and_local_refs(tmp_path: Path) -> None:
    (tmp_path / "paths").mkdir()
    (tmp_path / "openapi.json").write_text(
        '{"paths": {"/a/": {"$ref": "paths/a.json"}}, "components": {"x": {"type": "string"}}}'
    )
    (tmp_path / "paths/a.json").write_text(
        '{"get": {"schema": {"$ref": "../openapi.json#/components/x"}}}'
    )

    assert bundle_deprecated_docs(tmp_path / "openapi.json")["paths"] == {
        "/a/": {"get": {"schema": {"type": "string"}}}
    }


@pytest.mark.parametrize("mode", ["", "off"])
def test_plugin_is_inert_without_the_env_var(mode: str) -> None:
    from django.test.client import Client

    from sentry.testutils.pytest import openapi_responses

    config = mock.Mock(spec=["pluginmanager"])
    original = Client.request
    with mock.patch.dict("os.environ", {openapi_responses.ENV_VAR: mode}):
        openapi_responses.pytest_configure(config)
    assert Client.request is original
    config.pluginmanager.register.assert_not_called()


def test_rule_codes_match_the_api_guidelines_registry() -> None:
    # src can't import tools/, so this keeps the codes in sync with tools/api_guidelines/rules.py
    assert UNDOCUMENTED_STATUS == ApiRule.S036
    assert BODY_MISMATCH == ApiRule.S037


def test_reports_carry_the_version_the_tools_read() -> None:
    # src can't import tools/, so this keeps the two in sync
    assert Checker(SPEC, set()).report()["version"] == openapi_response.REPORT_VERSION


def test_a_run_whose_schema_didnt_build_still_writes_a_report(tmp_path: Path) -> None:
    plugin = openapi_responses.Plugin("report", tmp_path / "openapi.json")
    plugin.error = "spectacular failed"
    session: Any = mock.Mock(config=object())

    with mock.patch.object(openapi_responses, "REPORT_DIR", tmp_path):
        plugin.pytest_sessionfinish(session)

    report = orjson.loads((tmp_path / "report-main.json").read_bytes())
    assert report == {"version": openapi_response.REPORT_VERSION, "error": "spectacular failed"}


def test_the_summary_lists_a_worker_that_couldnt_run_the_check(tmp_path: Path) -> None:
    report = {"checked": 3, "skipped": 1, "check_seconds": 0.5, "findings": []}
    (tmp_path / "report-gw0.json").write_bytes(orjson.dumps(report))
    # gw1 timed out waiting for the schema, so it has no findings to add up
    error = {"version": openapi_response.REPORT_VERSION, "error": "openapi.json wasn't written"}
    (tmp_path / "report-gw1.json").write_bytes(orjson.dumps(error))
    lines: list[str] = []
    terminalreporter = mock.Mock(write_line=lines.append)

    with (
        mock.patch.object(openapi_responses, "REPORT_DIR", tmp_path),
        mock.patch.object(openapi_responses, "GENERATION_FAILED", tmp_path / "openapi.failed"),
    ):
        openapi_responses.Plugin("report", tmp_path / "openapi.json").pytest_terminal_summary(
            terminalreporter, mock.Mock(spec=[])
        )

    assert lines[0] == "report-gw1 couldn't run the check: openapi.json wasn't written"
    assert lines[1].startswith("3 responses to documented operations checked, 1 not in the schema")
