from __future__ import annotations

import argparse
import json
import os.path
import re

from sentry.build._download import urlopen_with_retries

_HERE = os.path.dirname(os.path.abspath(__file__))
_TARGET = os.path.join(_HERE, "..", "loader")

_REGISTRY_URL = "https://release-registry.services.sentry.io/sdks/sentry.javascript.browser"
_STABLE_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_BUNDLE_RE = re.compile(r"^bundle(\.[a-z0-9]+)*\.min\.js$")


def _newest_version_per_major(versions: object) -> list[str]:
    # The loader always serves the newest release of the selected major, so those are the
    # only versions whose bundles it needs to know. This runs without the sentry
    # dependencies installed, so it can't use `sentry.loader.browsersdkversion`.
    newest: dict[int, tuple[int, ...]] = {}
    if isinstance(versions, list):
        for version in versions:
            if not isinstance(version, str) or not _STABLE_VERSION_RE.match(version):
                continue
            release = tuple(int(part) for part in version.split("."))
            if release > newest.get(release[0], ()):
                newest[release[0]] = release
    return [".".join(map(str, newest[major])) for major in sorted(newest)]


def _bundle_hashes(files: object) -> dict[str, str]:
    hashes: dict[str, str] = {}
    if isinstance(files, dict):
        for name, info in files.items():
            if not isinstance(name, str) or not _BUNDLE_RE.match(name):
                continue
            checksums = info.get("checksums") if isinstance(info, dict) else None
            sha384 = checksums.get("sha384-base64") if isinstance(checksums, dict) else None
            if isinstance(sha384, str):
                hashes[name] = sha384
    return hashes


def _download(dest: str) -> None:
    resp = urlopen_with_retries(f"{_REGISTRY_URL}/versions")
    data = json.load(resp)
    with open(os.path.join(dest, "_registry.json"), "w", encoding="UTF-8") as f:
        json.dump(data, f, indent=2)

    bundles: dict[str, dict[str, str]] = {}
    for version in _newest_version_per_major(data.get("versions")):
        release = json.load(urlopen_with_retries(f"{_REGISTRY_URL}/{version}"))
        hashes = _bundle_hashes(release.get("files"))
        if hashes:
            bundles[version] = hashes
    with open(os.path.join(dest, "_bundles.json"), "w", encoding="UTF-8") as f:
        json.dump({"versions": bundles}, f, indent=2, sort_keys=True)


def main() -> int:  # convenience to debug with `python -m ...`
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", default=_TARGET)
    args = parser.parse_args()

    _download(args.dest)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
