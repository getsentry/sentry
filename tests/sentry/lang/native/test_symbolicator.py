import copy
from unittest import mock

import meteorjson as orjson
import pytest
from django.test import override_settings

from sentry.lang.native.sources import (
    get_sources_for_project,
    redact_internal_sources,
    reverse_aliases_map,
)
from sentry.lang.native.symbolicator import (
    FrameOrder,
    Symbolicator,
    SymbolicatorFunction,
    SymbolicatorTaskKind,
)
from sentry.models.project import Project
from sentry.testutils.helpers import Feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all

CUSTOM_SOURCE_CONFIG = """
[{
    "type": "http",
    "id": "custom",
    "layout": {"type": "symstore"},
    "url": "https://msdl.microsoft.com/download/symbols/"
},{
    "type": "appStoreConnect",
    "id": "asc",
    "name": "appconnect-disabled",
    "appconnectIssuer": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    "appconnectKey": "foobar",
    "appconnectPrivateKey": "quux",
    "appName": "test",
    "appId": "test",
    "bundleId": "test"
}]
"""


@django_db_all
@pytest.mark.parametrize(
    ("pool_urls", "expected_url"),
    [
        ({"default": "http://native.invalid", "js": "http://js.invalid/"}, "http://js.invalid"),
        ({"default": "http://native.invalid"}, "http://native.invalid"),
        ({}, "http://fallback.invalid"),
    ],
)
def test_symbolicator_with_function(
    default_project: Project, pool_urls: dict[str, str], expected_url: str
) -> None:
    on_request = mock.Mock()
    task_kind = SymbolicatorTaskKind(SymbolicatorFunction.native, is_reprocessing=True)
    with override_settings(
        SYMBOLICATOR_POOL_URLS=pool_urls,
        SENTRY_SYMBOLICATOR_OPTIONS={"url": "http://fallback.invalid/"},
    ):
        native = Symbolicator(task_kind, on_request, default_project, "0" * 32)
        javascript = native.with_function(SymbolicatorFunction.js)
    assert javascript.base_url == expected_url
    assert javascript.task_kind == SymbolicatorTaskKind(
        SymbolicatorFunction.js, is_reprocessing=True
    )
    assert javascript.project is default_project
    assert javascript.event_id == "0" * 32
    assert javascript.on_request is on_request
    assert native.task_kind == task_kind
    assert native.base_url == pool_urls.get("default", "http://fallback.invalid")


@django_db_all
@pytest.mark.parametrize("presigned", [False, True])
def test_minidump_metadata_download_url(default_project: Project, presigned: bool) -> None:
    symbolicator = Symbolicator(
        task_kind=SymbolicatorTaskKind(function=SymbolicatorFunction.native),
        on_request=lambda: None,
        project=default_project,
        event_id="0" * 32,
    )
    with (
        override_options({"objectstore.presigned-urls": presigned}),
        mock.patch.object(Symbolicator, "_invoke_tool") as invoke,
    ):
        symbolicator.get_minidump_metadata("minidump-key")

    url = invoke.call_args.args[1]["request_kind"]["minidump_or_report"]["storage_url"]
    assert "/minidump-key?" in url
    assert ("os_sig=" in url) is presigned
    assert ("os_duration=900" in url) is presigned
    assert ("os_auth=" in url) is not presigned


@django_db_all
@pytest.mark.parametrize("enabled", [False, True])
def test_process_payload_apply_source_server_info(default_project: Project, enabled: bool) -> None:
    default_project.update_option("sentry:enable_native_source_server_mapping", enabled)
    symbolicator = Symbolicator(
        task_kind=SymbolicatorTaskKind(function=SymbolicatorFunction.native),
        on_request=lambda: None,
        project=default_project,
        event_id="0" * 32,
    )

    with mock.patch.object(Symbolicator, "_process", return_value={}) as process:
        symbolicator.process_payload("native", [], [], FrameOrder.caller_first)

    assert process.call_args.kwargs["json"]["options"]["apply_source_server_info"] is enabled


@django_db_all
def test_sources_builtin(default_project: Project) -> None:
    features = {"organizations:custom-symbol-sources": False}

    default_project.update_option("sentry:builtin_symbol_sources", ["microsoft"])

    with Feature(features):
        sources = get_sources_for_project(default_project)

    # XXX: The order matters here! Project is always first, then builtin sources
    source_ids = list(map(lambda s: s["id"], sources))
    assert source_ids == ["sentry:project", "sentry:microsoft"]


# Test that a builtin source that is not declared in SENTRY_BUILTIN_SOURCES does
# not lead to an error. It should simply be ignored.
@django_db_all
def test_sources_builtin_unknown(default_project: Project) -> None:
    features = {"organizations:custom-symbol-sources": False}

    default_project.update_option("sentry:builtin_symbol_sources", ["invalid"])

    with Feature(features):
        sources = get_sources_for_project(default_project)

    source_ids = list(map(lambda s: s["id"], sources))
    assert source_ids == ["sentry:project"]


@django_db_all
def test_sources_custom(default_project: Project) -> None:
    features = {"organizations:custom-symbol-sources": True}

    # Remove builtin sources explicitly to avoid defaults
    default_project.update_option("sentry:builtin_symbol_sources", [])
    default_project.update_option("sentry:symbol_sources", CUSTOM_SOURCE_CONFIG)

    with Feature(features):
        sources = get_sources_for_project(default_project)

    # XXX: The order matters here! Project is always first, then custom sources
    # The appStoreConnect source should be filtered out.
    source_ids = list(map(lambda s: s["id"], sources))
    assert source_ids == ["sentry:project", "custom"]


@django_db_all
def test_sources_custom_with_event_id(default_project: Project) -> None:
    features = {"organizations:custom-symbol-sources": True}

    # Remove builtin sources explicitly to avoid defaults
    default_project.update_option("sentry:builtin_symbol_sources", [])
    default_project.update_option("sentry:symbol_sources", CUSTOM_SOURCE_CONFIG)

    event_id = "a" * 32
    with Feature(features):
        sources = get_sources_for_project(default_project, event_id)

    custom_source = sources[1]
    headers = custom_source.pop("headers")
    assert headers == {
        "x-sentry-project-id": str(default_project.id),
        "x-sentry-event-id": event_id,
    }

    assert custom_source == orjson.loads(CUSTOM_SOURCE_CONFIG)[0]


# Test that previously saved custom sources are not returned if the feature for
# custom sources is missing at query time.
@django_db_all
def test_sources_custom_disabled(default_project: Project) -> None:
    features = {"organizations:custom-symbol-sources": False}

    default_project.update_option("sentry:builtin_symbol_sources", [])
    default_project.update_option("sentry:symbol_sources", CUSTOM_SOURCE_CONFIG)

    with Feature(features):
        sources = get_sources_for_project(default_project)

    source_ids = list(map(lambda s: s["id"], sources))
    assert source_ids == ["sentry:project"]


class TestInternalSourcesRedaction:
    def test_custom_untouched(self) -> None:
        debug_id = "451a38b5-0679-79d2-0738-22a5ceb24c4b"
        candidates = [
            {
                "source": "custom",
                "location": "http://example.net/prefix/path",
                "download": {"status": "ok"},
            },
        ]
        response = {"modules": [{"debug_id": debug_id, "candidates": copy.copy(candidates)}]}
        redact_internal_sources(response)
        assert response["modules"][0]["candidates"] == candidates

    def test_location_debug_id(self) -> None:
        debug_id = "451a38b5-0679-79d2-0738-22a5ceb24c4b"
        candidates = [
            {
                "source": "sentry:microsoft",
                "location": "http://microsoft.com/prefix/path0",
                "download": {"status": "ok"},
            },
        ]
        response = {"modules": [{"debug_id": debug_id, "candidates": copy.copy(candidates)}]}
        redact_internal_sources(response)
        expected = [{"source": "sentry:microsoft", "download": {"status": "ok"}}]
        assert response["modules"][0]["candidates"] == expected

    def test_notfound_deduplicated(self) -> None:
        debug_id = "451a38b5-0679-79d2-0738-22a5ceb24c4b"
        candidates = [
            {
                "source": "sentry:microsoft",
                "location": "http://microsoft.com/prefix/path0",
                "download": {"status": "notfound"},
            },
            {
                "source": "sentry:microsoft",
                "location": "http://microsoft.com/prefix/path1",
                "download": {"status": "notfound"},
            },
        ]
        response = {"modules": [{"debug_id": debug_id, "candidates": copy.copy(candidates)}]}
        redact_internal_sources(response)
        expected = [{"source": "sentry:microsoft", "download": {"status": "notfound"}}]
        assert response["modules"][0]["candidates"] == expected

    def test_notfound_omitted(self) -> None:
        debug_id = "451a38b5-0679-79d2-0738-22a5ceb24c4b"
        candidates = [
            {
                "source": "sentry:microsoft",
                "location": "http://microsoft.com/prefix/path0",
                "download": {"status": "notfound"},
            },
            {
                "source": "sentry:microsoft",
                "location": "http://microsoft.com/prefix/path1",
                "download": {"status": "ok"},
            },
        ]
        response = {"modules": [{"debug_id": debug_id, "candidates": copy.copy(candidates)}]}
        redact_internal_sources(response)
        expected = [{"source": "sentry:microsoft", "download": {"status": "ok"}}]
        assert response["modules"][0]["candidates"] == expected

    def test_multiple_notfound_filtered(self) -> None:
        debug_id = "451a38b5-0679-79d2-0738-22a5ceb24c4b"
        candidates = [
            {
                "source": "sentry:microsoft",
                "location": "http://microsoft.com/prefix/path0",
                "download": {"status": "notfound"},
            },
            {
                "source": "sentry:microsoft",
                "location": "http://microsoft.com/prefix/path1",
                "download": {"status": "ok"},
            },
            {
                "source": "sentry:apple",
                "location": "http://microsoft.com/prefix/path0",
                "download": {"status": "notfound"},
            },
            {
                "source": "sentry:apple",
                "location": "http://microsoft.com/prefix/path1",
                "download": {"status": "ok"},
            },
        ]
        response = {"modules": [{"debug_id": debug_id, "candidates": copy.copy(candidates)}]}
        redact_internal_sources(response)
        expected = [
            {"source": "sentry:microsoft", "download": {"status": "ok"}},
            {"source": "sentry:apple", "download": {"status": "ok"}},
        ]
        assert response["modules"][0]["candidates"] == expected

    def test_sentry_project(self) -> None:
        debug_id = "451a38b5-0679-79d2-0738-22a5ceb24c4b"
        candidates = [
            {
                "source": "sentry:project",
                "location": "sentry://project_debug_file/123",
                "download": {"status": "ok"},
            },
        ]
        response = {"modules": [{"debug_id": debug_id, "candidates": copy.copy(candidates)}]}
        redact_internal_sources(response)
        expected = [
            {
                "source": "sentry:project",
                "location": "sentry://project_debug_file/123",
                "download": {"status": "ok"},
            },
        ]
        assert response["modules"][0]["candidates"] == expected

    def test_sentry_project_notfound_no_location(self) -> None:
        # For sentry:project status=notfound the location needs to be removed
        debug_id = "451a38b5-0679-79d2-0738-22a5ceb24c4b"
        candidates = [
            {
                "source": "sentry:project",
                "location": "Not the locacation you are looking for",
                "download": {"status": "notfound"},
            },
        ]
        response = {"modules": [{"debug_id": debug_id, "candidates": copy.copy(candidates)}]}
        redact_internal_sources(response)
        expected = [{"source": "sentry:project", "download": {"status": "notfound"}}]
        assert response["modules"][0]["candidates"] == expected


class TestAliasReversion:
    @pytest.fixture
    def builtin_sources(self) -> dict[str, dict[str, object]]:
        return {
            "ios": {
                "id": "sentry:ios",
                "name": "Apple",
                "type": "alias",
                "sources": ["ios-source", "tvos-source"],
            },
            "ios-source": {
                "id": "sentry:ios-source",
                "name": "iOS",
                "type": "gcs",
            },
            "tvos-source": {
                "id": "sentry:tvos-source",
                "name": "TvOS",
                "type": "gcs",
            },
        }

    def test_reverse_aliases(self, builtin_sources: dict[str, dict[str, object]]) -> None:
        reverse_aliases = reverse_aliases_map(builtin_sources)
        expected = {"sentry:ios-source": "sentry:ios", "sentry:tvos-source": "sentry:ios"}
        assert reverse_aliases == expected
