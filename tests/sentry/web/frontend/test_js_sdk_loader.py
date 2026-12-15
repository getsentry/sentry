import base64
import hashlib
from collections.abc import Generator
from functools import cached_property
from typing import TYPE_CHECKING
from unittest import mock
from unittest.mock import MagicMock

import pytest
import responses
from django.test import override_settings
from django.urls import reverse

from sentry.build._js_sdk_registry import _newest_version_per_major
from sentry.loader.dynamic_sdk_options import DynamicSdkLoaderOption
from sentry.models.projectkey import ProjectKey
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.apigateway import ApiGatewayTestCase
from sentry.testutils.helpers.response import close_streaming_response
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import control_silo_test
from sentry.utils import json

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse


def _manifest(*versions: str) -> dict[str, dict[str, dict[str, object]]]:
    """The bundle manifest that the build step writes for these registry versions, without
    any bundles, so that the loader guesses bundle names"""
    return {
        "versions": {
            version.split(".")[0]: {"version": version, "bundles": {}}
            for version in _newest_version_per_major(list(versions))
        }
    }


@override_settings(
    JS_SDK_LOADER_DEFAULT_SDK_URL="https://s3.amazonaws.com/getsentry-cdn/@sentry/browser/%s/bundle.min.js",
)
class JavaScriptSdkLoaderTest(TestCase):
    @pytest.fixture(autouse=True)
    def _bundle_manifest(self) -> Generator[None]:
        # Tests that need other SDK versions patch this again.
        with mock.patch(
            "sentry.loader.browsersdkversion.load_bundle_manifest",
            return_value=_manifest("11.0.0"),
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
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("6.19.7", "7.0.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="6.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_less_than_v7_returns_es6(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/6.19.7/bundle.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("6.19.7", "7.0.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_equal_to_v7_returns_es5(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.0.0/bundle.es5.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("7.3.15"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_greater_than_v7_returns_es5(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.3.15/bundle.es5.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("7.37.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_es6_with_defaults(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.37.0/bundle.tracing.replay.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("8.1.0", "7.1.0", "7.0.1", "6.1.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="latest"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_latest_pre_v8_version_when_latest_is_selected(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.1.0/bundle.tracing.replay.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("9.1.0", "8.1.0", "6.1.0", "5.0.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="latest"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_latest_without_v7_version_is_a_registry_miss(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader-noop.js.tmpl")

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("8.1.0", "8.0.0", "8", "8.0.0-alpha.0", "7.100.0", "6.1.0", "5.0.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="latest"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_latest_pre_v8_version_when_latest_is_selected_various_v8_versions_available(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/7.100.0/bundle.tracing.replay.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("8.0.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_equal_to_v8_returns_default_bundle(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/8.0.0/bundle.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("8.1.0", "8.0.0", "8", "8.0.0-alpha.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
    )
    def test_returns_latest_v8_version_when_various_v8_versions_available(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        self.projectkey.data = {}
        self.projectkey.save()
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert b"/8.1.0/bundle.min.js" in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("7.37.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
    )
    def test_bundle_kind_modifiers(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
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

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("7.120.3"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="7.x"
    )
    def test_queues_configure_scope_before_v8(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        for path in (self.path, self.min_path):
            resp = self.client.get(path)
            assert resp.status_code == 200
            assert b'"configureScope"' in resp.content
            assert b'"captureException"' in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("8.0.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    def test_does_not_queue_configure_scope_from_v8_0_0_on(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        for path in (self.path, self.min_path):
            resp = self.client.get(path)
            assert resp.status_code == 200
            assert b"configureScope" not in resp.content
            assert b'"captureException"' in resp.content

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("8.11.1"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    def test_does_not_queue_configure_scope_from_in_v8(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
    ) -> None:
        for path in (self.path, self.min_path):
            resp = self.client.get(path)
            assert resp.status_code == 200
            assert b"configureScope" not in resp.content
            assert b'"captureException"' in resp.content

    def test_headers(self) -> None:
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

    @mock.patch("sentry.loader.browsersdkversion.logger")
    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest(),
    )
    def test_noop_without_registry(
        self, load_bundle_manifest: MagicMock, mock_logger: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader-noop.js.tmpl")
        mock_logger.error.assert_called_once_with(
            "js-sdk-loader.registry-miss",
            extra={"selected_version": "11.x", "fallback": "none"},
        )

    @mock.patch("sentry.loader.browsersdkversion.logger")
    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest(),
    )
    @override_settings(
        JS_SDK_LOADER_SDK_VERSION="7.37.0",
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
    )
    def test_configured_sdk_version_without_registry(
        self, load_bundle_manifest: MagicMock, mock_logger: MagicMock
    ) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        assert resp.context["jsSdkUrl"].startswith("https://browser.sentry-cdn.com/7.37.0/bundle")
        mock_logger.error.assert_called_once_with(
            "js-sdk-loader.registry-miss",
            extra={"selected_version": "11.x", "fallback": "setting"},
        )

    @mock.patch("sentry.web.frontend.js_sdk_loader.logger")
    def test_no_fallback_error_for_release_without_bundles(self, mock_logger: MagicMock) -> None:
        resp = self.client.get(self.path)
        assert resp.status_code == 200
        mock_logger.error.assert_not_called()

    def test_absolute_url(self) -> None:
        assert (
            reverse("sentry-js-sdk-loader", args=[self.public_key, ".min"])
            in self.projectkey.js_sdk_loader_cdn_url
        )
        with self.settings(JS_SDK_LOADER_CDN_URL="https://js.sentry-cdn.com/"):
            assert (
                "https://js.sentry-cdn.com/%s.min.js" % self.public_key
            ) == self.projectkey.js_sdk_loader_cdn_url

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("10.0.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="10.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
    )
    def test_logs_and_metrics_bundle_modifiers(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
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

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("11.0.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="11.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
        JS_SDK_LOADER_SDK_VERSION="11.0.0",
    )
    def test_v11_logs_and_metrics_omit_enable_logs(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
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

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("9.99.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="9.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
    )
    def test_logs_and_metrics_not_available_before_v10(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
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

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value=_manifest("8.10.0"),
    )
    @mock.patch(
        "sentry.loader.browsersdkversion.get_selected_browser_sdk_version", return_value="8.x"
    )
    @override_settings(
        JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js",
    )
    def test_logs_and_metrics_not_available_on_v8(
        self, load_bundle_manifest: MagicMock, get_selected_browser_sdk_version: MagicMock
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


def _bundle_files(*modifiers: str) -> dict[str, str]:
    return {
        f"bundle{modifier}{variant}.min.js": f"hash{modifier}{variant}"
        for modifier in modifiers
        for variant in ("", ".debug")
    }


_V7_BUNDLES = _bundle_files(
    "",
    ".es5",
    ".tracing",
    ".tracing.es5",
    ".replay",
    ".feedback",
    ".tracing.replay",
    ".tracing.replay.feedback",
)
_V8_BUNDLES = _bundle_files(
    "", ".tracing", ".replay", ".feedback", ".tracing.replay", ".tracing.replay.feedback"
)
_V10_BUNDLES = {
    **_V8_BUNDLES,
    **_bundle_files(
        ".replay.feedback",
        ".logs.metrics",
        ".tracing.logs.metrics",
        ".replay.logs.metrics",
        ".tracing.replay.logs.metrics",
        ".tracing.replay.feedback.logs.metrics",
    ),
}

MOCK_BUNDLES = {
    "5.30.0": {
        "bundle.min.js": "hash",
        "bundle.es6.min.js": "hash",
        "bundle.tracing.min.js": "hash",
    },
    "6.19.7": _bundle_files("", ".es6", ".tracing", ".tracing.es6"),
    "7.120.4": _V7_BUNDLES,
    "8.55.2": _V8_BUNDLES,
    "9.47.2": _V8_BUNDLES,
    "10.70.0": _V10_BUNDLES,
    "10.78.0": _V10_BUNDLES,
    "11.26.0": _V10_BUNDLES,
}


@override_settings(
    JS_SDK_LOADER_DEFAULT_SDK_URL="https://browser.sentry-cdn.com/%s/bundle%s.min.js"
)
class JavaScriptSdkLoaderBundleManifestTest(TestCase):
    def render(
        self,
        version: str,
        *options: DynamicSdkLoaderOption,
        bundles: dict[str, str] | None = None,
    ) -> tuple[str, dict[str, object]]:
        resp = self.get_loader(version, *options, bundles=bundles)
        return resp.context["jsSdkUrl"], resp.context["config"]

    def get_loader(
        self,
        version: str,
        *options: DynamicSdkLoaderOption,
        bundles: dict[str, str] | None = None,
    ) -> "_MonkeyPatchedWSGIResponse":
        major = version.split(".")[0]
        assert self.projectkey.public_key is not None
        self.projectkey.data = {
            "browserSdkVersion": f"{major}.x",
            "dynamicSdkLoaderOptions": {option.value: True for option in options},
        }
        self.projectkey.save()
        release = {"version": version, "bundles": MOCK_BUNDLES.get(version, {})}
        if bundles is not None:
            release["bundles"] = bundles
        with mock.patch(
            "sentry.loader.browsersdkversion.load_bundle_manifest",
            return_value={"versions": {major: release}},
        ):
            resp = self.client.get(
                reverse("sentry-js-sdk-loader", args=[self.projectkey.public_key])
            )
        assert resp.status_code == 200
        self.assertTemplateUsed(resp, "sentry/js-sdk-loader.js.tmpl")
        return resp

    def test_replay_and_feedback_before_v10_serves_tracing_bundle(self) -> None:
        dsn = self.projectkey.get_dsn(public=True)
        for version in ("7.120.4", "8.55.2", "9.47.2"):
            url, config = self.render(
                version, DynamicSdkLoaderOption.HAS_REPLAY, DynamicSdkLoaderOption.HAS_FEEDBACK
            )
            assert (
                url
                == f"https://browser.sentry-cdn.com/{version}/bundle.tracing.replay.feedback.min.js"
            )
            assert config == {
                "dsn": dsn,
                "replaysSessionSampleRate": 0.1,
                "replaysOnErrorSampleRate": 1,
                "autoInjectFeedback": True,
            }

    def test_replay_and_feedback_from_v10_serves_replay_feedback_bundle(self) -> None:
        url, _ = self.render(
            "10.78.0", DynamicSdkLoaderOption.HAS_REPLAY, DynamicSdkLoaderOption.HAS_FEEDBACK
        )
        assert url == "https://browser.sentry-cdn.com/10.78.0/bundle.replay.feedback.min.js"

    def test_prefers_es5_build_when_published(self) -> None:
        url, _ = self.render(
            "7.120.4", DynamicSdkLoaderOption.HAS_PERFORMANCE, DynamicSdkLoaderOption.HAS_DEBUG
        )
        assert url == "https://browser.sentry-cdn.com/7.120.4/bundle.tracing.es5.debug.min.js"

        url, _ = self.render("7.120.4", DynamicSdkLoaderOption.HAS_REPLAY)
        assert url == "https://browser.sentry-cdn.com/7.120.4/bundle.replay.min.js"

    def test_features_below_their_minimum_version_get_no_bundle_or_config(self) -> None:
        dsn = self.projectkey.get_dsn(public=True)
        url, config = self.render(
            "6.19.7", DynamicSdkLoaderOption.HAS_PERFORMANCE, DynamicSdkLoaderOption.HAS_DEBUG
        )
        assert url == "https://browser.sentry-cdn.com/6.19.7/bundle.debug.min.js"
        assert config == {"dsn": dsn, "debug": True}

        url, config = self.render("9.47.2", DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS)
        assert url == "https://browser.sentry-cdn.com/9.47.2/bundle.min.js"
        assert config == {"dsn": dsn}

    def test_debug_bundle_only_from_v6(self) -> None:
        dsn = self.projectkey.get_dsn(public=True)
        for version in ("4.6.6", "5.30.0"):
            url, config = self.render(version, DynamicSdkLoaderOption.HAS_DEBUG)
            assert url == f"https://browser.sentry-cdn.com/{version}/bundle.min.js"
            assert config == {"dsn": dsn}

        url, config = self.render("6.19.7", DynamicSdkLoaderOption.HAS_DEBUG)
        assert url == "https://browser.sentry-cdn.com/6.19.7/bundle.debug.min.js"
        assert config == {"dsn": dsn, "debug": True}

    def test_logs_and_metrics_never_set_enable_logs(self) -> None:
        dsn = self.projectkey.get_dsn(public=True)
        for version in ("10.70.0", "10.78.0", "11.26.0"):
            url, config = self.render(version, DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS)
            assert url == f"https://browser.sentry-cdn.com/{version}/bundle.logs.metrics.min.js"
            assert config == {"dsn": dsn}

    def test_config_follows_served_bundle(self) -> None:
        url, config = self.render(
            "10.78.0",
            DynamicSdkLoaderOption.HAS_PERFORMANCE,
            DynamicSdkLoaderOption.HAS_FEEDBACK,
            DynamicSdkLoaderOption.HAS_LOGS_AND_METRICS,
        )
        assert (
            url
            == "https://browser.sentry-cdn.com/10.78.0/bundle.tracing.replay.feedback.logs.metrics.min.js"
        )
        assert config == {
            "dsn": self.projectkey.get_dsn(public=True),
            "tracesSampleRate": 1,
            "autoInjectFeedback": True,
        }

    def test_sets_integrity_of_bundle_from_manifest(self) -> None:
        sha384 = base64.b64encode(hashlib.sha384(b"bundle").digest()).decode()
        resp = self.get_loader(
            "10.78.0", DynamicSdkLoaderOption.HAS_REPLAY, bundles={"bundle.replay.min.js": sha384}
        )
        assert resp.context["sdkIntegrity"] == f"sha384-{sha384}"
        assert f'"sha384-{sha384}"'.encode() in resp.content

    def test_integrity_is_escaped(self) -> None:
        payload = "x';alert(1);'</script>"
        integrity = f"sha384-{payload}"
        resp = self.get_loader("10.78.0", bundles={"bundle.min.js": payload})
        assert resp.context["sdkIntegrity"] == integrity
        assert integrity.encode() not in resp.content
        assert json.dumps_htmlsafe(integrity).encode() in resp.content

    def test_no_integrity_for_bundles_missing_from_manifest(self) -> None:
        resp = self.get_loader("4.6.6")
        assert resp.context["jsSdkUrl"] == "https://browser.sentry-cdn.com/4.6.6/bundle.min.js"
        assert resp.context["sdkIntegrity"] == ""

    def test_no_integrity_outside_of_sentry_cdn(self) -> None:
        for sdk_url in (
            "https://cdn.example.com/%s/bundle%s.min.js",
            # The bundle that was picked isn't part of this URL.
            "https://browser.sentry-cdn.com/%s/bundle.min.js",
        ):
            with override_settings(JS_SDK_LOADER_DEFAULT_SDK_URL=sdk_url):
                resp = self.get_loader("10.78.0", DynamicSdkLoaderOption.HAS_REPLAY)
            assert resp.context["sdkIntegrity"] == ""

    @mock.patch("sentry.web.frontend.js_sdk_loader.logger")
    def test_serves_closest_bundle_when_none_has_every_feature(
        self, mock_logger: MagicMock
    ) -> None:
        url, config = self.render(
            "10.78.0",
            DynamicSdkLoaderOption.HAS_PERFORMANCE,
            DynamicSdkLoaderOption.HAS_FEEDBACK,
            bundles=_bundle_files("", ".tracing", ".replay"),
        )
        assert url == "https://browser.sentry-cdn.com/10.78.0/bundle.tracing.min.js"
        assert config == {"dsn": self.projectkey.get_dsn(public=True), "tracesSampleRate": 1}
        mock_logger.error.assert_called_once_with(
            "js-sdk-loader.bundle-fallback",
            extra={
                "reason": "missing_features",
                "sdk_version": "10.78.0",
                "requested": ["feedback", "tracing"],
            },
        )

    @mock.patch("sentry.web.frontend.js_sdk_loader.logger")
    def test_falls_back_to_rules_for_versions_without_bundles(self, mock_logger: MagicMock) -> None:
        url, _ = self.render("4.6.6", DynamicSdkLoaderOption.HAS_PERFORMANCE)
        assert url == "https://browser.sentry-cdn.com/4.6.6/bundle.min.js"
        mock_logger.error.assert_not_called()

    @mock.patch("sentry.web.frontend.js_sdk_loader.logger")
    def test_falls_back_to_rules_when_no_bundle_matches(self, mock_logger: MagicMock) -> None:
        url, _ = self.render(
            "10.78.0", DynamicSdkLoaderOption.HAS_PERFORMANCE, bundles={"bundle.es6.min.js": "h"}
        )
        assert url == "https://browser.sentry-cdn.com/10.78.0/bundle.tracing.min.js"
        mock_logger.error.assert_called_once_with(
            "js-sdk-loader.bundle-fallback",
            extra={"reason": "no_match", "sdk_version": "10.78.0", "requested": ["tracing"]},
        )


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
