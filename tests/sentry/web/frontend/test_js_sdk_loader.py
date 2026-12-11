from collections.abc import Callable, Generator
from typing import Any
from unittest import mock

import pytest
import responses
from django.test import override_settings
from django.test.client import Client
from django.urls import reverse

from sentry.loader.dynamic_sdk_options import DynamicSdkLoaderOption as Option
from sentry.models.projectkey import ProjectKey
from sentry.testutils.helpers.apigateway import ApiGatewayTestCase
from sentry.testutils.helpers.response import close_streaming_response
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.silo import control_silo_test
from sentry.utils import json

PERFORMANCE = Option.HAS_PERFORMANCE
REPLAY = Option.HAS_REPLAY
FEEDBACK = Option.HAS_FEEDBACK
LOGS_AND_METRICS = Option.HAS_LOGS_AND_METRICS
DEBUG = Option.HAS_DEBUG

CDN = "https://browser.sentry-cdn.com"


def _with_debug_builds(*modifiers: str) -> list[str]:
    return [f"bundle{m}{debug}.min.js" for m in modifiers for debug in ("", ".debug")]


_V8_BUNDLES = [
    "",
    ".feedback",
    ".replay",
    ".tracing",
    ".tracing.replay",
    ".tracing.replay.feedback",
]
_V10_BUNDLES = [
    *_V8_BUNDLES,
    ".logs.metrics",
    ".replay.feedback",
    ".replay.logs.metrics",
    ".tracing.logs.metrics",
    ".tracing.replay.logs.metrics",
    ".tracing.replay.feedback.logs.metrics",
]

# The bundle files that these releases publish on the CDN. There is no 9.x release.
MANIFEST = {
    "4": {"version": "4.6.6", "bundles": []},
    "5": {
        "version": "5.30.0",
        "bundles": ["bundle.min.js", "bundle.es6.min.js", "bundle.tracing.min.js"],
    },
    "7": {
        "version": "7.120.4",
        "bundles": _with_debug_builds(*_V8_BUNDLES, ".es5", ".tracing.es5"),
    },
    "8": {"version": "8.55.2", "bundles": _with_debug_builds(*_V8_BUNDLES)},
    "10": {"version": "10.78.0", "bundles": _with_debug_builds(*_V10_BUNDLES)},
    "11": {"version": "11.26.0", "bundles": _with_debug_builds(*_V10_BUNDLES)},
}

GetLoader = Callable[..., Any]


@pytest.fixture
def get_loader(client: Client, default_projectkey: ProjectKey) -> Generator[GetLoader]:
    """Requests the loader of a key that has this SDK version and these options turned on.

    `get_loader("8.x", REPLAY, DEBUG)` returns the response. Without a version, the key
    uses the default of its project.
    """

    def get(sdk_version: str | None = None, *options: Option, minified: bool = False) -> Any:
        default_projectkey.data = {
            "browserSdkVersion": sdk_version,
            "dynamicSdkLoaderOptions": {option.value: True for option in options},
        }
        default_projectkey.save()
        url_args = [default_projectkey.public_key, *([".min"] if minified else [])]
        resp = client.get(reverse("sentry-js-sdk-loader", args=url_args))
        assert resp.status_code == 200
        return resp

    with (
        override_settings(JS_SDK_LOADER_DEFAULT_SDK_URL=f"{CDN}/%s/bundle%s.min.js"),
        mock.patch("sentry.loader.browsersdkversion._load_bundle_manifest", return_value=MANIFEST),
    ):
        yield get


def _template(resp: Any) -> str:
    return resp.templates[0].name


def _bundle(resp: Any) -> str:
    """The served bundle as `<version>/<file name>`"""
    return resp.context["jsSdkUrl"].removeprefix(f"{CDN}/")


def _init_config(resp: Any) -> dict[str, object]:
    """The options that the loader passes to `Sentry.init`, without the DSN"""
    config = dict(resp.context["config"])
    del config["dsn"]
    return config


# Which loader is rendered


@django_db_all
def test_unknown_key_gets_noop_loader(client: Client) -> None:
    resp = client.get(reverse("sentry-js-sdk-loader", args=["abc"]))

    assert resp.status_code == 200
    assert _template(resp) == "sentry/js-sdk-loader-noop.js.tmpl"


@django_db_all
@override_settings(JS_SDK_LOADER_DEFAULT_SDK_URL="")
def test_no_sdk_url_gets_noop_loader(get_loader: GetLoader) -> None:
    assert _template(get_loader("8.x")) == "sentry/js-sdk-loader-noop.js.tmpl"


@django_db_all
def test_loader_has_key_and_bundle_url(
    get_loader: GetLoader, default_projectkey: ProjectKey
) -> None:
    resp = get_loader("8.x")

    assert _template(resp) == "sentry/js-sdk-loader.js.tmpl"
    assert str(default_projectkey.public_key).encode() in resp.content
    assert default_projectkey.dsn_public.encode() in resp.content
    assert f"{CDN}/8.55.2/bundle.min.js".encode() in resp.content


@django_db_all
def test_minified_loader_is_smaller(get_loader: GetLoader) -> None:
    resp = get_loader("8.x")
    min_resp = get_loader("8.x", minified=True)

    assert _template(min_resp) == "sentry/js-sdk-loader.min.js.tmpl"
    assert f"{CDN}/8.55.2/bundle.min.js".encode() in min_resp.content
    assert len(min_resp.content) < len(resp.content)


@django_db_all
def test_headers(get_loader: GetLoader, default_projectkey: ProjectKey) -> None:
    resp = get_loader("8.x")

    assert resp["Access-Control-Allow-Origin"] == "*"
    for directive in ("max-age", "s-maxage", "stale-while-revalidate", "stale-if-error"):
        assert directive in resp["Cache-Control"]
    assert resp["Surrogate-Key"] == f"project/{default_projectkey.project_id} sdk/8.55.2 sdk-loader"
    for header in ("Content-Encoding", "Set-Cookie", "Vary"):
        assert header not in resp


@django_db_all
def test_loader_cdn_url_of_key(default_projectkey: ProjectKey) -> None:
    public_key = default_projectkey.public_key

    assert default_projectkey.js_sdk_loader_cdn_url.endswith(
        reverse("sentry-js-sdk-loader", args=[public_key, ".min"])
    )

    with override_settings(JS_SDK_LOADER_CDN_URL="https://js.sentry-cdn.com/"):
        assert (
            default_projectkey.js_sdk_loader_cdn_url
            == f"https://js.sentry-cdn.com/{public_key}.min.js"
        )


# Which SDK release is served


@django_db_all
@pytest.mark.parametrize(
    ("sdk_version", "expected"),
    [
        pytest.param("8.x", "8.55.2/bundle.min.js", id="newest release of the major"),
        pytest.param("latest", "7.120.4/bundle.es5.min.js", id="latest stays on v7"),
        pytest.param(None, "11.26.0/bundle.min.js", id="default of the project"),
    ],
)
def test_sdk_release(get_loader: GetLoader, sdk_version: str | None, expected: str) -> None:
    assert _bundle(get_loader(sdk_version)) == expected


@django_db_all
@pytest.mark.parametrize("sdk_version", ["9.x", "latest"])
@override_settings(JS_SDK_LOADER_SDK_VERSION="4.1.0")
def test_major_without_release_serves_configured_version(
    get_loader: GetLoader, sdk_version: str
) -> None:
    with mock.patch.dict(MANIFEST):
        del MANIFEST["7"]
        resp = get_loader(sdk_version, PERFORMANCE, DEBUG)

    # The bundle files of the configured version are unknown, so it's the base bundle.
    assert _bundle(resp) == "4.1.0/bundle.min.js"


@django_db_all
@override_settings(JS_SDK_LOADER_SDK_VERSION="")
def test_major_without_release_or_configured_version_gets_noop_loader(
    get_loader: GetLoader,
) -> None:
    with mock.patch("sentry.loader.browsersdkversion.metrics") as metrics:
        resp = get_loader("9.x")

    assert _template(resp) == "sentry/js-sdk-loader-noop.js.tmpl"
    metrics.incr.assert_called_once_with("js-sdk-loader.registry-miss", skip_internal=False)


@django_db_all
@pytest.mark.parametrize(
    ("url_template", "expected"),
    [
        pytest.param(
            "https://example.com/%s/bundle%s.min.js",
            "https://example.com/8.55.2/bundle.tracing.min.js",
            id="version and bundle",
        ),
        pytest.param(
            "https://example.com/%s/bundle.min.js",
            "https://example.com/8.55.2/bundle.min.js",
            id="version only",
        ),
        pytest.param(
            "https://example.com/0.0.0/bundle.min.js",
            "https://example.com/0.0.0/bundle.min.js",
            id="fixed url",
        ),
        pytest.param("https://example.com/%s/%s/%s.js", "", id="too many slots"),
    ],
)
def test_sdk_url_template(get_loader: GetLoader, url_template: str, expected: str) -> None:
    with override_settings(JS_SDK_LOADER_DEFAULT_SDK_URL=url_template):
        resp = get_loader("8.x", PERFORMANCE)

    assert (resp.context or {}).get("jsSdkUrl", "") == expected


# Which bundle is served


@django_db_all
@pytest.mark.parametrize(
    ("sdk_version", "options", "expected"),
    [
        ("8.x", [], "8.55.2/bundle.min.js"),
        ("8.x", [PERFORMANCE], "8.55.2/bundle.tracing.min.js"),
        ("8.x", [REPLAY], "8.55.2/bundle.replay.min.js"),
        ("8.x", [FEEDBACK], "8.55.2/bundle.feedback.min.js"),
        ("8.x", [PERFORMANCE, REPLAY], "8.55.2/bundle.tracing.replay.min.js"),
        ("8.x", [PERFORMANCE, REPLAY, FEEDBACK], "8.55.2/bundle.tracing.replay.feedback.min.js"),
        ("10.x", [LOGS_AND_METRICS], "10.78.0/bundle.logs.metrics.min.js"),
        ("10.x", [REPLAY, FEEDBACK], "10.78.0/bundle.replay.feedback.min.js"),
        ("10.x", [REPLAY, LOGS_AND_METRICS], "10.78.0/bundle.replay.logs.metrics.min.js"),
        ("10.x", [PERFORMANCE, LOGS_AND_METRICS], "10.78.0/bundle.tracing.logs.metrics.min.js"),
        (
            "10.x",
            [PERFORMANCE, REPLAY, LOGS_AND_METRICS],
            "10.78.0/bundle.tracing.replay.logs.metrics.min.js",
        ),
        (
            "11.x",
            [PERFORMANCE, REPLAY, FEEDBACK, LOGS_AND_METRICS],
            "11.26.0/bundle.tracing.replay.feedback.logs.metrics.min.js",
        ),
    ],
)
def test_bundle_with_exactly_the_enabled_features(
    get_loader: GetLoader, sdk_version: str, options: list[Option], expected: str
) -> None:
    assert _bundle(get_loader(sdk_version, *options)) == expected


@django_db_all
@pytest.mark.parametrize(
    ("sdk_version", "options", "expected"),
    [
        pytest.param(
            "8.x",
            [REPLAY, FEEDBACK],
            "8.55.2/bundle.tracing.replay.feedback.min.js",
            id="replay and feedback before v10 come with tracing",
        ),
        pytest.param(
            "10.x",
            [PERFORMANCE, FEEDBACK],
            "10.78.0/bundle.tracing.replay.feedback.min.js",
            id="tracing and feedback come with replay",
        ),
        pytest.param(
            "10.x",
            [FEEDBACK, LOGS_AND_METRICS],
            "10.78.0/bundle.tracing.replay.feedback.logs.metrics.min.js",
            id="feedback with logs and metrics comes with everything",
        ),
    ],
)
def test_smallest_bundle_when_the_cdn_has_none_with_exactly_the_enabled_features(
    get_loader: GetLoader, sdk_version: str, options: list[Option], expected: str
) -> None:
    assert _bundle(get_loader(sdk_version, *options)) == expected


@django_db_all
@pytest.mark.parametrize(
    ("sdk_version", "options", "expected"),
    [
        pytest.param("8.x", [DEBUG], "8.55.2/bundle.debug.min.js", id="debug"),
        pytest.param(
            "8.x", [REPLAY, DEBUG], "8.55.2/bundle.replay.debug.min.js", id="debug with a feature"
        ),
        pytest.param(
            "10.x",
            [LOGS_AND_METRICS, DEBUG],
            "10.78.0/bundle.logs.metrics.debug.min.js",
            id="debug with logs and metrics",
        ),
        pytest.param("5.x", [DEBUG], "5.30.0/bundle.min.js", id="v5 has no debug build"),
        pytest.param("7.x", [], "7.120.4/bundle.es5.min.js", id="v7 prefers es5"),
        pytest.param("7.x", [DEBUG], "7.120.4/bundle.es5.debug.min.js", id="v7 es5 debug"),
        pytest.param(
            "7.x", [PERFORMANCE], "7.120.4/bundle.tracing.es5.min.js", id="v7 tracing es5"
        ),
        pytest.param(
            "7.x",
            [PERFORMANCE, DEBUG],
            "7.120.4/bundle.tracing.es5.debug.min.js",
            id="v7 tracing es5 debug",
        ),
        pytest.param("7.x", [REPLAY], "7.120.4/bundle.replay.min.js", id="v7 replay has no es5"),
        pytest.param(
            "7.x",
            [PERFORMANCE, REPLAY, DEBUG],
            "7.120.4/bundle.tracing.replay.debug.min.js",
            id="v7 debug without es5",
        ),
    ],
)
def test_debug_and_es5_builds(
    get_loader: GetLoader, sdk_version: str, options: list[Option], expected: str
) -> None:
    assert _bundle(get_loader(sdk_version, *options)) == expected


@django_db_all
@pytest.mark.parametrize(
    ("sdk_version", "options", "expected"),
    [
        pytest.param(
            "5.x",
            [PERFORMANCE, REPLAY, FEEDBACK, LOGS_AND_METRICS],
            "5.30.0/bundle.min.js",
            id="no features before v7",
        ),
        pytest.param(
            "8.x", [LOGS_AND_METRICS], "8.55.2/bundle.min.js", id="no logs and metrics before v10"
        ),
        pytest.param(
            "8.x",
            [REPLAY, LOGS_AND_METRICS],
            "8.55.2/bundle.replay.min.js",
            id="other features stay",
        ),
        pytest.param(
            "4.x", [PERFORMANCE, DEBUG], "4.6.6/bundle.min.js", id="bundle files are unknown"
        ),
    ],
)
def test_base_bundle_when_the_release_lacks_a_feature(
    get_loader: GetLoader, sdk_version: str, options: list[Option], expected: str
) -> None:
    assert _bundle(get_loader(sdk_version, *options)) == expected


# What the loader passes to `Sentry.init`


@django_db_all
@pytest.mark.parametrize(
    ("option", "expected"),
    [
        (PERFORMANCE, {"tracesSampleRate": 1}),
        (REPLAY, {"replaysSessionSampleRate": 0.1, "replaysOnErrorSampleRate": 1}),
        (FEEDBACK, {"autoInjectFeedback": True}),
        (LOGS_AND_METRICS, {}),
        (DEBUG, {"debug": True}),
    ],
)
def test_init_config_of_each_option(
    get_loader: GetLoader, option: Option, expected: dict[str, object]
) -> None:
    assert _init_config(get_loader("11.x", option)) == expected


@django_db_all
def test_init_config_without_options_has_only_the_dsn(
    get_loader: GetLoader, default_projectkey: ProjectKey
) -> None:
    assert get_loader("11.x").context["config"] == {"dsn": default_projectkey.dsn_public}


@django_db_all
def test_init_config_leaves_features_off_that_only_the_bundle_brought(
    get_loader: GetLoader,
) -> None:
    resp = get_loader("8.x", REPLAY, FEEDBACK)

    assert _bundle(resp) == "8.55.2/bundle.tracing.replay.feedback.min.js"
    assert _init_config(resp) == {
        "replaysSessionSampleRate": 0.1,
        "replaysOnErrorSampleRate": 1,
        "autoInjectFeedback": True,
    }


@django_db_all
def test_init_config_leaves_features_off_that_the_bundle_lacks(get_loader: GetLoader) -> None:
    resp = get_loader("5.x", PERFORMANCE, REPLAY, FEEDBACK, DEBUG)

    assert _init_config(resp) == {"debug": True}


# How the loader script behaves


@django_db_all
@pytest.mark.parametrize(
    ("options", "is_lazy"),
    [
        pytest.param([], True, id="base bundle"),
        pytest.param([DEBUG], True, id="debug build of the base bundle"),
        pytest.param([REPLAY], False, id="bundle with a feature"),
    ],
)
def test_loads_sdk_lazily_unless_bundle_has_features(
    get_loader: GetLoader, options: list[Option], is_lazy: bool
) -> None:
    assert get_loader("8.x", *options).context["isLazy"] is is_lazy


@django_db_all
@pytest.mark.parametrize("minified", [False, True])
@pytest.mark.parametrize(("sdk_version", "is_queued"), [("7.x", True), ("8.x", False)])
def test_queues_configure_scope_only_before_v8(
    get_loader: GetLoader, sdk_version: str, is_queued: bool, minified: bool
) -> None:
    resp = get_loader(sdk_version, minified=minified)

    assert (b'"configureScope"' in resp.content) is is_queued
    assert b'"captureException"' in resp.content


def _get_incr_calls(mock_metrics: mock.MagicMock) -> set[tuple[str, tuple[tuple[str, str], ...]]]:
    return {
        (args[0], tuple(sorted(kwargs["tags"].items())))
        for args, kwargs in mock_metrics.incr.call_args_list
    }


@control_silo_test(cells=[ApiGatewayTestCase.CELL])
class JavaScriptSdkLoaderProxyTest(ApiGatewayTestCase):
    def _create_project_key_with_mapping(self) -> ProjectKey:
        with outbox_runner():
            project_key = self.create_project_key(self.project)

        return project_key

    @responses.activate
    def test_proxy_js_sdk_loader(self) -> None:
        project_key = self._create_project_key_with_mapping()
        responses.add(
            responses.GET,
            f"{self.CELL.address}/js-sdk-loader/{project_key.public_key}.js",
            json={"proxy": True, "public_key": project_key.public_key},
        )
        with (
            override_settings(MIDDLEWARE=tuple(self.middleware), ROOT_URLCONF="sentry.web.urls"),
            mock.patch("sentry.hybridcloud.apigateway.apigateway.metrics") as mock_metrics,
        ):
            resp = self.client.get(f"/js-sdk-loader/{project_key.public_key}.js")
            assert resp.status_code == 200
            resp_json = json.loads(close_streaming_response(resp))
            assert resp_json["proxy"] is True
            mock_metrics.incr.assert_called_with(
                "apigateway.proxy_request",
                tags={
                    "url_name": "sentry-js-sdk-loader",
                    "kind": "cell_resolver",
                    "request_method": "GET",
                },
            )

    @responses.activate
    def test_proxy_js_sdk_loader_minified(self) -> None:
        project_key = self._create_project_key_with_mapping()
        responses.add(
            responses.GET,
            f"{self.CELL.address}/js-sdk-loader/{project_key.public_key}.min.js",
            json={"proxy": True},
        )
        with (
            override_settings(MIDDLEWARE=tuple(self.middleware), ROOT_URLCONF="sentry.web.urls"),
            mock.patch("sentry.hybridcloud.apigateway.apigateway.metrics") as mock_metrics,
        ):
            resp = self.client.get(f"/js-sdk-loader/{project_key.public_key}.min.js")
            assert resp.status_code == 200
            resp_json = json.loads(close_streaming_response(resp))
            assert resp_json["proxy"] is True
            mock_metrics.incr.assert_called_with(
                "apigateway.proxy_request",
                tags={
                    "url_name": "sentry-js-sdk-loader",
                    "kind": "cell_resolver",
                    "request_method": "GET",
                },
            )

    @responses.activate
    def test_proxy_js_sdk_loader_no_mapping_falls_through_to_regionpin(self) -> None:
        unmapped_key = "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4"
        responses.add(
            responses.GET,
            f"{self.CELL.address}/js-sdk-loader/{unmapped_key}.js",
            json={"proxy": True, "fallback": True},
        )
        with (
            override_settings(MIDDLEWARE=tuple(self.middleware), ROOT_URLCONF="sentry.web.urls"),
            mock.patch("sentry.hybridcloud.apigateway.apigateway.metrics") as mock_metrics,
        ):
            resp = self.client.get(f"/js-sdk-loader/{unmapped_key}.js")
            assert resp.status_code == 200
            resp_json = json.loads(close_streaming_response(resp))
            assert resp_json["proxy"] is True
            assert resp_json["fallback"] is True
            # Only regionpin — cell_resolver should not fire when no cell was resolved
            incr_calls = _get_incr_calls(mock_metrics)
            assert (
                "apigateway.proxy_request",
                (
                    ("kind", "regionpin"),
                    ("request_method", "GET"),
                    ("url_name", "sentry-js-sdk-loader"),
                ),
            ) in incr_calls
            assert (
                "apigateway.proxy_request",
                (
                    ("kind", "cell_resolver"),
                    ("request_method", "GET"),
                    ("url_name", "sentry-js-sdk-loader"),
                ),
            ) not in incr_calls

    @responses.activate
    def test_proxy_js_sdk_loader_invalid_key_falls_through_to_regionpin(self) -> None:
        responses.add(
            responses.GET,
            f"{self.CELL.address}/js-sdk-loader/nonexistent_key.js",
            json={"proxy": True, "fallback": True},
        )
        with (
            override_settings(MIDDLEWARE=tuple(self.middleware), ROOT_URLCONF="sentry.web.urls"),
            mock.patch("sentry.hybridcloud.apigateway.apigateway.metrics") as mock_metrics,
        ):
            resp = self.client.get("/js-sdk-loader/nonexistent_key.js")
            assert resp.status_code == 200
            resp_json = json.loads(close_streaming_response(resp))
            assert resp_json["proxy"] is True
            assert resp_json["fallback"] is True
            incr_calls = _get_incr_calls(mock_metrics)
            assert (
                "apigateway.proxy_request",
                (
                    ("kind", "cell_resolver"),
                    ("request_method", "GET"),
                    ("url_name", "sentry-js-sdk-loader"),
                ),
            ) not in incr_calls
            assert (
                "apigateway.proxy_request",
                (
                    ("kind", "regionpin"),
                    ("request_method", "GET"),
                    ("url_name", "sentry-js-sdk-loader"),
                ),
            ) in incr_calls
