from __future__ import annotations

import argparse
import json
import os.path
import re

from sentry.build._download import urlopen_with_retries

_HERE = os.path.dirname(os.path.abspath(__file__))
_TARGET = os.path.join(_HERE, "..", "loader")

_REGISTRY_URL = "https://release-registry.services.sentry.io/sdks/sentry.javascript.browser"
_STABLE_VERSION_RE = re.compile(r"\d+\.\d+\.\d+")


def _newest_release_per_major(versions: list[str]) -> dict[str, str]:
    """Maps each SDK major to its newest stable release, the one the JS loader serves"""
    stable = [version for version in versions if _STABLE_VERSION_RE.fullmatch(version)]
    stable.sort(key=lambda version: [int(part) for part in version.split(".")])
    return {version.split(".")[0]: version for version in stable}


def _download(dest: str) -> None:
    data = json.load(urlopen_with_retries(f"{_REGISTRY_URL}/versions"))
    # Nothing reads this file anymore, but the self-hosted and getsentry images check for it.
    with open(os.path.join(dest, "_registry.json"), "w", encoding="UTF-8") as f:
        json.dump(data, f, indent=2)

    releases = {}
    for major, version in _newest_release_per_major(data["versions"]).items():
        # Old releases, such as 4.6.6, have no file list in the registry.
        files = json.load(urlopen_with_retries(f"{_REGISTRY_URL}/{version}")).get("files", {})
        releases[major] = {
            "version": version,
            "bundles": sorted(
                name for name in files if name.startswith("bundle") and name.endswith(".min.js")
            ),
        }
    with open(os.path.join(dest, "_bundles.json"), "w", encoding="UTF-8") as f:
        json.dump(releases, f, indent=2)


def main() -> int:  # convenience to debug with `python -m ...`
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", default=_TARGET)
    args = parser.parse_args()

    _download(args.dest)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
