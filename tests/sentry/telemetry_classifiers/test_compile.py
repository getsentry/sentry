from collections.abc import Generator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from rest_framework.exceptions import APIException, Throttled, ValidationError
from urllib3.exceptions import TimeoutError as Urllib3TimeoutError

from sentry.seer.models.seer_api_models import SeerApiError
from sentry.telemetry_classifiers.compile import (
    COMPILED_CLASSIFIER_TTL,
    CompiledClassifier,
    _compiled_key,
    compile_classifier,
    get_compiled_classifier,
    save_compiled_classifier,
)
from sentry.telemetry_classifiers.compiled_prompt import SeerDecisionPrompt
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.utils.redis import redis_clusters

QUESTION = {"type": "predicate", "instructions": "Did the user ask for a refund?"}
COMPILED_RESULT = {
    "status": "ok",
    "question": QUESTION,
    "name": "Refund requested",
    "result_attribute": "refund_requested",
}
COMPILED = CompiledClassifier(
    natural_language_prompt="refund requests",
    dataset="conversation",
    compiled_prompt=SeerDecisionPrompt.parse_obj(
        {"runner": "seer_decision", "version": 1, "question": QUESTION}
    ),
    name="Refund requested",
    result_attribute="refund_requested",
)


class CompileClassifierTest(TestCase):
    @pytest.fixture(autouse=True)
    def mock_seer(self) -> Generator[None]:
        with patch("sentry.telemetry_classifiers.compile.run_oneshot") as run_oneshot:
            self.run_oneshot = run_oneshot
            yield

    def compile(self) -> CompiledClassifier:
        return compile_classifier("refund requests", "conversation", self.project, self.user.id)

    def test_compiles_prompt(self) -> None:
        self.run_oneshot.return_value = COMPILED_RESULT

        assert self.compile() == COMPILED
        self.run_oneshot.assert_called_once_with(
            "telemetry_classifier_compile",
            {
                "custom_prompt": "refund requests",
                "dataset": "conversation",
                "allowed_output_types": ["binary"],
            },
            self.organization,
            user_id=self.user.id,
            timeout=30,
        )

    @patch("sentry.telemetry_classifiers.compile.metrics.incr")
    def test_returns_rejections_on_the_prompt_field(self, mock_incr: MagicMock) -> None:
        self.run_oneshot.return_value = {
            "status": "rejected",
            "reason": "unsupported_output_type",
            "explanation": "This asks for a topic.",
            "fitting_output_type": "choice",
        }

        with pytest.raises(ValidationError) as error:
            self.compile()

        assert error.value.detail == {
            "naturalLanguagePrompt": ["Only yes or no questions are supported."],
            "code": "unsupported_output_type",
            "explanation": "This asks for a topic.",
        }
        mock_incr.assert_any_call(
            "telemetry_classifiers.compile",
            tags={"outcome": "unsupported_output_type", "fitting_output_type": "choice"},
        )

    def test_maps_seer_failures_to_responses(self) -> None:
        failures: list[tuple[Exception, int]] = [
            (Urllib3TimeoutError("timed out"), 503),
            (SeerApiError("failed", 500), 503),
            (SeerApiError("slow down", 429), 429),
            (SeerApiError("bad payload", 400), 502),
        ]
        for failure, status_code in failures:
            with self.subTest(failure=failure):
                self.run_oneshot.side_effect = failure

                with pytest.raises(APIException) as error:
                    self.compile()

                assert error.value.status_code == status_code

    @freeze_time("2026-01-01 12:00:00")
    @patch("sentry.telemetry_classifiers.compile.USER_COMPILES_PER_MINUTE", 1)
    def test_limits_compiles_per_user(self) -> None:
        self.run_oneshot.return_value = COMPILED_RESULT
        other_user = self.create_user()

        self.compile()
        with pytest.raises(Throttled):
            self.compile()
        compile_classifier("refund requests", "conversation", self.project, other_user.id)

        assert self.run_oneshot.call_count == 2

    @freeze_time("2026-01-01 12:00:00")
    @patch("sentry.telemetry_classifiers.compile.ORGANIZATION_COMPILES_PER_HOUR", 1)
    def test_limits_compiles_per_organization(self) -> None:
        self.run_oneshot.return_value = COMPILED_RESULT
        other_project = self.create_project(organization=self.create_organization())

        self.compile()
        with pytest.raises(Throttled):
            compile_classifier("refund requests", "conversation", self.project, None)
        compile_classifier("refund requests", "conversation", other_project, None)

        assert self.run_oneshot.call_count == 2

    def test_rejects_malformed_answers(self) -> None:
        answers: list[dict[str, Any]] = [
            {},
            {**COMPILED_RESULT, "question": {"type": "choice", "instructions": "Which topic?"}},
            {"status": "rejected", "reason": "unknown", "explanation": "No."},
        ]
        for answer in answers:
            with self.subTest(answer=answer):
                self.run_oneshot.return_value = answer

                with pytest.raises(APIException) as error:
                    self.compile()

                assert error.value.status_code == 502


class CompiledClassifierStorageTest(TestCase):
    def test_returns_saved_classifier(self) -> None:
        compile_id = save_compiled_classifier(COMPILED, self.project)

        assert get_compiled_classifier(compile_id, self.project) == COMPILED
        ttl = redis_clusters.get("default").ttl(_compiled_key(self.project, compile_id))
        assert 0 < ttl <= COMPILED_CLASSIFIER_TTL.total_seconds()

    def test_hides_classifiers_of_other_projects(self) -> None:
        compile_id = save_compiled_classifier(COMPILED, self.project)

        assert get_compiled_classifier(compile_id, self.create_project()) is None

    def test_returns_none_for_unknown_ids(self) -> None:
        assert get_compiled_classifier("unknown", self.project) is None
