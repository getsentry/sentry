from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from sentry.api.event_search import SearchConfig, SearchFilter, parse_search_query
from sentry.exceptions import InvalidSearchQuery
from sentry.models.project import Project
from sentry.preprod.vcs.status_checks.size.types import RuleArtifactType, StatusCheckRule
from sentry.search.events.constants import WILDCARD_OPERATOR_MAP
from sentry.utils import json

logger = logging.getLogger(__name__)

ENABLED_OPTION_KEY = "sentry:preprod_size_status_checks_enabled"
RULES_OPTION_KEY = "sentry:preprod_size_status_checks_rules"

VALID_STATUS_CHECK_METRICS = frozenset({"install_size", "download_size"})
VALID_STATUS_CHECK_MEASUREMENTS = frozenset({"absolute", "absolute_diff", "relative_diff"})
VALID_STATUS_CHECK_FILTER_KEYS = frozenset(
    {"app_id", "build_configuration_name", "git_head_ref", "platform_name"}
)
FILTER_KEY = "|".join(sorted(VALID_STATUS_CHECK_FILTER_KEYS))
FILTER_WILDCARD_OPERATOR = "|".join(
    WILDCARD_OPERATOR_MAP[name] for name in ("contains", "starts_with", "ends_with")
)
UNQUOTED_VALUE = r"(?!//)[\w./@+#*-]+"
QUOTED_VALUE = r'"(?! +")[\w ./@+#*(),:=<>!&\x27-]+"'
FILTER_VALUE = rf"(?:{UNQUOTED_VALUE}|{QUOTED_VALUE})"
FILTER_LIST = rf"\[{FILTER_VALUE}(?:, ?{FILTER_VALUE})*\]"
SAFE_FILTER = rf"!?(?:{FILTER_KEY}):(?:{FILTER_WILDCARD_OPERATOR})?(?:{FILTER_LIST}|{FILTER_VALUE})"
SAFE_FILTER_QUERY = re.compile(rf" *{SAFE_FILTER}(?: +{SAFE_FILTER})* *")
STATUS_CHECK_FILTER_OPERATOR_NEGATIONS = {
    "contains": "notContains",
    "endsWith": "notEndsWith",
    "equals": "notEquals",
    "in": "notIn",
    "matches": "notMatches",
    "startsWith": "notStartsWith",
}
VALID_STATUS_CHECK_FILTER_OPERATORS = frozenset(
    {
        *STATUS_CHECK_FILTER_OPERATOR_NEGATIONS.keys(),
        *STATUS_CHECK_FILTER_OPERATOR_NEGATIONS.values(),
    }
)

PREPROD_ARTIFACT_SEARCH_CONFIG = SearchConfig.create_from(
    SearchConfig[Literal[True]](),
    text_operator_keys=VALID_STATUS_CHECK_FILTER_KEYS,
    key_mappings={
        "platform_name": ["platform_name"],
        "git_head_ref": ["git_head_ref"],
        "app_id": ["app_id"],
        "build_configuration_name": ["build_configuration_name"],
    },
    allowed_keys=VALID_STATUS_CHECK_FILTER_KEYS,
)


class InvalidRulesReason(StrEnum):
    UNREADABLE = "unreadable"
    NOT_A_LIST = "not_a_list"
    RULE_NOT_AN_OBJECT = "rule_not_an_object"
    INVALID_ID = "invalid_id"
    INVALID_METRIC = "invalid_metric"
    INVALID_MEASUREMENT = "invalid_measurement"
    INVALID_VALUE = "invalid_value"
    INVALID_ARTIFACT_TYPE = "invalid_artifact_type"
    INVALID_FILTER = "invalid_filter"


@dataclass(frozen=True)
class StrictRules:
    rules: tuple[StatusCheckRule, ...] = ()
    invalid_reason: InvalidRulesReason | None = None


def get_status_checks_enabled(project: Project) -> bool:
    return bool(project.get_option(ENABLED_OPTION_KEY, default=True))


def get_status_check_rules(
    project: Project, option_key: str = RULES_OPTION_KEY
) -> list[StatusCheckRule]:
    """
    Fetch and parse size rules from a project option.

    ``option_key`` defaults to the status-check rules option; callers that store
    a separate rule set (e.g. PR comments) pass their own key. The rule schema is
    identical across option keys.

    Returns an empty list if feature is disabled or no rules configured.
    """

    raw = project.get_option(option_key, default=None)
    if not raw:
        return []

    try:
        # Handle bytes from project options (json.loads requires str, not bytes)
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        rules_data = json.loads(raw) if isinstance(raw, str) else raw

        if not isinstance(rules_data, list):
            logger.warning(
                "preprod.status_checks.rules.invalid_format",
                extra={"project_id": project.id, "rules_type": type(rules_data).__name__},
            )
            return []

        rules: list[StatusCheckRule] = []
        for rule_dict in rules_data:
            rule = _parse_rule(rule_dict, project_id=project.id)
            if rule is not None:
                rules.append(rule)
        return rules
    except (json.JSONDecodeError, TypeError, ValueError, AttributeError) as e:
        logger.warning(
            "preprod.status_checks.rules.parse_error",
            extra={"project_id": project.id, "error": str(e)},
        )
        return []


def _parse_rule(rule_dict: Any, *, project_id: int) -> StatusCheckRule | None:
    rule_id = rule_dict.get("id")
    metric = rule_dict.get("metric")
    measurement = rule_dict.get("measurement")
    value = rule_dict.get("value")

    if (
        not isinstance(rule_id, str)
        or not isinstance(metric, str)
        or not isinstance(measurement, str)
        or not isinstance(value, (int, float))
    ):
        logger.warning(
            "preprod.status_checks.rules.invalid_rule",
            extra={"project_id": project_id, "rule_id": rule_id},
        )
        return None

    filter_query_raw = rule_dict.get("filterQuery", "")
    filter_query = str(filter_query_raw) if filter_query_raw is not None else ""
    artifact_type = (
        RuleArtifactType.from_raw(rule_dict.get("artifactType")) or RuleArtifactType.MAIN_ARTIFACT
    )

    return StatusCheckRule(
        id=rule_id,
        metric=metric,
        measurement=measurement,
        value=float(value),
        filter_query=str(filter_query),
        artifact_type=artifact_type,
    )


def read_rules_strictly(project: Project) -> StrictRules:
    raw = project.get_option(RULES_OPTION_KEY, default=None)
    if not raw:
        return StrictRules()

    try:
        decoded = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        rules_data = json.loads(decoded) if isinstance(decoded, str) else decoded
    except (ValueError, RecursionError):
        return StrictRules(invalid_reason=InvalidRulesReason.UNREADABLE)

    if not isinstance(rules_data, list):
        return StrictRules(invalid_reason=InvalidRulesReason.NOT_A_LIST)

    rules: list[StatusCheckRule] = []
    for rule_data in rules_data:
        rule = _parse_rule_strictly(rule_data)
        if isinstance(rule, InvalidRulesReason):
            return StrictRules(invalid_reason=rule)
        rules.append(rule)
    return StrictRules(rules=tuple(rules))


def _parse_rule_strictly(rule_data: object) -> StatusCheckRule | InvalidRulesReason:
    if not isinstance(rule_data, dict):
        return InvalidRulesReason.RULE_NOT_AN_OBJECT

    rule_id = rule_data.get("id")
    if not isinstance(rule_id, str):
        return InvalidRulesReason.INVALID_ID

    metric = rule_data.get("metric")
    if not isinstance(metric, str) or metric not in VALID_STATUS_CHECK_METRICS:
        return InvalidRulesReason.INVALID_METRIC

    measurement = rule_data.get("measurement")
    if not isinstance(measurement, str) or measurement not in VALID_STATUS_CHECK_MEASUREMENTS:
        return InvalidRulesReason.INVALID_MEASUREMENT

    value = _finite_float(rule_data.get("value"))
    if value is None:
        return InvalidRulesReason.INVALID_VALUE

    artifact_type: RuleArtifactType | None = RuleArtifactType.MAIN_ARTIFACT
    raw_artifact_type = rule_data.get("artifactType")
    if raw_artifact_type is not None:
        artifact_type = RuleArtifactType.from_raw(raw_artifact_type)
    if artifact_type is None:
        return InvalidRulesReason.INVALID_ARTIFACT_TYPE

    filter_query = rule_data.get("filterQuery")
    if filter_query is None:
        filter_query = ""
    if not isinstance(filter_query, str):
        return InvalidRulesReason.INVALID_FILTER
    if not filter_query.strip():
        filter_query = ""
    elif not _is_supported_filter_query(filter_query):
        return InvalidRulesReason.INVALID_FILTER

    return StatusCheckRule(
        id=rule_id,
        metric=metric,
        measurement=measurement,
        value=value,
        filter_query=filter_query,
        artifact_type=artifact_type,
    )


def _finite_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        converted = float(value)
    except OverflowError:
        return None
    return converted if math.isfinite(converted) else None


def _is_supported_filter_query(query: str) -> bool:
    if not SAFE_FILTER_QUERY.fullmatch(query):
        return False
    try:
        tokens = parse_search_query(query, config=PREPROD_ARTIFACT_SEARCH_CONFIG)
    except (InvalidSearchQuery, RecursionError):
        return False
    return bool(tokens) and all(
        isinstance(token, SearchFilter) and token.key.name in VALID_STATUS_CHECK_FILTER_KEYS
        for token in tokens
    )
