from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path

from tools.api_guidelines import openapi_response
from tools.api_guidelines.baseline import (
    ApiEnforcementBaselineCoverage,
    ApiEnforcementFileCoverage,
    build_baseline_entries,
    merge_covered_entries,
)
from tools.api_guidelines.check_new import Flake8ApiEnforcementTool
from tools.api_guidelines.entries import EXCEPTIONS_PATH, describe_entry, diff_entries
from tools.api_guidelines.rules import FLAKE8_BASELINED_RULES

OWNER_MAP_PATH = Path(".artifacts/api-endpoint-owners.json")
_REPO_ROOT = Path(__file__).resolve().parents[2]


def write_exceptions(
    entries: list[dict[str, object]], dest_file: Path, generated: str, commit: str | None = None
) -> None:
    """Writes entries to the exceptions.json file.
    `entries` a list of already generated entries to go into the exceptions.json baseline
    `dest_file` the path of the file to write to, i.e api_exceptions/exceptions.json. Its folder is created if it doesn't exist and an existing file is replaced
    `generated` the date of this run, written at the top so the report card can say what the file is as of
    `commit` the commit of the last full scan, so you can tell what code the file reflects. A
    `--files` run keeps the previous value since most entries weren't rescanned
    Returns nothing since it only writes the file

    Note: we need dest_file as a param, even though every time this is called `dest_file` is almost always exceptions.json just for handling test cases since we don't want to override exceptions.json for testing
    """

    data = {"version": 1, "generated": generated, "commit": commit, "entries": entries}

    # create the output's folder if needed then write the file (create it or replace it)
    dest_file.parent.mkdir(parents=True, exist_ok=True)
    dest_file.write_text(json.dumps(data, indent=2) + "\n")


def _possible_moves(
    removed: list[dict[str, object]], added: list[dict[str, object]]
) -> list[tuple[dict[str, object], dict[str, object]]]:
    """Finds entries that look like they moved to another file, i.e because the file was renamed
    `removed` the entries a run removed
    `added` the entries a run added
    Returns (removed, added) pairs with the same rule, scope and key in different files. A moved
    entry starts over with the defaults, so its old status and reason need copying by hand
    """
    # {(rule, scope, key) -> [added entries]}
    added_by_finding: dict[tuple[object, object, object], list[dict[str, object]]] = {}
    for entry in added:
        added_by_finding.setdefault((entry["rule"], entry["scope"], entry["key"]), []).append(entry)

    moves: list[tuple[dict[str, object], dict[str, object]]] = []
    for old in removed:
        for new in added_by_finding.get((old["rule"], old["scope"], old["key"]), []):
            moves.append((old, new))
    return moves


def _rescan_path(path: str, root: Path) -> str | None:
    """A `--files` path as a repo-relative path in `root`
    `path` the path as given, i.e "src/sentry/a.py", "./src/sentry/a.py" or an absolute path inside `root`
    `root` the checkout being scanned
    Returns the path like "src/sentry/a.py", or None when it isn't a Python file under root/src
    """
    path = path.replace("\\", "/")
    if path.startswith("/"):
        try:
            path = Path(path).resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return None

    path = path.removeprefix("./")
    if not (path.startswith("src/") and path.endswith(".py")):
        return None
    return path


def _head_commit(root: Path) -> str | None:
    """The commit checked out in `root`. Local changes that aren't committed aren't part of it
    `root` the checkout that was scanned
    Returns None when `root` isn't the top of a git checkout, i.e a plain copy that sits inside
    another repo, where git would answer with the outer repo's HEAD
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel", "HEAD"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return None
    if result.returncode != 0:
        return None
    toplevel, commit = result.stdout.splitlines()
    if Path(toplevel).resolve() != root.resolve():
        return None
    return commit


def main(argv: list[str] | None = None) -> int:
    """Generates the exceptions.json baseline from every existing API violation.
    `argv` the CLI arguments. None means use the real ones (tests pass their own list)
    Returns 0 when the file was written and 1 when it stopped early
    """

    # parse and read the arguments
    parser = argparse.ArgumentParser(description="Generate the API exceptions baseline once.")
    parser.add_argument("--owner-map", type=Path, default=_REPO_ROOT / OWNER_MAP_PATH)
    parser.add_argument("--output", type=Path, default=_REPO_ROOT / EXCEPTIONS_PATH)
    parser.add_argument("--date", type=str, default=date.today().isoformat())
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--files", nargs="+", help="only rescan these files and merge them into the existing file"
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="rescan every file and record the response check reports, if any, merging into the existing file and keeping each entry's status, reason and first_seen",
    )
    parser.add_argument(
        "--commit",
        help="the commit to record in the file. Defaults to the scanned checkout's HEAD, or the existing file's commit with --files",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=_REPO_ROOT,
        help="the checkout to scan, i.e an older commit's worktree. The rules, owner map and output still come from this checkout",
    )
    args = parser.parse_args(argv)

    if not args.owner_map.exists():
        print(
            f"{args.owner_map} not found. Run `make api-owner-map` first (needs Redis: `devservices up`).",
            file=sys.stderr,
        )
        return 1

    if args.update and (args.files or args.force):
        print("--update can't be combined with --files or --force.", file=sys.stderr)
        return 1

    # --files and --update both merge into the existing file instead of replacing it
    merging = bool(args.files) or args.update

    if merging:
        if not args.output.exists():
            print(
                f"{args.output} not found. Run without --files or --update first to generate it.",
                file=sys.stderr,
            )
            return 1
    elif args.output.exists() and not args.force:
        print(
            f"{args.output} already exists. Pass --force to replace it (this resets every reviewed status and reason).",
            file=sys.stderr,
        )
        return 1

    if not (args.root / "src").is_dir():
        print(
            f"{args.root} has no src folder. Pass the top folder of a sentry checkout.",
            file=sys.stderr,
        )
        return 1

    owner_map: dict[str, dict[str, str]] = json.loads(args.owner_map.read_text())

    rescan_paths: list[str] | None = None
    old_entries: list[dict[str, object]] = []

    # {path of a file that's gone but wasn't in --files -> how many entries it had}
    unlisted_gone: Counter[str] = Counter()

    old_commit: str | None = None
    flake8_old_entries: list[dict[str, object]] = []
    if merging:
        old_data = json.loads(args.output.read_text())
        old_entries = old_data["entries"]
        old_commit = old_data.get("commit")
        # only these can be rescanned. The merge keeps other sources' entries, i.e the response
        # check's, since the scan can't see them
        for entry in old_entries:
            if entry["rule"] in FLAKE8_BASELINED_RULES:
                flake8_old_entries.append(entry)

    if args.files:
        paths_with_entries: set[object] = set()
        for entry in flake8_old_entries:
            paths_with_entries.add(entry["path"])

        rescan_paths = []
        for given in args.files:
            path = _rescan_path(given, args.root)
            if path is None:
                print(f"Skipped {given}: not a .py file under {args.root}/src", file=sys.stderr)
            # a missing file with entries was deleted so rescanning it removes them. Without
            # entries there's nothing to remove and it's often a typo like exampel.py
            elif not (args.root / path).exists() and path not in paths_with_entries:
                print(
                    f"Skipped {given}: it's not in {args.root} and has no entries (a typo, or a deleted file with no findings)",
                    file=sys.stderr,
                )
            # skip repeats too i.e file.py and ./file.py, so the "Rescanned N files" count is right
            elif path not in rescan_paths:
                rescan_paths.append(path)

        if not rescan_paths:
            print(
                "None of the --files paths can be rescanned. Nothing was changed.", file=sys.stderr
            )
            return 1

        for entry in flake8_old_entries:
            if entry["path"] in rescan_paths:
                continue
            # a file that's gone has no findings left, i.e it was renamed and only its new path was
            # listed. Keeping its entries would leave them next to the new ones. It has to be gone
            # from this checkout too: an older --root may not have a file that exists here yet
            path = str(entry["path"])
            if not (args.root / path).exists() and not (_REPO_ROOT / path).exists():
                unlisted_gone[path] += 1

    scan_paths = tuple(rescan_paths) if rescan_paths is not None else None
    repo = Flake8ApiEnforcementTool.for_repo(
        root=args.root, paths=scan_paths, owner_map=owner_map
    ).repo_findings()
    entries = build_baseline_entries(repo.findings, today=args.date)

    # every finding should land in exactly one entry so stop before writing a wrong file
    counted = 0
    for entry in entries:
        count = entry["count"]
        assert isinstance(count, int)
        counted += count

    if counted != len(repo.findings):
        print(
            f"bug: entries count {counted} findings but the scan found {len(repo.findings)}",
            file=sys.stderr,
        )
        return 1

    if merging:
        coverage = repo.coverage
        # the tool can't scan a file that's gone, so it can't cover it. Covering it here drops its
        # entries
        if isinstance(coverage, ApiEnforcementFileCoverage) and coverage.paths is not None:
            coverage = replace(coverage, paths=coverage.paths | frozenset(unlisted_gone))
        coverages: list[ApiEnforcementBaselineCoverage] = [coverage]

        # the response check covers the endpoint methods its test run called rather than files,
        # so only a full update records its reports
        if args.update:
            report_dir = _REPO_ROOT / openapi_response.REPORT_DIR
            try:
                reports = openapi_response.read_reports(report_dir)
            except openapi_response.OpenApiResponseCheckFailed as error:
                # the flake8 rescan doesn't depend on the reports, so it still goes in
                print(f"::notice::{error}. Only the flake8 rules were recorded")
                reports = {}
            except ValueError as error:
                print(error, file=sys.stderr)
                return 1
            if reports:
                # a report left from an earlier test run would be recorded too, so say which ones
                print(f"Recording {len(reports)} response check reports from {report_dir}:")
                for report_path in reports:
                    print(f"    {report_path.relative_to(report_dir)}")
                responses = openapi_response.OpenApiResponseApiEnforcementTool.for_repo(
                    tuple(reports.values())
                ).repo_findings()
                entries += build_baseline_entries(responses.findings, today=args.date)
                coverages.append(responses.coverage)

        entries = merge_covered_entries(
            new_entries=entries, old_entries=old_entries, coverages=coverages
        )

    if args.commit:
        commit: str | None = args.commit
    # only the listed files were scanned now, so the rest still reflects the last full scan
    elif args.files:
        commit = old_commit
    else:
        commit = _head_commit(args.root)
    write_exceptions(entries, dest_file=args.output, generated=args.date, commit=commit)

    if merging:
        added, removed, changed = diff_entries(old_entries=old_entries, new_entries=entries)
        rescanned = f"{len(rescan_paths)} files" if rescan_paths is not None else "every file"
        print(
            f"Rescanned {rescanned} ({len(repo.findings)} findings). {args.output} now has {len(entries)} entries"
        )
        print(f"    {len(added)} new, {len(removed)} fixed, {len(changed)} with a changed count")
        for entry in added:
            print(f"    new    {describe_entry(entry)}")
        for entry in removed:
            print(f"    fixed  {describe_entry(entry)}")
        for old, new in changed:
            print(f"    count  {describe_entry(new)}: {old['count']} -> {new['count']}")
        moved_from: set[object] = set()
        for old, new in _possible_moves(removed, added):
            moved_from.add(old["path"])
            print(
                f"Possibly moved: {describe_entry(old)} -> {new['path']}. Its status and reason were not "
                "carried over, so copy them by hand if they were reviewed.",
                file=sys.stderr,
            )
        # a renamed file whose new path wasn't listed: its findings show up as new on the next run
        for path in sorted(unlisted_gone):
            if path not in moved_from:
                print(
                    f"Removed {unlisted_gone[path]} entries for {path}: the file is gone and it "
                    "wasn't in --files. If it was renamed, rescan its new path too.",
                    file=sys.stderr,
                )
    else:
        print(f"Wrote {len(entries)} entries ({len(repo.findings)} findings) to {args.output}")

    # the per-owner totals cover the whole file so with `--files` they include the entries that weren't rescanned
    findings_per_owner: Counter[str] = Counter()
    entries_per_owner: Counter[str] = Counter()
    for entry in entries:
        count = entry["count"]
        assert isinstance(count, int)
        owner = str(entry["owner"])
        findings_per_owner[owner] += count
        entries_per_owner[owner] += 1

    # unowned much higher than the last run means the owner map is stale (re-run make api-owner-map)
    print(f"    {'owner':35}{'findings':>9}{'entries':>9}")
    for owner, findings in findings_per_owner.most_common():
        print(f"    {owner:35}{findings:>9}{entries_per_owner[owner]:>9}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
