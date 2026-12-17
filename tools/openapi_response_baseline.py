"""Records the undocumented responses a test run found in exceptions.json.

Run the tests with SENTRY_OPENAPI_RESPONSE_CHECK=report first. Each pytest process writes a
report, and this merges them. Only the S036 and S037 entries of endpoint methods the run's tests
called are replaced, so running one test file updates that file's endpoints and leaves the rest
alone, including every other rule's entries. A replaced entry keeps its reviewed status, reason and
first_seen.
"""

from __future__ import annotations

import argparse
import json  # noqa: S003 - tools run without the sentry package
import sys
from datetime import date
from pathlib import Path
from typing import Any

from tools.api_guidelines.entries import (
    EXCEPTIONS_PATH,
    describe_entry,
    diff_entries,
    entry_signature,
    merge_entries,
)
from tools.api_guidelines.rules import OPENAPI_RESPONSE_RULES
from tools.flake8_plugin import PublishStatus

REPO_ROOT = Path(__file__).resolve().parents[1]
# src/sentry/testutils/pytest/openapi_responses.py writes the reports and reads the baseline
REPORT_DIR = REPO_ROOT / ".artifacts/openapi-response-check"
BASELINE_PATH = REPO_ROOT / EXCEPTIONS_PATH


def merge(
    reports: list[dict[str, Any]], old_entries: list[dict[str, object]], today: str
) -> list[dict[str, object]]:
    """The exceptions.json entries after a test run
    `reports` the report-*.json files of the run
    `old_entries` every entry in exceptions.json
    `today` the first_seen of a new entry
    Returns every entry, sorted the way exceptions.json is. The S036 and S037 entries of the
    endpoint methods the run called are replaced by its findings, and the rest are kept as is
    """
    exercised: set[tuple[object, object]] = set()
    for report in reports:
        for path, scope in report["exercised"]:
            exercised.add((path, scope))

    kept_entries: list[dict[str, object]] = []
    for entry in old_entries:
        if entry["rule"] in OPENAPI_RESPONSE_RULES and (entry["path"], entry["scope"]) in exercised:
            continue
        kept_entries.append(entry)

    # several workers can get the same undocumented response, so one entry per signature
    new_by_signature: dict[tuple[object, object, object, object], dict[str, object]] = {}
    for report in reports:
        for finding in report["findings"]:
            signature = entry_signature(finding)
            if signature in new_by_signature:
                continue
            new_by_signature[signature] = {
                "rule": finding["rule"],
                "path": finding["path"],
                "scope": finding["scope"],
                "key": finding["key"],
                # one undocumented response of one endpoint method, however many tests got it
                "count": 1,
                "owner": finding["owner"],
                # raises on a value ApiPublishStatus doesn't have, so it can't reach the file
                "publish_status": PublishStatus(finding["publish_status"]),
                "status": "debt-breaking",
                # merge_entries decides the reason, this only keeps the key in its place
                "reason": "new since the baseline",
                "first_seen": today,
            }

    return merge_entries(
        new_entries=list(new_by_signature.values()),
        old_entries=old_entries,
        kept_entries=kept_entries,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "reports", nargs="*", type=Path, help=f"report files (default: {REPORT_DIR}/report-*.json)"
    )
    parser.add_argument("--output", type=Path, default=BASELINE_PATH)
    parser.add_argument("--date", default=date.today().isoformat())
    args = parser.parse_args(argv)

    paths: list[Path] = args.reports or sorted(REPORT_DIR.glob("report-*.json"))
    if not paths:
        print(
            "No reports. Run the tests with SENTRY_OPENAPI_RESPONSE_CHECK=report first.",
            file=sys.stderr,
        )
        return 1
    if not args.output.exists():
        print(f"{args.output} not found. Run `make api-baseline` first.", file=sys.stderr)
        return 1

    reports: list[dict[str, Any]] = []
    for path in paths:
        reports.append(json.loads(path.read_text()))

    data = json.loads(args.output.read_text())
    old_entries: list[dict[str, object]] = data["entries"]
    entries = merge(reports, old_entries, args.date)
    # generated and commit say what the last flake8 scan saw, so only the entries change
    data["entries"] = entries
    args.output.write_text(json.dumps(data, indent=2) + "\n")

    added, removed, _changed = diff_entries(old_entries=old_entries, new_entries=entries)
    print(f"{args.output} has {len(entries)} entries: {len(added)} new, {len(removed)} fixed")
    for entry in added:
        print(f"    new    {describe_entry(entry)}")
    for entry in removed:
        print(f"    fixed  {describe_entry(entry)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
