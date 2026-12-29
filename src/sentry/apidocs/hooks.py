import json  # noqa: S003
import os
import re
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any, Literal, NotRequired, TypedDict, cast
from urllib.parse import urlsplit

from django.http import HttpResponseBase
from drf_spectacular.generators import EndpointEnumerator, SchemaGenerator
from drf_spectacular.settings import spectacular_settings

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.apidocs.api_ownership_allowlist_dont_modify import API_OWNERSHIP_ALLOWLIST_DONT_MODIFY
from sentry.apidocs.build import OPENAPI_TAGS
from sentry.apidocs.error_codes import SENTRY_API_ERROR_COMPONENT, sentry_api_error_schema
from sentry.apidocs.omission_apply import OmissionError
from sentry.apidocs.omission_guard import (
    check_schema_omissions,
    omissions_disabled,
    omissions_enabled,
    recording_omissions,
)
from sentry.apidocs.scopes import SENTRY_API_SCOPE_COMPONENT, sentry_api_scope_schema
from sentry.apidocs.utils import SentryApiBuildError, is_internal_build
from sentry.silo.base import SiloLimit, SiloMode

HTTP_METHOD_NAME = Literal[
    "GET", "POST", "PUT", "OPTIONS", "HEAD", "DELETE", "TRACE", "CONNECT", "PATCH"
]
HTTP_METHODS_SET = set[HTTP_METHOD_NAME]


class EndpointRegistryType(TypedDict):
    methods: HTTP_METHODS_SET


PUBLIC_ENDPOINTS: dict[str, EndpointRegistryType] = {}

_DEFINED_TAG_SET = {t["name"] for t in OPENAPI_TAGS}
_OWNERSHIP_FILE = "api_ownership_stats_dont_modify.json"

# path prefixes to exclude
# this is useful if we're duplicating an endpoint for legacy purposes
# but do not want to document it
EXCLUSION_PATH_PREFIXES = [
    "/api/0/monitors/",
    # Legacy aliases for the documented agents/conversations endpoints.
    "/api/0/organizations/{organization_id_or_slug}/ai-conversations/",
    # Issue URLS have an expression of group|issue that resolves to `var`
    "/api/0/{var}/{issue_id}/",
]


def __get_line_count_for_team_stats(team_stats: Mapping[ApiPublishStatus, set[str]]) -> int:
    """
    Returns number of lines it takes to write ownership for each team.
    For example returns 15 for:
    enterprise: {
        block_start: {line_number_for_enterprise},
        public=[ExamplePublicEndpoint::GET],
        private=[ExamplePrivateEndpoint::GET],
        experimental=[ExampleExperimentalEndpoint::GET],
        public_experimental=[ExamplePublicExperimentalEndpoint::GET]
    }
    """

    # Add 3 lines for team name, block_start and }
    line_count = 3
    for group in team_stats:
        if len(team_stats[group]) == 0:
            line_count += 1
        else:
            line_count += len(team_stats[group]) + 2
    return line_count


def __write_ownership_data(
    ownership_data: dict[ApiOwner, dict[ApiPublishStatus, set[str]]],
) -> None:
    """
    Writes API ownership for all the teams in _OWNERSHIP_FILE.
    This file is used by Sentaur slack bot to inform teams on status of their APIs
    """
    processed_data: dict[str, dict[str, int | list[str]]] = {}
    index = 2
    for team in ownership_data:
        # sorting APIs list so it doesn't trigger file change on every commit
        processed_data[team.value] = {
            "block_start": index,
            ApiPublishStatus.PUBLIC.value: sorted(ownership_data[team][ApiPublishStatus.PUBLIC]),
            ApiPublishStatus.PRIVATE.value: sorted(ownership_data[team][ApiPublishStatus.PRIVATE]),
            ApiPublishStatus.EXPERIMENTAL.value: sorted(
                ownership_data[team][ApiPublishStatus.EXPERIMENTAL]
            ),
            ApiPublishStatus.PUBLIC_EXPERIMENTAL.value: sorted(
                ownership_data[team][ApiPublishStatus.PUBLIC_EXPERIMENTAL]
            ),
        }
        index += __get_line_count_for_team_stats(ownership_data[team])
    dir = os.path.dirname(os.path.realpath(__file__))
    file_to_write = open(f"{dir}/{_OWNERSHIP_FILE}", "w")
    file_to_write.writelines(json.dumps(processed_data, indent=4))
    file_to_write.write("\n")
    file_to_write.close()


class CustomEndpointEnumerator(EndpointEnumerator):
    _non_capturing = re.compile(r"\(\?:[a-z-]+\|[a-z-]+\)")

    def collect_endpoints(self) -> list[tuple[str, str, str, Callable[..., HttpResponseBase]]]:
        enumerate_endpoints = cast(
            "Callable[[], list[tuple[str, str, str, Callable[..., HttpResponseBase]]]]",
            self.get_api_endpoints,
        )
        return enumerate_endpoints()

    def get_path_from_regex(self, path_regex: str) -> str:
        # User feedback routes also answer to the legacy `user-reports` name, which isn't documented.
        path_regex = path_regex.replace("(?:user-feedback|user-reports)", "user-feedback")
        # Issue notes also answer to the legacy `comments` name, which isn't documented.
        path_regex = path_regex.replace("(?:notes|comments)", "notes")
        # django 4.x changes to simplify_regex breaks these urls
        path_regex = self._non_capturing.sub("{var}", path_regex)
        return cast("Callable[[str], str]", super().get_path_from_regex)(path_regex)


class CustomGenerator(SchemaGenerator):
    endpoint_inspector_cls = CustomEndpointEnumerator

    def __init__(self, *args: object, **kwargs: object) -> None:
        cast("Callable[..., None]", super().__init__)(*args, **kwargs)

    def get_schema(self, request: Any = None, public: bool = False) -> dict[str, Any]:
        """Build the schema, then prove its omissions changed only what they declare.

        The baseline is a second build, on a fresh registry, with omissions off."""
        baseline_generator = type(self)(
            patterns=self.patterns, urlconf=self.urlconf, api_version=self.api_version
        )
        get_schema = cast("Callable[..., Any]", SchemaGenerator.get_schema)
        super_get_schema = cast("Callable[..., Any]", super().get_schema)
        with omissions_disabled():
            baseline = cast("dict[str, Any]", get_schema(baseline_generator, request, public))
        with recording_omissions() as recorded:
            schema = cast("dict[str, Any]", super_get_schema(request, public))
        try:
            check_schema_omissions(baseline, schema, recorded)
        except OmissionError as exc:
            raise SentryApiBuildError(str(exc)) from exc
        return schema


# Collected during preprocessing, used in postprocessing
_ENDPOINT_SERVERS: dict[str, list[dict[str, Any]]] = {}

# (path, lowercased method) pairs published as PUBLIC_EXPERIMENTAL. Preprocessing only
# filters endpoint tuples, so the marker has to be stamped onto the operation later.
_EXPERIMENTAL_OPERATIONS: set[tuple[str, str]] = set()

# Unpublished (path, lowercased method) pairs that the internal build adds, with their
# status. Postprocessing marks every operation of that build with PUBLISH_STATUS_EXTENSION.
_INTERNAL_OPERATIONS: dict[tuple[str, str], ApiPublishStatus] = {}

PUBLISH_STATUS_EXTENSION = "x-sentry-publish-status"

DeclaredSilo = Literal["control", "cell", "both", "unknown"]


class RoutingMetadata(TypedDict):
    silo: DeclaredSilo
    organizationParameter: NotRequired[str]


# (canonical path, lowercased method) pairs whose endpoint lists the method in
# `idempotent_methods`. Collected for unpublished endpoints too, like silos.
_IDEMPOTENT_OPERATIONS: set[tuple[str, str]] = set()

# RFC 9110 9.2.1: these never change server state, so clients may always resend them.
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

# (canonical path, lowercased method) -> the endpoint's `project_scope` value for the
# method. Collected for unpublished endpoints too, like silos.
_PROJECT_SCOPE_OPERATIONS: dict[tuple[str, str], str] = {}

_PROJECT_PATH_PARAMETER = "{project_id_or_slug}"
_PROJECT_SCOPE_RESPONSE_PREFIX = "response:"
# RFC 6901: each segment escapes "~" as "~0" and "/" as "~1". A "*" segment is
# also allowed and matches every element of an array.
_JSON_POINTER = re.compile(r"(/([^/~]|~[01])*)+")


def _project_scope_error(method: str, value: str) -> str | None:
    if value in ("filter", "org-metadata"):
        if value == "org-metadata" and method != "GET":
            return "org-metadata is only for GET"
        return None
    if value.startswith(_PROJECT_SCOPE_RESPONSE_PREFIX):
        if method != "GET":
            return "response: is only for GET"
        if not _JSON_POINTER.fullmatch(value.removeprefix(_PROJECT_SCOPE_RESPONSE_PREFIX)):
            return "response: must be followed by a JSON pointer such as /project/id"
        return None
    return 'the value must be "filter", "org-metadata", or "response:<JSON pointer>"'


def _takes_project_filter(operation: Mapping[str, Any]) -> bool:
    return any(
        param.get("in") == "query" and param.get("name") == "project"
        for param in operation.get("parameters", [])
    )


def _schemas_at_pointer(
    schema: Mapping[str, Any], segments: list[str], components: Mapping[str, Any]
) -> list[Mapping[str, Any]]:
    """Every schema that a JSON pointer can reach, across $ref, allOf, oneOf, and anyOf."""
    while "$ref" in schema:
        schema = components[schema["$ref"].split("/")[-1]]
    found = [
        reached
        for key in ("allOf", "oneOf", "anyOf")
        for branch in schema.get(key, [])
        for reached in _schemas_at_pointer(branch, segments, components)
    ]
    if not segments:
        return [*found, schema]
    head, *rest = segments
    child = schema.get("items") if head == "*" else schema.get("properties", {}).get(head)
    if child is not None:
        found.extend(_schemas_at_pointer(child, rest, components))
    return found


def _check_project_scope_pointer(
    operation: Mapping[str, Any], components: Mapping[str, Any], endpoint_name: str
) -> None:
    scope = operation.get("x-sentry-project-scope", "")
    if not scope.startswith(_PROJECT_SCOPE_RESPONSE_PREFIX):
        return
    pointer = scope.removeprefix(_PROJECT_SCOPE_RESPONSE_PREFIX)
    segments = [s.replace("~1", "/").replace("~0", "~") for s in pointer.split("/")[1:]]
    response = operation.get("responses", {}).get("200", {})
    schema = response.get("content", {}).get("application/json", {}).get("schema")
    reached = _schemas_at_pointer(schema, segments, components) if schema else []
    if not any(s.get("type") in ("integer", "string") for s in reached):
        raise SentryApiBuildError(
            f"project_scope {scope!r} of endpoint {endpoint_name} does not point to a string or integer field in its 200 response."
        )


# Include non-spectacular endpoints so existing APPEND_PATHS operations can use
# their backend declaration without changing which methods are published.
_OPERATION_SILOS: dict[tuple[str, str], DeclaredSilo] = {}


def _declared_silo(view_class: type) -> DeclaredSilo:
    """Export class availability, not host preference or handler-level behavior."""
    silo_limit = getattr(view_class, "silo_limit", None)
    if not isinstance(silo_limit, SiloLimit):
        return "unknown"
    control = SiloMode.CONTROL in silo_limit.modes
    cell = SiloMode.CELL in silo_limit.modes
    if control and cell:
        return "both"
    if control:
        return "control"
    if cell:
        return "cell"
    return "unknown"


# Prepended to the description of every PUBLIC_EXPERIMENTAL operation. The docs render
# operation descriptions as markdown but have no badge for `x-sentry-experimental`, so
# this is what actually warns a reader. Wording matches the note endpoints used to write
# by hand before the status existed.
EXPERIMENTAL_NOTICE = "**Experimental:** This API is under active development and may change."


def _declares_schema(view_class: type, method: str) -> bool:
    """Whether `method` of `view_class` has an `@extend_schema`, on the handler or the class.

    drf-spectacular keeps a handler's decorator in `handler.kwargs["schema"]`. A class
    decorator sets `schema` on the decorated class itself; DRF's `APIView` has one too,
    so only Sentry's own classes count.
    """
    handler = getattr(view_class, method.lower(), None)
    if handler is not None and "schema" in getattr(handler, "kwargs", {}):
        return True
    return any(
        "schema" in vars(cls)
        for cls in view_class.__mro__
        if cls.__module__.startswith(("sentry.", "getsentry."))
    )


def custom_preprocessing_hook(endpoints: Any) -> Any:  # TODO: organize method, rename
    _ENDPOINT_SERVERS.clear()
    _EXPERIMENTAL_OPERATIONS.clear()
    _INTERNAL_OPERATIONS.clear()
    internal_build = is_internal_build()
    _OPERATION_SILOS.clear()
    _IDEMPOTENT_OPERATIONS.clear()
    _PROJECT_SCOPE_OPERATIONS.clear()

    filtered = []
    ownership_data: dict[ApiOwner, dict[ApiPublishStatus, set[str]]] = {}
    for path, path_regex, method, callback in endpoints:
        # Collect servers from endpoint class for postprocessing
        endpoint_servers = getattr(callback.view_class, "servers", None)
        if endpoint_servers is not None:
            _ENDPOINT_SERVERS[path] = endpoint_servers

        owner_team = callback.view_class.owner
        if owner_team not in ownership_data:
            ownership_data[owner_team] = {
                ApiPublishStatus.PUBLIC: set(),
                ApiPublishStatus.PRIVATE: set(),
                ApiPublishStatus.EXPERIMENTAL: set(),
                ApiPublishStatus.PUBLIC_EXPERIMENTAL: set(),
            }

        # Fail if endpoint is unowned
        if owner_team == ApiOwner.UNOWNED:
            if path not in API_OWNERSHIP_ALLOWLIST_DONT_MODIFY:
                raise SentryApiBuildError(
                    f"Endpoint {callback.view_class} is missing the attribute owner: ApiOwner. \n"
                    + "If you can't find your team in ApiOwners feel free to add the associated github group. ",
                )

        # Fail if a method does not declare a publish_status
        if method not in callback.view_class.publish_status:
            raise SentryApiBuildError(
                f"All methods must declare a publish_status. Please add a valid publish status for Endpoint {callback.view_class} {method} method.",
            )

        declared_idempotent: frozenset[str] | None = getattr(
            callback.view_class, "idempotent_methods", None
        )
        idempotent_methods = declared_idempotent or frozenset()
        if not idempotent_methods <= callback.view_class.publish_status.keys():
            raise SentryApiBuildError(
                f"Endpoint {callback.view_class} declares idempotent_methods that it does not implement: {sorted(idempotent_methods - callback.view_class.publish_status.keys())}.",
            )
        if idempotent_methods & _SAFE_METHODS:
            raise SentryApiBuildError(
                f"Endpoint {callback.view_class} lists safe methods in idempotent_methods: {sorted(idempotent_methods & _SAFE_METHODS)}. Safe methods are always idempotent; only list non-safe methods such as POST.",
            )

        project_scope: Mapping[str, str] = getattr(callback.view_class, "project_scope", {})
        project_scope_value = project_scope.get(method)
        if not project_scope.keys() <= callback.view_class.publish_status.keys():
            raise SentryApiBuildError(
                f"Endpoint {callback.view_class} declares project_scope for methods that it does not implement: {sorted(project_scope.keys() - callback.view_class.publish_status.keys())}.",
            )
        if project_scope_value is not None:
            error = _project_scope_error(method, project_scope_value)
            if error is not None:
                raise SentryApiBuildError(
                    f"Endpoint {callback.view_class} declares project_scope {project_scope_value!r} for {method}: {error}. See src/sentry/apidocs/README.md.",
                )
            if _PROJECT_PATH_PARAMETER in path:
                raise SentryApiBuildError(
                    f'Endpoint {callback.view_class} declares project_scope for {method} {path}, which names the project in its path and gets project_scope "path" automatically.',
                )

        if any(path.startswith(p) for p in EXCLUSION_PATH_PREFIXES):
            pass

        else:
            operation_key = (_canonical_issue_path(path), method.lower())
            _OPERATION_SILOS[operation_key] = _declared_silo(callback.view_class)
            if method in idempotent_methods:
                _IDEMPOTENT_OPERATIONS.add(operation_key)
            if project_scope_value is not None:
                _PROJECT_SCOPE_OPERATIONS[operation_key] = project_scope_value
            # endpoints that are documented via tooling
            status = callback.view_class.publish_status.get(method)
            if status is not None and status.is_published:
                if declared_idempotent is None and method not in _SAFE_METHODS:
                    raise SentryApiBuildError(
                        f"Endpoint {callback.view_class} publishes {method} but does not declare idempotent_methods. List the methods a client may resend after a timeout or 5xx without changing the outcome, or set `idempotent_methods = frozenset()` if there are none. See src/sentry/apidocs/README.md.",
                    )
                # only pass declared public methods of the endpoint
                # to the rest of the OpenAPI build pipeline
                filtered.append((path, path_regex, method, callback))
                if status is ApiPublishStatus.PUBLIC_EXPERIMENTAL:
                    _EXPERIMENTAL_OPERATIONS.add((path, method.lower()))
            elif (
                status is not None
                and internal_build
                and _declares_schema(callback.view_class, method)
            ):
                # An unpublished method that doesn't declare a schema would add an
                # operation that says nothing about its response, so it stays out.
                filtered.append((path, path_regex, method, callback))
                _INTERNAL_OPERATIONS[(path, method.lower())] = status

        ownership_data[owner_team][callback.view_class.publish_status[method]].add(
            f"{callback.view_class.__name__}::{method}"
        )

    __write_ownership_data(ownership_data)
    return filtered


def dereference_schema(
    schema: dict[str, Any],
    schema_components: Mapping[str, Any],
) -> dict[str, Any]:
    """
    Dereferences the schema reference if it exists. Otherwise, returns the schema as is.
    """
    if len(schema) == 1 and "$ref" in schema:
        # The reference always takes the form of #/components/schemas/{schema_name}
        schema_name = schema["$ref"].split("/")[-1]
        schema = schema_components[schema_name]
    return schema


def _validate_request_body(
    request_body: dict[str, Any], schema_components: Mapping[str, Any], endpoint_name: str
) -> None:
    """
    1. Dereferences schema if needed.
    2. Requires all body parameters to have a description.
    3. Ensures body parameters are sorted by placing required parameters first.
    """
    content = request_body["content"]
    # media type can either "multipart/form-data" or "application/json"
    if "multipart/form-data" in content:
        schema = content["multipart/form-data"]["schema"]
    else:
        schema = content["application/json"]["schema"]

    # Dereference schema if needed and raise error on schema component collisions
    schema = dereference_schema(schema, schema_components)
    if "properties" not in schema and isinstance(schema.get("additionalProperties"), dict):
        # A map body, such as files keyed by checksum: its values carry the named fields.
        schema = dereference_schema(schema["additionalProperties"], schema_components)

    for body_param, param_data in schema["properties"].items():
        # Ensure body parameters have a description. Our API docs don't
        # display body params without a description, so it's easy to miss them.

        # There is an edge case where a body param might be reference that we should ignore for now
        # The baseline build restores omitted fields, which are exactly the ones
        # allowed to lack a description, and it is never published.
        if "description" not in param_data and "$ref" not in param_data and omissions_enabled():
            raise SentryApiBuildError(
                f"""Body parameter '{body_param}' is missing a description for endpoint {endpoint_name}.

            Add a 'help_text' kwarg to the serializer field, or remove the field if you're
            using an inline_serializer.

            Withholding it instead -- @sentry_schema_serializer(omit_from_public_schema=
            {{"{body_param}": "<why>"}}) -- drops it from the schema and every generated SDK.
            Only do that if the field should not be public at all, never to fix this error."""
            )

    # Required params are stored in a list and not in the param itself
    required = set(schema.get("required", []))
    if required:
        # Explicitly sort body params by converting the dict to an ordered dict
        schema["properties"] = OrderedDict(
            sorted(
                schema["properties"].items(),
                key=lambda param: 0 if param[0] in required else 1,
            )
        )


def custom_postprocessing_hook(
    result: dict[str, Any], generator: Any, **kwargs: Any
) -> dict[str, Any]:
    # Stamp before alias canonicalization so metadata stays with its operation.
    for path, operations in result["paths"].items():
        for method, operation in operations.items():
            operation_key = (_canonical_issue_path(path), method)
            routing: RoutingMetadata = {"silo": _OPERATION_SILOS.get(operation_key, "unknown")}
            operation["x-sentry-routing"] = routing
            if operation_key in _IDEMPOTENT_OPERATIONS:
                operation["x-sentry-idempotent"] = True
            if _PROJECT_PATH_PARAMETER in operation_key[0]:
                operation["x-sentry-project-scope"] = "path"
            elif operation_key in _PROJECT_SCOPE_OPERATIONS:
                operation["x-sentry-project-scope"] = _PROJECT_SCOPE_OPERATIONS[operation_key]
            elif _takes_project_filter(operation):
                operation["x-sentry-project-scope"] = "filter"

    # Add servers override from endpoint class definitions
    for path, servers in _ENDPOINT_SERVERS.items():
        if path in result["paths"]:
            for method_info in result["paths"][path].values():
                method_info["servers"] = servers

    if is_internal_build():
        _mark_publish_status(result)

    # Must run before _fix_issue_paths, which rewrites the path keys this is keyed on.
    for path, method in _EXPERIMENTAL_OPERATIONS:
        method_info = result["paths"].get(path, {}).get(method)
        if method_info is not None:
            method_info["x-sentry-experimental"] = True
            description = method_info.get("description")
            # Only prepend to an existing description; a missing one must still fail
            # _check_description below rather than be silently satisfied here.
            if description:
                method_info["description"] = f"{EXPERIMENTAL_NOTICE}\n\n{description}"

    _fix_issue_paths(result)
    _fix_nullable_enums(result)
    if is_internal_build():
        _drop_undescribed_unpublished_operations(result)

    # Fetch schema component references
    schema_components = result["components"]["schemas"]
    schema_components[SENTRY_API_ERROR_COMPONENT] = sentry_api_error_schema()
    schema_components[SENTRY_API_SCOPE_COMPONENT] = sentry_api_scope_schema()

    # The API docs derive each page's URL slug from its summary, so two public
    # operations sharing a summary would collide on the same docs URL.
    summaries_seen: dict[str, str] = {}

    for path, endpoints in result["paths"].items():
        for method_info in endpoints.values():
            # These are the organization kwargs understood by the API gateway.
            # Require the generated path parameter as well as its placeholder:
            # aliases and legacy schemas can have incomplete parameter metadata.
            organization_parameters = {
                param["name"]
                for param in method_info.get("parameters", [])
                if param["in"] == "path"
                and param["name"] in ("organization_id_or_slug", "organization_slug")
                and "{" + param["name"] + "}" in path
            }
            if len(organization_parameters) == 1:
                method_info["x-sentry-routing"]["organizationParameter"] = (
                    organization_parameters.pop()
                )

            endpoint_name = f"'{method_info['operationId']}'"

            if _is_unpublished(method_info):
                # The internal build has unpublished operations for their types only. The
                # checks below keep the published reference complete, so they skip them.
                continue

            summary = method_info.get("summary")
            if summary is not None:
                if summary in summaries_seen:
                    raise SentryApiBuildError(
                        f"Duplicate summary {summary!r} on endpoints {summaries_seen[summary]} "
                        f"and {endpoint_name}. Summaries must be unique because the API docs "
                        "derive each page's URL from them."
                    )
                summaries_seen[summary] = endpoint_name

            _check_tag(method_info, endpoint_name)
            _check_project_scope_pointer(method_info, schema_components, endpoint_name)
            _check_description(
                method_info,
                f"Please add a description to your endpoint {endpoint_name} via docstring",
            )

            # Ensure path parameters have a description
            for param in method_info.get("parameters", []):
                if param["in"] == "path":
                    _check_description(
                        param,
                        f"Please add a description to your path parameter '{param['name']}' for endpoint {endpoint_name}",
                    )

            try:
                requestBody = method_info.get("requestBody")
                if requestBody is not None:
                    _validate_request_body(requestBody, schema_components, endpoint_name)
            except KeyError as e:
                raise SentryApiBuildError(
                    f"Unable to parse body parameters due to KeyError {e} for endpoint {endpoint_name}. Please post in #discuss-api to fix."
                )
    return result


def relative_paths_hook(result: dict[str, Any], generator: Any, **kwargs: Any) -> dict[str, Any]:
    """Make every path relative to the path of the first server URL, the API base path.

    Clients then read the base path, and the API version in it, from `servers` instead of
    from each path. An endpoint's `servers` name origins, so they get the base path too.
    """
    base_path = urlsplit(result["servers"][0]["url"]).path.rstrip("/")
    paths = {}
    for path, path_item in result["paths"].items():
        if not path.startswith(f"{base_path}/"):
            raise SentryApiBuildError(f"{path} is not under the API base path {base_path}.")
        for operation in path_item.values():
            if isinstance(operation, dict) and "servers" in operation:
                # New dicts: the originals are the endpoint class's own `servers`.
                operation["servers"] = [
                    {**server, "url": server["url"] + base_path} for server in operation["servers"]
                ]
        paths[path.removeprefix(base_path)] = path_item
    result["paths"] = paths
    return result


def _mark_publish_status(result: dict[str, Any]) -> None:
    """Mark each operation with its publish status, before `_fix_issue_paths` renames paths."""
    for path, operations in result["paths"].items():
        # The hand-written docs in api-docs/ replace the generated operations of their paths.
        # They are published, whatever publish_status the endpoint declares.
        hand_written = path in spectacular_settings.APPEND_PATHS
        for method, operation in operations.items():
            status = _INTERNAL_OPERATIONS.get((path, method), ApiPublishStatus.PUBLIC)
            if hand_written:
                status = ApiPublishStatus.PUBLIC
            if status is ApiPublishStatus.PUBLIC and (path, method) in _EXPERIMENTAL_OPERATIONS:
                status = ApiPublishStatus.PUBLIC_EXPERIMENTAL
            operation[PUBLISH_STATUS_EXTENSION] = status.value


def _describes_success(operation: Mapping[str, Any]) -> bool:
    """Whether `operation` declares what it returns when it succeeds.

    drf-spectacular gives a method it can't read a 200 without a body, so a 200 has to
    have one. Other successes, like a 204, may not.
    """
    successes = {
        status: response
        for status, response in operation.get("responses", {}).items()
        if status.startswith("2")
    }
    return bool(successes) and "content" in successes.get("200", {"content": None})


def _drop_undescribed_unpublished_operations(result: dict[str, Any]) -> None:
    """Remove the unpublished operations whose types would say nothing.

    Those that don't describe a success, and those whose path still has an alias that
    the build can't name, such as `{var}` for `(?:issues|groups)`. Their callers keep
    a hand-written response type, and the test response check skips them.
    """
    for path, operations in list(result["paths"].items()):
        for method, operation in list(operations.items()):
            if _is_unpublished(operation) and (
                "{var}" in path or not _describes_success(operation)
            ):
                del operations[method]
        if not operations:
            del result["paths"][path]


def _is_unpublished(operation: Mapping[str, Any]) -> bool:
    status = operation.get(PUBLISH_STATUS_EXTENSION)
    return status is not None and not ApiPublishStatus(status).is_published


def _check_tag(method_info: Mapping[str, Any], endpoint_name: str) -> None:
    if method_info.get("tags") is None:
        raise SentryApiBuildError(
            f"Please add a single tag to {endpoint_name}. The list of tags is defined at OPENAPI_TAGS in src/sentry/apidocs/build.py "
        )

    num_of_tags = len(method_info["tags"])

    if num_of_tags > 1:
        raise SentryApiBuildError(
            f"Please add only a single tag to {endpoint_name}. Right now there are {num_of_tags}."
        )

    tag = method_info["tags"][0]

    if tag not in _DEFINED_TAG_SET:
        raise SentryApiBuildError(
            f"""{tag} is not defined by OPENAPI_TAGS in src/sentry/apidocs/build.py for {endpoint_name}.
            Please use a suitable tag or add a new one to OPENAPI_TAGS"""
        )


def _check_description(json_body: Mapping[str, Any], err_str: str) -> None:
    if json_body.get("description") is None:
        raise SentryApiBuildError(err_str)


def _fix_nullable_enums(node: Any) -> None:
    """Add null to the values of any nullable enum schema.

    A nullable enum must list null among its enum values; otherwise strict validators
    reject a null value even when "nullable: true" is set, because in OpenAPI 3.0 the
    enum membership constraint is evaluated independently of nullability.
    """
    if isinstance(node, dict):
        if node.get("nullable") and isinstance(node.get("enum"), list) and None not in node["enum"]:
            node["enum"].append(None)
        for value in node.values():
            _fix_nullable_enums(value)
    elif isinstance(node, list):
        for item in node:
            _fix_nullable_enums(item)


def _canonical_issue_path(path: str) -> str:
    if "/shared/{var}/{share_id}" in path:
        return path.replace("/shared/{var}/{share_id}", "/shared/issues/{share_id}")
    if "{var}/{issue_id}" not in path:
        return path
    path = path.replace("{var}/{issue_id}", "issues/{issue_id}")
    if path.startswith("/api/0/issues/"):
        path = path.replace(
            "/api/0/issues/", "/api/0/organizations/{organization_id_or_slug}/issues/"
        )
    return path


def _fix_issue_paths(result: Any) -> Any:
    """
    The way we define `/issues/` paths causes some problems with drf-spectacular:
    - The path may be defined twice, with `/organizations/{organization_id_slug}` prefix and
      without. We want to use the `/organizations` prefixed path as it works across regions.
    - The `/issues/` part of the path, including in `/shared/issues/`, is defined as
      `issues|groups` for compatibility reasons, but we only want to use `issues` in the docs

    This function removes duplicate paths, removes the `issues|groups` path parameter and
    replaces it with `issues` in the path.
    """
    items = list(result["paths"].items())

    modified_paths = []

    for path, endpoint in items:
        if _canonical_issue_path(path) != path:
            modified_paths.append(path)

    for path in modified_paths:
        updated_path = _canonical_issue_path(path)
        endpoint = result["paths"][path]
        for method in endpoint.keys():
            endpoint[method]["parameters"] = [
                param
                for param in endpoint[method]["parameters"]
                if not (param["in"] == "path" and param["name"] == "var")
            ]
        result["paths"][updated_path] = endpoint
        del result["paths"][path]
