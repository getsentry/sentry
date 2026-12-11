from collections.abc import Generator
from functools import cached_property
from typing import Any
from unittest import mock

import pytest
import responses
from django.test import override_settings
from django.urls import reverse

from sentry.models.projectkey import ProjectKey
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.apigateway import ApiGatewayTestCase
from sentry.testutils.helpers.response import close_streaming_response
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.utils import json


def _bundles(*modifiers: str) -> list[str]:
    """The file names of these bundles and of their debug builds"""
    return [f"bundle{m}{debug}.min.js" for m in modifiers for debug in ("", ".debug")]


_V8_BUNDLES = [
    "",
    ".feedback",
    ".replay",
    ".tracing",
    ".tracing.replay",
    ".tracing.replay.feedback",
]

# The bundles that these releases publish on the CDN
MANIFEST = {
    "4": {"version": "4.6.6", "bundles": []},
    "5": {
        "version": "5.30.0",
        "bundles": ["bundle.min.js", "bundle.es6.min.js", "bundle.tracing.min.js"],
    },
    "7": {"version": "7.120.4", "bundles": _bundles(*_V8_BUNDLES, ".es5", ".tracing.es5")},
    "8": {"version": "8.55.2", "bundles": _bundles(*_V8_BUNDLES)},
    "10": {
        "version": "10.78.0",
        "bundles": _bundles(
            *_V8_BUNDLES,
            ".logs.metrics",
            ".replay.feedback",
            ".replay.logs.metrics",
            ".tracing.logs.metrics",
            ".tracing.replay.logs.metrics",
            ".tracing.replay.feedback.logs.metrics",
        ),
    },
}

TRACING: dict[str, object] = {"tracesSampleRate": 1}
REPLAY: dict[str, object] = {"replaysSessionSampleRate": 0.1, "replaysOnErrorSampleRate": 1}
FEEDBACK: dict[str, object] = {"autoInjectFeedback": True}
DEBUG: dict[str, object] = {"debug": True}


@override_settings(
    JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
)
class JavaScriptSdkLoaderTest(TestCase):
    @pytest.fixture(autouse=True)
    def _bundle_manifest(self) -> Generator[None]:
        with mock.patch(
            "sentry.loader.browsersdkversion._load_bundle_manifest", return_value=MANIFEST
        ):
            yield

    @cached_property
    def public_key(self) -> str:
        assert self.projectkey.public_key is not None
        return self.projectkey.public_key

    @cached_property
    def path(self) -> str:
        return reverse("sentry-js-sdk-loader", args=[self.public_key])

    @cached_property
    def min_path(self) -> str:
        return reverse("sentry-js-sdk-loader", args=[self.public_key, ".min"])

    def _get_loader(self, sdk_version: str, *options: str) -> Any:
        self.projectkey.data = {
            "browserSdkVersion": sdk_version,
            "dynamicSdkLoaderOptions": {option: True for option in options},
        }
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        return resp

    def test_noop_for_unknown_key(self) -> None:
        resp = self.client.get(reverse("sentry-js-sdk-loader", args=["abc"]))
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader-noop.js.tmpl")

    @override_settings(JS_SDK_LOADER_DEFAULT_SDK_URL="")
    def test_noop_without_sdk_url(self) -> None:
        resp = self._get_loader("8.x")
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader-noop.js.tmpl")

    @override_settings(JS_SDK_LOADER_DEFAULT_SDK_URL="https://example.com/0.0.0/bundle.min.js")
    def test_sdk_url_without_slots(self) -> None:
        resp = self._get_loader("8.x", "hasPerformance")
        assert resp.context["jsSdkUrl"] == "https://example.com/0.0.0/bundle.min.js"

    @override_settings(JS_SDK_LOADER_DEFAULT_SDK_URL="https://example.com/%s/bundle.min.js")
    def test_sdk_url_with_version_slot_only(self) -> None:
        resp = self._get_loader("8.x", "hasPerformance")
        assert resp.context["jsSdkUrl"] == "https://example.com/8.55.2/bundle.min.js"

    def test_renders_js_loader(self) -> None:
        resp = self._get_loader("8.x")
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert self.public_key.encode() in resp.content
        assert b"https://browser.sentry-cdn.com/8.55.2/bundle.min.js" in resp.content

    def test_minified(self) -> None:
        resp = self._get_loader("8.x")
        min_resp = self.client.get(self.min_path)
        assert min_resp.status_code == 200
        self.assertTemplateUsed(min_resp, "sentry/js-sdk-loader.min.js.tmpl")
        assert self.public_key.encode() in min_resp.content
        assert b"https://browser.sentry-cdn.com/8.55.2/bundle.min.js" in min_resp.content
        assert len(resp.content) > len(min_resp.content)

    def test_bundle_and_config(self) -> None:
        dsn = self.projectkey.get_dsn(public=True)

        cases: list[tuple[str, list[str], str, dict[str, object]]] = [
            # v7 has ES5 builds of the bundles without replay and feedback
            ("7.x", [], "7.120.4/bundle.es5", {}),
            ("latest", [], "7.120.4/bundle.es5", {}),
            ("7.x", ["hasDebug"], "7.120.4/bundle.es5.debug", DEBUG),
            ("7.x", ["hasPerformance"], "7.120.4/bundle.tracing.es5", TRACING),
            ("7.x", ["hasReplay"], "7.120.4/bundle.replay", REPLAY),
            ("8.x", [], "8.55.2/bundle", {}),
            ("8.x", ["hasFeedback", "hasDebug"], "8.55.2/bundle.feedback.debug", FEEDBACK | DEBUG),
            (
                "8.x",
                ["hasPerformance", "hasReplay"],
                "8.55.2/bundle.tracing.replay",
                TRACING | REPLAY,
            ),
            # Before v10, the only bundle with replay and feedback also has tracing
            (
                "8.x",
                ["hasReplay", "hasFeedback"],
                "8.55.2/bundle.tracing.replay.feedback",
                REPLAY | FEEDBACK,
            ),
            (
                "10.x",
                ["hasReplay", "hasFeedback"],
                "10.78.0/bundle.replay.feedback",
                REPLAY | FEEDBACK,
            ),
            # The only bundle with tracing and feedback also has replay
            (
                "8.x",
                ["hasPerformance", "hasFeedback"],
                "8.55.2/bundle.tracing.replay.feedback",
                TRACING | FEEDBACK,
            ),
            # Logs and metrics have no config, and no bundle before v10
            ("8.x", ["hasLogsAndMetrics"], "8.55.2/bundle", {}),
            ("10.x", ["hasLogsAndMetrics"], "10.78.0/bundle.logs.metrics", {}),
            (
                "10.x",
                ["hasReplay", "hasLogsAndMetrics"],
                "10.78.0/bundle.replay.logs.metrics",
                REPLAY,
            ),
            # The only bundle with feedback, logs and metrics has every feature
            (
                "10.x",
                ["hasFeedback", "hasLogsAndMetrics"],
                "10.78.0/bundle.tracing.replay.feedback.logs.metrics",
                FEEDBACK,
            ),
            (
                "10.x",
                ["hasPerformance", "hasReplay", "hasFeedback", "hasLogsAndMetrics", "hasDebug"],
                "10.78.0/bundle.tracing.replay.feedback.logs.metrics.debug",
                TRACING | REPLAY | FEEDBACK | DEBUG,
            ),
            # Before v7, we serve the base bundle only, and v5 has no debug build of it
            (
                "5.x",
                ["hasPerformance", "hasReplay", "hasFeedback", "hasDebug"],
                "5.30.0/bundle",
                DEBUG,
            ),
            # The bundles of 4.6.6 are unknown
            ("4.x", ["hasPerformance", "hasDebug"], "4.6.6/bundle", DEBUG),
        ]
        for sdk_version, options, expected_bundle, expected_config in cases:
            with self.subTest(sdk_version=sdk_version, options=options):
                resp = self._get_loader(sdk_version, *options)
                assert (
                    resp.context["jsSdkUrl"]
                    == f"https://browser.sentry-cdn.com/{expected_bundle}.min.js"
                )
                assert resp.context["config"] == {"dsn": dsn, **expected_config}

    def test_lazy_unless_bundle_has_features(self) -> None:
        assert self._get_loader("8.x").context["isLazy"] is True
        assert self._get_loader("8.x", "hasDebug").context["isLazy"] is True
        assert self._get_loader("8.x", "hasReplay").context["isLazy"] is False
        # No bundle of v8 has logs and metrics
        assert self._get_loader("8.x", "hasLogsAndMetrics").context["isLazy"] is True

    def test_queues_configure_scope_before_v8(self) -> None:
        self._get_loader("7.x")
        for path in (self.path, self.min_path):
            resp = self.client.get(path)
            assert b'"configureScope"' in resp.content
            assert b'"captureException"' in resp.content

    def test_does_not_queue_configure_scope_from_v8_on(self) -> None:
        self._get_loader("8.x")
        for path in (self.path, self.min_path):
            resp = self.client.get(path)
            assert b"configureScope" not in resp.content
            assert b'"captureException"' in resp.content

    def test_headers(self) -> None:
        resp = self._get_loader("8.x")
        assert "*" in resp["Access-Control-Allow-Origin"]
        assert "stale-if-error" in resp["Cache-Control"]
        assert "stale-while-revalidate" in resp["Cache-Control"]
        assert "s-maxage" in resp["Cache-Control"]
        assert "max-age" in resp["Cache-Control"]
        assert (
            resp["Surrogate-Key"] == f"project/{self.projectkey.project_id} sdk/8.55.2 sdk-loader"
        )
        assert "Content-Encoding" not in resp
        assert "Set-Cookie" not in resp
        assert "Vary" not in resp, f"Found Vary header: {resp['Vary']}"

    @mock.patch("sentry.loader.browsersdkversion.metrics")
    def test_noop_without_release_and_configured_version(
        self, mock_metrics: mock.MagicMock
    ) -> None:
        resp = self._get_loader("9.x")
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader-noop.js.tmpl")
        mock_metrics.incr.assert_called_once_with(
            "js-sdk-loader.registry-miss", skip_internal=False
        )

    @override_settings(JS_SDK_LOADER_SDK_VERSION="4.1.0")
    def test_configured_version_without_release(self) -> None:
        resp = self._get_loader("9.x", "hasPerformance", "hasDebug")
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert resp.context["jsSdkUrl"] == "https://browser.sentry-cdn.com/4.1.0/bundle.min.js"

    def test_absolute_url(self) -> None:
        assert (
            reverse("sentry-js-sdk-loader", args=[self.public_key, ".min"])
            in self.projectkey.js_sdk_loader_cdn_url
        )
        with self.settings(JS_SDK_LOADER_CDN_URL="https://js.sentry-cdn.com/"):
            assert (
                "https://js.sentry-cdn.com/%s.min.js" % self.public_key
            ) == self.projectkey.js_sdk_loader_cdn_url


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
