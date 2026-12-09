import logging

import pytest

from sentry import options
from sentry.dependency_health.client_classes import CLIENT_CLASSES
from sentry.dependency_health.outcomes import Outcome
from sentry.dependency_health.settings import (
    DEFAULT_SETTINGS,
    ClassSettings,
    load_failure_outcomes,
    load_settings,
    parse_settings,
)
from sentry.testutils.helpers.options import override_options


def test_parse_settings_overrides_by_name() -> None:
    assert parse_settings({"org_min_calls": 5, "org_min_failed_share": 1}) == ClassSettings(
        org_min_calls=5, org_min_failed_share=1.0
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"nope": 1},
        {"org_min_calls": 2.5},
        {"org_min_real_failures": True},
        {"org_min_calls": -1},
        {"recent_span_seconds": 0},
        {"org_min_failed_share": 0},
        {"org_min_failed_share": 1.5},
        {"org_min_calls": 5, "org_min_failed_share": 1.5},
    ],
)
def test_parse_settings_rejects_bad_overrides(
    overrides: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="sentry.dependency_health.settings"):
        assert parse_settings(overrides) == DEFAULT_SETTINGS
    assert [r.message for r in caplog.records] == ["dependency_health.bad_settings"]


def test_every_class_has_a_registered_thresholds_option() -> None:
    for client_class in CLIENT_CLASSES:
        assert options.lookup_key(client_class.thresholds_option).default() == {}


def test_load_settings_reads_the_option() -> None:
    with override_options({"dependency_health.thresholds.backend": {"org_min_calls": 7}}):
        assert load_settings("dependency_health.thresholds.backend").org_min_calls == 7


def test_load_failure_outcomes_skips_unknown_values() -> None:
    with override_options({"dependency_health.failure_outcomes": ["4xx", "teapot"]}):
        assert load_failure_outcomes() == {Outcome.CLIENT_ERROR}
