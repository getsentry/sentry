import base64
import hashlib
import io
from pathlib import Path
from unittest import mock

from sentry.build import _js_sdk_registry
from sentry.utils import json

_REGISTRY_URL = "https://release-registry.services.sentry.io/sdks/sentry.javascript.browser"


def _sha384(content: bytes) -> str:
    return base64.b64encode(hashlib.sha384(content).digest()).decode()


_ES5_HASH = _sha384(b"es5")
_BASE_HASH = _sha384(b"base")
_FULL_HASH = _sha384(b"full")

_RESPONSES: dict[str, object] = {
    f"{_REGISTRY_URL}/versions": {
        "latest": "11.26.0",
        "versions": ["4.6.6", "7.120.3", "7.120.4", "8.0.0-beta.1", "11.26.0", "11.27.0-alpha.0"],
    },
    # Some old releases have no file list at all.
    f"{_REGISTRY_URL}/4.6.6": {"version": "4.6.6"},
    f"{_REGISTRY_URL}/7.120.4": {
        "files": {
            "bundle.es5.min.js": {"checksums": {"sha384-base64": _ES5_HASH}},
            "bundle.es5.min.js.map": {"checksums": {"sha384-base64": _sha384(b"map")}},
            "bundle.js": {"checksums": {"sha384-base64": _sha384(b"unminified")}},
        }
    },
    f"{_REGISTRY_URL}/11.26.0": {
        "files": {
            "bundle.min.js": {"checksums": {"sha384-base64": _BASE_HASH}},
            "bundle.tracing.replay.debug.min.js": {"checksums": {"sha384-base64": _FULL_HASH}},
            "bundle.feedback.min.js": {"checksums": {}},
            "bundle.replay.min.js": {"checksums": {"sha384-base64": "x';alert(1);'"}},
            "bundle.tracing.min.js": {"checksums": {"sha384-base64": _BASE_HASH[:-1]}},
        }
    },
}


def _urlopen(url: str) -> io.BytesIO:
    return io.BytesIO(json.dumps(_RESPONSES[url]).encode())


@mock.patch("sentry.build._js_sdk_registry.urlopen_with_retries", side_effect=_urlopen)
def test_download_writes_newest_release_per_major(urlopen: mock.MagicMock, tmp_path: Path) -> None:
    _js_sdk_registry._download(str(tmp_path))

    assert (
        json.loads((tmp_path / "_registry.json").read_text())
        == _RESPONSES[f"{_REGISTRY_URL}/versions"]
    )
    assert json.loads((tmp_path / "_bundles.json").read_text()) == {
        "versions": {
            "4": {"version": "4.6.6", "bundles": {}},
            "7": {"version": "7.120.4", "bundles": {"bundle.es5.min.js": _ES5_HASH}},
            "11": {
                "version": "11.26.0",
                "bundles": {
                    "bundle.min.js": _BASE_HASH,
                    "bundle.tracing.replay.debug.min.js": _FULL_HASH,
                },
            },
        }
    }


def test_newest_version_per_major_only_counts_stable_releases() -> None:
    assert _js_sdk_registry._newest_version_per_major(
        [
            # Prereleases newer than the newest stable release
            "10.9.0",
            "10.10.0-alpha.0",
            "10.10.0-beta.1",
            "10.10.0-rc.2",
            # Compared as numbers, not strings
            "10.10.0",
            "10.9.1",
            # A major with only prereleases
            "12.0.0-alpha.0",
            # Not full x.y.z versions
            "11",
            "11.1",
            "v11.2.0",
            "11.3.0+build.1",
            "11.4.0.0",
            "11.5.0\n",
            "latest",
            "",
            None,
            11,
            "11.0.0",
        ]
    ) == ["10.10.0", "11.0.0"]

    assert _js_sdk_registry._newest_version_per_major(None) == []
