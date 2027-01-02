from typing import Any

from django.test import override_settings

from sentry.telemetry_classifiers.compile import CompiledClassifier, save_compiled_classifier
from sentry.telemetry_classifiers.compiled_prompt import PredicateQuestion, SeerDecisionPrompt
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
@override_settings(SENTRY_SELF_HOSTED=False)
class OrganizationTelemetryClassifierPreviewTest(APITestCase):
    endpoint = "sentry-api-0-organization-telemetry-classifier-preview"
    method = "post"
    features = {
        "organizations:classifiers-ui": True,
        "organizations:classifiers-custom": True,
        "organizations:classifier-conversation-frustrated-user-visible": True,
    }

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def payload(self, **kwargs: Any) -> dict[str, Any]:
        return {
            "project": self.project.id,
            "dataset": "conversation",
            "filterQuery": "conversation.errors:>0",
            "prebuiltClassifierKey": "conversation_frustrated_user",
            **kwargs,
        }

    def custom_payload(self, compile_id: str) -> dict[str, Any]:
        payload = self.payload(compileId=compile_id)
        del payload["prebuiltClassifierKey"]
        return payload

    def test_requires_feature(self) -> None:
        with self.feature("organizations:classifiers-custom"):
            self.get_error_response(self.organization.slug, **self.payload(), status_code=404)

    def test_previews_a_prebuilt_classifier(self) -> None:
        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, **self.payload())

        assert response.data["total"] == 400
        assert [match["title"] for match in response.data["matches"]] == [
            "Summarize Q2 revenue trends",
            "Debug failing auth middleware",
            "Draft onboarding email sequence",
            "Plan the database migration",
        ]
        assert {match["projectId"] for match in response.data["matches"]} == {self.project.id}
        assert not TelemetryClassifier.objects.exists()

    def test_previews_a_compiled_classifier(self) -> None:
        compile_id = save_compiled_classifier(
            CompiledClassifier(
                natural_language_prompt="refund requests",
                dataset="conversation",
                compiled_prompt=SeerDecisionPrompt(
                    runner="seer_decision",
                    version=1,
                    question=PredicateQuestion(
                        type="predicate", instructions="Compiled instructions"
                    ),
                ),
                name="Refund requested",
                result_attribute="refund_requested",
            ),
            self.project,
        )

        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, **self.custom_payload(compile_id)
            )

        assert response.data["total"] == 400

    def test_rejects_an_expired_compiled_classifier(self) -> None:
        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug, **self.custom_payload("expired"), status_code=400
            )

        assert response.data == {
            "compileId": ["This compiled prompt doesn't exist or has expired."]
        }

    def test_requires_exactly_one_classifier(self) -> None:
        payload = self.payload()
        del payload["prebuiltClassifierKey"]

        for sources in (
            {},
            {"compileId": "1", "prebuiltClassifierKey": "conversation_frustrated_user"},
        ):
            with self.subTest(sources=sources), self.feature(self.features):
                response = self.get_error_response(
                    self.organization.slug, **payload, **sources, status_code=400
                )

                assert response.data["nonFieldErrors"] == [
                    "Pass exactly one of prebuiltClassifierKey or compileId."
                ]

    def test_rejects_invalid_requests(self) -> None:
        for field, value in [
            ("prebuiltClassifierKey", "unknown"),
            ("filterQuery", "conversation.errors:many"),
            ("project", "unknown"),
        ]:
            with self.subTest(field=field), self.feature(self.features):
                response = self.get_error_response(
                    self.organization.slug, **self.payload(**{field: value}), status_code=400
                )

                assert field in response.data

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
