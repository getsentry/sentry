"""
Tests for Dart/Flutter enhancement rules on the *javascript* platform (a.k.a. the "browser"/"dart2js" output
executed in a JavaScript runtime).
"""

from __future__ import annotations

from typing import Any

from sentry.grouping.enhancer import ENHANCEMENT_BASES
from sentry.testutils.cases import TestCase


class _BaseJavaScriptDartFlutterEnhancerTest(TestCase):
    PLATFORM = "javascript"

    def setUp(self) -> None:
        super().setUp()
        self.enhancements = ENHANCEMENT_BASES["all-platforms:2026-01-20"]

    def apply_rules(self, frame: dict[str, Any]) -> dict[str, Any]:
        frames = [frame]
        self.enhancements.apply_category_and_updated_in_app_to_frames(frames, self.PLATFORM, {})
        return frames[0]


class TestDartFlutterEnhancerJavaScript(_BaseJavaScriptDartFlutterEnhancerTest):
    """Tests that are expected to run with platform="javascript" only."""

    # ------------------------------------------------------------------
    # Dart SDK
    # ------------------------------------------------------------------

    def test_dart_sdk_not_in_app(self) -> None:
        """All frames coming from the Dart SDK must be out-of-app."""
        sdk_paths = [
            "org-dartlang-sdk:///sdk/lib/core/object.dart",
            "org-dartlang-sdk:///sdk/lib/async/future.dart",
            "org-dartlang-sdk:///sdk/lib/collection/list.dart",
            "org-dartlang-sdk:///flutter/lib/ui/window.dart",
        ]
        for path in sdk_paths:
            frame = {"abs_path": path}
            result = self.apply_rules(frame)
            assert result["in_app"] is False

    # ------------------------------------------------------------------
    # Flutter framework (compiled to JS)
    # ------------------------------------------------------------------

    def test_flutter_packages_not_in_app(self) -> None:
        """Flutter framework modules compiled to JS (dart2js) are out-of-app."""
        frame = {"module": "packages/flutter/src/widgets/framework.dart"}
        result = self.apply_rules(frame)
        assert result["in_app"] is False

        # Another example module
        frame = {"module": "packages/flutter/src/widgets/container.dart"}
        result = self.apply_rules(frame)
        assert result["in_app"] is False

    # ------------------------------------------------------------------
    # pub-cache packages (Flutter web / dart2js source maps)
    # ------------------------------------------------------------------

    def test_pub_cache_not_in_app(self) -> None:
        """Third-party packages coming from the pub-cache are out-of-app on JS.

        Flutter web (dart2js) source maps emit relative `.pub-cache` paths. The
        SDK currently marks those frames in-app; the enhancer must override.
        """
        frame = {
            "abs_path": (
                "../../../../../../.pub-cache/hosted/pub.dev/"
                "desktop_drop-0.5.0/lib/desktop_drop_web.dart"
            ),
            "function": "DesktopDropWeb._registerEvents.<anonymous function>.<anonymous function>",
            "lineno": 92,
            "in_app": True,
        }
        result = self.apply_rules(frame)
        assert result["in_app"] is False

        frame = {
            "abs_path": (
                "../../../../../../.pub-cache/hosted/pub.dev/"
                "desktop_drop-0.5.0/lib/desktop_drop_web.dart"
            ),
            "function": "DesktopDropWeb._registerEvents.<anonymous function>",
            "lineno": 90,
            "in_app": True,
        }
        result = self.apply_rules(frame)
        assert result["in_app"] is False

        frame = {
            "abs_path": "/Users/dev/.pub-cache/hosted/pub.dev/http-0.13.5/lib/http.dart",
            "in_app": True,
        }
        result = self.apply_rules(frame)
        assert result["in_app"] is False

        frame = {
            "abs_path": "/home/user/.pub-cache/git/some_package-abc123/lib/main.dart",
        }
        result = self.apply_rules(frame)
        assert result["in_app"] is False

    def test_user_javascript_frames_stay_in_app(self) -> None:
        """App frames that are not from pub-cache must remain in-app."""
        frame = {"abs_path": "/main.dart.js", "in_app": True}
        result = self.apply_rules(frame)
        assert result["in_app"] is True

        frame = {"abs_path": "packages/myapp/lib/main.dart", "in_app": True}
        result = self.apply_rules(frame)
        assert result["in_app"] is True

    # ------------------------------------------------------------------
    # Ensure native-specific rules do not leak into JS
    # ------------------------------------------------------------------

    def test_android_app_rule_does_not_apply_on_javascript(self) -> None:
        """The APK rule is native-specific and must not affect JS frames."""
        frame = {
            "package": "/data/app/com.example.myapp-1/base.apk",
            "abs_path": "package:myapp/main.dart",
        }
        result = self.apply_rules(frame)
        # The JS family definitions have no such rule → in_app should be untouched
        assert result.get("in_app") is None, f"{frame['abs_path']} should be untouched"


def test_flutter_wasm_frames() -> None:
    # Browser events mix native Wasm frames with JavaScript glue.
    package = "https://example.com/web/main.dart.wasm"
    wasm = {"platform": "native", "package": package, "in_app": True}
    app = "file:///build/app/lib/main.dart"
    example = "file:///build/packages/flutter/example/lib/screens/errors_screen.dart"
    web = "file:///build/app/web/start.dart"
    frames: list[dict[str, Any]] = [
        {**wasm, "abs_path": app},
        {**wasm, "abs_path": example},
        {**wasm, "abs_path": web},
        {**wasm, "abs_path": "file:///sdk/packages/flutter/lib/src/material/ink_well.dart"},
        {**wasm, "abs_path": "file:///sdk/packages/flutter_web_plugins/lib/src/navigation.dart"},
        {**wasm, "abs_path": "file:///sdk/packages/flutter_localizations/lib/src/material.dart"},
        {**wasm, "abs_path": "file:///build/.pub-cache/hosted/pub.dev/foo-1.0.0/lib/foo.dart"},
        {**wasm, "abs_path": "org-dartlang-sdk:///dart-sdk/lib/async/zone.dart"},
        {**wasm, "abs_path": "org-dartlang-sdk:///lib/_engine/engine/pointer_binding.dart"},
        {**wasm, "abs_path": "file:///build/app/.dart_tool/flutter_build/hash/main.dart"},
        {**wasm, "abs_path": package},
        {"platform": "native", "abs_path": package, "in_app": True},
        {"abs_path": "https://example.com/web/main.dart.mjs", "in_app": True},
    ]

    enhancements = ENHANCEMENT_BASES["all-platforms:2026-01-20"]
    enhancements.apply_category_and_updated_in_app_to_frames(frames, "javascript", {})

    assert [frame["abs_path"] for frame in frames if frame["in_app"]] == [app, example, web]


def test_flutter_wasm_preserves_sdk_classification() -> None:
    wasm = {"platform": "native", "package": "https://example.com/main.dart.wasm"}
    app = "file:///build/app/lib/main.dart"
    generated = {"abs_path": "file:///build/app/.dart_tool/build.dart", "in_app": True}
    frames: list[dict[str, Any]] = [
        {**wasm, "abs_path": app, "in_app": False},
        {**wasm, "abs_path": app},
        {**generated, "platform": "javascript", "package": wasm["package"]},
        {**generated, "platform": "native", "package": "https://example.com/other.wasm"},
        {"platform": "native", "abs_path": "/sdk/packages/flutter/src/app.dart", "in_app": True},
    ]

    enhancements = ENHANCEMENT_BASES["all-platforms:2026-01-20"]
    enhancements.apply_category_and_updated_in_app_to_frames(frames, "javascript", {})

    assert [frame.get("in_app") for frame in frames] == [False, None, True, True, False]
