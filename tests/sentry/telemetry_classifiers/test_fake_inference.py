from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from sentry.models.organization import Organization
from sentry.telemetry_classifiers.definitions import resolve_prebuilt_definition
from sentry.telemetry_classifiers.fake_inference import MATCH_PROBABILITY
from sentry.telemetry_classifiers.inference import classify
from sentry.testutils.helpers.options import override_options

ORGANIZATION = Organization(id=1, slug="org-slug")
FRUSTRATED = resolve_prebuilt_definition("conversation_frustrated_user", "conversation")


@pytest.mark.django_db
@patch("sentry.telemetry_classifiers.inference.run_oneshot")
def test_classify_uses_fake_behind_option(run_oneshot: MagicMock) -> None:
    events: list[dict[str, Any]] = [{"role": "user", "content": "this is useless"}]
    with override_options({"telemetry-classifiers.fake-inference.enabled": True}):
        result = classify(FRUSTRATED, events, ORGANIZATION)

    run_oneshot.assert_not_called()
    assert result["probability"] == MATCH_PROBABILITY


@pytest.mark.django_db
@patch("sentry.telemetry_classifiers.inference.run_oneshot")
def test_classify_calls_seer_by_default(run_oneshot: MagicMock) -> None:
    run_oneshot.return_value = {"type": "predicate", "name": "match", "probability": 0.1}

    classify(FRUSTRATED, [{"role": "user", "content": "useless"}], ORGANIZATION)

    run_oneshot.assert_called_once()
