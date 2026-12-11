from unittest import TestCase, mock

from packaging.version import Version

from sentry.loader.browsersdkversion import (
    get_all_browser_sdk_version_versions,
    get_available_bundles,
    get_highest_browser_sdk_version,
    match_selected_version_to_browser_sdk_version,
)

MOCK_VERSIONS = [
    "4.0.0-rc.1",
    "4.6.4",
    "4.7.4-beta1",
    "5.0.0",
    "5.0.1",
    "5.0.2-beta1",
    "5.1.1",
    "5.10.1",
    "7.120.4",
    "8.0.1-beta2",
    "8.1.1",
    "10.2.3",
    "11.0.0",
    "11.1.0",
    "11.2.0-beta.0",
]


class BrowserSdkVersionTestCase(TestCase):
    def test_get_all_browser_sdk_version_versions(self) -> None:
        assert "latest" in get_all_browser_sdk_version_versions()
        assert "4.x" in get_all_browser_sdk_version_versions()
        assert "11.x" in get_all_browser_sdk_version_versions()

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file", return_value=MOCK_VERSIONS
    )
    def test_get_highest_browser_sdk_version_from_versions(
        self, load_version_from_file: mock.MagicMock
    ) -> None:
        assert str(get_highest_browser_sdk_version(load_version_from_file())) == "11.1.0"

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file", return_value=MOCK_VERSIONS
    )
    def test_get_highest_selected_version(self, load_version_from_file: mock.MagicMock) -> None:
        assert str(match_selected_version_to_browser_sdk_version("4.x")) == "4.6.4"
        assert str(match_selected_version_to_browser_sdk_version("5.x")) == "5.10.1"
        assert str(match_selected_version_to_browser_sdk_version("10.x")) == "10.2.3"
        assert str(match_selected_version_to_browser_sdk_version("11.x")) == "11.1.0"
        assert (
            str(match_selected_version_to_browser_sdk_version("latest")) == "7.120.4"
        )  # Should not select version 8, since v8 is the first version that doesn't support latest

    @mock.patch(
        "sentry.loader.browsersdkversion.load_version_from_file",
        return_value=["7.1.0", "7.2.0-beta.1", "v7.3.0", "not-a-version", "", "12.0.0-alpha.0"],
    )
    def test_get_highest_selected_version_ignores_unusual_versions(
        self, load_version_from_file: mock.MagicMock
    ) -> None:
        assert str(match_selected_version_to_browser_sdk_version("latest")) == "7.1.0"
        assert str(match_selected_version_to_browser_sdk_version("7.x")) == "7.1.0"
        assert match_selected_version_to_browser_sdk_version("12.x") is None

    @mock.patch("sentry.loader.browsersdkversion.load_version_from_file", return_value=[])
    def test_get_highest_selected_version_no_version(
        self, load_version_from_file: mock.MagicMock
    ) -> None:
        assert match_selected_version_to_browser_sdk_version("4.x") is None
        assert match_selected_version_to_browser_sdk_version("5.x") is None
        assert match_selected_version_to_browser_sdk_version("latest") is None

    @mock.patch(
        "sentry.loader.browsersdkversion.load_bundle_manifest",
        return_value={"versions": {"10.78.0": {"bundle.min.js": "abc"}, "4.6.6": {}}},
    )
    def test_get_available_bundles(self, load_bundle_manifest: mock.MagicMock) -> None:
        assert get_available_bundles(Version("10.78.0")) == {"bundle.min.js": "abc"}
        assert get_available_bundles(Version("4.6.6")) is None
        assert get_available_bundles(Version("9.47.2")) is None

    @mock.patch("sentry.loader.browsersdkversion.load_bundle_manifest", return_value=None)
    def test_get_available_bundles_without_manifest(
        self, load_bundle_manifest: mock.MagicMock
    ) -> None:
        assert get_available_bundles(Version("10.78.0")) is None
