from collections.abc import Mapping
from typing import Any
from unittest.mock import patch

import pytest
from django.test import override_settings
from sentry_ophio.glob import is_glob_match
from sentry_relay.processing import validate_rule_condition

from sentry.ingest.inbound_filters import (
    ACTIVE_GENERIC_FILTERS,
    CONSOLE_PLATFORM_FILTERS,
    CUSTOM_INBOUND_FILTER_ID_PREFIX,
    InboundFilterFeatures,
    _chunk_load_error_filter,
    _ConsolePlatformFilter,
    _custom_error_filter,
    _error_message_condition,
    _hydration_error_filter,
    get_custom_inbound_filter_generic_filters,
    get_generic_filters,
    get_global_generic_filters,
    get_supported_condition_types,
)
from sentry.models.custominboundfilter import ConditionType, DataType, LegacyFilter
from sentry.models.project import Project
from sentry.testutils.factories import Factories
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.utils import json

CUSTOM_PATTERNS: list[tuple[str | None, str | None]] = [
    ("MyError", "Something went wrong *"),
    (None, "*known flaky test*"),
]


def exception_matches_filters(
    exc_type: str,
    exc_message: str,
    patterns: list[tuple[str | None, str | None]],
) -> bool:
    """Same matching rules as _error_message_condition / Relay generic filters."""
    for type_pattern, message_pattern in patterns:
        if type_pattern is not None and not is_glob_match(exc_type, type_pattern):
            continue
        if message_pattern is not None and not is_glob_match(exc_message, message_pattern):
            continue
        return True
    return False


def message_matches_filters(
    message: str,
    patterns: list[tuple[str | None, str | None]],
) -> bool:
    """Matching rules for logentry messages: only type-less patterns apply."""
    for type_pattern, message_pattern in patterns:
        if type_pattern is not None or message_pattern is None:
            continue
        if is_glob_match(message, message_pattern):
            return True
    return False


def test_custom_error_filter_empty() -> None:
    # No custom values means there is no shared condition to emit.
    with override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=[]):
        condition = _custom_error_filter()

    assert condition is None
    assert not exception_matches_filters("MyError", "Something went wrong in checkout", [])


def test_custom_error_filter_builds_one_rule_per_pattern() -> None:
    with override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=CUSTOM_PATTERNS):
        condition = _custom_error_filter()

    # The custom filter matches exceptions AND messages: the exception branch iterates
    # over event.exception.values, while type-less patterns also glob the logentry message.
    assert condition == {
        "op": "or",
        "inner": [
            {
                "op": "any",
                "name": "event.exception.values",
                "inner": {
                    "op": "or",
                    "inner": [
                        {
                            "op": "and",
                            "inner": [
                                {"op": "glob", "name": "ty", "value": ["MyError"]},
                                {
                                    "op": "glob",
                                    "name": "value",
                                    "value": ["Something went wrong *"],
                                },
                            ],
                        },
                        {"op": "glob", "name": "value", "value": ["*known flaky test*"]},
                    ],
                },
            },
            {
                "op": "glob",
                "name": "event.logentry.formatted",
                "value": ["*known flaky test*"],
            },
        ],
    }


def test_custom_error_filter_exception_only_patterns_omit_logentry_branch() -> None:
    # Without any type-less pattern there is nothing that can match a message, so the
    # filter collapses back to the plain exception condition.
    with override_settings(
        SENTRY_INBOUND_FILTER_CUSTOM_VALUES=[("MyError", "Something went wrong *")]
    ):
        condition = _custom_error_filter()

    assert condition == {
        "op": "any",
        "name": "event.exception.values",
        "inner": {
            "op": "or",
            "inner": [
                {
                    "op": "and",
                    "inner": [
                        {"op": "glob", "name": "ty", "value": ["MyError"]},
                        {"op": "glob", "name": "value", "value": ["Something went wrong *"]},
                    ],
                },
            ],
        },
    }


def test_chunk_load_filter_unchanged_by_logentry_matching() -> None:
    # Built-in filters must not gain message matching: they keep the exception-only shape.
    condition = _chunk_load_error_filter()

    # An "any" top level (rather than the "or" wrapper) means there is no logentry branch.
    assert condition["op"] == "any"
    assert "event.logentry.formatted" not in repr(condition)


def test_error_message_condition_logentry_disabled_by_default() -> None:
    # The logentry branch is opt-in; the default keeps the historical exception-only shape.
    condition = _error_message_condition([(None, "*known flaky test*")])

    assert condition == {
        "op": "any",
        "name": "event.exception.values",
        "inner": {
            "op": "or",
            "inner": [{"op": "glob", "name": "value", "value": ["*known flaky test*"]}],
        },
    }


GLOBAL_CONSOLE_PLATFORM_FILTERS = [
    {"id": console_filter.filter_id, "isEnabled": False, "condition": console_filter.condition()}
    for console_filter in CONSOLE_PLATFORM_FILTERS
]


@override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=CUSTOM_PATTERNS)
def test_global_generic_filters_have_disabled_definitions() -> None:
    generic_filters = get_global_generic_filters()

    assert generic_filters == {
        "version": 1,
        "filters": [
            {
                "id": "chunk-load-error",
                "isEnabled": False,
                "condition": _chunk_load_error_filter(),
            },
            {
                "id": "react-hydration-errors",
                "isEnabled": False,
                "condition": _hydration_error_filter(),
            },
            {
                "id": "custom-error",
                "isEnabled": False,
                "condition": _custom_error_filter(),
            },
            *GLOBAL_CONSOLE_PLATFORM_FILTERS,
        ],
    }


@override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=[])
def test_global_generic_filters_omit_custom_error_without_values() -> None:
    generic_filters = get_global_generic_filters()

    assert generic_filters == {
        "version": 1,
        "filters": [
            {
                "id": "chunk-load-error",
                "isEnabled": False,
                "condition": _chunk_load_error_filter(),
            },
            {
                "id": "react-hydration-errors",
                "isEnabled": False,
                "condition": _hydration_error_filter(),
            },
            *GLOBAL_CONSOLE_PLATFORM_FILTERS,
        ],
    }


@django_db_all
@pytest.mark.parametrize("inbound_filters_custom_error_values", [[], CUSTOM_PATTERNS])
def test_shared_filter_references(
    default_project: Project,
    inbound_filters_custom_error_values: list[tuple[str | None, str | None]],
) -> None:
    with override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=inbound_filters_custom_error_values):
        generic_filters = get_generic_filters(default_project, InboundFilterFeatures())

    assert generic_filters == {
        "version": 1,
        "filters": [
            {"id": "chunk-load-error", "isEnabled": True, "condition": None},
            {"id": "react-hydration-errors", "isEnabled": True, "condition": None},
            {"id": "custom-error", "isEnabled": True, "condition": None},
        ],
    }


@django_db_all
@override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=CUSTOM_PATTERNS)
def test_disabled_custom_error_filter_reference_omitted(default_project: Project) -> None:
    default_project.update_option("filters:custom-error", "0")

    generic_filters = get_generic_filters(default_project, InboundFilterFeatures())

    assert generic_filters == {
        "version": 1,
        "filters": [
            {"id": "chunk-load-error", "isEnabled": True, "condition": None},
            {"id": "react-hydration-errors", "isEnabled": True, "condition": None},
        ],
    }


@django_db_all
def test_disabled_shared_filter_reference_does_not_hide_later_ones(
    default_project: Project,
) -> None:
    # The first filter in ACTIVE_GENERIC_FILTERS is off; the ones after it must still be read.
    default_project.update_option("filters:chunk-load-error", "0")

    generic_filters = get_generic_filters(default_project, InboundFilterFeatures())

    assert generic_filters == {
        "version": 1,
        "filters": [
            {"id": "react-hydration-errors", "isEnabled": True, "condition": None},
            {"id": "custom-error", "isEnabled": True, "condition": None},
        ],
    }


@django_db_all
@pytest.mark.parametrize(
    ("stored_value", "enabled"),
    [
        pytest.param("1", True, id="string_one"),
        # Some projects stored the toggle as a boolean by mistake; True must still enable it.
        pytest.param(True, True, id="legacy_bool_true"),
        pytest.param("0", False, id="string_zero"),
        pytest.param(False, False, id="legacy_bool_false"),
    ],
)
def test_shared_filter_reference_reads_string_and_legacy_bool_toggles(
    default_project: Project, stored_value: str | bool, enabled: bool
) -> None:
    for builtin_filter_id, _ in ACTIVE_GENERIC_FILTERS:
        default_project.update_option(f"filters:{builtin_filter_id}", "0")
    default_project.update_option("filters:react-hydration-errors", stored_value)

    generic_filters = get_generic_filters(default_project, InboundFilterFeatures())

    if not enabled:
        assert generic_filters is None
        return

    assert generic_filters == {
        "version": 1,
        "filters": [{"id": "react-hydration-errors", "isEnabled": True, "condition": None}],
    }


@pytest.mark.parametrize(
    ("exc_type", "exc_message", "expected"),
    [
        ("MyError", "Something went wrong in checkout", True),
        ("MyError", "Unexpected failure", False),
        ("Error", "This is a known flaky test timeout", True),
        ("OtherError", "Something went wrong in checkout", False),
    ],
)
def test_custom_error_filter_matches_concrete_messages(
    exc_type: str, exc_message: str, expected: bool
) -> None:
    with override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=CUSTOM_PATTERNS):
        _custom_error_filter()

    assert exception_matches_filters(exc_type, exc_message, CUSTOM_PATTERNS) is expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        # Type-less pattern matches a plain message (capture_message) event.
        ("This is a known flaky test timeout", True),
        ("Something else entirely", False),
        # Patterns that carry an exception type cannot match a type-less message.
        ("Something went wrong in checkout", False),
    ],
)
def test_custom_error_filter_matches_concrete_messages_via_logentry(
    message: str, expected: bool
) -> None:
    with override_settings(SENTRY_INBOUND_FILTER_CUSTOM_VALUES=CUSTOM_PATTERNS):
        _custom_error_filter()

    assert message_matches_filters(message, CUSTOM_PATTERNS) is expected


def assert_relay_accepts_condition(condition: object) -> None:
    # Raises if Relay's actual rule parser considers the condition invalid or
    # unsupported, so these tests verify more than the expected dict shape.
    validate_rule_condition(json.dumps(condition))


def error_message_rule_condition(values: list[str]) -> dict[str, object]:
    return {
        "op": "or",
        "inner": [
            {
                "op": "any",
                "name": "event.exception.values",
                "inner": {
                    "op": "or",
                    "inner": [
                        {"op": "glob", "name": "ty", "value": values},
                        {"op": "glob", "name": "value", "value": values},
                    ],
                },
            },
            {"op": "glob", "name": "event.logentry.formatted", "value": values},
        ],
    }


def error_type_rule_condition(values: list[str]) -> dict[str, object]:
    return {
        "op": "any",
        "name": "event.exception.values",
        "inner": {"op": "glob", "name": "ty", "value": values},
    }


RELEASE_FIELDS = [
    "event.release",
    "log.attributes.sentry.release.value",
    "trace_metric.attributes.sentry.release.value",
    "replay.release",
    "span.attributes.sentry.release.value",
    "transaction.release",
]


ENVIRONMENT_FIELDS = [
    "event.environment",
    "log.attributes.sentry.environment.value",
    "trace_metric.attributes.sentry.environment.value",
    "replay.environment",
    "span.attributes.sentry.environment.value",
    "transaction.environment",
]


BROWSER_NAME_FIELDS = [
    "event.contexts.browser.name",
    "log.attributes.browser.name.value",
    "trace_metric.attributes.browser.name.value",
    "replay.contexts.browser.name",
    "span.attributes.browser.name.value",
    "transaction.contexts.browser.name",
]


BROWSER_VERSION_FIELDS = [
    "event.contexts.browser.version",
    "log.attributes.browser.version.value",
    "trace_metric.attributes.browser.version.value",
    "replay.contexts.browser.version",
    "span.attributes.browser.version.value",
    "transaction.contexts.browser.version",
]


def span_condition(
    attribute: str, transaction_field: str, **condition: object
) -> dict[str, object]:
    """A span filter's field: the attribute of a span or the field of a transaction."""
    return {
        "op": "or",
        "inner": [
            {**condition, "name": f"span.attributes.{attribute}.value"},
            {**condition, "name": f"transaction.{transaction_field}"},
        ],
    }


def release_rule_condition(values: list[str]) -> dict[str, object]:
    """The catch-all shape: the release field of every data type, combined with OR."""
    return {
        "op": "or",
        "inner": [{"op": "glob", "name": name, "value": values} for name in RELEASE_FIELDS],
    }


def release_version_rule_condition(comparator: str, release: str) -> dict[str, object]:
    """The catch-all shape of a version comparison."""
    return {
        "op": "or",
        "inner": [
            {"op": "release", "name": name, "comparator": comparator, "value": release}
            for name in RELEASE_FIELDS
        ],
    }


@django_db_all
@pytest.mark.parametrize(
    ("data_type", "conditions", "expected_condition"),
    [
        pytest.param(
            "error",
            [
                {"type": "error_message", "value": ["*ConnectionError*"]},
                {"type": "release", "value": ["1.*", "2.*"]},
            ],
            {
                "op": "and",
                "inner": [
                    error_message_rule_condition(["*ConnectionError*"]),
                    {"op": "glob", "name": "event.release", "value": ["1.*", "2.*"]},
                ],
            },
            id="error_message_and_release",
        ),
        pytest.param(
            "error",
            [{"type": "error_type", "value": ["TypeError", "*Timeout"]}],
            error_type_rule_condition(["TypeError", "*Timeout"]),
            id="error_type_only",
        ),
        pytest.param(
            "error",
            [
                {"type": "error_type", "value": ["TypeError"]},
                {"type": "error_message", "value": ["*undefined*"]},
            ],
            {
                "op": "and",
                "inner": [
                    error_type_rule_condition(["TypeError"]),
                    error_message_rule_condition(["*undefined*"]),
                ],
            },
            id="error_type_and_error_message",
        ),
        pytest.param(
            "error",
            [
                {"type": "error_type", "value": ["TypeError"]},
                {"type": "release", "value": ["1.*"]},
            ],
            {
                "op": "and",
                "inner": [
                    error_type_rule_condition(["TypeError"]),
                    {"op": "glob", "name": "event.release", "value": ["1.*"]},
                ],
            },
            id="error_type_and_release",
        ),
        pytest.param(
            "log",
            [
                {"type": "log_message", "value": ["*DEBUG*"]},
                {"type": "release", "value": ["1.2.3"]},
            ],
            {
                "op": "and",
                "inner": [
                    {"op": "glob", "name": "log.body", "value": ["*DEBUG*"]},
                    {
                        "op": "glob",
                        "name": "log.attributes.sentry.release.value",
                        "value": ["1.2.3"],
                    },
                ],
            },
            id="log_message_and_release",
        ),
        pytest.param(
            "metric",
            [
                {"type": "metric_name", "value": ["checkout.*"]},
                {"type": "release", "value": ["1.2.3"]},
            ],
            {
                "op": "and",
                "inner": [
                    {"op": "glob", "name": "trace_metric.name", "value": ["checkout.*"]},
                    {
                        "op": "glob",
                        "name": "trace_metric.attributes.sentry.release.value",
                        "value": ["1.2.3"],
                    },
                ],
            },
            id="metric_name_and_release",
        ),
        pytest.param(
            "metric",
            [{"type": "metric_name", "value": ["checkout.*"]}],
            {"op": "glob", "name": "trace_metric.name", "value": ["checkout.*"]},
            id="single_condition_is_not_wrapped",
        ),
        pytest.param(
            "span",
            [{"type": "release", "value": ["1.2.3"]}],
            {
                "op": "or",
                "inner": [
                    {
                        "op": "glob",
                        "name": "span.attributes.sentry.release.value",
                        "value": ["1.2.3"],
                    },
                    {"op": "glob", "name": "transaction.release", "value": ["1.2.3"]},
                ],
            },
            id="release_on_spans_reads_the_span_and_the_transaction",
        ),
        pytest.param(
            "error",
            [{"type": "release", "value": ["1.*"]}],
            {"op": "glob", "name": "event.release", "value": ["1.*"]},
            id="release_on_errors_reads_the_event_field_only",
        ),
        pytest.param(
            "replay",
            [
                {"type": "release", "operator": "lt", "value": ["2.0.0"]},
                {"type": "environment", "operator": "equals", "value": ["staging"]},
                {"type": "browser_name", "operator": "equals", "value": ["Chrome"]},
                {"type": "browser_version", "operator": "lt", "value": ["110"]},
            ],
            {
                "op": "and",
                "inner": [
                    {
                        "op": "release",
                        "name": "replay.release",
                        "comparator": "lt",
                        "value": "2.0.0",
                    },
                    {"op": "glob", "name": "replay.environment", "value": ["staging"]},
                    {"op": "glob", "name": "replay.contexts.browser.name", "value": ["Chrome"]},
                    {
                        "op": "release",
                        "name": "replay.contexts.browser.version",
                        "comparator": "lt",
                        "value": "110",
                    },
                ],
            },
            id="replay_fields",
        ),
        pytest.param(
            "all",
            [{"type": "release", "value": ["1.*"]}],
            release_rule_condition(["1.*"]),
            id="catch_all_release",
        ),
        pytest.param(
            "error",
            [{"type": "environment", "operator": "equals", "value": ["staging"]}],
            {"op": "glob", "name": "event.environment", "value": ["staging"]},
            id="environment_on_errors",
        ),
        pytest.param(
            "log",
            [{"type": "environment", "operator": "equals", "value": ["staging"]}],
            {"op": "glob", "name": "log.attributes.sentry.environment.value", "value": ["staging"]},
            id="environment_on_logs",
        ),
        pytest.param(
            "metric",
            [{"type": "environment", "operator": "starts_with", "value": ["dev"]}],
            {
                "op": "glob",
                "name": "trace_metric.attributes.sentry.environment.value",
                "value": ["dev*"],
            },
            id="environment_on_metrics",
        ),
        pytest.param(
            "span",
            [{"type": "environment", "operator": "glob", "value": ["staging-*"]}],
            span_condition("sentry.environment", "environment", op="glob", value=["staging-*"]),
            id="environment_on_spans",
        ),
        pytest.param(
            "all",
            [{"type": "environment", "operator": "equals", "value": ["staging", "qa"]}],
            {
                "op": "or",
                "inner": [
                    {"op": "glob", "name": name, "value": ["staging", "qa"]}
                    for name in ENVIRONMENT_FIELDS
                ],
            },
            id="catch_all_environment",
        ),
        pytest.param(
            "all",
            [{"type": "environment", "operator": "does_not_start_with", "value": ["prod"]}],
            {
                "op": "and",
                "inner": [
                    {
                        "op": "or",
                        "inner": [
                            {"op": "glob", "name": name, "value": ["*"]}
                            for name in ENVIRONMENT_FIELDS
                        ],
                    },
                    {
                        "op": "not",
                        "inner": {
                            "op": "or",
                            "inner": [
                                {"op": "glob", "name": name, "value": ["prod*"]}
                                for name in ENVIRONMENT_FIELDS
                            ],
                        },
                    },
                ],
            },
            id="catch_all_environment_negated",
        ),
        pytest.param(
            "all",
            [
                {"type": "release", "operator": "gte", "value": ["2.0"]},
                {"type": "release", "operator": "lt", "value": ["4.0"]},
            ],
            {
                "op": "and",
                "inner": [
                    release_version_rule_condition("gte", "2.0"),
                    release_version_rule_condition("lt", "4.0"),
                ],
            },
            id="catch_all_release_range",
        ),
        pytest.param(
            "error",
            [
                {"type": "release", "operator": "gt", "value": ["1.2.0"]},
                {"type": "release", "operator": "lte", "value": ["myapp@2.0"]},
            ],
            {
                "op": "and",
                "inner": [
                    {
                        "op": "release",
                        "name": "event.release",
                        "comparator": "gt",
                        "value": "1.2.0",
                    },
                    {
                        "op": "release",
                        "name": "event.release",
                        "comparator": "lte",
                        "value": "myapp@2.0",
                    },
                ],
            },
            id="release_version_comparison_on_errors",
        ),
        pytest.param(
            "span",
            [{"type": "release", "operator": "lt", "value": ["3.0.0"]}],
            span_condition(
                "sentry.release", "release", op="release", comparator="lt", value="3.0.0"
            ),
            id="release_version_comparison_on_spans",
        ),
        pytest.param(
            "error",
            [
                {"type": "browser_name", "operator": "equals", "value": ["Chrome"]},
                {"type": "browser_version", "operator": "lt", "value": ["110"]},
            ],
            {
                "op": "and",
                "inner": [
                    {"op": "glob", "name": "event.contexts.browser.name", "value": ["Chrome"]},
                    {
                        "op": "release",
                        "name": "event.contexts.browser.version",
                        "comparator": "lt",
                        "value": "110",
                    },
                ],
            },
            id="browser_on_errors_reads_the_browser_context",
        ),
        pytest.param(
            "error",
            [{"type": "browser_name", "operator": "glob", "value": ["Chrome*"]}],
            {"op": "glob", "name": "event.contexts.browser.name", "value": ["Chrome*"]},
            id="browser_name_trailing_wildcard",
        ),
        pytest.param(
            "all",
            [{"type": "browser_name", "operator": "glob", "value": ["*Safari", "Firefox*"]}],
            {
                "op": "or",
                "inner": [
                    {"op": "glob", "name": name, "value": ["*Safari", "Firefox*"]}
                    for name in BROWSER_NAME_FIELDS
                ],
            },
            id="catch_all_browser_name_leading_wildcard",
        ),
        pytest.param(
            "span",
            [{"type": "browser_name", "operator": "glob", "value": ["Edge?Mobile"]}],
            span_condition(
                "browser.name", "contexts.browser.name", op="glob", value=["Edge?Mobile"]
            ),
            id="browser_name_single_character_wildcard",
        ),
        pytest.param(
            "error",
            [{"type": "browser_name", "operator": "equals", "value": ["Chrome*"]}],
            {"op": "glob", "name": "event.contexts.browser.name", "value": [r"Chrome\*"]},
            id="browser_name_equals_reads_the_wildcard_literally",
        ),
        pytest.param(
            "span",
            [
                {"type": "browser_name", "operator": "starts_with", "value": ["Chrome"]},
                {"type": "browser_version", "operator": "gte", "value": ["120"]},
                {"type": "browser_version", "operator": "lte", "value": ["122.0.6261"]},
            ],
            {
                "op": "and",
                "inner": [
                    span_condition(
                        "browser.name", "contexts.browser.name", op="glob", value=["Chrome*"]
                    ),
                    span_condition(
                        "browser.version",
                        "contexts.browser.version",
                        op="release",
                        comparator="gte",
                        value="120",
                    ),
                    span_condition(
                        "browser.version",
                        "contexts.browser.version",
                        op="release",
                        comparator="lte",
                        value="122.0.6261",
                    ),
                ],
            },
            id="browser_version_range_on_spans",
        ),
        pytest.param(
            "log",
            [{"type": "browser_version", "operator": "starts_with", "value": ["109."]}],
            {"op": "glob", "name": "log.attributes.browser.version.value", "value": ["109.*"]},
            id="browser_version_text_operator_on_logs",
        ),
        pytest.param(
            "metric",
            [{"type": "browser_name", "operator": "does_not_contain", "value": ["Mobile"]}],
            {
                "op": "and",
                "inner": [
                    {
                        "op": "glob",
                        "name": "trace_metric.attributes.browser.name.value",
                        "value": ["*"],
                    },
                    {
                        "op": "not",
                        "inner": {
                            "op": "glob",
                            "name": "trace_metric.attributes.browser.name.value",
                            "value": ["*Mobile*"],
                        },
                    },
                ],
            },
            id="browser_name_negated_on_metrics",
        ),
        pytest.param(
            "all",
            [
                {"type": "browser_name", "operator": "equals", "value": ["Safari"]},
                {"type": "browser_version", "operator": "lt", "value": ["16"]},
            ],
            {
                "op": "and",
                "inner": [
                    {
                        "op": "or",
                        "inner": [
                            {"op": "glob", "name": name, "value": ["Safari"]}
                            for name in BROWSER_NAME_FIELDS
                        ],
                    },
                    {
                        "op": "or",
                        "inner": [
                            {"op": "release", "name": name, "comparator": "lt", "value": "16"}
                            for name in BROWSER_VERSION_FIELDS
                        ],
                    },
                ],
            },
            id="catch_all_browser",
        ),
        pytest.param(
            "error",
            [{"type": "release", "operator": "equals", "value": ["1.0", "2.0"]}],
            {"op": "glob", "name": "event.release", "value": ["1.0", "2.0"]},
            id="equals_is_the_literal_glob",
        ),
        pytest.param(
            "error",
            [{"type": "release", "operator": "starts_with", "value": ["1."]}],
            {"op": "glob", "name": "event.release", "value": ["1.*"]},
            id="starts_with",
        ),
        pytest.param(
            "log",
            [{"type": "log_message", "operator": "contains", "value": ["timeout", "refused"]}],
            {"op": "glob", "name": "log.body", "value": ["*timeout*", "*refused*"]},
            id="contains",
        ),
        pytest.param(
            "metric",
            [{"type": "metric_name", "operator": "ends_with", "value": [".count"]}],
            {"op": "glob", "name": "trace_metric.name", "value": ["*.count"]},
            id="ends_with",
        ),
        pytest.param(
            "error",
            [{"type": "release", "operator": "glob", "value": ["1.*", "2.?"]}],
            {"op": "glob", "name": "event.release", "value": ["1.*", "2.?"]},
            id="glob_passes_the_values_through",
        ),
        pytest.param(
            "log",
            [{"type": "log_message", "operator": "does_not_contain", "value": ["ok", "[2*"]}],
            {
                "op": "and",
                "inner": [
                    {"op": "glob", "name": "log.body", "value": ["*"]},
                    {
                        "op": "not",
                        "inner": {"op": "glob", "name": "log.body", "value": ["*ok*", r"*\[2\**"]},
                    },
                ],
            },
            id="does_not_contain",
        ),
        pytest.param(
            "error",
            [{"type": "error_type", "operator": "does_not_start_with", "value": ["Http"]}],
            {
                "op": "and",
                "inner": [
                    error_type_rule_condition(["*"]),
                    {"op": "not", "inner": error_type_rule_condition(["Http*"])},
                ],
            },
            id="does_not_start_with_on_error_type",
        ),
        pytest.param(
            "all",
            [{"type": "release", "operator": "does_not_end_with", "value": ["-rc"]}],
            {
                "op": "and",
                "inner": [
                    release_rule_condition(["*"]),
                    {"op": "not", "inner": release_rule_condition(["*-rc"])},
                ],
            },
            id="catch_all_does_not_end_with",
        ),
        pytest.param(
            "error",
            [
                {"type": "error_message", "operator": "contains", "value": ["*[401]*"]},
                {"type": "release", "operator": "equals", "value": ["a?b{c,d}\\e"]},
            ],
            {
                "op": "and",
                "inner": [
                    error_message_rule_condition([r"*\*\[401\]\**"]),
                    {"op": "glob", "name": "event.release", "value": [r"a\?b\{c,d\}\\e"]},
                ],
            },
            id="glob_characters_in_a_value_are_escaped",
        ),
        pytest.param(
            "error",
            [{"type": "error_type", "operator": "ends_with", "value": ["Error"]}],
            error_type_rule_condition(["*Error"]),
            id="text_operator_on_error_type",
        ),
        pytest.param(
            "error",
            [{"type": "ip_address", "operator": "cidr", "value": ["10.0.0.0/8"]}],
            {"op": "cidr", "name": "envelope.client_ip", "value": ["10.0.0.0/8"]},
            id="cidr_on_ip_address",
        ),
        pytest.param(
            "error",
            [{"type": "ip_address", "operator": "not_cidr", "value": ["10.0.0.0/8"]}],
            {
                "op": "not",
                "inner": {"op": "cidr", "name": "envelope.client_ip", "value": ["10.0.0.0/8"]},
            },
            id="not_cidr_on_ip_address",
        ),
        pytest.param(
            "all",
            [{"type": "release", "operator": "starts_with", "value": ["1."]}],
            release_rule_condition(["1.*"]),
            id="catch_all_text_operator",
        ),
        pytest.param(
            "error",
            [
                {"type": "error_message", "operator": "contains", "value": ["timeout"]},
                {"type": "release", "operator": "gte", "value": ["2.0"]},
                {"type": "ip_address", "operator": "cidr", "value": ["10.0.0.0/8"]},
            ],
            {
                "op": "and",
                "inner": [
                    error_message_rule_condition(["*timeout*"]),
                    {"op": "release", "name": "event.release", "comparator": "gte", "value": "2.0"},
                    {"op": "cidr", "name": "envelope.client_ip", "value": ["10.0.0.0/8"]},
                ],
            },
            id="operators_combine_with_and",
        ),
        pytest.param(
            "error",
            [{"type": "ip_address", "value": ["10.0.0.0/8", "203.0.113.7"]}],
            {"op": "cidr", "name": "envelope.client_ip", "value": ["10.0.0.0/8", "203.0.113.7"]},
            id="ip_address_reads_the_envelope_client_ip",
        ),
        pytest.param(
            "error",
            [{"type": "release", "value": ["1.*", "[23].?"]}],
            {"op": "glob", "name": "event.release", "value": ["1.*", "[23].?"]},
            id="a_condition_without_an_operator_holds_raw_globs",
        ),
        pytest.param(
            "error",
            [{"type": "geo_country_code", "value": ["US", "CA"]}],
            {"op": "glob", "name": "event.user.geo.country_code", "value": ["US", "CA"]},
            id="geo_country_code_reads_the_event_user_geo",
        ),
        pytest.param(
            "all",
            [{"type": "ip_address", "value": ["10.0.0.0/8"]}],
            {"op": "cidr", "name": "envelope.client_ip", "value": ["10.0.0.0/8"]},
            id="catch_all_ip_address_needs_no_per_data_type_field",
        ),
        pytest.param(
            "log",
            [
                {"type": "log_message", "value": ["*DEBUG*"]},
                {"type": "ip_address", "value": ["10.0.0.0/8"]},
            ],
            {
                "op": "and",
                "inner": [
                    {"op": "glob", "name": "log.body", "value": ["*DEBUG*"]},
                    {"op": "cidr", "name": "envelope.client_ip", "value": ["10.0.0.0/8"]},
                ],
            },
            id="ip_address_combines_with_item_conditions",
        ),
    ],
)
def test_custom_inbound_filter_condition_translation(
    default_project: Project,
    factories: Factories,
    data_type: str,
    conditions: list[dict[str, object]],
    expected_condition: dict[str, object],
) -> None:
    custom_filter = factories.create_project_custom_inbound_filter(
        default_project, data_type=data_type, conditions=conditions
    )

    [generic_filter] = get_custom_inbound_filter_generic_filters(default_project)
    assert generic_filter == {
        "id": f"custom-inbound-filter:{custom_filter.id}",
        "isEnabled": True,
        "condition": limited_to_data_type(data_type, conditions, expected_condition),
    }
    assert_relay_accepts_condition(generic_filter["condition"])


RELAY_DATA_TYPES = {
    "error": [
        "error",
        "default",
        "csp",
        "feedback",
        "event",
        "session",
    ],
    "log": ["log"],
    "metric": ["trace_metric"],
    "replay": ["replay"],
    "span": ["span", "transaction"],
    "all": [
        "error",
        "default",
        "csp",
        "feedback",
        "event",
        "transaction",
        "replay",
        "session",
        "profile",
        "span",
        "log",
        "trace_metric",
    ],
}


def limited_to_data_type(
    data_type: str, conditions: list[dict[str, object]], condition: dict[str, object]
) -> dict[str, object]:
    """
    ``condition``, the translation of ``conditions``, as a filter of ``data_type`` sends it:
    behind the item types of the data type.
    """
    data_type_condition = {"op": "eq", "name": "$datatype", "value": RELAY_DATA_TYPES[data_type]}
    inner = condition["inner"] if len(conditions) > 1 else [condition]
    assert isinstance(inner, list)
    return {"op": "and", "inner": [data_type_condition, *inner]}


def test_catch_all_item_types_cover_every_data_type() -> None:
    for data_type, relay_data_types in RELAY_DATA_TYPES.items():
        assert set(relay_data_types) <= set(RELAY_DATA_TYPES["all"]), data_type


def test_catch_all_condition_types_are_stable() -> None:
    # A filter on all data types accepts a condition type only if every data type has a
    # field for it. A new data type that lacks one of these fields removes the condition
    # type here, and stored catch-all filters that use it stop reaching Relay.
    assert get_supported_condition_types(DataType.ALL) == [
        ConditionType.RELEASE,
        ConditionType.ENVIRONMENT,
        ConditionType.IP_ADDRESS,
        ConditionType.BROWSER_NAME,
        ConditionType.BROWSER_VERSION,
    ]


def relay_matches(condition: Mapping[str, Any], item: Mapping[str, str]) -> bool:
    """
    How Relay evaluates a condition against an item. ``item`` maps each field path the
    item carries to its value. A field the item does not carry matches no glob.
    """
    op = condition["op"]
    if op == "and":
        return all(relay_matches(inner, item) for inner in condition["inner"])
    if op == "or":
        return any(relay_matches(inner, item) for inner in condition["inner"])
    if op == "not":
        return not relay_matches(condition["inner"], item)
    if op == "eq":
        return item.get(condition["name"]) in condition["value"]
    assert op == "glob"
    value = item.get(condition["name"])
    return value is not None and any(
        is_glob_match(value, pattern, case_insensitive=True) for pattern in condition["value"]
    )


RELEASE_FIELD_BY_DATA_TYPE = dict(zip(["error", "log", "metric", "replay", "span"], RELEASE_FIELDS))
RELAY_DATA_TYPE_BY_DATA_TYPE = {
    "error": "error",
    "log": "log",
    "metric": "trace_metric",
    "replay": "replay",
    "span": "span",
}


@django_db_all
@pytest.mark.parametrize("data_type", ["error", "log", "metric", "replay", "span"])
@pytest.mark.parametrize(
    "operator", ["does_not_start_with", "does_not_contain", "does_not_end_with"]
)
def test_negated_condition_drops_only_items_of_its_data_type(
    default_project: Project, factories: Factories, data_type: str, operator: str
) -> None:
    factories.create_project_custom_inbound_filter(
        default_project,
        data_type=data_type,
        conditions=[{"type": "release", "operator": operator, "value": ["1.0.0"]}],
    )
    [generic_filter] = get_custom_inbound_filter_generic_filters(default_project)
    condition = generic_filter["condition"]
    assert condition is not None

    def item(item_type: str, release: str | None) -> dict[str, str]:
        fields = {"$datatype": RELAY_DATA_TYPE_BY_DATA_TYPE[item_type]}
        if release is not None:
            fields[RELEASE_FIELD_BY_DATA_TYPE[item_type]] = release
        return fields

    dropped = {
        item_type
        for item_type in RELEASE_FIELD_BY_DATA_TYPE
        if relay_matches(condition, item(item_type, "2.3.4"))
    }
    assert dropped == {data_type}

    assert not relay_matches(condition, item(data_type, "1.0.0"))
    for item_type in RELEASE_FIELD_BY_DATA_TYPE:
        assert not relay_matches(condition, item(item_type, None))


@django_db_all
@pytest.mark.parametrize(
    ("data_type", "dropped"),
    [("error", {"error"}), ("span", {"span", "transaction"}), ("replay", {"replay"})],
)
def test_filter_drops_only_the_items_of_its_data_type(
    default_project: Project, factories: Factories, data_type: str, dropped: set[str]
) -> None:
    factories.create_project_custom_inbound_filter(
        default_project,
        data_type=data_type,
        conditions=[{"type": "release", "operator": "starts_with", "value": ["1."]}],
    )
    [generic_filter] = get_custom_inbound_filter_generic_filters(default_project)
    condition = generic_filter["condition"]
    assert condition is not None

    # Relay answers `event.*` for errors, transactions and replays alike.
    items = {
        "error": {"$datatype": "error", "event.release": "1.0", "error.release": "1.0"},
        "transaction": {
            "$datatype": "transaction",
            "event.release": "1.0",
            "transaction.release": "1.0",
        },
        "replay": {"$datatype": "replay", "event.release": "1.0", "replay.release": "1.0"},
        "span": {"$datatype": "span", "span.attributes.sentry.release.value": "1.0"},
    }
    assert {name for name, item in items.items() if relay_matches(condition, item)} == dropped


@django_db_all
def test_custom_inbound_filter_row_becomes_relay_config(
    default_project: Project, factories: Factories
) -> None:
    # Golden test for the whole path: a stored filter row in, the exact generic filters
    # config Relay receives out. Spelled out literally so a change in the emitted JSON
    # has to be made deliberately here.
    for builtin_filter_id, _ in ACTIVE_GENERIC_FILTERS:
        default_project.update_option(f"filters:{builtin_filter_id}", "0")

    custom_filter = factories.create_project_custom_inbound_filter(
        default_project,
        data_type="error",
        conditions=[
            {
                "type": "error_message",
                "operator": "contains",
                "value": ["ConnectionError", "Timeout"],
            },
            {"type": "release", "operator": "starts_with", "value": ["1."]},
        ],
    )

    generic_filters = get_generic_filters(
        default_project,
        InboundFilterFeatures(custom_inbound_filters=True, custom_inbound_filters_v2=True),
    )

    assert generic_filters == {
        "version": 1,
        "filters": [
            {
                "id": f"custom-inbound-filter:{custom_filter.id}",
                "isEnabled": True,
                "condition": {
                    "op": "and",
                    "inner": [
                        {
                            "op": "eq",
                            "name": "$datatype",
                            "value": [
                                "error",
                                "default",
                                "csp",
                                "feedback",
                                "event",
                                "session",
                            ],
                        },
                        {
                            "op": "or",
                            "inner": [
                                {
                                    "op": "any",
                                    "name": "event.exception.values",
                                    "inner": {
                                        "op": "or",
                                        "inner": [
                                            {
                                                "op": "glob",
                                                "name": "ty",
                                                "value": ["*ConnectionError*"],
                                            },
                                            {"op": "glob", "name": "ty", "value": ["*Timeout*"]},
                                            {
                                                "op": "glob",
                                                "name": "value",
                                                "value": ["*ConnectionError*"],
                                            },
                                            {"op": "glob", "name": "value", "value": ["*Timeout*"]},
                                        ],
                                    },
                                },
                                {
                                    "op": "glob",
                                    "name": "event.logentry.formatted",
                                    "value": ["*ConnectionError*"],
                                },
                                {
                                    "op": "glob",
                                    "name": "event.logentry.formatted",
                                    "value": ["*Timeout*"],
                                },
                            ],
                        },
                        {"op": "glob", "name": "event.release", "value": ["1.*"]},
                    ],
                },
            }
        ],
    }
    assert_relay_accepts_condition(generic_filters["filters"][0]["condition"])


@django_db_all
def test_custom_inbound_filter_skips_inactive_filters(
    default_project: Project, factories: Factories
) -> None:
    factories.create_project_custom_inbound_filter(
        default_project,
        active=False,
        conditions=[{"type": "release", "value": ["1.*"]}],
    )

    assert get_custom_inbound_filter_generic_filters(default_project) == []


@django_db_all
def test_custom_inbound_filter_skips_untranslatable_filters(
    default_project: Project, factories: Factories
) -> None:
    # A condition that cannot be translated must disable the whole filter: conditions
    # are combined with AND, so dropping just the broken condition would filter more
    # data than the user configured.
    factories.create_project_custom_inbound_filter(
        default_project,
        data_type="error",
        conditions=[
            {"type": "error_message", "value": ["*Error*"]},
            {"type": "unknown_type", "value": ["nope"]},
        ],
    )
    factories.create_project_custom_inbound_filter(
        default_project,
        conditions=[{"type": "release", "value": []}],
    )
    # A data type this revision does not know, e.g. one a newer deploy wrote.
    factories.create_project_custom_inbound_filter(
        default_project,
        data_type="unknown_data_type",
        conditions=[{"type": "release", "value": ["1.*"]}],
    )
    # A span filter accepts release alone, so any other condition disables the filter
    # rather than widening it.
    factories.create_project_custom_inbound_filter(
        default_project,
        data_type="span",
        conditions=[{"type": "error_type", "value": ["TypeError"]}],
    )
    # A catch-all can only carry conditions every data type has a field for.
    factories.create_project_custom_inbound_filter(
        default_project,
        data_type="all",
        conditions=[{"type": "error_message", "value": ["*Error*"]}],
    )
    # A log carries no exception type, so a filter mixing data types matches nothing.
    factories.create_project_custom_inbound_filter(
        default_project,
        data_type="error",
        conditions=[
            {"type": "error_type", "value": ["TypeError"]},
            {"type": "log_message", "value": ["*DEBUG*"]},
        ],
    )
    # An operator this revision does not know, e.g. one a newer deploy wrote.
    factories.create_project_custom_inbound_filter(
        default_project,
        conditions=[{"type": "release", "operator": "matches", "value": ["1.*"]}],
    )
    # An IP address is no text, and only a release compares as a version, against exactly
    # one value.
    factories.create_project_custom_inbound_filter(
        default_project,
        conditions=[{"type": "ip_address", "operator": "starts_with", "value": ["10."]}],
    )
    factories.create_project_custom_inbound_filter(
        default_project,
        conditions=[{"type": "ip_address", "operator": "glob", "value": ["10.*"]}],
    )
    factories.create_project_custom_inbound_filter(
        default_project,
        conditions=[{"type": "error_type", "operator": "gt", "value": ["1.0"]}],
    )
    factories.create_project_custom_inbound_filter(
        default_project,
        conditions=[{"type": "release", "operator": "gt", "value": ["1.0", "2.0"]}],
    )
    factories.create_project_custom_inbound_filter(default_project, conditions=[])
    valid_filter = factories.create_project_custom_inbound_filter(
        default_project,
        conditions=[{"type": "release", "value": ["1.*"]}],
    )

    [generic_filter] = get_custom_inbound_filter_generic_filters(default_project)
    assert generic_filter["id"] == f"custom-inbound-filter:{valid_filter.id}"


@django_db_all
def test_custom_inbound_filters_are_ordered_by_id(
    default_project: Project, factories: Factories
) -> None:
    created = [
        factories.create_project_custom_inbound_filter(
            default_project,
            conditions=[{"type": "release", "value": [f"{version}.*"]}],
        )
        for version in (1, 2, 3)
    ]

    generic_filters = get_custom_inbound_filter_generic_filters(default_project)
    assert [generic_filter["id"] for generic_filter in generic_filters] == [
        f"custom-inbound-filter:{custom_filter.id}" for custom_filter in created
    ]


@django_db_all
@patch("sentry.ingest.inbound_filters.MAX_FILTERS_PER_PROJECT", 2)
def test_custom_inbound_filters_stop_at_the_project_cap(
    default_project: Project, factories: Factories
) -> None:
    # The API refuses to create a filter past the cap, so rows past it exist only if they
    # were made some other way. Relay still gets at most the cap, oldest first.
    factories.create_project_custom_inbound_filter(
        default_project,
        data_type="all",
        conditions=[{"type": "release", "value": ["0.*"]}],
        legacy_filter=LegacyFilter.RELEASE_VERSION,
    )
    created = [
        factories.create_project_custom_inbound_filter(
            default_project,
            conditions=[{"type": "release", "value": [f"{version}.*"]}],
        )
        for version in (1, 2, 3)
    ]

    generic_filters = get_custom_inbound_filter_generic_filters(default_project)
    assert [generic_filter["id"] for generic_filter in generic_filters] == [
        f"custom-inbound-filter:{custom_filter.id}" for custom_filter in created[:2]
    ]


@django_db_all
@pytest.mark.parametrize(
    ("filter_features", "expected_ids"),
    [
        pytest.param(InboundFilterFeatures(), [], id="no_features"),
        pytest.param(
            InboundFilterFeatures(logs=True, metrics=True),
            [],
            id="inner_features_without_the_outer_one",
        ),
        pytest.param(
            InboundFilterFeatures(custom_inbound_filters=True),
            [],
            id="outer_feature_alone",
        ),
        pytest.param(
            InboundFilterFeatures(custom_inbound_filters=True, logs=True),
            ["log-message"],
            id="log_messages",
        ),
        pytest.param(
            InboundFilterFeatures(custom_inbound_filters=True, metrics=True),
            ["trace-metric-name"],
            id="trace_metric_names",
        ),
        pytest.param(
            InboundFilterFeatures(custom_inbound_filters=True, custom_inbound_filters_v2=True),
            ["cif"],
            id="custom_inbound_filters_v2",
        ),
        pytest.param(
            InboundFilterFeatures(generic_ip_filter=True),
            ["ip-address"],
            id="generic_ip_filter_needs_no_plan_feature",
        ),
        pytest.param(
            InboundFilterFeatures(custom_inbound_filters_v2=True),
            [],
            id="custom_inbound_filters_v2_need_plan_feature",
        ),
        pytest.param(
            InboundFilterFeatures(True, True, True, True, True),
            ["ip-address", "log-message", "trace-metric-name", "cif"],
            id="every_feature",
        ),
    ],
)
def test_get_generic_filters_gates_each_source_on_its_feature(
    default_project: Project,
    factories: Factories,
    filter_features: InboundFilterFeatures,
    expected_ids: list[str],
) -> None:
    for builtin_filter_id, _ in ACTIVE_GENERIC_FILTERS:
        default_project.update_option(f"filters:{builtin_filter_id}", "0")
    default_project.update_option("sentry:blacklisted_ips", ["10.0.0.0/8"])
    default_project.update_option("sentry:log_messages", ["some log"])
    default_project.update_option("sentry:trace_metric_names", ["some.metric"])
    custom_filter = factories.create_project_custom_inbound_filter(
        default_project, conditions=[{"type": "release", "value": ["1.*"]}]
    )

    generic_filters = get_generic_filters(default_project, filter_features)

    if not expected_ids:
        assert generic_filters is None
        return

    assert generic_filters is not None
    assert [f["id"] for f in generic_filters["filters"]] == [
        f"{CUSTOM_INBOUND_FILTER_ID_PREFIX}{custom_filter.id}" if id == "cif" else id
        for id in expected_ids
    ]


@django_db_all
def test_get_generic_filters_omits_gated_sources_without_configuration(
    default_project: Project,
) -> None:
    for builtin_filter_id, _ in ACTIVE_GENERIC_FILTERS:
        default_project.update_option(f"filters:{builtin_filter_id}", "0")

    assert (
        get_generic_filters(default_project, InboundFilterFeatures(True, True, True, True, True))
        is None
    )


@django_db_all
def test_ip_denylist_becomes_a_generic_filter_with_the_native_reason(
    default_project: Project,
) -> None:
    for builtin_filter_id, _ in ACTIVE_GENERIC_FILTERS:
        default_project.update_option(f"filters:{builtin_filter_id}", "0")
    default_project.update_option("sentry:blacklisted_ips", ["10.0.0.0/8", "2001:db8::1"])

    generic_filters = get_generic_filters(
        default_project, InboundFilterFeatures(generic_ip_filter=True)
    )

    assert generic_filters == {
        "version": 1,
        "filters": [
            {
                "id": "ip-address",
                "isEnabled": True,
                "condition": {
                    "op": "cidr",
                    "name": "envelope.client_ip",
                    "value": ["10.0.0.0/8", "2001:db8::1"],
                },
            }
        ],
    }
    assert_relay_accepts_condition(generic_filters["filters"][0]["condition"])


@django_db_all
def test_log_and_trace_metric_lists_become_glob_conditions(default_project: Project) -> None:
    for builtin_filter_id, _ in ACTIVE_GENERIC_FILTERS:
        default_project.update_option(f"filters:{builtin_filter_id}", "0")
    default_project.update_option("sentry:log_messages", ["health check*", "*heartbeat"])
    default_project.update_option("sentry:trace_metric_names", ["debug.*"])

    generic_filters = get_generic_filters(
        default_project,
        InboundFilterFeatures(custom_inbound_filters=True, logs=True, metrics=True),
    )

    assert generic_filters == {
        "version": 1,
        "filters": [
            {
                "id": "log-message",
                "isEnabled": True,
                "condition": {
                    "op": "glob",
                    "name": "log.body",
                    "value": ["health check*", "*heartbeat"],
                },
            },
            {
                "id": "trace-metric-name",
                "isEnabled": True,
                "condition": {"op": "glob", "name": "trace_metric.name", "value": ["debug.*"]},
            },
        ],
    }
    for generic_filter in generic_filters["filters"]:
        assert_relay_accepts_condition(generic_filter["condition"])


CONSOLE_FILTER_REFERENCES = {
    "playstation": {"id": "console-platform-playstation", "isEnabled": True, "condition": None},
    "xbox": {"id": "console-platform-xbox", "isEnabled": True, "condition": None},
}


@django_db_all
def test_console_platform_filters_need_feature(default_project: Project) -> None:
    generic_filters = get_generic_filters(default_project, InboundFilterFeatures())

    assert generic_filters is not None
    assert not [f for f in generic_filters["filters"] if f["id"].startswith("console-platform-")]


@django_db_all
@pytest.mark.parametrize(
    ("enabled_platforms", "filtered_platforms"),
    [
        pytest.param(None, ["playstation", "xbox"], id="no_option"),
        pytest.param([], ["playstation", "xbox"], id="empty_option"),
        pytest.param(["playstation"], ["xbox"], id="playstation_only"),
        pytest.param(["xbox", "nintendo-switch"], ["playstation"], id="xbox_and_switch"),
        pytest.param(["playstation", "xbox"], [], id="playstation_and_xbox"),
    ],
)
def test_console_platform_filters_for_platforms_without_access(
    default_project: Project,
    enabled_platforms: list[str] | None,
    filtered_platforms: list[str],
) -> None:
    for builtin_filter_id, _ in ACTIVE_GENERIC_FILTERS:
        default_project.update_option(f"filters:{builtin_filter_id}", "0")
    if enabled_platforms is not None:
        default_project.organization.update_option(
            "sentry:enabled_console_platforms", enabled_platforms
        )

    generic_filters = get_generic_filters(
        default_project, InboundFilterFeatures(console_platforms=True)
    )

    if not filtered_platforms:
        assert generic_filters is None
        return

    assert generic_filters == {
        "version": 1,
        "filters": [CONSOLE_FILTER_REFERENCES[platform] for platform in filtered_platforms],
    }


@pytest.mark.parametrize("console_filter", CONSOLE_PLATFORM_FILTERS, ids=lambda f: f.platform)
def test_console_platform_filter_conditions_are_valid(
    console_filter: _ConsolePlatformFilter,
) -> None:
    validate_rule_condition(json.dumps(console_filter.condition()))


@pytest.mark.parametrize(
    ("event", "expected_platform"),
    [
        pytest.param(
            {"event.sdk.name": "sentry.native.playstation"}, "playstation", id="ps_native"
        ),
        pytest.param(
            {"event.sdk.name": "sentry.native.playstation.unreal"}, "playstation", id="ps_unreal"
        ),
        pytest.param({"event.sdk.name": "sentry.playstation.crs"}, "playstation", id="ps_relay"),
        pytest.param(
            {"event.sdk.name": "sentry.dotnet.unity", "event.contexts.os.name": "PlayStation"},
            "playstation",
            id="ps_unity_os",
        ),
        pytest.param(
            {"event.sdk.name": "sentry.unity.lite", "event.contexts.os.name": "orbis_08.508.001"},
            "playstation",
            id="ps_orbis_os",
        ),
        pytest.param(
            {"event.sdk.name": "sentry.native.unreal", "event.contexts.os.name": "PS5"},
            "playstation",
            id="ps5_unreal_os",
        ),
        pytest.param({"event.contexts.os.name": "PS5"}, None, id="ps5_os_no_sdk"),
        pytest.param({"event.sdk.name": "sentry.native.xbox.unreal"}, "xbox", id="xbox_unreal"),
        pytest.param({"event.sdk.name": "sentry.native.xbox"}, "xbox", id="xbox_native"),
        pytest.param(
            {"event.sdk.name": "sentry.dotnet.unity", "event.contexts.os.name": "Xbox"},
            "xbox",
            id="xbox_unity_os",
        ),
        pytest.param(
            {"event.sdk.name": "sentry.unity.lite", "event.contexts.os.name": "DurangoOS"},
            "xbox",
            id="xbox_durango_os",
        ),
        pytest.param({"event.sdk.name": "nintendo.crash_report"}, None, id="switch_crash_report"),
        pytest.param({"event.sdk.name": "sentry.native.switch.unity"}, None, id="switch_unity"),
        pytest.param(
            {"event.sdk.name": "sentry.dotnet.unity", "event.contexts.os.name": "Nintendo OS"},
            None,
            id="switch_unity_os",
        ),
        pytest.param(
            {"event.sdk.name": "sentry.javascript.react", "event.contexts.os.name": "Xbox"},
            None,
            id="browser_on_xbox",
        ),
        pytest.param(
            {
                "event.sdk.name": "sentry.javascript.browser",
                "event.contexts.os.name": "PlayStation",
            },
            None,
            id="browser_on_playstation",
        ),
        pytest.param(
            {"event.sdk.name": "sentry.native.wingdk.unreal", "event.contexts.os.name": "Windows"},
            None,
            id="windows_gdk",
        ),
        pytest.param({"event.sdk.name": "sentry.native.unreal"}, None, id="unreal_desktop"),
        pytest.param(
            {"event.sdk.name": "sentry.native", "event.contexts.os.name": "Xbox"},
            None,
            id="native_on_xbox",
        ),
        pytest.param(
            {"event.sdk.name": "sentry.native", "event.contexts.os.name": "Linux"}, None, id="linux"
        ),
    ],
)
def test_console_platform_filter_conditions_match(
    event: Mapping[str, str], expected_platform: str | None
) -> None:
    matched = [f.platform for f in CONSOLE_PLATFORM_FILTERS if relay_matches(f.condition(), event)]

    assert matched == ([expected_platform] if expected_platform else [])
