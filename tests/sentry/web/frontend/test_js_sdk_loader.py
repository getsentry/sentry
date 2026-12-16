from functools import cached_property
from unittest import mock
from unittest.mock import MagicMock, patch

import responses
from django.test import override_settings
from django.urls import reverse

from sentry.loader.dynamic_sdk_options import DynamicSdkLoaderOption
from sentry.models.projectkey import ProjectKey
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.apigateway import ApiGatewayTestCase
from sentry.testutils.helpers.response import close_streaming_response
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.utils import json


@override_settings(
    JS_SDK_LOADER_SDK_VERSION="0.5.2",
    JS_SDK_LOADER_DEFAULT_SDK_URL="https://s3.amazonaws.com/getsentry-cdn/@sentry/browser/%s/bundle.min.js",
)
class JavaScriptSdkLoaderTest(TestCase):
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

    def test_noop_no_pub_key(self) -> None:
        resp = self.client.get(reverse("sentry-js-sdk-loader", args=["abc"]))
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader-noop.js.tmpl")

    @override_settings(JS_SDK_LOADER_DEFAULT_SDK_URL="")
    def test_noop(self) -> None:
        resp = self.client.get(reverse("sentry-js-sdk-loader", args=[self.public_key]))
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader-noop.js.tmpl")

    @override_settings(
        JS_SDK_LOADER_SDK_VERSION="0.5.2",
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://s3.amazonaws.com/getsentry-cdn/@sentry/browser/0.0.0/bundle.min.js",
    )
    def test_no_replace(self) -> None:
        resp = self.client.get(reverse("sentry-js-sdk-loader", args=[self.public_key]))
        assert resp.status_code == 200
        assert (
            b"https://s3.amazonaws.com/getsentry-cdn/@sentry/browser/0.0.0/bundle.min.js"
            in resp.content
        )
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")

    def test_renders_js_loader(self) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert self.public_key.encode("utf-8") in resp.content
        assert b"bundle.min.js" in resp.content

    def test_minified(self) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        min_resp = self.client.get(reverse("sentry-js-sdk-loader", args=[self.public_key, ".min"]))
        assert min_resp.status_code == 200
        self.assertTemplateUsed(min_resp, "sentry/js-sdk-loader.min.js.tmpl")
        assert self.public_key.encode("utf-8") in min_resp.content
        assert b"bundle.min.js" in min_resp.content
        assert len(resp.content) > len(min_resp.content)

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file", return_value=["6.19.7", "7.0.0"]
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="6.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_less_than_v7_returns_es6(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/6.19.7/bundle.min.js" in resp.content

    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_debug_bundle_only_from_v6(self) -> None:
        self.projectkey.data = {
            "dynamicSdkLoaderOptions": {DynamicSdkLoaderOption.HAS_DEBUG.value: True}
        }
        self.projectkey.save()

        for selected, versions, expected_bundle, expects_debug in [
            ("4.x", ["4.6.6"], b"/4.6.6/bundle.min.js", False),
            ("5.x", ["5.30.0"], b"/5.30.0/bundle.min.js", False),
            ("6.x", ["6.19.7"], b"/6.19.7/bundle.debug.min.js", True),
        ]:
            with (
                patch(
                    "sentry.loader.browsersdkversion.load_version_from_file",
                    return_value=versions,
                ),
                patch(
                    "sentry.loader.browsersdkversion.get_selected_browser_sdk_version",
                    return_value=selected,
                ),
            ):
                resp = self.client.get(self.path)
            assert resp.status_code == 200
            assert expected_bundle in resp.content
            assert (b'"debug":true' in resp.content) is expects_debug

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file", return_value=["6.19.7", "7.0.0"]
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_equal_to_v7_returns_es5(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.0.0/bundle.es5.min.js" in resp.content

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["7.3.15"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_greater_than_v7_returns_es5(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.3.15/bundle.es5.min.js" in resp.content

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["7.37.0"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_es6_with_defaults(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.37.0/bundle.tracing.replay.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file",
        return_value=["8.1.0", "7.1.0", "7.0.1", "6.1.0"],
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="latest"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_latest_pre_v8_version_when_latest_is_selected(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.1.0/bundle.tracing.replay.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file",
        return_value=["9.1.0", "8.1.0", "6.1.0", "5.0.0"],
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="latest"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_latest_pre_v8_version_when_latest_is_selected_with_no_available_v7_version(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/6.1.0/bundle.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file",
        return_value=["8.1.0", "8.0.0", "8", "8.0.0-alpha.0", "7.100.0", "6.1.0", "5.0.0"],
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="latest"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_latest_pre_v8_version_when_latest_is_selected_various_v8_versions_available(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.100.0/bundle.tracing.replay.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file",
        return_value=["8.0.0"],
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_equal_to_v8_returns_default_bundle(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/8.0.0/bundle.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file",
        return_value=["8.1.0", "8.0.0", "8", "8.0.0-alpha.0"],
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_latest_v8_version_when_various_v8_versions_available(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/8.1.0/bundle.min.js" in resp.content

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["7.37.0"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
        JS_SDK_LOADER_SDK_VERSION="7.32.0",
    )
    def test_bundle_kind_modifiers(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        dsn = self.projectkey.get_dsn(public=True)

        for data, expected_bundle, expected_options in [
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                    }
                },
                b"/7.37.0/bundle.tracing.es5.min.js",
                {"dsn": dsn, "tracesSampleRate": 1},
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_DEBUG.value: True,
                    }
                },
                b"/7.37.0/bundle.es5.debug.min.js",
                {"dsn": dsn, "debug": True},
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                    }
                },
                b"/7.37.0/bundle.replay.min.js",
                {"dsn": dsn, "replaysSessionSampleRate": 0.1, "replaysOnErrorSampleRate": 1},
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                    }
                },
                b"/7.37.0/bundle.tracing.replay.min.js",
                {
                    "dsn": dsn,
                    "tracesSampleRate": 1,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                },
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                        DynamicSdkLoaderOption.HAS_DEBUG.value: True,
                    }
                },
                b"/7.37.0/bundle.replay.debug.min.js",
                {
                    "dsn": dsn,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                    "debug": True,
                },
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_DEBUG.value: True,
                    }
                },
                b"/7.37.0/bundle.tracing.es5.debug.min.js",
                {"dsn": dsn, "tracesSampleRate": 1, "debug": True},
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_DEBUG.value: True,
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                    }
                },
                b"/7.37.0/bundle.tracing.replay.debug.min.js",
                {
                    "dsn": dsn,
                    "tracesSampleRate": 1,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                    "debug": True,
                },
            ),
            # Feedback bundle tests
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                    }
                },
                b"/7.37.0/bundle.feedback.min.js",
                {"dsn": dsn, "autoInjectFeedback": True},
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                        DynamicSdkLoaderOption.HAS_DEBUG.value: True,
                    }
                },
                b"/7.37.0/bundle.feedback.debug.min.js",
                {"dsn": dsn, "debug": True, "autoInjectFeedback": True},
            ),
            # Note: There is no bundle.tracing.feedback.
            # When feedback is combined with tracing (but not replay), we serve the full bundle.
            # Even though the full bundle includes replay, we should NOT enable replay config
            # because the user didn't explicitly enable replay.
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                    }
                },
                b"/7.37.0/bundle.tracing.replay.feedback.min.js",
                {
                    "dsn": dsn,
                    "tracesSampleRate": 1,  # User explicitly enabled tracing
                    "autoInjectFeedback": True,
                },
            ),
            # Note: bundle.replay.feedback DOES exist, so we don't need to force tracing
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                    }
                },
                b"/7.37.0/bundle.replay.feedback.min.js",
                {
                    "dsn": dsn,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                    "autoInjectFeedback": True,
                },
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                    }
                },
                b"/7.37.0/bundle.tracing.replay.feedback.min.js",
                {
                    "dsn": dsn,
                    "tracesSampleRate": 1,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                    "autoInjectFeedback": True,
                },
            ),
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                        DynamicSdkLoaderOption.HAS_DEBUG.value: True,
                    }
                },
                b"/7.37.0/bundle.tracing.replay.feedback.debug.min.js",
                {
                    "dsn": dsn,
                    "tracesSampleRate": 1,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                    "debug": True,
                    "autoInjectFeedback": True,
                },
            ),
        ]:
            self.projectkey.data = data
            self.projectkey.save()
            resp = self.client.get(self.path)
            assert resp.status_code == 200
            self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
            assert expected_bundle in resp.content

            for key in expected_options:
                # Convert to e.g. "option_name": 0.1
                single_option = {key: expected_options[key]}
                assert json.dumps(single_option)[1:-1].encode() in resp.content

            self.projectkey.data = {}
            self.projectkey.save()

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["7.120.3"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    def test_queues_configure_scope_before_v8(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        for path in (self.path, self.min_path):
            resp = self.client.get(path)
            assert resp.status_code == 200
            assert b'"configureScope"' in resp.content
            assert b'"captureException"' in resp.content

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["8.0.0"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    def test_does_not_queue_configure_scope_from_v8_0_0_on(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        for path in (self.path, self.min_path):
            resp = self.client.get(path)
            assert resp.status_code == 200
            assert b"configureScope" not in resp.content
            assert b'"captureException"' in resp.content

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["8.11.1"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    def test_does_not_queue_configure_scope_from_in_v8(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        for path in (self.path, self.min_path):
            resp = self.client.get(path)
            assert resp.status_code == 200
            assert b"configureScope" not in resp.content
            assert b'"captureException"' in resp.content

    @patch("sentry.loader.browsersdkversion.load_version_from_file")
    def test_headers(self, mock_load_version_from_file: MagicMock) -> None:
        #  We want to always load the major version here since otherwise we fall back to
        #  the default value which isn't correct.
        mocked_version = "4.9.9"
        mock_load_version_from_file.return_value = [mocked_version]

        resp = self.client.get(self.path)
        assert resp.status_code == 200, resp
        assert "*" in resp["Access-Control-Allow-Origin"]
        assert "stale-if-error" in resp["Cache-Control"]
        assert "stale-while-revalidate" in resp["Cache-Control"]
        assert "s-maxage" in resp["Cache-Control"]
        assert "max-age" in resp["Cache-Control"]
        assert "project/%s" % self.projectkey.project_id in resp["Surrogate-Key"]
        assert "sdk/" in resp["Surrogate-Key"]
        assert "sdk-loader" in resp["Surrogate-Key"]
        assert "Content-Encoding" not in resp
        assert "Set-Cookie" not in resp
        assert "Vary" not in resp, f"Found Vary header: {resp['Vary']}"

    def test_absolute_url(self) -> None:
        assert (
            reverse("sentry-js-sdk-loader", args=[self.public_key, ".min"])
            in self.projectkey.js_sdk_loader_cdn_url
        )
        with self.settings(JS_SDK_LOADER_CDN_URL="https://js.sentry-cdn.com/"):
            assert (
                "https://js.sentry-cdn.com/%s.min.js" % self.public_key
            ) == self.projectkey.js_sdk_loader_cdn_url

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["10.0.0"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="10.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
        JS_SDK_LOADER_SDK_VERSION="10.0.0",
    )
    def test_logs_and_metrics_bundle_modifiers(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        """Test logs and metrics bundles which require SDK >= 10.0.0"""
        dsn = self.projectkey.get_dsn(public=True)

        cases: list[tuple[dict[str, object], bytes, dict[str, object]]] = [
            # Logs and metrics alone (no tracing required, bundle.logs.metrics exists)
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                    }
                },
                b"/10.0.0/bundle.logs.metrics.min.js",
                {"dsn": dsn},
            ),
            # Logs and metrics with performance (user explicitly enables tracing)
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                    }
                },
                b"/10.0.0/bundle.tracing.logs.metrics.min.js",
                {"dsn": dsn, "tracesSampleRate": 1},
            ),
            # Logs and metrics with debug (no tracing required)
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                        DynamicSdkLoaderOption.HAS_DEBUG.value: True,
                    }
                },
                b"/10.0.0/bundle.logs.metrics.debug.min.js",
                {"dsn": dsn, "debug": True},
            ),
            # Logs and metrics with replay (bundle.replay.logs.metrics exists, no tracing required)
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                    }
                },
                b"/10.0.0/bundle.replay.logs.metrics.min.js",
                {
                    "dsn": dsn,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                },
            ),
            # Logs and metrics with tracing and replay (bundle.tracing.replay.logs.metrics exists)
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                    }
                },
                b"/10.0.0/bundle.tracing.replay.logs.metrics.min.js",
                {
                    "dsn": dsn,
                    "tracesSampleRate": 1,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                },
            ),
            # Logs and metrics with feedback (should use full bundle)
            # Note: There's no bundle.feedback.logs.metrics, so we must use full bundle.
            # Even though the full bundle includes tracing and replay, we should NOT enable
            # their configs because the user didn't explicitly enable them.
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                    }
                },
                b"/10.0.0/bundle.tracing.replay.feedback.logs.metrics.min.js",
                {
                    "dsn": dsn,
                    "autoInjectFeedback": True,
                },
            ),
            # Logs and metrics with tracing and feedback (full bundle, replay not explicitly enabled)
            # Note: There's no bundle.tracing.feedback.logs.metrics, so we must use full bundle.
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                    }
                },
                b"/10.0.0/bundle.tracing.replay.feedback.logs.metrics.min.js",
                {
                    "dsn": dsn,
                    "tracesSampleRate": 1,  # User explicitly enabled tracing
                    "autoInjectFeedback": True,
                },
            ),
            # Logs and metrics with replay and feedback (full bundle required)
            # Note: There's no bundle.replay.feedback.logs.metrics
            # Even though the full bundle includes tracing, we should NOT enable
            # tracesSampleRate because the user didn't explicitly enable it.
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                    }
                },
                b"/10.0.0/bundle.tracing.replay.feedback.logs.metrics.min.js",
                {
                    "dsn": dsn,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                    "autoInjectFeedback": True,
                },
            ),
            # Logs and metrics with all features
            (
                {
                    "dynamicSdkLoaderOptions": {
                        DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
                        DynamicSdkLoaderOption.HAS_PERFORMANCE.value: True,
                        DynamicSdkLoaderOption.HAS_REPLAY.value: True,
                        DynamicSdkLoaderOption.HAS_FEEDBACK.value: True,
                        DynamicSdkLoaderOption.HAS_DEBUG.value: True,
                    }
                },
                b"/10.0.0/bundle.tracing.replay.feedback.logs.metrics.debug.min.js",
                {
                    "dsn": dsn,
                    "tracesSampleRate": 1,
                    "replaysSessionSampleRate": 0.1,
                    "replaysOnErrorSampleRate": 1,
                    "debug": True,
                    "autoInjectFeedback": True,
                },
            ),
        ]
        for data, expected_bundle, expected_options in cases:
            self.projectkey.data = data
            self.projectkey.save()
            resp = self.client.get(self.path)
            assert resp.status_code == 200
            self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
            assert expected_bundle in resp.content

            for key in expected_options:
                # Convert to e.g. "option_name": 0.1
                single_option = {key: expected_options[key]}
                assert json.dumps(single_option)[1:-1].encode() in resp.content

            self.projectkey.data = {}
            self.projectkey.save()

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["11.0.0"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="11.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
        JS_SDK_LOADER_SDK_VERSION="11.0.0",
    )
    def test_v11_logs_and_metrics_omit_enable_logs(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        for enabled, expected_bundle in [
            (True, b"/11.0.0/bundle.logs.metrics.min.js"),
            (False, b"/11.0.0/bundle.min.js"),
        ]:
            self.projectkey.data = {
                "dynamicSdkLoaderOptions": {
                    DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: enabled,
                }
            }
            self.projectkey.save()

            for path in (self.path, self.min_path):
                resp = self.client.get(path)
                assert resp.status_code == 200
                assert expected_bundle in resp.content
                assert b"enableLogs" not in resp.content

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["9.99.0"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="9.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
        JS_SDK_LOADER_SDK_VERSION="9.99.0",
    )
    def test_logs_and_metrics_not_available_before_v10(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        """Test that logs and metrics are not loaded for SDK < 10.0.0"""
        self.projectkey.data = {
            "dynamicSdkLoaderOptions": {
                DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
            }
        }
        self.projectkey.save()

        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        # Should not include logs.metrics in the bundle name
        assert b"logs.metrics" not in resp.content
        # Should fall back to base bundle without logs and metrics
        assert b"/9.99.0/bundle.min.js" in resp.content

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=["8.10.0"])
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
        JS_SDK_LOADER_SDK_VERSION="8.10.0",
    )
    def test_logs_and_metrics_not_available_on_v8(
        self, load_version_from_file: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        """Test that logs and metrics are not loaded for v8 SDK"""
        self.projectkey.data = {
            "dynamicSdkLoaderOptions": {
                DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS.value: True,
            }
        }
        self.projectkey.save()

        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        # Should not include logs.metrics in the bundle name for v8
        assert b"logs.metrics" not in resp.content
        # Should fall back to base bundle without logs and metrics
        assert b"/8.10.0/bundle.min.js" in resp.content


def _get_incr_calls(mock_metrics: mock.MagicMock) -> set[tuple[str, tuple[tuple[str, str], ...]]]:
    return {
        (args[0], tuple(sorted(kwargs["tags"].items())))
        for args, kwargs in mock_metrics.incr.call_args_list
    }


@control_silo_test(cells=[ApiGatewayTestCase.CELL])
@override_settings(JS_SDK_LOADER_SDK_VERSION="0.5.2")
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
