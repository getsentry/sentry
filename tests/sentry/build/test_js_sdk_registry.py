import io
from pathlib import Path
from unittest import mock

from sentry.build import _js_sdk_registry
from sentry.utils import json

_REGISTRY_URL = "https://release-registry.services.sentry.io/sdks/sentry.javascript.browser"

_RESPONSES: dict[str, object] = {
    f"{_REGISTRY_URL}/versions": {
        "latest": "11.26.0",
        "versions": ["4.6.6", "7.120.3", "7.120.4", "8.0.0-beta.1", "11.26.0", "11.27.0-alpha.0"],
    },
    # Some old releases have no file list at all.
    f"{_REGISTRY_URL}/4.6.6": {"version": "4.6.6"},
    f"{_REGISTRY_URL}/7.120.4": {
        "files": {
            "bundle.es5.min.js": {"checksums": {"sha384-base64": "es5hash"}},
            "bundle.es5.min.js.map": {"checksums": {"sha384-base64": "maphash"}},
            "bundle.js": {"checksums": {"sha384-base64": "unminifiedhash"}},
        }
    },
    f"{_REGISTRY_URL}/11.26.0": {
        "files": {
            "bundle.min.js": {"checksums": {"sha384-base64": "basehash"}},
            "bundle.tracing.replay.debug.min.js": {"checksums": {"sha384-base64": "fullhash"}},
            "bundle.feedback.min.js": {"checksums": {}},
        }
    },
}


def _urlopen(url: str) -> io.BytesIO:
    return io.BytesIO(json.dumps(_RESPONSES[url]).encode())


@mock.patch("sentry.build._js_sdk_registry.urlopen_with_retries", side_effect=_urlopen)
def test_download_writes_bundles_of_newest_version_per_major(
    urlopen: mock.MagicMock, tmp_path: Path
) -> None:
    _js_sdk_registry._download(str(tmp_path))

    assert (
        json.loads((tmp_path / "_registry.json").read_text())
        == _RESPONSES[f"{_REGISTRY_URL}/versions"]
    )
    assert json.loads((tmp_path / "_bundles.json").read_text()) == {
        "versions": {
            "7.120.4": {"bundle.es5.min.js": "es5hash"},
            "11.26.0": {
                "bundle.min.js": "basehash",
                "bundle.tracing.replay.debug.min.js": "fullhash",
            },
        }
    }
