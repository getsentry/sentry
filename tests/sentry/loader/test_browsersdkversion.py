from collections.abc import Generator
from unittest import mock

import pytest
from django.test import override_settings
from packaging.version import Version

from sentry.loader.browsersdkversion import (
    BrowserSdkRelease,
    get_all_browser_sdk_version_versions,
    get_browser_sdk_release,
)
from sentry.testutils.cases import TestCase

MANIFEST = {
    "7": {"version": "7.120.4", "bundles": ["bundle.es5.min.js", "bundle.min.js"]},
    "8": {"version": "8.55.2", "bundles": ["bundle.min.js"]},
}


def test_get_all_browser_sdk_version_versions() -> None:
    assert "latest" in get_all_browser_sdk_version_versions()
    assert "4.x" in get_all_browser_sdk_version_versions()
    assert "11.x" in get_all_browser_sdk_version_versions()


class GetBrowserSdkReleaseTest(TestCase):
    @pytest.fixture(autouse=True)
    def _bundle_manifest(self) -> Generator[None]:
        with mock.patch(
            "sentry.loader.browsersdkversion._load_bundle_manifest", return_value=MANIFEST
        ):
            yield

    def _release_for(self, selected_version: str) -> BrowserSdkRelease | None:
        self.projectkey.data = {"browserSdkVersion": selected_version}
        return get_browser_sdk_release(self.projectkey)

    def test_newest_release_of_selected_major(self) -> None:
        assert self._release_for("8.x") == BrowserSdkRelease(
            Version("8.55.2"), frozenset({"bundle.min.js"})
        )

    def test_latest_stays_on_v7(self) -> None:
        assert self._release_for("latest") == BrowserSdkRelease(
            Version("7.120.4"), frozenset({"bundle.es5.min.js", "bundle.min.js"})
        )

    @override_settings(JS_SDK_LOADER_SDK_VERSION="4.1.0")
    def test_unknown_major_serves_configured_version(self) -> None:
        assert self._release_for("9.x") == BrowserSdkRelease(Version("4.1.0"))

    @override_settings(JS_SDK_LOADER_SDK_VERSION="")
    def test_unknown_major_without_configured_version(self) -> None:
        assert self._release_for("9.x") is None
