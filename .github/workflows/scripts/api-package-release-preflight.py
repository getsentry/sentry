#!/usr/bin/env python3
"""Decide whether openapi.yml releases @sentry/api, and with which bump.

HEAD is a master commit whose spec files are in SPEC_DIR. To release, writes
`version=<bump>` for craft to GITHUB_OUTPUT. To skip, writes nothing.

Craft's skip_if_pending handles a release that is still pending and a version
that is already tagged. This script only picks the bump: it compares the spec
files with the ones attached to the last release.

Environment:
  SPEC_DIR           The package's spec/ files built from HEAD.
  GH_TOKEN           A token that can read this repository's releases.
  GITHUB_REPOSITORY  Set by GitHub Actions.
  GITHUB_OUTPUT      Set by GitHub Actions.
"""

from __future__ import annotations

import filecmp
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PACKAGE_DIR = "static/packages/api"
TAG_PREFIX = "api@"
SPEC_FILE = "openapi-derefed.json"
RPC_FILE = "rpc_method_schema.json"


class Skip(Exception):
    pass


def git(*args: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, timeout=timeout, check=False
    )


def output(*args: str, timeout: int = 60) -> str:
    return subprocess.run(
        args, capture_output=True, text=True, timeout=timeout, check=True
    ).stdout.strip()


def choose_bump(
    *, spec_changed: bool, package_changed: bool, rpc_changed: bool, breaking: str
) -> str:
    """Spec updates are minor releases, as they were in sentry-api-schema,
    unless a breaking change since the last release makes them a major: a minor
    must not remove exports. Package changes take craft's bump from their
    commits. RPC schema changes alone are patches."""
    if spec_changed:
        return "major" if breaking else "minor"
    if package_changed:
        return "auto"
    if rpc_changed:
        return "patch"
    raise Skip("Nothing changed since the last release.")


def last_release() -> str:
    # The checkout's tags can predate a release that finished while this run
    # waited, and Craft bumps from the latest tag.
    output("git", "fetch", "--quiet", "--force", "--tags", "origin", timeout=120)

    described = git("describe", "--tags", "--abbrev=0", "--match", f"{TAG_PREFIX}*")
    if described.returncode != 0:
        raise Skip(f"No {TAG_PREFIX} release yet. Cut the first one with the Release workflow.")
    base = described.stdout.strip()

    # A newer tag outside HEAD's history means HEAD predates that release, so
    # comparing with the older one would release changes that already shipped.
    # The suffix setting sorts a prerelease such as 2.6.0-rc.0 before 2.6.0.
    tags = output(
        "git",
        "-c",
        "versionsort.suffix=-",
        "tag",
        "--list",
        f"{TAG_PREFIX}*",
        "--sort=-version:refname",
    ).split()
    if tags and tags[0] != base:
        raise Skip(f"HEAD predates release {tags[0]}.")

    # A bump of a prerelease promotes it: minor turns 3.0.0-rc.0 into 3.0.0. So
    # while a prerelease is the latest, people cut the next release by hand.
    if "-" in base:
        raise Skip(
            f"The latest release, {base}, is a prerelease. Cut the next one with the Release workflow."
        )
    return base


def download_released_specs(base: str, repository: str, into: str) -> None:
    # Craft's github target attaches the spec files before it merges the
    # release branch. A release without them cannot be compared, and treating
    # every file as changed would cut a release for nothing.
    assets = json.loads(
        output("gh", "release", "view", base, "--repo", repository, "--json", "assets")
    )["assets"]
    if not any(asset["name"].endswith(".json") for asset in assets):
        print(f"::error::Release {base} has no spec files attached to compare with.")
        sys.exit(1)
    output(
        "gh",
        "release",
        "download",
        base,
        "--repo",
        repository,
        "--pattern",
        "*.json",
        "--dir",
        into,
        timeout=300,
    )


def changed(built: Path, released: Path) -> bool:
    if not (built.is_file() and released.is_file()):
        return True
    return not filecmp.cmp(built, released, shallow=False)


def package_changed(base: str) -> bool:
    diff = git("diff", "--quiet", base, "HEAD", "--", PACKAGE_DIR)
    if diff.returncode not in (0, 1):
        sys.exit(diff.returncode)
    return diff.returncode == 1


def main() -> int:
    spec_dir = Path(os.environ["SPEC_DIR"])
    if not (spec_dir / SPEC_FILE).is_file():
        print(f"::error::{spec_dir} has no {SPEC_FILE}.")
        return 1

    try:
        base = last_release()
        with tempfile.TemporaryDirectory() as released:
            download_released_specs(base, os.environ["GITHUB_REPOSITORY"], released)
            # The API ownership stats ship as a release asset too, but nothing
            # reads them on a schedule, so a change to them alone does not cut
            # a release.
            spec_changed = changed(spec_dir / SPEC_FILE, Path(released) / SPEC_FILE)
            rpc_changed = changed(spec_dir / RPC_FILE, Path(released) / RPC_FILE)

        breaking = ""
        if spec_changed:
            head = output("git", "rev-parse", "HEAD")
            breaking = output(
                "node", f"{PACKAGE_DIR}/test/consumers/pending-major.mjs", base, head, timeout=120
            )
            if breaking:
                print(f"::notice::Breaking changes since {base} make this a major.")
                print(breaking)

        bump = choose_bump(
            spec_changed=spec_changed,
            package_changed=package_changed(base),
            rpc_changed=rpc_changed,
            breaking=breaking,
        )
    except Skip as skip:
        print(f"::notice::{skip}")
        return 0

    print(f"::notice::Releasing a {bump} bump on {base}.")
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"version={bump}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
