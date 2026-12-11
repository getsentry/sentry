import io
from pathlib import Path
from unittest import mock

from sentry.build._js_sdk_registry import _REGISTRY_URL, _download, _newest_release_per_major
from sentry.utils import json


def test_newest_release_per_major() -> None:
    versions = ["7.100.0", "8.9.0", "8.10.0", "8.1.0", "8", "8.11.0-alpha.0", "latest"]

    assert _newest_release_per_major(versions) == {"7": "7.100.0", "8": "8.10.0"}


def test_download_writes_bundles_of_newest_releases(tmp_path: Path) -> None:
    registry = {
        f"{_REGISTRY_URL}/versions": {"versions": ["4.6.6", "8.0.0", "8.55.2"]},
        f"{_REGISTRY_URL}/4.6.6": {"version": "4.6.6"},
        f"{_REGISTRY_URL}/8.55.2": {
            "files": {
                "bundle.tracing.min.js": {},
                "bundle.min.js": {},
                "bundle.js": {},
                "replay.min.js": {},
            }
        },
    }

    with mock.patch(
        "sentry.build._js_sdk_registry.urlopen_with_retries",
        side_effect=lambda url: io.BytesIO(json.dumps(registry[url]).encode()),
    ):
        _download(str(tmp_path))

    assert json.loads((tmp_path / "_bundles.json").read_text()) == {
        "4": {"version": "4.6.6", "bundles": []},
        "8": {"version": "8.55.2", "bundles": ["bundle.min.js", "bundle.tracing.min.js"]},
    }
    assert json.loads((tmp_path / "_registry.json").read_text()) == {
        "versions": ["4.6.6", "8.0.0", "8.55.2"]
    }
