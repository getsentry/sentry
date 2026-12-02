#!/usr/bin/env python3
"""Write a PR's changed files and previous filenames to $GITHUB_OUTPUT.

Lists the files of pull request PR_NUMBER in GITHUB_REPOSITORY through the
GitHub API with GH_TOKEN, and appends two outputs:
  files=<space-separated filenames>
  previous-filenames=<space-separated old names for renamed files>

Both lists are empty, which consumers treat as "run the full suite", when the
PR is too large to select tests from: the API stops listing files at 3000, and
a long list can't be passed on as a single env var or workflow dispatch input.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from typing import Any

# The pulls/files API returns at most this many files, so the list may be incomplete.
MAX_API_FILES = 3000
# GitHub's workflow_dispatch inputs limit, well below Linux's 128 KiB limit on one env var.
MAX_LIST_LENGTH = 65_535
PER_PAGE = 100

REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def list_pr_files(api_url: str, repository: str, pr_number: int, token: str) -> list[Any]:
    files: list[Any] = []
    page = 1
    while True:
        request = urllib.request.Request(
            f"{api_url}/repos/{repository}/pulls/{pr_number}/files?per_page={PER_PAGE}&page={page}",
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            batch = json.load(response)
        files.extend(batch)
        if len(batch) < PER_PAGE:
            return files
        page += 1


def changed_files_outputs(files: list[Any]) -> dict[str, str]:
    changed = [f["filename"] for f in files]
    previous = [
        f["previous_filename"]
        for f in files
        if f.get("status") == "renamed" and f.get("previous_filename")
    ]

    changed_str = " ".join(changed)
    previous_str = " ".join(previous)
    if len(files) >= MAX_API_FILES or len(changed_str) + len(previous_str) > MAX_LIST_LENGTH:
        print(
            f"{len(files)} changed files is too many to select tests from; running the full suite",
            file=sys.stderr,
        )
        changed_str = previous_str = ""

    return {"files": changed_str, "previous-filenames": previous_str}


def main() -> None:
    repository = os.environ["GITHUB_REPOSITORY"]
    if not REPOSITORY_RE.match(repository):
        raise SystemExit(f"GITHUB_REPOSITORY is not owner/name: {repository!r}")
    pr_number = os.environ["PR_NUMBER"]
    if not pr_number.isdigit():
        raise SystemExit(f"PR_NUMBER is not a number: {pr_number!r}")

    files = list_pr_files(
        os.environ["GITHUB_API_URL"], repository, int(pr_number), os.environ["GH_TOKEN"]
    )
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        for name, value in changed_files_outputs(files).items():
            output.write(f"{name}={value}\n")


if __name__ == "__main__":
    main()
