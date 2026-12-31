from __future__ import annotations

from tools.api_guidelines.baseline import (
    ApiEnforcementBaselineCoverage,
    ApiEnforcementEndpointMethodCoverage,
    ApiEnforcementFileCoverage,
    merge_covered_entries,
)
from tools.api_guidelines.rules import ApiRule

A = "src/sentry/api/endpoints/a.py"
B = "src/sentry/api/endpoints/b.py"


def _entry(rule: str, path: str, scope: str, key: str) -> dict[str, object]:
    return {
        "rule": rule,
        "path": path,
        "scope": scope,
        "key": key,
        "count": 1,
        "owner": "issues-feed",
        "publish_status": "public",
        "status": "accepted",
        "reason": "reviewed",
        "first_seen": "2026-11-02",
    }


FLAKE8_IN_A = _entry("S026", A, "AEndpoint.get", "query:id")
FLAKE8_IN_B = _entry("S026", B, "BEndpoint.get", "query:id")
RESPONSE_IN_A = _entry("S036", A, "AEndpoint.get", "status:404")
RESPONSE_IN_B = _entry("S036", B, "BEndpoint.get", "status:404")
ENTRIES = [FLAKE8_IN_A, FLAKE8_IN_B, RESPONSE_IN_A, RESPONSE_IN_B]


def _covered(coverage: ApiEnforcementBaselineCoverage) -> list[dict[str, object]]:
    covered: list[dict[str, object]] = []
    for entry in ENTRIES:
        if coverage.covers(entry):
            covered.append(entry)
    return covered


def test_coverage_of_files_covers_its_rules_in_those_files() -> None:
    coverage = ApiEnforcementFileCoverage(rules=frozenset({ApiRule.S026}), paths=frozenset({A}))
    assert _covered(coverage) == [FLAKE8_IN_A]


def test_coverage_of_every_file_covers_its_rules_everywhere() -> None:
    coverage = ApiEnforcementFileCoverage(rules=frozenset({ApiRule.S026}), paths=None)
    assert _covered(coverage) == [FLAKE8_IN_A, FLAKE8_IN_B]


def test_coverage_of_endpoint_methods_covers_its_rules_in_those_methods() -> None:
    coverage = ApiEnforcementEndpointMethodCoverage(
        rules=frozenset({ApiRule.S036}), scopes=frozenset({(B, "BEndpoint.get")})
    )
    assert _covered(coverage) == [RESPONSE_IN_B]


def test_merge_replaces_covered_entries_and_keeps_the_rest() -> None:
    flake8 = ApiEnforcementFileCoverage(rules=frozenset({ApiRule.S026}), paths=frozenset({A}))
    response = ApiEnforcementEndpointMethodCoverage(
        rules=frozenset({ApiRule.S036}), scopes=frozenset({(B, "BEndpoint.get")})
    )
    # the response check found B's 404 again, and A's S026 is fixed
    found_again = _entry("S036", B, "BEndpoint.get", "status:404") | {"status": "debt-breaking"}

    merged = merge_covered_entries(
        new_entries=[found_again], old_entries=ENTRIES, coverages=[flake8, response]
    )

    assert merged == [RESPONSE_IN_A, FLAKE8_IN_B, RESPONSE_IN_B]
