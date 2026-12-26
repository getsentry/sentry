from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from tools.api_guidelines.api_enforcement_tool import ApiEnforcementTool
from tools.api_guidelines.baseline import (
    ApiEnforcementBaselineFinding,
    ApiEnforcementFileCoverage,
    ApiEnforcementRepoFindings,
)
from tools.api_guidelines.findings import (
    ApiEnforcementFinding,
    ApiEnforcementToolName,
    write_findings,
)
from tools.api_guidelines.owners import owner_for
from tools.api_guidelines.rules import FLAKE8_BASELINED_RULES, RULES, ApiRule
from tools.api_guidelines.scan import collect_findings
from tools.api_guidelines.signature import BaselineSignature, normalize_path
from tools.flake8_plugin import INPUT_CHECKED_STATUSES, ApiInputViolation, PublishStatus

_REPO_ROOT = Path(__file__).resolve().parents[2]
# .github/workflows/api-findings-comment.yml looks the rows up by this name
FINDINGS_PATH = Path(".artifacts/api-findings-flake8.json")

Finding = tuple[str, ApiInputViolation]


# a signature plus its endpoint's publish status, so find_new can tell which way a status flipped
Key = tuple[BaselineSignature, PublishStatus]


def changed_paths(raw: str | None) -> list[str]:
    """The changed files the API rules can check
    `raw` CHANGED_FILES, a JSON array of repo paths. Empty when the PR changed over 1000 files
    Returns the Python files under src/, sorted and without duplicates
    """
    if not raw:
        return []

    kept: set[str] = set()
    for path in json.loads(raw):
        if path.startswith("src/") and path.endswith(".py"):
            kept.add(path)
    return sorted(kept)


def _git(root: Path, *args: str) -> bytes:
    """Runs git in `root`, leaving its errors on stderr for the workflow log
    `root` the checkout
    `args` the git arguments
    Returns git's stdout
    """
    return subprocess.run(["git", *args], cwd=root, stdout=subprocess.PIPE, check=True).stdout


def write_base_files(root: Path, merge_base: str, paths: list[str], into: Path) -> list[str]:
    """Writes each changed file's version at the merge base under `into`
    `root` the checkout, which only has the PR's head commit until the merge base is fetched
    `merge_base` the commit the PR branched from
    `paths` repo paths of the changed files
    `into` the folder to write them to
    Returns the paths that exist at the merge base, since a file the PR added has no base version
    """
    _git(root, "fetch", "--no-tags", "--depth=1", "origin", merge_base)
    listed = _git(root, "ls-tree", "-r", "-z", "--name-only", merge_base, "--", *paths)

    existing: list[str] = []
    for path in listed.decode().split("\0"):
        if not path:
            continue
        file = into / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(_git(root, "show", f"{merge_base}:{path}"))
        existing.append(path)
    return existing


def added_lines(diff: str) -> dict[str, set[int]]:
    """The lines a diff adds to each file, read off its hunk headers
    `diff` the output of `git diff -U0`, so each hunk header covers only changed lines
    Returns {repo path: line numbers in the new version}, i.e {"src/sentry/x.py": {5, 6}}
    """
    added: dict[str, set[int]] = {}
    path: str | None = None
    # file headers come between "diff --git" and the first hunk, so an added line that happens
    # to start with "++ " isn't read as one
    in_header = False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            in_header = True
            path = None
        elif in_header and line.startswith("+++ "):
            target = line.removeprefix("+++ ")
            # a deleted file's target is /dev/null
            path = target.removeprefix("b/") if target.startswith("b/") else None
        elif line.startswith("@@ "):
            in_header = False
            if path is None:
                continue
            # "@@ -a,b +c,d @@": the new version's d lines start at c, and d is 1 when left out
            start, _, length = line.split(" ")[2].removeprefix("+").partition(",")
            lines = added.setdefault(path, set())
            for number in range(int(start), int(start) + int(length or 1)):
                lines.add(number)
    return added


def scan(root: Path, paths: list[str]) -> tuple[dict[Key, list[Finding]], list[str]]:
    """Scans `paths` and groups the baselined rules' findings by signature and publish status
    `root` the folder the paths are under
    `paths` repo paths of the files to scan
    Returns ({(signature, publish status): findings}, paths that couldn't be parsed)
    """
    by_key: dict[Key, list[Finding]] = {}
    unparsed: list[str] = []

    for path in paths:
        try:
            findings = collect_findings(root, [path])
        except (SyntaxError, UnicodeDecodeError):
            unparsed.append(path)
            continue

        for found_path, violation in findings:
            if violation.rule not in FLAKE8_BASELINED_RULES:
                continue
            signature = BaselineSignature(
                rule=violation.rule, path=found_path, scope=violation.scope, key=violation.key
            )
            key = (signature, violation.publish_status)
            by_key.setdefault(key, []).append((found_path, violation))
    return by_key, unparsed


def base_counts(base_root: Path, paths: list[str]) -> dict[Key, int]:
    """How many findings each (signature, publish status) has in the changed files' base versions
    `base_root` the folder write_base_files wrote them to
    `paths` repo paths of the files that exist at the merge base
    Returns {(signature, publish status): count}. A base file that doesn't parse has none
    """
    by_key, _ = scan(base_root, paths)
    counts: dict[Key, int] = {}
    for key, found in by_key.items():
        counts[key] = len(found)
    return counts


def _rank(status: PublishStatus) -> int:
    """How public a publish status is
    `status` a checked endpoint's status
    Returns 0 for public and higher numbers for less public statuses
    """
    return INPUT_CHECKED_STATUSES.index(status)


def find_new(
    root: Path, paths: list[str], counts: dict[Key, int], added: dict[str, set[int]]
) -> tuple[list[Finding], list[str]]:
    """Rescans `paths` and keeps the findings their base versions don't have
    `root` the checkout to scan
    `paths` repo paths of the files to rescan
    `counts` {(signature, publish status): count} from base_counts
    `added` {repo path: line numbers} the PR's diff adds, from added_lines
    Returns (new findings, paths that couldn't be parsed). A finding's base count is its signature's
    findings at the same status or a more public one, so a flip toward public makes them all new
    and a flip toward private doesn't. When the count goes up, only the findings on lines the PR
    added are new, as long as there are at least as many of them as the increase. Otherwise, i.e
    after a status flip, every finding with that signature and status is new, since there's no
    way to tell which ones the PR caused
    """
    by_key, unparsed = scan(root, paths)

    new: list[Finding] = []
    for (signature, status), found in by_key.items():
        rank = _rank(status)
        base = 0
        for (base_signature, base_status), count in counts.items():
            if base_signature == signature and _rank(base_status) <= rank:
                base += count
        if len(found) > base:
            in_diff: list[Finding] = []
            for path, violation in found:
                # check if the PR is editing the middle of a multi-line call
                span = range(violation.line, violation.end_line + 1)
                if not added.get(path, set()).isdisjoint(span):
                    in_diff.append((path, violation))
            # the diff only explains the increase when it covers all of it, i.e not after a flip
            # toward public that also touched one read
            if len(in_diff) >= len(found) - base:
                new += in_diff
            else:
                new += found
    new.sort(key=lambda finding: (finding[0], finding[1].line))
    return new, unparsed


def _escape_data(value: str) -> str:
    """A workflow command's message, escaped the way GitHub expects"""
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(value: str) -> str:
    """A workflow command's property (i.e file or title), escaped the way GitHub expects"""
    return _escape_data(value).replace(":", "%3A").replace(",", "%2C")


def baseline_finding(
    path: str, violation: ApiInputViolation, owner_map: dict[str, dict[str, str]]
) -> ApiEnforcementBaselineFinding:
    """A flake8 violation as the finding exceptions.json records
    `path` the path of the violation
    `violation` what the scan found
    `owner_map` {path: {class name: owner}}, from `make api-owner-map`
    Returns it with its owner, looked up with the normalized path
    """
    path = normalize_path(path)
    return ApiEnforcementBaselineFinding(
        rule=violation.rule,
        path=path,
        scope=violation.scope,
        key=violation.key,
        owner=owner_for(path, violation.scope, violation.caller, owner_map),
        publish_status=violation.publish_status,
    )


@dataclass(frozen=True)
class Flake8ApiEnforcementTool(ApiEnforcementTool):
    """The baselined flake8 findings: the ones a PR adds to the files it changes, or every one in
    the scanned files. Build it with for_pr() or for_repo(), since each method needs its own inputs
    `root` the checkout to scan, which is the PR's head in CI
    `paths` repo paths of the files to check: the changed files for a PR, or None for every file
    under root/src
    `merge_base` the commit the PR branched from, for pr_findings()
    `owner_map` {path: {class name: owner}} from `make api-owner-map`, for repo_findings()
    """

    name: ClassVar[ApiEnforcementToolName] = ApiEnforcementToolName.FLAKE8
    # scan() only keeps these. Every flake8 rule once ENG-9063 makes the rest structured
    rules: ClassVar[frozenset[ApiRule]] = FLAKE8_BASELINED_RULES

    root: Path
    paths: tuple[str, ...] | None
    merge_base: str | None = None
    owner_map: dict[str, dict[str, str]] | None = None

    @classmethod
    def for_pr(
        cls, root: Path, merge_base: str, paths: tuple[str, ...]
    ) -> Flake8ApiEnforcementTool:
        """The tool for pr_findings()
        `root` the checkout to scan, which is the PR's head in CI
        `merge_base` the commit the PR branched from
        `paths` repo paths of the changed files the rules can check, from changed_paths
        """
        return cls(root=root, paths=paths, merge_base=merge_base)

    @classmethod
    def for_repo(
        cls, root: Path, paths: tuple[str, ...] | None, owner_map: dict[str, dict[str, str]]
    ) -> Flake8ApiEnforcementTool:
        """The tool for repo_findings()
        `root` the checkout to scan
        `paths` repo paths of the files to scan, or None for every file under root/src
        `owner_map` {path: {class name: owner}}, from `make api-owner-map`
        """
        return cls(root=root, paths=paths, owner_map=owner_map)

    def pr_findings(self) -> list[ApiEnforcementFinding]:
        """Prints a notice on each changed file that doesn't parse, since it isn't checked
        Returns the findings the changed files' versions at the merge base don't have. Raises
        CalledProcessError when those versions can't be read
        """
        if self.merge_base is None or self.paths is None:
            raise ValueError(
                "pr_findings() needs merge_base and paths, build the tool with for_pr()"
            )
        paths = list(self.paths)
        with tempfile.TemporaryDirectory() as base_dir:
            base_paths = write_base_files(self.root, self.merge_base, paths, Path(base_dir))
            # renames are off so a renamed file counts as added, the same way base_counts sees it
            diff = _git(
                self.root,
                "diff",
                "-U0",
                "--no-renames",
                "--no-color",
                "--no-ext-diff",
                self.merge_base,
                "--",
                *paths,
            )
            counts = base_counts(Path(base_dir), base_paths)

        new, unparsed = find_new(self.root, paths, counts, added_lines(diff.decode()))
        for path in unparsed:
            print(f"::notice file={_escape_property(path)}::doesn't parse, so it wasn't checked")

        findings: list[ApiEnforcementFinding] = []
        for path, violation in new:
            findings.append(
                ApiEnforcementFinding(
                    rule=violation.rule,
                    path=path,
                    line=violation.line,
                    scope=violation.scope,
                    key=violation.key,
                    publish_status=violation.publish_status,
                )
            )
        return findings

    def repo_findings(self) -> ApiEnforcementRepoFindings:
        """Returns the baselined rules' findings, covering the scanned files"""
        if self.owner_map is None:
            raise ValueError("repo_findings() needs owner_map, build the tool with for_repo()")
        scan_paths = list(self.paths) if self.paths is not None else None
        findings: list[ApiEnforcementBaselineFinding] = []
        # the scan returns every rule's findings, and only the rules with a baseline are kept
        for path, violation in collect_findings(self.root, scan_paths):
            if violation.rule in self.rules:
                findings.append(baseline_finding(path, violation, self.owner_map))

        covered = frozenset(self.paths) if self.paths is not None else None
        return ApiEnforcementRepoFindings(
            findings=findings,
            coverage=ApiEnforcementFileCoverage(rules=self.rules, paths=covered),
        )

    def _format_finding(self, finding: ApiEnforcementFinding) -> str:
        """One new finding as a github warning annotation that shows on that line of the PR
        `finding` the finding
        Returns a line like "::warning file=src/sentry/x.py,line=12,title=New API finding S026::S026 xyz"
        """
        rule = finding.rule
        message = (
            f"{rule} {RULES[rule].summary}. If it's intentional, mark it with "
            f"`# api-exception: {rule} <status> - <reason>` (this doesn't silence the warning yet)"
        )
        properties = f"file={_escape_property(finding.path)},line={finding.line},title=New API finding {rule}"
        return f"::warning {properties}::{_escape_data(message)}"


def main(root: Path = _REPO_ROOT) -> int:
    """Prints the CHANGED_FILES findings that aren't at MERGE_BASE and writes them to FINDINGS_PATH
    `root` the checkout to scan
    Returns 1 only when the files at MERGE_BASE can't be read, so the PR comment says the check
    couldn't run. The workflow step's continue-on-error keeps that from blocking the PR
    """
    paths = changed_paths(os.environ.get("CHANGED_FILES"))
    if not paths:
        return 0

    merge_base = os.environ.get("MERGE_BASE")
    if not merge_base:
        print("No merge base, so no files were checked")
        return 1

    tool = Flake8ApiEnforcementTool.for_pr(root=root, merge_base=merge_base, paths=tuple(paths))
    try:
        findings = tool.pr_findings()
    except subprocess.CalledProcessError:
        print(f"Couldn't read the changed files at {merge_base}, so no files were checked")
        return 1

    tool.print_findings(findings)
    print(f"{len(findings)} new API findings in {len(paths)} checked files")
    write_findings(root / FINDINGS_PATH, findings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
