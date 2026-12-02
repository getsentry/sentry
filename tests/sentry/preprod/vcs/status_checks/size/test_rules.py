from __future__ import annotations

from typing import Any
from unittest import mock

from sentry.exceptions import InvalidSearchQuery
from sentry.preprod.vcs.status_checks.size.rules import (
    RULES_OPTION_KEY,
    InvalidRulesReason,
    StrictRules,
    read_rules_strictly,
)
from sentry.preprod.vcs.status_checks.size.tasks import _rule_matches_artifact
from sentry.preprod.vcs.status_checks.size.types import RuleArtifactType, StatusCheckRule
from sentry.search.events.constants import WILDCARD_OPERATOR_MAP
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test
from sentry.utils import json

VALID: dict[str, Any] = {
    "id": "r",
    "metric": "install_size",
    "measurement": "absolute",
    "value": 100,
}


def rule(**kw: Any) -> dict[str, Any]:
    return {**VALID, **kw}


CONTAINS = WILDCARD_OPERATOR_MAP["contains"]
STARTS_WITH = WILDCARD_OPERATOR_MAP["starts_with"]

INVALID: list[tuple[Any, str]] = [
    ("{bad", "unreadable"),
    ("[" * 100_000, "unreadable"),
    ({"a": 1}, "not_a_list"),
    ([1], "rule_not_an_object"),
    ([rule(id=1)], "invalid_id"),
    ([rule(metric="other")], "invalid_metric"),
    ([rule(metric=[])], "invalid_metric"),
    ([rule(measurement="other")], "invalid_measurement"),
    *[([rule(value=v)], "invalid_value") for v in (True, "1", float("nan"), 10**400)],
    ([rule(artifactType="other")], "invalid_artifact_type"),
    ([rule(filterQuery=1)], "invalid_filter"),
]

INVALID_FILTERS = (
    '""',
    "free text",
    "unknown_key:a",
    "(app_id:com.example.other)",
    "has:app_id",
    "app_id[*]:[a,b]",
    "app_id:>com.example.app",
    "app_id:=com.example.app",
    f"app_id:{CONTAINS}!=x",
    "app_id:a OR app_id:b",
    '"app_id":a',
    "count():>1",
    "app_id:a*{2}",
    "build_configuration_name:a\\b",
    'app_id:""',
    '!app_id:""',
    'app_id:"  "',
)

FILTERS_READ_DIFFERENTLY = (
    "build_configuration_name://x OR build_configuration_name:Release"
    " OR build_configuration_name:y//",
    "build_configuration_name://x app_id:a//",
    "app_id:[a,b]\ngit_head_ref:[c,d]",
    "app_id:[a,b]\tgit_head_ref:[c,d]",
    "app_id:a\xa0platform_name:apple",
    "app_id:a\rplatform_name:apple",
    'app_id:[a,b]("")',
    "build_configuration_name:Release{2}*",
    f"build_configuration_name:{CONTAINS}Release{{2}}",
    f'build_configuration_name:{STARTS_WITH}"\\"Release\\""',
    f'!build_configuration_name:{CONTAINS}"\\""',
    "build_configuration_name:[a\\b,c*]",
    f"app_id:[{CONTAINS}a,b]",
    "app_id:[a,b], git_head_ref:[c,d]",
    "app_id:[a,b]git_head_ref:[c,d]",
    'build_configuration_name:"Release{2}*"',
    'build_configuration_name:"a\\b*"',
)

MATCHING_FILTERS: tuple[tuple[str, dict[str, str], dict[str, str]], ...] = (
    (f"app_id:{CONTAINS}example", {"app_id": "com.example.app"}, {"app_id": "com.other.app"}),
    ("!app_id:[a, b]", {"app_id": "c"}, {"app_id": "b"}),
    (
        'build_configuration_name:"Release (arm64)"',
        {"build_configuration_name": "Release (arm64)"},
        {"build_configuration_name": "Release arm64"},
    ),
    (
        " platform_name:apple  git_head_ref:main ",
        {"platform_name": "apple", "git_head_ref": "main"},
        {"platform_name": "apple", "git_head_ref": "other"},
    ),
)

VALID_RULE = StatusCheckRule(
    id="r",
    metric="install_size",
    measurement="absolute",
    value=100.0,
    filter_query="",
    artifact_type=RuleArtifactType.MAIN_ARTIFACT,
)


@cell_silo_test
class StrictRulesTest(TestCase):
    def assert_invalid(self, cases: list[tuple[Any, str]]) -> None:
        for raw, expected in cases:
            with self.subTest(raw=repr(raw)[:100]):
                self.project.update_option(RULES_OPTION_KEY, raw)
                assert read_rules_strictly(self.project) == StrictRules(
                    invalid_reason=InvalidRulesReason(expected)
                )

    def test_invalid(self) -> None:
        self.assert_invalid(INVALID)

    def test_invalid_filters(self) -> None:
        queries = (*INVALID_FILTERS, *FILTERS_READ_DIFFERENTLY)
        self.assert_invalid([([rule(filterQuery=q)], "invalid_filter") for q in queries])

    def test_filter_the_parser_rejects(self) -> None:
        for error in (InvalidSearchQuery, RecursionError):
            with (
                self.subTest(error=error.__name__),
                mock.patch(
                    "sentry.preprod.vcs.status_checks.size.rules.parse_search_query",
                    side_effect=error,
                ),
                self.assertNoLogs("sentry.preprod", level="DEBUG"),
            ):
                self.assert_invalid([([rule(filterQuery="app_id:a")], "invalid_filter")])

    def test_first_invalid_entry_gives_the_reason(self) -> None:
        self.assert_invalid(
            [
                ([rule(metric="other"), 1], "invalid_metric"),
                ([rule(value=None, artifactType="other")], "invalid_value"),
            ]
        )

    def test_never_set(self) -> None:
        assert read_rules_strictly(self.project) == StrictRules()

    def test_no_rules(self) -> None:
        empty: tuple[object, ...] = ([], "[]", "", b"")
        for raw in empty:
            with (
                self.subTest(raw=raw),
                mock.patch.object(self.project, "get_option", return_value=raw),
            ):
                assert read_rules_strictly(self.project) == StrictRules()

    def test_bytes(self) -> None:
        with mock.patch.object(self.project, "get_option", return_value=b"\xff"):
            assert read_rules_strictly(self.project) == StrictRules(
                invalid_reason=InvalidRulesReason.UNREADABLE
            )

    def test_complete_rule(self) -> None:
        raw = {
            "id": "complete",
            "metric": "download_size",
            "measurement": "relative_diff",
            "value": 2.5,
            "artifactType": "watch_artifact",
            "filterQuery": "app_id:com.example.app",
        }
        self.project.update_option(RULES_OPTION_KEY, json.dumps([raw]))

        assert read_rules_strictly(self.project) == StrictRules(
            rules=(
                StatusCheckRule(
                    id="complete",
                    metric="download_size",
                    measurement="relative_diff",
                    value=2.5,
                    filter_query="app_id:com.example.app",
                    artifact_type=RuleArtifactType.WATCH_ARTIFACT,
                ),
            )
        )

    def test_empty_filter_is_no_filter(self) -> None:
        for query in (None, "   "):
            with self.subTest(query=query):
                self.project.update_option(RULES_OPTION_KEY, [rule(filterQuery=query)])
                assert read_rules_strictly(self.project) == StrictRules(rules=(VALID_RULE,))

    def test_duplicate_rules_are_kept(self) -> None:
        self.project.update_option(RULES_OPTION_KEY, [VALID, VALID])
        assert read_rules_strictly(self.project) == StrictRules(rules=(VALID_RULE, VALID_RULE))

    def test_filters_match_builds(self) -> None:
        for query, matching_build, other_build in MATCHING_FILTERS:
            with self.subTest(query=query):
                self.project.update_option(RULES_OPTION_KEY, [rule(filterQuery=query)])
                (parsed,) = read_rules_strictly(self.project).rules
                assert _rule_matches_artifact(parsed, matching_build) is True
                assert _rule_matches_artifact(parsed, other_build) is False
