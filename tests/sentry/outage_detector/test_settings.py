import logging

import pytest

from sentry import options
from sentry.outage_detector.client_classes import CLIENT_CLASSES
from sentry.outage_detector.outcomes import Outcome
from sentry.outage_detector.settings import (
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
        {"recent_call_rate_weight": 0},
        {"org_min_failed_share": 0},
        {"org_min_failed_share": 1.5},
        {"org_min_calls": 5, "org_min_failed_share": 1.5},
    ],
)
def test_parse_settings_rejects_bad_overrides(
    overrides: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="sentry.outage_detector.settings"):
        assert parse_settings(overrides) == DEFAULT_SETTINGS
    assert [r.message for r in caplog.records] == ["outage_detector.bad_settings"]


def test_every_class_has_a_registered_thresholds_option() -> None:
    for client_class in CLIENT_CLASSES:
        assert options.lookup_key(client_class.thresholds_option).default() == {}


def test_load_settings_reads_the_option() -> None:
    with override_options({"outage_detector.thresholds.backend": {"org_min_calls": 7}}):
        assert load_settings("outage_detector.thresholds.backend").org_min_calls == 7


def test_load_failure_outcomes_skips_unknown_values() -> None:
    with override_options({"outage_detector.failure_outcomes": ["4xx", "teapot"]}):
        assert load_failure_outcomes() == {Outcome.CLIENT_ERROR}
