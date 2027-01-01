from unittest import TestCase, mock

from packaging.version import Version

from sentry.loader.browsersdkversion import (
    get_all_browser_sdk_version_versions,
    get_available_bundles,
    match_selected_version_to_browser_sdk_version,
)

MOCK_MANIFEST = {
    "versions": {
        "4": {"version": "4.6.6", "bundles": {}},
        "7": {"version": "7.120.4", "bundles": {"bundle.es5.min.js": "es5hash"}},
        "10": {"version": "10.78.0", "bundles": {"bundle.min.js": "abc"}},
        "11": {"version": "11.26.0", "bundles": {"bundle.min.js": "def"}},
    }
}


class BrowserSdkVersionTestCase(TestCase):
    def test_get_all_browser_sdk_version_versions(self) -> None:
        assert "latest" in get_all_browser_sdk_version_versions()
        assert "4.x" in get_all_browser_sdk_version_versions()
        assert "11.x" in get_all_browser_sdk_version_versions()

    @mock.patch("sentry.loader.browsersdkversion.load_bundle_manifest", return_value=MOCK_MANIFEST)
    def test_match_selected_version(self, load_bundle_manifest: mock.MagicMock) -> None:
        assert str(match_selected_version_to_browser_sdk_version("4.x")) == "4.6.6"
        assert str(match_selected_version_to_browser_sdk_version("10.x")) == "10.78.0"
        assert str(match_selected_version_to_browser_sdk_version("11.x")) == "11.26.0"
        # v8 is the first major that doesn't support "latest"
        assert str(match_selected_version_to_browser_sdk_version("latest")) == "7.120.4"
        assert match_selected_version_to_browser_sdk_version("5.x") is None
        assert match_selected_version_to_browser_sdk_version("") is None

    @mock.patch("sentry.loader.browsersdkversion.load_bundle_manifest", return_value=None)
    def test_match_selected_version_without_manifest(
        self, load_bundle_manifest: mock.MagicMock
    ) -> None:
        assert match_selected_version_to_browser_sdk_version("10.x") is None
        assert match_selected_version_to_browser_sdk_version("latest") is None

    @mock.patch("sentry.loader.browsersdkversion.load_bundle_manifest", return_value=MOCK_MANIFEST)
    def test_get_available_bundles(self, load_bundle_manifest: mock.MagicMock) -> None:
        assert get_available_bundles(Version("10.78.0")) == {"bundle.min.js": "abc"}
        # Releases without bundles, and versions that aren't the newest of their major
        assert get_available_bundles(Version("4.6.6")) is None
        assert get_available_bundles(Version("10.70.0")) is None
        assert get_available_bundles(Version("9.47.2")) is None

    @mock.patch("sentry.loader.browsersdkversion.load_bundle_manifest", return_value=None)
    def test_get_available_bundles_without_manifest(
        self, load_bundle_manifest: mock.MagicMock
    ) -> None:
        assert get_available_bundles(Version("10.78.0")) is None
