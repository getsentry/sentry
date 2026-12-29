from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from django.test import override_settings

from sentry.telemetry_classifiers.compile import get_compiled_classifier
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
@override_settings(SENTRY_SELF_HOSTED=False)
class OrganizationTelemetryClassifierCompileTest(APITestCase):
    endpoint = "sentry-api-0-organization-telemetry-classifier-compile"
    method = "post"
    features = {"organizations:classifiers-custom": True}

    @pytest.fixture(autouse=True)
    def mock_seer(self) -> Generator[None]:
        with patch("sentry.telemetry_classifiers.compile.run_oneshot") as run_oneshot:
            run_oneshot.return_value = {
                "status": "ok",
                "question": {"type": "predicate", "instructions": "Compiled instructions"},
                "name": "Refund requested",
                "result_attribute": "refund_requested",
            }
            self.run_oneshot = run_oneshot
            yield

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def payload(self, **kwargs: Any) -> dict[str, Any]:
        return {
            "project": self.project.slug,
            "dataset": "conversation",
            "naturalLanguagePrompt": "refund requests",
            **kwargs,
        }

    def test_requires_feature(self) -> None:
        with self.feature("organizations:classifiers-ui"):
            self.get_error_response(self.organization.slug, **self.payload(), status_code=404)

    def test_respects_hidden_ai_features(self) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)

        with self.feature(self.features):
            self.get_error_response(self.organization.slug, **self.payload(), status_code=403)
        self.run_oneshot.assert_not_called()

    def test_returns_suggestions_without_the_compiled_prompt(self) -> None:
        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, **self.payload())

        compile_id = response.data["compileId"]
        assert response.data == {
            "compileId": compile_id,
            "outputType": "binary",
            "name": "Refund requested",
            "resultAttribute": "refund_requested",
        }
        compiled = get_compiled_classifier(compile_id, self.project)
        assert compiled is not None
        assert compiled.natural_language_prompt == "refund requests"
        assert compiled.compiled_prompt.question.instructions == "Compiled instructions"

    def test_returns_rejections(self) -> None:
        self.run_oneshot.return_value = {
            "status": "rejected",
            "reason": "too_vague",
            "explanation": "It isn't clear what counts as good.",
            "fitting_output_type": None,
        }

        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug, **self.payload(), status_code=400
            )

        assert response.data == {
            "naturalLanguagePrompt": [
                "This prompt is too vague. Describe what should count as a match."
            ],
            "code": "too_vague",
            "explanation": "It isn't clear what counts as good.",
        }

    def test_rejects_invalid_requests(self) -> None:
        for field, value in [
            ("naturalLanguagePrompt", ""),
            ("naturalLanguagePrompt", "a" * 2_001),
            ("dataset", "trace_spans"),
            ("project", "unknown"),
        ]:
            with self.subTest(field=field), self.feature(self.features):
                response = self.get_error_response(
                    self.organization.slug, **self.payload(**{field: value}), status_code=400
                )

                assert field in response.data
        self.run_oneshot.assert_not_called()

    def test_requires_project_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        payload = self.payload()
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        self.login_as(member)

        with self.feature(self.features):
            response = self.get_error_response(self.organization.slug, **payload, status_code=400)

        assert response.data["project"] == ["Insufficient access to project"]
        self.run_oneshot.assert_not_called()

    def test_member_can_compile(self) -> None:
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        self.login_as(member)

        with self.feature(self.features):
            self.get_success_response(self.organization.slug, **self.payload())
