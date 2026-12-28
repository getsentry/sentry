import logging

import msgspec
import pytest

from sentry import options
from sentry.outage_detector.client_classes import BACKEND, BROWSER, CLIENT_CLASSES, MOBILE
from sentry.outage_detector.outcomes import Outcome
from sentry.outage_detector.settings import (
    DEFAULT_SETTINGS,
    ClassSettings,
    fit_ready_waits,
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


@pytest.mark.parametrize(
    "overrides,window_seconds,fits",
    [
        ({}, 30, True),
        ({"ready_max_wait": 300}, 30, True),
        ({"ready_max_wait": 301}, 30, False),
        ({"ready_volume_windows": 18}, 30, True),
        ({"ready_volume_windows": 19}, 30, False),
        ({"ready_fixed_delay": 840}, 30, True),
        ({"ready_fixed_delay": 841}, 30, False),
        ({"ready_fixed_delay": 840}, 60, False),
    ],
)
def test_fit_ready_waits(
    overrides: dict[str, int], window_seconds: int, fits: bool, caplog: pytest.LogCaptureFixture
) -> None:
    settings = msgspec.structs.replace(ClassSettings(org_min_calls=7), **overrides)
    with caplog.at_level(logging.ERROR, logger="sentry.outage_detector.settings"):
        fitted = fit_ready_waits(settings, window_seconds)
    assert fitted == (settings if fits else DEFAULT_SETTINGS)
    assert [r.message for r in caplog.records] == ([] if fits else ["outage_detector.bad_settings"])


def test_every_class_has_a_registered_thresholds_option() -> None:
    for client_class in CLIENT_CLASSES:
        assert options.lookup_key(client_class.thresholds_option).default() == {}


def test_load_settings_reads_the_option() -> None:
    with override_options({"outage_detector.thresholds.backend": {"org_min_calls": 7}}):
        assert load_settings("outage_detector.thresholds.backend").org_min_calls == 7


def test_class_defaults_apply_under_the_option() -> None:
    assert BACKEND.default_settings.fast_confirm_seconds == 60
    assert MOBILE.default_settings.fast_confirm_seconds == 90
    assert BROWSER.default_settings.fast_confirm_seconds == 90
    option = MOBILE.thresholds_option
    with override_options({option: {"org_min_calls": 7}}):
        settings = load_settings(option, MOBILE.default_settings)
    assert (settings.org_min_calls, settings.fast_confirm_seconds) == (7, 90)
    with override_options({option: {"fast_confirm_seconds": 120}}):
        assert load_settings(option, MOBILE.default_settings).fast_confirm_seconds == 120


def test_bad_overrides_fall_back_to_the_class_defaults() -> None:
    defaults = MOBILE.default_settings
    assert parse_settings({"org_min_calls": -1}, defaults) == defaults
    too_long = msgspec.structs.replace(defaults, ready_fixed_delay=841)
    assert fit_ready_waits(too_long, 30, defaults) == defaults


def test_load_failure_outcomes_skips_unknown_values() -> None:
    with override_options({"outage_detector.failure_outcomes": ["4xx", "teapot"]}):
        assert load_failure_outcomes() == {Outcome.CLIENT_ERROR}
