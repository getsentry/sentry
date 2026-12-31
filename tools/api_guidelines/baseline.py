from __future__ import annotations

from dataclasses import dataclass

from tools.api_guidelines.entries import merge_entries
from tools.api_guidelines.rules import ApiRule
from tools.api_guidelines.signature import BaselineSignature
from tools.flake8_plugin import PublishStatus


@dataclass(frozen=True)
class ApiEnforcementBaselineFinding:
    """One finding a tool reports for exceptions.json. Findings with the same signature become one
    counted entry
    `rule` the rule it breaks
    `path` the file it's in
    `scope` where in the file, i.e "ExampleEndpoint.get"
    `key` what it's about within the scope, i.e "query:id" or "status:404", or None when the scope
    is enough
    `owner` the team that owns the endpoint
    `publish_status` the endpoint method's publish status
    """

    rule: ApiRule
    path: str
    scope: str
    key: str | None
    owner: str
    publish_status: PublishStatus


@dataclass(frozen=True)
class ApiEnforcementFileCoverage:
    """The files a tool scanned, so the merge only replaces their entries. The rest are kept as is,
    i.e a file `--files` didn't list
    `rules` the rules the tool reports
    `paths` repo paths of the files it scanned, or None for every file
    """

    rules: frozenset[ApiRule]
    paths: frozenset[str] | None

    def covers(self, entry: dict[str, object]) -> bool:
        """Whether the tool would have found `entry` again if it still applied
        `entry` an exceptions.json entry
        """
        if entry["rule"] not in self.rules:
            return False
        return self.paths is None or entry["path"] in self.paths


@dataclass(frozen=True)
class ApiEnforcementEndpointMethodCoverage:
    """The endpoint methods a tool checked, so the merge only replaces their entries. The rest are
    kept as is, i.e an endpoint method no test called
    `rules` the rules the tool reports
    `scopes` the (path, scope) of each endpoint method it checked
    """

    rules: frozenset[ApiRule]
    scopes: frozenset[tuple[str, str]]

    def covers(self, entry: dict[str, object]) -> bool:
        """Whether the tool would have found `entry` again if it still applied
        `entry` an exceptions.json entry
        """
        if entry["rule"] not in self.rules:
            return False
        return (entry["path"], entry["scope"]) in self.scopes


ApiEnforcementBaselineCoverage = ApiEnforcementFileCoverage | ApiEnforcementEndpointMethodCoverage


@dataclass(frozen=True)
class ApiEnforcementRepoFindings:
    """What a tool found, and what it looked at to find it
    `findings` one per occurrence, so the entry counts add up
    `coverage` the files or endpoint methods it looked at
    """

    findings: list[ApiEnforcementBaselineFinding]
    coverage: ApiEnforcementBaselineCoverage


def _sort_key(signature: BaselineSignature) -> tuple[str, str, str, str]:
    """exceptions.json's order: path, then scope, then rule, then key (key can be None)"""
    return (signature.path, signature.scope, signature.rule, signature.key or "")


def build_baseline_entries(
    findings: list[ApiEnforcementBaselineFinding], today: str
) -> list[dict[str, object]]:
    """One entry per signature (rule, path, scope, key), counted, with the defaults a new entry gets
    `findings` what a tool found, from repo_findings
    `today` the date the entry was added to exceptions.json
    Returns the entries sorted by path, scope, rule and key. Each takes the owner and publish
    status of the first finding with its signature
    """
    counts: dict[BaselineSignature, int] = {}
    first_findings: dict[BaselineSignature, ApiEnforcementBaselineFinding] = {}
    for finding in findings:
        signature = BaselineSignature(
            rule=finding.rule, path=finding.path, scope=finding.scope, key=finding.key
        )
        if signature not in first_findings:
            first_findings[signature] = finding
        counts[signature] = counts.get(signature, 0) + 1

    entries: list[dict[str, object]] = []
    for signature in sorted(first_findings, key=_sort_key):
        first = first_findings[signature]
        entries.append(
            {
                "rule": str(signature.rule),
                "path": signature.path,
                "scope": signature.scope,
                "key": signature.key,
                "count": counts[signature],
                "owner": first.owner,
                "publish_status": first.publish_status,
                # the safe default until the review issue sets the real status
                "status": "debt-breaking",
                "reason": f"legacy: predates {signature.rule}",
                "first_seen": today,
            }
        )
    return entries


def merge_covered_entries(
    new_entries: list[dict[str, object]],
    old_entries: list[dict[str, object]],
    coverages: list[ApiEnforcementBaselineCoverage],
) -> list[dict[str, object]]:
    """Replaces the entries the tools covered with the ones they built now
    `new_entries` the entries build_baseline_entries built from the tools' findings
    `old_entries` every entry in exceptions.json before this run
    `coverages` what each tool looked at, from repo_findings
    Returns every entry, like merge_entries. An old entry no tool covered is kept as is
    """
    kept_entries: list[dict[str, object]] = []
    for entry in old_entries:
        covered = False
        for coverage in coverages:
            if coverage.covers(entry):
                covered = True
        if not covered:
            kept_entries.append(entry)
    return merge_entries(
        new_entries=new_entries, old_entries=old_entries, kept_entries=kept_entries
    )
