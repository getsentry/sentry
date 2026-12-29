import os
from collections.abc import Iterator
from typing import Any
from unittest import TestCase
from unittest.mock import Mock, patch

import pytest
from drf_spectacular.settings import patched_settings

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint
from sentry.api.endpoints.organization_api_key_index import OrganizationApiKeyIndexEndpoint
from sentry.apidocs.error_codes import SENTRY_API_ERROR_COMPONENT, sentry_api_error_schema
from sentry.apidocs.hooks import (
    _ENDPOINT_SERVERS,
    _EXPERIMENTAL_OPERATIONS,
    _IDEMPOTENT_OPERATIONS,
    _INTERNAL_OPERATIONS,
    _OPERATION_SILOS,
    _PROJECT_SCOPE_OPERATIONS,
    EXPERIMENTAL_NOTICE,
    PUBLISH_STATUS_EXTENSION,
    CustomEndpointEnumerator,
    _fix_nullable_enums,
    custom_postprocessing_hook,
    custom_preprocessing_hook,
    relative_paths_hook,
)
from sentry.apidocs.scopes import SENTRY_API_SCOPE_COMPONENT, sentry_api_scope_schema
from sentry.apidocs.utils import INTERNAL_BUILD_ENV_VAR, SentryApiBuildError
from sentry.core.endpoints.organization_index import OrganizationIndexEndpoint
from sentry.core.endpoints.project_details import ProjectDetailsEndpoint
from sentry.core.endpoints.team_details import TeamDetailsEndpoint
from sentry.investigations.apidocs import investigation_endpoints
from sentry.issues.endpoints.group_details import GroupDetailsEndpoint
from sentry.notebooks.endpoints.base import OrganizationNotebooksBaseEndpoint


@pytest.mark.django_db
def test_investigation_schema_selects_only_private_frontend_routes() -> None:
    with patched_settings({"PREPROCESSING_HOOKS": []}):
        endpoints = CustomEndpointEnumerator().collect_endpoints()
    selected = investigation_endpoints(endpoints)
    assert (
        "/api/0/organizations/{organization_id_or_slug}/notebooks/workflow-runs/{workflow_run_id}/writer/",
        "PUT",
    ) in {(path, method) for path, _regex, method, _callback in selected}
    assert all(
        path.startswith(
            (
                "/api/0/organizations/{organization_id_or_slug}/investigations/",
                "/api/0/organizations/{organization_id_or_slug}/investigation-workflows/",
                "/api/0/organizations/{organization_id_or_slug}/notebooks/",
            )
        )
        for path, _regex, _method, _callback in selected
    )
    assert all(
        not callback.view_class.publish_status[method].is_published
        for _path, _regex, method, callback in selected
    )
    with patch("sentry.apidocs.hooks.__write_ownership_data"):
        published = custom_preprocessing_hook(endpoints)
    assert not {(entry[0], entry[2]) for entry in selected}.intersection(
        (entry[0], entry[2]) for entry in published
    )


def test_investigation_schema_keeps_unpublished_notebook_methods() -> None:
    view_class = type(
        "FakeNotebookEndpoint",
        (OrganizationNotebooksBaseEndpoint,),
        {
            "publish_status": {
                "GET": ApiPublishStatus.PRIVATE,
                "POST": ApiPublishStatus.EXPERIMENTAL,
                "PUT": ApiPublishStatus.PUBLIC_EXPERIMENTAL,
                "DELETE": ApiPublishStatus.PUBLIC,
            }
        },
    )
    callback = type("FakeCallback", (), {"view_class": view_class})
    endpoints = [
        ("/api/0/notebooks/", "/api/0/notebooks/", method, callback)
        for method in ("GET", "POST", "PUT", "DELETE")
    ]

    selected = investigation_endpoints(endpoints)

    assert [method for _path, _regex, method, _callback in selected] == ["GET", "POST"]


class EndpointServersTest(TestCase):
    def setUp(self) -> None:
        _ENDPOINT_SERVERS.clear()

    def tearDown(self) -> None:
        _ENDPOINT_SERVERS.clear()

    def test_servers_applied_to_endpoint(self) -> None:
        """Test that servers from _ENDPOINT_SERVERS are applied to matching paths."""
        _ENDPOINT_SERVERS["/api/0/seer/models/"] = [{"url": "https://{region}.sentry.io"}]

        result = {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/seer/models/": {
                    "get": {
                        "tags": ["Seer"],
                        "description": "Get models",
                        "operationId": "get models",
                        "parameters": [],
                    }
                },
                "/api/0/other/endpoint/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "Other endpoint",
                        "operationId": "get other",
                        "parameters": [],
                    }
                },
            },
        }

        processed = custom_postprocessing_hook(result, None)

        # Servers should be applied to the matching endpoint
        assert processed["paths"]["/api/0/seer/models/"]["get"]["servers"] == [
            {"url": "https://{region}.sentry.io"}
        ]
        # Servers should NOT be applied to non-matching endpoint
        assert "servers" not in processed["paths"]["/api/0/other/endpoint/"]["get"]


class RelativePathsHookTest(TestCase):
    def test_paths_are_relative_to_the_server_path(self) -> None:
        endpoint_servers = [{"url": "https://{region}.sentry.io"}]
        result = {
            "servers": [{"url": "https://{region}.sentry.io/api/0"}],
            "paths": {
                "/api/0/seer/models/": {"get": {"servers": endpoint_servers}},
                "/api/0/organizations/": {"get": {}},
            },
        }

        processed = relative_paths_hook(result, None)

        assert processed["paths"] == {
            "/seer/models/": {"get": {"servers": [{"url": "https://{region}.sentry.io/api/0"}]}},
            "/organizations/": {"get": {}},
        }
        assert endpoint_servers == [{"url": "https://{region}.sentry.io"}]

    def test_rejects_a_path_outside_the_base_path(self) -> None:
        result = {
            "servers": [{"url": "https://{region}.sentry.io/api/0"}],
            "paths": {"/oauth/token/": {}},
        }

        with pytest.raises(SentryApiBuildError, match="not under the API base path /api/0"):
            relative_paths_hook(result, None)


class PublishStatusFilterTest(TestCase):
    """Only published statuses reach the OpenAPI pipeline, and PUBLIC_EXPERIMENTAL is marked."""

    def setUp(self) -> None:
        _EXPERIMENTAL_OPERATIONS.clear()
        _OPERATION_SILOS.clear()

    def tearDown(self) -> None:
        _ENDPOINT_SERVERS.clear()
        _EXPERIMENTAL_OPERATIONS.clear()
        _OPERATION_SILOS.clear()

    def _endpoint(self, path: str, status: ApiPublishStatus) -> tuple[Any, Any, str, Any]:
        view_class = type(
            "FakeEndpoint",
            (),
            {
                "owner": ApiOwner.CRONS,
                "publish_status": {"GET": status},
                "servers": None,
            },
        )
        callback = type("FakeCallback", (), {"view_class": view_class})
        return (path, path, "GET", callback)

    @patch("sentry.apidocs.hooks.__write_ownership_data")
    def test_only_published_statuses_pass_the_filter(self, _write_ownership: Any) -> None:
        endpoints = [
            self._endpoint("/api/0/public/", ApiPublishStatus.PUBLIC),
            self._endpoint("/api/0/public-experimental/", ApiPublishStatus.PUBLIC_EXPERIMENTAL),
            self._endpoint("/api/0/experimental/", ApiPublishStatus.EXPERIMENTAL),
            self._endpoint("/api/0/private/", ApiPublishStatus.PRIVATE),
        ]

        filtered = custom_preprocessing_hook(endpoints)

        assert [path for path, _regex, _method, _cb in filtered] == [
            "/api/0/public/",
            "/api/0/public-experimental/",
        ]
        assert _EXPERIMENTAL_OPERATIONS == {("/api/0/public-experimental/", "get")}

    def test_experimental_marker_stamped_on_operation(self) -> None:
        _EXPERIMENTAL_OPERATIONS.add(("/api/0/public-experimental/", "get"))

        result = {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/public-experimental/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "An unstable endpoint",
                        "operationId": "get-unstable",
                        "parameters": [],
                    }
                },
                "/api/0/public/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "A stable endpoint",
                        "operationId": "get-stable",
                        "parameters": [],
                    }
                },
            },
        }

        processed = custom_postprocessing_hook(result, None)

        experimental = processed["paths"]["/api/0/public-experimental/"]["get"]
        assert experimental["x-sentry-experimental"] is True
        assert "x-sentry-experimental" not in processed["paths"]["/api/0/public/"]["get"]

        # The docs render the description, not the marker, so the notice is the
        # part a reader actually sees.
        assert experimental["description"] == f"{EXPERIMENTAL_NOTICE}\n\nAn unstable endpoint"
        assert processed["paths"]["/api/0/public/"]["get"]["description"] == "A stable endpoint"


@patch("sentry.apidocs.hooks.__write_ownership_data")
class IdempotentOperationsTest(TestCase):
    """Declared idempotent methods are collected for every endpoint and stamped as a marker."""

    def setUp(self) -> None:
        _IDEMPOTENT_OPERATIONS.clear()
        _OPERATION_SILOS.clear()

    def tearDown(self) -> None:
        _ENDPOINT_SERVERS.clear()
        _EXPERIMENTAL_OPERATIONS.clear()
        _IDEMPOTENT_OPERATIONS.clear()
        _OPERATION_SILOS.clear()

    def _endpoints(
        self, path: str, methods: dict[str, ApiPublishStatus], idempotent: frozenset[str] | None
    ) -> list[tuple[Any, Any, str, Any]]:
        view_class = type(
            "FakeEndpoint",
            (),
            {
                "owner": ApiOwner.CRONS,
                "publish_status": methods,
                "idempotent_methods": idempotent,
                "servers": None,
            },
        )
        callback = type("FakeCallback", (), {"view_class": view_class})
        return [(path, path, method, callback) for method in methods]

    def _operation(self, operation_id: str) -> dict[str, Any]:
        return {
            "tags": ["Events"],
            "description": "An endpoint",
            "operationId": operation_id,
            "parameters": [],
        }

    def test_only_declared_methods_are_marked(self, _write_ownership: Any) -> None:
        custom_preprocessing_hook(
            self._endpoints(
                "/api/0/assemble/",
                {"POST": ApiPublishStatus.PUBLIC, "PUT": ApiPublishStatus.PUBLIC},
                frozenset({"POST"}),
            )
        )
        result = {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/assemble/": {
                    "post": self._operation("assemble"),
                    "put": self._operation("update-assembly"),
                },
            },
        }

        processed = custom_postprocessing_hook(result, None)

        operations = processed["paths"]["/api/0/assemble/"]
        assert operations["post"]["x-sentry-idempotent"] is True
        assert "x-sentry-idempotent" not in operations["put"]

    def test_unpublished_methods_are_collected(self, _write_ownership: Any) -> None:
        filtered = custom_preprocessing_hook(
            self._endpoints(
                "/api/0/private-assemble/",
                {"POST": ApiPublishStatus.PRIVATE},
                frozenset({"POST"}),
            )
        )

        assert filtered == []
        assert _IDEMPOTENT_OPERATIONS == {("/api/0/private-assemble/", "post")}

    def test_next_build_does_not_reuse_previous_markers(self, _write_ownership: Any) -> None:
        _IDEMPOTENT_OPERATIONS.add(("/api/0/stale/", "post"))

        custom_preprocessing_hook(
            self._endpoints("/api/0/fresh/", {"POST": ApiPublishStatus.PUBLIC}, frozenset())
        )

        assert _IDEMPOTENT_OPERATIONS == set()

    def test_undeclared_method_raises(self, _write_ownership: Any) -> None:
        endpoints = self._endpoints(
            "/api/0/assemble/", {"POST": ApiPublishStatus.PUBLIC}, frozenset({"PUT"})
        )

        with pytest.raises(SentryApiBuildError, match="does not implement"):
            custom_preprocessing_hook(endpoints)

    def test_published_write_without_declaration_raises(self, _write_ownership: Any) -> None:
        endpoints = self._endpoints("/api/0/assemble/", {"POST": ApiPublishStatus.PUBLIC}, None)

        with pytest.raises(SentryApiBuildError, match="does not declare idempotent_methods"):
            custom_preprocessing_hook(endpoints)

    def test_undeclared_reads_and_private_writes_are_allowed(self, _write_ownership: Any) -> None:
        filtered = custom_preprocessing_hook(
            self._endpoints(
                "/api/0/assemble/",
                {"GET": ApiPublishStatus.PUBLIC, "POST": ApiPublishStatus.PRIVATE},
                None,
            )
        )

        assert [method for _, _, method, _ in filtered] == ["GET"]
        assert _IDEMPOTENT_OPERATIONS == set()

    def test_safe_method_raises(self, _write_ownership: Any) -> None:
        endpoints = self._endpoints(
            "/api/0/assemble/", {"GET": ApiPublishStatus.PUBLIC}, frozenset({"GET"})
        )

        with pytest.raises(SentryApiBuildError, match="safe methods"):
            custom_preprocessing_hook(endpoints)


class TestProjectScopeOperations:
    """Declared project scopes are collected per method; project paths get "path"."""

    @pytest.fixture(autouse=True)
    def isolate_metadata(self) -> Iterator[None]:
        _PROJECT_SCOPE_OPERATIONS.clear()
        _OPERATION_SILOS.clear()
        with patch("sentry.apidocs.hooks.__write_ownership_data"):
            yield
        _ENDPOINT_SERVERS.clear()
        _EXPERIMENTAL_OPERATIONS.clear()
        _IDEMPOTENT_OPERATIONS.clear()
        _PROJECT_SCOPE_OPERATIONS.clear()
        _OPERATION_SILOS.clear()

    def endpoints(
        self, path: str, methods: dict[str, ApiPublishStatus], project_scope: dict[str, str]
    ) -> list[tuple[Any, Any, str, Any]]:
        view_class = type(
            "FakeEndpoint",
            (),
            {
                "owner": ApiOwner.CRONS,
                "publish_status": methods,
                "idempotent_methods": frozenset(),
                "project_scope": project_scope,
                "servers": None,
            },
        )
        callback = type("FakeCallback", (), {"view_class": view_class})
        return [(path, path, method, callback) for method in methods]

    def operation(
        self,
        operation_id: str,
        parameters: list[dict[str, Any]] | None = None,
        response: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        operation: dict[str, Any] = {
            "tags": ["Events"],
            "description": "An endpoint",
            "operationId": operation_id,
            "parameters": parameters or [],
        }
        if response is not None:
            operation["responses"] = {
                "200": {"content": {"application/json": {"schema": response}}}
            }
        return operation

    def process(
        self, paths: dict[str, Any], components: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return custom_postprocessing_hook(
            {"components": {"schemas": components or {}}, "paths": paths}, None
        )

    project_param = {"in": "query", "name": "project", "description": "Projects"}
    project_id_response = {
        "type": "object",
        "properties": {"project": {"type": "object", "properties": {"id": {"type": "string"}}}},
    }

    def test_declared_values_are_stamped_per_method(self) -> None:
        path = "/api/0/organizations/{organization_id_or_slug}/things/"
        custom_preprocessing_hook(
            self.endpoints(
                path,
                {
                    "GET": ApiPublishStatus.PUBLIC,
                    "PUT": ApiPublishStatus.PUBLIC,
                    "POST": ApiPublishStatus.PUBLIC,
                },
                {"GET": "response:/projects/*/id", "PUT": "filter"},
            )
        )
        result = self.process(
            {
                path: {
                    "get": self.operation(
                        "get-thing", response={"$ref": "#/components/schemas/Thing"}
                    ),
                    "put": self.operation("update-things"),
                    "post": self.operation("create-thing"),
                }
            },
            components={
                "Thing": {
                    "type": "object",
                    "properties": {
                        "projects": {
                            "type": "array",
                            "items": {"type": "object", "properties": {"id": {"type": "integer"}}},
                        }
                    },
                }
            },
        )

        operations = result["paths"][path]
        assert operations["get"]["x-sentry-project-scope"] == "response:/projects/*/id"
        assert operations["put"]["x-sentry-project-scope"] == "filter"
        assert "x-sentry-project-scope" not in operations["post"]

    def test_project_paths_get_path_automatically(self) -> None:
        path = "/api/0/projects/{organization_id_or_slug}/{project_id_or_slug}/things/"
        custom_preprocessing_hook(self.endpoints(path, {"POST": ApiPublishStatus.PUBLIC}, {}))
        result = self.process({path: {"post": self.operation("create-thing")}})

        assert result["paths"][path]["post"]["x-sentry-project-scope"] == "path"

    def test_declaring_a_project_path_raises(self) -> None:
        path = "/api/0/projects/{organization_id_or_slug}/{project_id_or_slug}/things/"
        endpoints = self.endpoints(path, {"GET": ApiPublishStatus.PUBLIC}, {"GET": "filter"})

        with pytest.raises(SentryApiBuildError, match="automatically"):
            custom_preprocessing_hook(endpoints)

    @pytest.mark.parametrize(
        "published_path",
        [
            "/api/0/organizations/{organization_id_or_slug}/{var}/{issue_id}/",
            "/api/0/organizations/{organization_id_or_slug}/issues/{issue_id}/",
        ],
    )
    def test_issue_alias_keeps_its_project_scope(self, published_path: str) -> None:
        source_path = "/api/0/organizations/{organization_id_or_slug}/{var}/{issue_id}/"
        custom_preprocessing_hook(
            [(source_path, source_path, "GET", GroupDetailsEndpoint.as_view())]
        )
        result = self.process(
            {
                published_path: {
                    "get": self.operation("get-issue", response=self.project_id_response)
                }
            }
        )

        canonical_path = "/api/0/organizations/{organization_id_or_slug}/issues/{issue_id}/"
        operation = result["paths"][canonical_path]["get"]
        assert operation["x-sentry-project-scope"] == "response:/project/id"

    def test_unpublished_methods_are_collected(self) -> None:
        path = "/api/0/organizations/{organization_id_or_slug}/private-things/"
        filtered = custom_preprocessing_hook(
            self.endpoints(path, {"GET": ApiPublishStatus.PRIVATE}, {"GET": "org-metadata"})
        )

        assert filtered == []
        assert _PROJECT_SCOPE_OPERATIONS == {(path, "get"): "org-metadata"}

    def test_next_build_does_not_reuse_previous_values(self) -> None:
        _PROJECT_SCOPE_OPERATIONS[("/api/0/stale/", "get")] = "filter"

        custom_preprocessing_hook(
            self.endpoints("/api/0/fresh/", {"GET": ApiPublishStatus.PUBLIC}, {})
        )

        assert _PROJECT_SCOPE_OPERATIONS == {}

    def test_undeclared_method_raises(self) -> None:
        endpoints = self.endpoints(
            "/api/0/things/", {"GET": ApiPublishStatus.PUBLIC}, {"PUT": "filter"}
        )

        with pytest.raises(SentryApiBuildError, match="does not implement"):
            custom_preprocessing_hook(endpoints)

    @pytest.mark.parametrize(
        ("method", "value", "error"),
        [
            ("GET", "path", "the value must be"),
            ("GET", "projects", "the value must be"),
            ("PUT", "org-metadata", "org-metadata is only for GET"),
            ("PUT", "response:/project/id", "response: is only for GET"),
            ("GET", "response:", "JSON pointer"),
            ("GET", "response:project/id", "JSON pointer"),
            ("GET", "response:/project~2/id", "JSON pointer"),
        ],
    )
    def test_invalid_value_raises(self, method: str, value: str, error: str) -> None:
        endpoints = self.endpoints(
            "/api/0/things/", {method: ApiPublishStatus.PUBLIC}, {method: value}
        )

        with pytest.raises(SentryApiBuildError, match=error):
            custom_preprocessing_hook(endpoints)

    def test_documented_project_parameter_derives_filter(self) -> None:
        path = "/api/0/organizations/{organization_id_or_slug}/things/"
        custom_preprocessing_hook(
            self.endpoints(
                path, {"GET": ApiPublishStatus.PUBLIC, "PUT": ApiPublishStatus.PUBLIC}, {}
            )
        )
        result = self.process(
            {
                path: {
                    "get": self.operation("list-things", [self.project_param]),
                    "put": self.operation("update-things"),
                }
            }
        )

        assert result["paths"][path]["get"]["x-sentry-project-scope"] == "filter"
        assert "x-sentry-project-scope" not in result["paths"][path]["put"]

    def test_declaration_wins_over_derived_filter(self) -> None:
        path = "/api/0/organizations/{organization_id_or_slug}/things/{thing_id}/"
        custom_preprocessing_hook(
            self.endpoints(path, {"GET": ApiPublishStatus.PUBLIC}, {"GET": "response:/project/id"})
        )
        result = self.process(
            {
                path: {
                    "get": self.operation(
                        "get-thing", [self.project_param], self.project_id_response
                    )
                }
            }
        )

        assert result["paths"][path]["get"]["x-sentry-project-scope"] == "response:/project/id"

    def test_project_path_wins_over_derived_filter(self) -> None:
        path = "/api/0/projects/{organization_id_or_slug}/{project_id_or_slug}/things/"
        custom_preprocessing_hook(self.endpoints(path, {"GET": ApiPublishStatus.PUBLIC}, {}))
        result = self.process({path: {"get": self.operation("list-things", [self.project_param])}})

        assert result["paths"][path]["get"]["x-sentry-project-scope"] == "path"

    @pytest.mark.parametrize(
        "pointer",
        [
            "/project/id",
            "/project/name",
            "/project",
            "/projects/*/id",
            "/project/id/value",
        ],
    )
    def test_pointer_missing_from_response_raises(self, pointer: str) -> None:
        path = "/api/0/organizations/{organization_id_or_slug}/things/{thing_id}/"
        custom_preprocessing_hook(
            self.endpoints(path, {"GET": ApiPublishStatus.PUBLIC}, {"GET": f"response:{pointer}"})
        )
        response = {
            "type": "object",
            "properties": {
                "project": {"type": "object", "properties": {"slug": {"type": "string"}}}
            },
        }
        if pointer == "/project/id/value":
            response = self.project_id_response

        with pytest.raises(SentryApiBuildError, match="does not point to a string or integer"):
            self.process({path: {"get": self.operation("get-thing", response=response)}})

    def test_pointer_follows_refs_and_union_branches(self) -> None:
        path = "/api/0/organizations/{organization_id_or_slug}/things/{thing_id}/"
        custom_preprocessing_hook(
            self.endpoints(
                path, {"GET": ApiPublishStatus.PUBLIC}, {"GET": "response:/data/project~1id"}
            )
        )
        components = {
            "Thing": {
                "type": "object",
                "properties": {
                    "data": {
                        "allOf": [{"$ref": "#/components/schemas/ThingData"}],
                        "nullable": True,
                    }
                },
            },
            "ThingData": {
                "type": "object",
                "properties": {"project/id": {"oneOf": [{"type": "string"}, {"type": "integer"}]}},
            },
        }
        result = self.process(
            {
                path: {
                    "get": self.operation(
                        "get-thing", response={"$ref": "#/components/schemas/Thing"}
                    )
                }
            },
            components,
        )

        assert (
            result["paths"][path]["get"]["x-sentry-project-scope"] == "response:/data/project~1id"
        )


class SummaryUniquenessTest(TestCase):
    def _operation(self, summary: str) -> dict[str, Any]:
        return {
            "tags": ["Events"],
            "description": "An endpoint",
            "operationId": summary.lower().replace(" ", "-"),
            "summary": summary,
            "parameters": [],
        }

    def test_duplicate_summary_raises(self) -> None:
        result = {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/foo/": {"get": self._operation("List Foos")},
                "/api/0/bar/": {"get": self._operation("List Foos")},
            },
        }
        with pytest.raises(SentryApiBuildError):
            custom_postprocessing_hook(result, None)

    def test_unique_summaries_pass(self) -> None:
        result = {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/foo/": {"get": self._operation("List Foos")},
                "/api/0/bar/": {"get": self._operation("List Bars")},
            },
        }
        # Should not raise.
        custom_postprocessing_hook(result, None)


class MapRequestBodyTest(TestCase):
    """A body keyed by arbitrary strings documents the fields of its values."""

    def _result(self, value_properties: dict[str, Any]) -> dict[str, Any]:
        return {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/assemble/": {
                    "post": {
                        "tags": ["Events"],
                        "description": "An endpoint",
                        "operationId": "assemble",
                        "parameters": [],
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "additionalProperties": {
                                            "type": "object",
                                            "properties": value_properties,
                                        },
                                    }
                                }
                            }
                        },
                    }
                }
            },
        }

    def test_undescribed_value_field_raises(self) -> None:
        with pytest.raises(SentryApiBuildError, match="'name' is missing a description"):
            custom_postprocessing_hook(self._result({"name": {"type": "string"}}), None)

    def test_described_value_fields_pass(self) -> None:
        # Should not raise.
        custom_postprocessing_hook(
            self._result({"name": {"type": "string", "description": "The file name."}}), None
        )


class FixIssueRoutesTest(TestCase):
    def test_issue_route_fixes(self) -> None:
        BEFORE = {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/organizations/{organization_id_or_slug}/{var}/{issue_id}/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "Get issues",
                        "operationId": "get issue",
                        "parameters": [
                            {
                                "in": "path",
                                "name": "organization_id_or_slug",
                                "schema": {"type": "string"},
                                "description": "The ID or slug of the organization the resource belongs to.",
                                "required": True,
                            },
                            {
                                "in": "path",
                                "name": "var",
                                "schema": {"type": "string"},
                                "description": "Issues or groups",
                                "required": True,
                            },
                        ],
                    }
                },
                "/api/0/{var}/{issue_id}/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "Get issues",
                        "operationId": "get issue",
                        "parameters": [
                            {
                                "in": "path",
                                "name": "var",
                                "schema": {"type": "string"},
                                "description": "Issues or groups",
                                "required": True,
                            },
                        ],
                    }
                },
                "/api/0/some/path/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "Something else",
                        "operationId": "get something",
                        "parameters": [],
                    }
                },
            },
        }

        # Issue route with /organizations/{organization_id_or_slug}/ should be removed
        # Issue route with /{var}/{issue_id}/ should be renamed to /issues/{issue_id}/
        # "var" and "organization_id_or_slug" path parameters should be removed
        AFTER = {
            "paths": {
                "/api/0/some/path/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "Something else",
                        "operationId": "get something",
                        "parameters": [],
                        "x-sentry-routing": {"silo": "unknown"},
                    }
                },
                "/api/0/organizations/{organization_id_or_slug}/issues/{issue_id}/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "Get issues",
                        "operationId": "get issue",
                        "parameters": [],
                        "x-sentry-routing": {"silo": "unknown"},
                    }
                },
            },
            "components": {
                "schemas": {
                    SENTRY_API_ERROR_COMPONENT: sentry_api_error_schema(),
                    SENTRY_API_SCOPE_COMPONENT: sentry_api_scope_schema(),
                }
            },
        }
        assert custom_postprocessing_hook(BEFORE, None) == AFTER

    def test_shared_issue_route_fixes(self) -> None:
        operation = {
            "tags": ["Events"],
            "description": "Get a shared issue",
            "operationId": "get shared issue",
            "parameters": [
                {
                    "in": "path",
                    "name": "var",
                    "schema": {"type": "string"},
                    "description": "Issues or groups",
                    "required": True,
                },
            ],
        }
        BEFORE = {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/organizations/{organization_id_or_slug}/shared/{var}/{share_id}/": {
                    "get": operation
                },
            },
        }

        result = custom_postprocessing_hook(BEFORE, None)

        assert list(result["paths"]) == [
            "/api/0/organizations/{organization_id_or_slug}/shared/issues/{share_id}/"
        ]
        assert next(iter(result["paths"].values()))["get"]["parameters"] == []


class UnannotatedRoutingEndpoint(Endpoint):
    owner = ApiOwner.CRONS
    publish_status = {"GET": ApiPublishStatus.PUBLIC_EXPERIMENTAL}


class TestOperationRouting:
    @pytest.fixture(autouse=True)
    def isolate_metadata(self) -> Iterator[None]:
        _ENDPOINT_SERVERS.clear()
        _EXPERIMENTAL_OPERATIONS.clear()
        _OPERATION_SILOS.clear()
        with patch("sentry.apidocs.hooks.__write_ownership_data"):
            yield
        _ENDPOINT_SERVERS.clear()
        _EXPERIMENTAL_OPERATIONS.clear()
        _OPERATION_SILOS.clear()

    def operation(self, parameters: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return {
            "tags": ["Events"],
            "description": "An endpoint",
            "operationId": "example",
            "parameters": parameters or [],
        }

    def parameter(self, name: str, location: str = "path") -> dict[str, Any]:
        return {"name": name, "in": location, "description": "Organization", "required": True}

    def process(self, paths: dict[str, Any]) -> dict[str, Any]:
        return custom_postprocessing_hook({"components": {"schemas": {}}, "paths": paths}, None)

    @pytest.mark.parametrize(
        ("path", "view", "expected"),
        [
            (
                "/api/0/teams/{organization_id_or_slug}/{team_id_or_slug}/",
                TeamDetailsEndpoint,
                {"silo": "cell", "organizationParameter": "organization_id_or_slug"},
            ),
            (
                "/api/0/projects/{organization_id_or_slug}/{project_id_or_slug}/",
                ProjectDetailsEndpoint,
                {"silo": "cell", "organizationParameter": "organization_id_or_slug"},
            ),
            ("/api/0/organizations/", OrganizationIndexEndpoint, {"silo": "both"}),
            ("/api/0/unannotated/", UnannotatedRoutingEndpoint, {"silo": "unknown"}),
        ],
    )
    def test_declared_availability(
        self, path: str, view: type[Endpoint], expected: dict[str, str]
    ) -> None:
        endpoint = (path, path, "GET", view.as_view())
        assert custom_preprocessing_hook([endpoint]) == [endpoint]
        result = self.process(
            {path: {"get": self.operation([self.parameter("organization_id_or_slug")])}}
        )
        assert result["paths"][path]["get"]["x-sentry-routing"] == expected

    def test_existing_appended_private_operation_keeps_its_control_annotation(self) -> None:
        path = "/api/0/organizations/{organization_id_or_slug}/api-keys/"
        endpoint = (path, path, "GET", OrganizationApiKeyIndexEndpoint.as_view())

        # Simulate a legacy operation supplied through APPEND_PATHS. Recording
        # routing must not cause preprocessing to publish new private operations.
        assert custom_preprocessing_hook([endpoint]) == []
        result = self.process(
            {path: {"get": self.operation([self.parameter("organization_id_or_slug")])}}
        )
        assert result["paths"][path]["get"]["x-sentry-routing"] == {
            "silo": "control",
            "organizationParameter": "organization_id_or_slug",
        }

    def test_metadata_does_not_leak_between_methods(self) -> None:
        path = "/api/0/teams/{organization_id_or_slug}/{team_id_or_slug}/"
        custom_preprocessing_hook([(path, path, "GET", TeamDetailsEndpoint.as_view())])
        result = self.process({path: {"get": self.operation(), "post": self.operation()}})

        assert result["paths"][path]["get"]["x-sentry-routing"] == {"silo": "cell"}
        assert result["paths"][path]["post"]["x-sentry-routing"] == {"silo": "unknown"}

    @pytest.mark.parametrize(
        ("path", "parameters", "expected"),
        [
            (
                "/api/0/arbitrary/{organization_slug}/",
                [("organization_slug", "path")],
                {"silo": "unknown", "organizationParameter": "organization_slug"},
            ),
            ("/api/0/organizations/", [("organization_id_or_slug", "query")], {"silo": "unknown"}),
            ("/api/0/no-placeholder/", [("organization_slug", "path")], {"silo": "unknown"}),
            ("/api/0/{organization_slug}/", [], {"silo": "unknown"}),
            (
                "/api/0/{organization_slug}/{organization_id_or_slug}/",
                [("organization_slug", "path"), ("organization_id_or_slug", "path")],
                {"silo": "unknown"},
            ),
        ],
    )
    def test_only_unambiguous_real_path_parameters_identify_the_organization(
        self, path: str, parameters: list[tuple[str, str]], expected: dict[str, str]
    ) -> None:
        result = self.process(
            {
                path: {
                    "get": self.operation([self.parameter(*parameter) for parameter in parameters])
                }
            }
        )
        assert result["paths"][path]["get"]["x-sentry-routing"] == expected

    @pytest.mark.parametrize(
        "published_path",
        [
            "/api/0/organizations/{organization_id_or_slug}/{var}/{issue_id}/",
            "/api/0/organizations/{organization_id_or_slug}/issues/{issue_id}/",
        ],
    )
    def test_issue_alias_and_already_canonical_appended_operation_keep_routing(
        self, published_path: str
    ) -> None:
        source_path = "/api/0/organizations/{organization_id_or_slug}/{var}/{issue_id}/"
        custom_preprocessing_hook(
            [(source_path, source_path, "GET", GroupDetailsEndpoint.as_view())]
        )
        operation = self.operation([self.parameter("organization_id_or_slug")])
        # GroupDetailsEndpoint's project_scope points into its response.
        operation["responses"] = {
            "200": {
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "object",
                            "properties": {
                                "project": {
                                    "type": "object",
                                    "properties": {"id": {"type": "string"}},
                                }
                            },
                        }
                    }
                }
            }
        }
        result = self.process({published_path: {"get": operation}})
        canonical_path = "/api/0/organizations/{organization_id_or_slug}/issues/{issue_id}/"
        assert result["paths"][canonical_path]["get"]["x-sentry-routing"] == {
            "silo": "cell",
            "organizationParameter": "organization_id_or_slug",
        }

    def test_excluded_legacy_issue_route_does_not_classify_canonical_route(self) -> None:
        legacy_path = "/api/0/{var}/{issue_id}/"
        assert (
            custom_preprocessing_hook(
                [(legacy_path, legacy_path, "GET", GroupDetailsEndpoint.as_view())]
            )
            == []
        )
        canonical_path = "/api/0/organizations/{organization_id_or_slug}/issues/{issue_id}/"
        result = self.process({canonical_path: {"get": self.operation()}})
        assert result["paths"][canonical_path]["get"]["x-sentry-routing"] == {"silo": "unknown"}

    def test_experimental_and_routing_metadata_coexist(self) -> None:
        path = "/api/0/example/"
        custom_preprocessing_hook([(path, path, "GET", UnannotatedRoutingEndpoint.as_view())])
        result = self.process({path: {"get": self.operation()}})
        operation = result["paths"][path]["get"]

        assert operation["x-sentry-experimental"] is True
        assert operation["x-sentry-routing"] == {"silo": "unknown"}

    def test_next_schema_build_does_not_reuse_previous_routing(self) -> None:
        path = "/api/0/teams/{organization_id_or_slug}/{team_id_or_slug}/"
        custom_preprocessing_hook([(path, path, "GET", TeamDetailsEndpoint.as_view())])
        first = self.process({path: {"get": self.operation()}})
        assert first["paths"][path]["get"]["x-sentry-routing"] == {"silo": "cell"}

        custom_preprocessing_hook([])
        second = self.process({path: {"get": self.operation()}})
        assert second["paths"][path]["get"]["x-sentry-routing"] == {"silo": "unknown"}


class FixNullableEnumsTest(TestCase):
    def test_adds_null_to_nullable_enum(self) -> None:
        schema = {"enum": ["a", "b"], "type": "string", "nullable": True}
        _fix_nullable_enums(schema)
        assert schema["enum"] == ["a", "b", None]

    def test_does_not_duplicate_null(self) -> None:
        schema = {"enum": ["a", None], "type": "string", "nullable": True}
        _fix_nullable_enums(schema)
        assert schema["enum"] == ["a", None]

    def test_ignores_non_nullable_enum(self) -> None:
        schema = {"enum": ["a", "b"], "type": "string"}
        _fix_nullable_enums(schema)
        assert schema["enum"] == ["a", "b"]

    def test_ignores_nullable_without_enum(self) -> None:
        schema = {"type": "string", "nullable": True}
        _fix_nullable_enums(schema)
        assert schema == {"type": "string", "nullable": True}

    def test_recurses_into_nested_dicts_and_lists(self) -> None:
        result = {
            "components": {
                "schemas": {
                    "Group": {
                        "properties": {
                            "substatus": {
                                "enum": ["ongoing", "new"],
                                "type": "string",
                                "nullable": True,
                            },
                            "status": {
                                "enum": ["resolved", "unresolved"],
                                "type": "string",
                            },
                        }
                    }
                }
            },
            "anyOfExample": [
                {"enum": ["x"], "nullable": True},
                {"type": "object", "nullable": True},
            ],
        }
        _fix_nullable_enums(result)
        # Nullable enums gain null wherever they are nested (deep in dicts and inside
        # lists); the non-nullable enum and the nullable-but-enumless schema are left
        # untouched.
        assert result == {
            "components": {
                "schemas": {
                    "Group": {
                        "properties": {
                            "substatus": {
                                "enum": ["ongoing", "new", None],
                                "type": "string",
                                "nullable": True,
                            },
                            "status": {
                                "enum": ["resolved", "unresolved"],
                                "type": "string",
                            },
                        }
                    }
                }
            },
            "anyOfExample": [
                {"enum": ["x", None], "nullable": True},
                {"type": "object", "nullable": True},
            ],
        }


class TestInternalBuild:
    """The internal spec adds unpublished methods that declare a schema, for their types."""

    @pytest.fixture(autouse=True)
    def internal_build(self) -> Iterator[None]:
        with (
            patch.dict(os.environ, {INTERNAL_BUILD_ENV_VAR: "1"}),
            patch("sentry.apidocs.hooks.__write_ownership_data"),
        ):
            yield
        _ENDPOINT_SERVERS.clear()
        _EXPERIMENTAL_OPERATIONS.clear()
        _IDEMPOTENT_OPERATIONS.clear()
        _INTERNAL_OPERATIONS.clear()
        _OPERATION_SILOS.clear()
        _PROJECT_SCOPE_OPERATIONS.clear()

    def endpoint(
        self, path: str, status: ApiPublishStatus, **attributes: Any
    ) -> tuple[str, str, str, Any]:
        view_class = type(
            "FakeEndpoint",
            (),
            {
                "__module__": "sentry.api.endpoints.fake",
                "owner": ApiOwner.CRONS,
                "publish_status": {"GET": status},
                "servers": None,
                **attributes,
            },
        )
        callback = type("FakeCallback", (), {"view_class": view_class})
        return (path, path, "GET", callback)

    def test_adds_unpublished_methods_that_declare_a_schema(self) -> None:
        def get(self: Any, request: Any) -> None:
            pass

        # what @extend_schema leaves on a handler
        get.kwargs = {"schema": object()}  # type: ignore[attr-defined]

        filtered = custom_preprocessing_hook(
            [
                self.endpoint("/api/0/public/", ApiPublishStatus.PUBLIC),
                self.endpoint("/api/0/method/", ApiPublishStatus.PRIVATE, get=get),
                self.endpoint("/api/0/class/", ApiPublishStatus.EXPERIMENTAL, schema=object()),
                self.endpoint("/api/0/undocumented/", ApiPublishStatus.PRIVATE),
            ]
        )

        assert [path for path, *_ in filtered] == [
            "/api/0/public/",
            "/api/0/method/",
            "/api/0/class/",
        ]
        assert _INTERNAL_OPERATIONS == {
            ("/api/0/method/", "get"): ApiPublishStatus.PRIVATE,
            ("/api/0/class/", "get"): ApiPublishStatus.EXPERIMENTAL,
        }

    def test_marks_publish_status_and_skips_reference_checks_for_unpublished(self) -> None:
        _INTERNAL_OPERATIONS[("/api/0/private/", "get")] = ApiPublishStatus.PRIVATE
        body = {"200": {"content": {"application/json": {"schema": {"type": "object"}}}}}
        result = {
            "components": {"schemas": {}},
            "paths": {
                "/api/0/public/": {
                    "get": {
                        "tags": ["Events"],
                        "description": "Documented",
                        "operationId": "public",
                        "parameters": [],
                        "responses": body,
                    }
                },
                # without a tag or a description, a published operation fails the build
                "/api/0/private/": {
                    "get": {"operationId": "private", "parameters": [], "responses": body}
                },
            },
        }

        paths = custom_postprocessing_hook(result, None)["paths"]

        assert paths["/api/0/public/"]["get"][PUBLISH_STATUS_EXTENSION] == "public"
        assert paths["/api/0/private/"]["get"][PUBLISH_STATUS_EXTENSION] == "private"

    def test_hand_written_docs_of_an_unpublished_method_are_public(self) -> None:
        path = "/api/0/hand-written/"
        _INTERNAL_OPERATIONS[(path, "get")] = ApiPublishStatus.PRIVATE
        operation: dict[str, Any] = {
            "tags": ["Events"],
            "description": "Documented",
            "operationId": "handWritten",
            "parameters": [],
            "responses": {"200": {"description": "ok"}},
        }
        docs = {path: {"get": operation}}
        result = {"components": {"schemas": {}}, "paths": docs}

        with patch("sentry.apidocs.hooks.spectacular_settings", Mock(APPEND_PATHS=docs)):
            paths = custom_postprocessing_hook(result, None)["paths"]

        assert paths[path]["get"][PUBLISH_STATUS_EXTENSION] == "public"

    def test_drops_unpublished_operations_that_describe_no_success(self) -> None:
        body = {"content": {"application/json": {"schema": {"type": "object"}}}}
        responses = {
            "body": {"200": body},
            "no-content": {"204": {"description": "No response body"}},
            # drf-spectacular's fallback for a method it can't read
            "fallback": {"200": {"description": "No response body"}},
            "errors-only": {"403": {"description": "Forbidden"}},
            "{var}": {"200": body},
        }
        result: dict[str, Any] = {"components": {"schemas": {}}, "paths": {}}
        for name, operation_responses in responses.items():
            path = f"/api/0/{name}/"
            _INTERNAL_OPERATIONS[(path, "get")] = ApiPublishStatus.PRIVATE
            result["paths"][path] = {
                "get": {"operationId": name, "parameters": [], "responses": operation_responses}
            }

        paths = custom_postprocessing_hook(result, None)["paths"]

        assert sorted(paths) == ["/api/0/body/", "/api/0/no-content/"]
