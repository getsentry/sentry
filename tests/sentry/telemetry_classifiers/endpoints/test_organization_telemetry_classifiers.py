from collections.abc import Generator
from dataclasses import replace
from typing import Any
from unittest.mock import patch

import pytest
from django.test import override_settings

from sentry.telemetry_classifiers.compile import CompiledClassifier, save_compiled_classifier
from sentry.telemetry_classifiers.compiled_prompt import SeerDecisionPrompt
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.prebuilt import PREBUILT_CLASSIFIERS
from sentry.telemetry_classifiers.processors import messages
from sentry.telemetry_classifiers.types import (
    Dataset,
    PrebuiltClassifier,
    PrebuiltClassifierAvailability,
    TelemetryClassifierOutputType,
    TelemetryClassifierStatus,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class OrganizationTelemetryClassifiersTest(APITestCase):
    endpoint = "sentry-api-0-organization-telemetry-classifiers"
    features = {"organizations:classifiers-ui": True}

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_requires_feature(self) -> None:
        self.create_telemetry_classifier()

        self.get_error_response(self.organization.slug, status_code=404)

    def test_lists_classifiers(self) -> None:
        enabled = self.create_telemetry_classifier(
            name="Frustration",
            result_attribute="frustration",
            filter_query="gen_ai.agent.name:support",
            created_by_id=self.user.id,
        )
        disabled = self.create_telemetry_classifier(
            name="Refusals", status=TelemetryClassifierStatus.DISABLED
        )

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug)

        assert [c["id"] for c in response.data] == [str(enabled.id), str(disabled.id)]
        enabled_data, disabled_data = response.data
        assert enabled_data.pop("createdBy")["id"] == str(self.user.id)
        assert enabled_data == {
            "id": str(enabled.id),
            "projectId": str(self.project.id),
            "name": "Frustration",
            "resultAttribute": "frustration",
            "dataset": "conversation",
            "filterQuery": "gen_ai.agent.name:support",
            "status": "enabled",
            "prebuiltClassifierKey": "conversation_user_frustration",
            "prebuiltClassifierName": "Agent not helpful",
            "prebuiltClassifierDescription": "When your agent fails to give users what they asked for.",
            "naturalLanguagePrompt": None,
            "outputType": "binary",
            "binaryThreshold": 0.8,
            "dateAdded": enabled.date_added,
            "dateUpdated": enabled.date_updated,
        }
        assert disabled_data["status"] == "disabled"
        assert disabled_data["createdBy"] is None

    def test_lists_custom_classifiers_without_their_compiled_prompt(self) -> None:
        self.create_telemetry_classifier(
            prebuilt_classifier_key=None,
            natural_language_prompt="Is the user frustrated?",
            compiled_prompt={
                "runner": "seer_decision",
                "version": 1,
                "question": {"type": "predicate", "instructions": "Compiled instructions"},
            },
            output_type=TelemetryClassifierOutputType.BINARY,
        )

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug)

        (data,) = response.data
        assert data["prebuiltClassifierKey"] is None
        assert data["prebuiltClassifierName"] is None
        assert data["prebuiltClassifierDescription"] is None
        assert data["naturalLanguagePrompt"] == "Is the user frustrated?"
        assert data["outputType"] == "binary"
        assert data["binaryThreshold"] == 0.8
        assert "Compiled instructions" not in response.content.decode()

    def test_hides_and_reports_classifiers_with_invalid_definition(self) -> None:
        valid = self.create_telemetry_classifier()
        invalid = self.create_telemetry_classifier(prebuilt_classifier_key="removed_classifier")

        with (
            self.feature(self.features),
            self.assertLogs("sentry.telemetry_classifiers.definitions", "ERROR") as logs,
        ):
            response = self.get_success_response(self.organization.slug)

        assert [c["id"] for c in response.data] == [str(valid.id)]
        assert logs.records[0].__dict__["classifier_id"] == invalid.id

    def test_sorts_newest_first_with_disabled_last(self) -> None:
        oldest = self.create_telemetry_classifier()
        disabled = self.create_telemetry_classifier(status=TelemetryClassifierStatus.DISABLED)
        newest = self.create_telemetry_classifier()

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug)

        assert [c["id"] for c in response.data] == [
            str(newest.id),
            str(oldest.id),
            str(disabled.id),
        ]

    def test_filters_by_project(self) -> None:
        other_project = self.create_project(organization=self.organization, teams=[self.team])
        self.create_telemetry_classifier()
        other = self.create_telemetry_classifier(project=other_project)

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, project=[other_project.id])

        assert [c["id"] for c in response.data] == [str(other.id)]

    def test_free_text_matches_name_or_result_attribute(self) -> None:
        by_name = self.create_telemetry_classifier(
            name="User Frustration", result_attribute="sentiment"
        )
        by_attribute = self.create_telemetry_classifier(
            name="Mood", result_attribute="user.frustrated"
        )
        self.create_telemetry_classifier(name="Refusals", result_attribute="refusal")

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, query=" FRUSTRAT ")

        assert [c["id"] for c in response.data] == [str(by_attribute.id), str(by_name.id)]

    def test_filters_by_name(self) -> None:
        exact = self.create_telemetry_classifier(name="Frustration", result_attribute="a")
        wildcard = self.create_telemetry_classifier(name="User Frustration", result_attribute="b")
        other = self.create_telemetry_classifier(name="Refusals", result_attribute="c")

        with self.feature(self.features):
            exact_response = self.get_success_response(
                self.organization.slug, query="name:frustration"
            )
            wildcard_response = self.get_success_response(
                self.organization.slug, query="name:*frustration"
            )
            negated_response = self.get_success_response(
                self.organization.slug, query="!name:frustration"
            )

        assert [c["id"] for c in exact_response.data] == [str(exact.id)]
        assert [c["id"] for c in wildcard_response.data] == [str(wildcard.id), str(exact.id)]
        assert [c["id"] for c in negated_response.data] == [str(other.id), str(wildcard.id)]

    def test_filters_by_name_with_wildcards(self) -> None:
        frustration = self.create_telemetry_classifier(
            name="User Frustration", result_attribute="a"
        )
        refusals = self.create_telemetry_classifier(name="Refusals", result_attribute="b")
        sentiment = self.create_telemetry_classifier(name="Sentiment", result_attribute="c")

        with self.feature(self.features):
            negated_response = self.get_success_response(
                self.organization.slug, query="!name:*frustr*"
            )
            list_response = self.get_success_response(
                self.organization.slug, query="name:[*frustr*, refusals]"
            )
            middle_response = self.get_success_response(
                self.organization.slug, query="name:sen*ent"
            )

        assert [c["id"] for c in negated_response.data] == [str(sentiment.id), str(refusals.id)]
        assert [c["id"] for c in list_response.data] == [str(refusals.id), str(frustration.id)]
        assert [c["id"] for c in middle_response.data] == [str(sentiment.id)]

    def test_filters_by_attribute(self) -> None:
        first = self.create_telemetry_classifier(result_attribute="user.frustrated")
        second = self.create_telemetry_classifier(result_attribute="refusal")
        self.create_telemetry_classifier(result_attribute="sentiment")

        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, query="attribute:[user.frustrated, refusal]"
            )

        assert [c["id"] for c in response.data] == [str(second.id), str(first.id)]

    def test_filters_by_status(self) -> None:
        enabled = self.create_telemetry_classifier(result_attribute="enabled")
        disabled = self.create_telemetry_classifier(
            result_attribute="disabled", status=TelemetryClassifierStatus.DISABLED
        )

        with self.feature(self.features):
            enabled_response = self.get_success_response(
                self.organization.slug, query="status:enabled"
            )
            not_enabled_response = self.get_success_response(
                self.organization.slug, query="!status:enabled"
            )

        assert [c["id"] for c in enabled_response.data] == [str(enabled.id)]
        assert [c["id"] for c in not_enabled_response.data] == [str(disabled.id)]

    def test_filters_by_dataset(self) -> None:
        spans_prebuilt = PrebuiltClassifier(
            key="spans_classifier",
            dataset=Dataset.TRACE_SPANS,
            output_type=TelemetryClassifierOutputType.BINARY,
            name="Spans",
            description="Classifies spans.",
            result_attribute="spans",
            processor=messages,
            binary_threshold=0.8,
        )
        conversation = self.create_telemetry_classifier(result_attribute="conversation")
        spans = self.create_telemetry_classifier(
            result_attribute="spans",
            dataset=Dataset.TRACE_SPANS,
            prebuilt_classifier_key=spans_prebuilt.key,
        )

        with (
            patch.dict(PREBUILT_CLASSIFIERS, {spans_prebuilt.key: spans_prebuilt}),
            self.feature(self.features),
        ):
            response = self.get_success_response(
                self.organization.slug, query="dataset:trace_spans"
            )
            excluded_response = self.get_success_response(
                self.organization.slug, query="!dataset:[trace_spans]"
            )

        assert [c["id"] for c in response.data] == [str(spans.id)]
        assert [c["id"] for c in excluded_response.data] == [str(conversation.id)]

    def test_combines_filters_and_free_text(self) -> None:
        match = self.create_telemetry_classifier(name="Frustration", result_attribute="a")
        self.create_telemetry_classifier(
            name="Frustration",
            result_attribute="b",
            status=TelemetryClassifierStatus.DISABLED,
        )
        self.create_telemetry_classifier(name="Refusals", result_attribute="c")

        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, query="status:enabled frustr"
            )

        assert [c["id"] for c in response.data] == [str(match.id)]

    def test_rejects_unknown_key(self) -> None:
        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug, query="prompt:foo", status_code=400
            )

        assert "query" in response.data

    def test_rejects_unsupported_operator(self) -> None:
        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug, query="!name:[a, b]", status_code=400
            )

        assert "query" in response.data

    def test_empty_query_returns_all(self) -> None:
        first = self.create_telemetry_classifier(result_attribute="first")
        second = self.create_telemetry_classifier(result_attribute="second")

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, query="")

        assert [c["id"] for c in response.data] == [str(second.id), str(first.id)]

    def test_excludes_other_organizations(self) -> None:
        own = self.create_telemetry_classifier()
        other_org = self.create_organization()
        self.create_telemetry_classifier(project=self.create_project(organization=other_org))

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, project=[-1])

        assert [c["id"] for c in response.data] == [str(own.id)]

    def test_excludes_inaccessible_projects(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        hidden_project = self.create_project(
            organization=self.organization, teams=[self.create_team(organization=self.organization)]
        )
        visible = self.create_telemetry_classifier()
        self.create_telemetry_classifier(project=hidden_project)
        self.login_as(member)

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, project=[-1])

        assert [c["id"] for c in response.data] == [str(visible.id)]

    def test_paginates(self) -> None:
        older = self.create_telemetry_classifier()
        newer = self.create_telemetry_classifier()

        with self.feature(self.features):
            first = self.get_success_response(self.organization.slug, per_page=1)
            assert [c["id"] for c in first.data] == [str(newer.id)]

            second = self.get_success_response(
                self.organization.slug, per_page=1, cursor=self.get_cursor_headers(first)[1]
            )

        assert [c["id"] for c in second.data] == [str(older.id)]


@cell_silo_test
class OrganizationTelemetryClassifiersCreateTest(APITestCase):
    endpoint = "sentry-api-0-organization-telemetry-classifiers"
    method = "post"
    features = {"organizations:classifiers-ui": True}

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def payload(self, **overrides: Any) -> dict[str, Any]:
        return {
            "project": self.project.id,
            "name": "Frustration",
            "resultAttribute": "frustration",
            "dataset": "conversation",
            "filterQuery": "gen_ai.agent.name:support",
            "prebuiltClassifierKey": "conversation_user_frustration",
            **overrides,
        }

    def test_requires_feature(self) -> None:
        self.get_error_response(self.organization.slug, **self.payload(), status_code=404)

        assert not TelemetryClassifier.objects.exists()

    def test_creates_prebuilt_classifier(self) -> None:
        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, **self.payload(), status_code=201
            )

        classifier = TelemetryClassifier.objects.get(id=response.data["id"])
        assert classifier.project_id == self.project.id
        assert classifier.created_by_id == self.user.id
        assert response.data.pop("createdBy")["id"] == str(self.user.id)
        assert response.data == {
            "id": str(classifier.id),
            "projectId": str(self.project.id),
            "name": "Frustration",
            "resultAttribute": "frustration",
            "dataset": "conversation",
            "filterQuery": "gen_ai.agent.name:support",
            "status": "enabled",
            "prebuiltClassifierKey": "conversation_user_frustration",
            "prebuiltClassifierName": "Agent not helpful",
            "prebuiltClassifierDescription": "When your agent fails to give users what they asked for.",
            "naturalLanguagePrompt": None,
            "outputType": "binary",
            "binaryThreshold": 0.8,
            "dateAdded": classifier.date_added,
            "dateUpdated": classifier.date_updated,
        }

    def test_accepts_project_slug_and_optional_fields(self) -> None:
        payload = self.payload(project=self.project.slug, status="disabled")
        del payload["filterQuery"]

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, **payload, status_code=201)

        assert response.data["projectId"] == str(self.project.id)
        assert response.data["status"] == "disabled"
        assert response.data["filterQuery"] == ""

    def test_requires_name_and_result_attribute(self) -> None:
        payload = self.payload()
        del payload["name"], payload["resultAttribute"]

        with self.feature(self.features):
            response = self.get_error_response(self.organization.slug, **payload, status_code=400)

        assert response.data == {
            "name": ["This field is required."],
            "resultAttribute": ["This field is required."],
        }

    def test_custom_classifier_requires_its_feature(self) -> None:
        custom = self.payload(naturalLanguagePrompt="Is the user frustrated?")
        del custom["prebuiltClassifierKey"]

        with self.feature(self.features):
            response = self.get_error_response(self.organization.slug, **custom, status_code=400)

        assert response.data["nonFieldErrors"] == ["Custom classifiers aren't available."]
        assert not TelemetryClassifier.objects.exists()

    def test_rejects_unknown_prebuilt_classifier_key(self) -> None:
        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug,
                **self.payload(prebuiltClassifierKey="unknown"),
                status_code=400,
            )

        assert "prebuiltClassifierKey" in response.data
        assert not TelemetryClassifier.objects.exists()

    def test_experimental_prebuilt_classifier_requires_its_feature(self) -> None:
        key = "conversation_refusal"
        experimental = replace(
            PREBUILT_CLASSIFIERS[key], availability=PrebuiltClassifierAvailability.EXPERIMENTAL
        )
        payload = self.payload(prebuiltClassifierKey=key)

        with patch.dict(PREBUILT_CLASSIFIERS, {key: experimental}), self.feature(self.features):
            response = self.get_error_response(self.organization.slug, **payload, status_code=400)
            assert response.data["prebuiltClassifierKey"] == [f'"{key}" is not a valid choice.']

            with self.feature("organizations:classifier-conversation-refusal-visible"):
                self.get_success_response(self.organization.slug, **payload, status_code=201)

    def test_deprecated_prebuilt_classifier_only_keeps_existing(self) -> None:
        key = "conversation_refusal"
        deprecated = replace(
            PREBUILT_CLASSIFIERS[key], availability=PrebuiltClassifierAvailability.DEPRECATED
        )
        existing = self.create_telemetry_classifier(prebuilt_classifier_key=key)

        with patch.dict(PREBUILT_CLASSIFIERS, {key: deprecated}), self.feature(self.features):
            self.get_error_response(
                self.organization.slug, **self.payload(prebuiltClassifierKey=key), status_code=400
            )
            response = self.get_success_response(self.organization.slug, method="get")

        assert [c["id"] for c in response.data] == [str(existing.id)]
        assert response.data[0]["prebuiltClassifierName"] == "Agent refused"

    def test_rejects_prebuilt_classifier_for_other_dataset(self) -> None:
        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug, **self.payload(dataset="trace_spans"), status_code=400
            )

        assert response.data["prebuiltClassifierKey"] == [
            "This prebuilt classifier doesn't support this dataset."
        ]
        assert not TelemetryClassifier.objects.exists()

    def test_rejects_duplicate_result_attribute_in_project(self) -> None:
        self.create_telemetry_classifier(project=self.project, result_attribute="frustration")
        other_project = self.create_project(organization=self.organization, teams=[self.team])

        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug, **self.payload(), status_code=400
            )
            assert "resultAttribute" in response.data

            self.get_success_response(
                self.organization.slug, **self.payload(project=other_project.id), status_code=201
            )

    def test_rejects_result_attribute_taken_during_the_request(self) -> None:
        self.create_telemetry_classifier(project=self.project, result_attribute="frustration")

        with (
            self.feature(self.features),
            patch(
                "sentry.telemetry_classifiers.serializers._is_result_attribute_taken",
                side_effect=[False, True],
            ),
        ):
            response = self.get_error_response(
                self.organization.slug, **self.payload(), status_code=400
            )

        assert response.data == {
            "resultAttribute": ["Another classifier in this project uses this attribute."]
        }
        assert TelemetryClassifier.objects.count() == 1

    def test_rejects_invalid_result_attribute(self) -> None:
        invalid = ["", "Frustration", "user frustration", ".frustration", "a..b", "a.", "é"]

        with self.feature(self.features):
            for result_attribute in invalid:
                response = self.get_error_response(
                    self.organization.slug,
                    **self.payload(resultAttribute=result_attribute),
                    status_code=400,
                )
                assert "resultAttribute" in response.data, result_attribute

        assert not TelemetryClassifier.objects.exists()

    def test_accepts_dotted_result_attribute(self) -> None:
        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug,
                **self.payload(resultAttribute="agent.user_frustration_2"),
                status_code=201,
            )

        assert response.data["resultAttribute"] == "agent.user_frustration_2"

    def test_accepts_conversation_aggregate_filter(self) -> None:
        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug,
                **self.payload(filterQuery="gen_ai.tool.name:search OR conversation.errors:>0"),
                status_code=201,
            )

        assert response.data["filterQuery"] == "gen_ai.tool.name:search OR conversation.errors:>0"

    def test_rejects_invalid_filter_query(self) -> None:
        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug,
                **self.payload(filterQuery="(gen_ai.agent.name:support"),
                status_code=400,
            )

        assert "filterQuery" in response.data
        assert not TelemetryClassifier.objects.exists()

    def test_rejects_project_in_other_organization(self) -> None:
        other_project = self.create_project(organization=self.create_organization())

        with self.feature(self.features):
            response = self.get_error_response(
                self.organization.slug, **self.payload(project=other_project.id), status_code=400
            )

        assert response.data["project"] == ["Invalid project"]
        assert not TelemetryClassifier.objects.exists()

    def test_member_can_create(self) -> None:
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        self.login_as(member)

        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, **self.payload(), status_code=201
            )

        assert response.data["createdBy"]["id"] == str(member.id)

    def test_requires_project_access(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        # Build the payload first: the lazy team fixture adds every existing member to the team.
        payload = self.payload()
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        self.login_as(member)

        with self.feature(self.features):
            response = self.get_error_response(self.organization.slug, **payload, status_code=400)

        assert response.data["project"] == ["Insufficient access to project"]
        assert not TelemetryClassifier.objects.exists()

    def test_team_admin_can_create(self) -> None:
        team_admin = self.create_user()
        self.create_member(
            organization=self.organization,
            user=team_admin,
            role="member",
            team_roles=[(self.team, "admin")],
        )
        self.login_as(team_admin)

        with self.feature(self.features):
            response = self.get_success_response(
                self.organization.slug, **self.payload(), status_code=201
            )

        assert response.data["createdBy"]["id"] == str(team_admin.id)


@cell_silo_test
@override_settings(SENTRY_SELF_HOSTED=False)
class OrganizationTelemetryClassifiersCreateCustomTest(APITestCase):
    endpoint = "sentry-api-0-organization-telemetry-classifiers"
    method = "post"
    features = {
        "organizations:classifiers-ui": True,
        "organizations:classifiers-custom": True,
    }
    question = {"type": "predicate", "instructions": "Did the user ask for a refund?"}
    compiled_prompt = {"runner": "seer_decision", "version": 1, "question": question}

    @pytest.fixture(autouse=True)
    def mock_seer(self) -> Generator[None]:
        with patch("sentry.telemetry_classifiers.compile.run_oneshot") as run_oneshot:
            run_oneshot.return_value = {
                "status": "ok",
                "question": self.question,
                "name": "Refund requested",
                "result_attribute": "refund_requested",
            }
            self.run_oneshot = run_oneshot
            yield

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def payload(self, **overrides: Any) -> dict[str, Any]:
        return {"project": self.project.id, "dataset": "conversation", **overrides}

    def compile(self, **overrides: Any) -> str:
        compiled = CompiledClassifier(
            **{
                "natural_language_prompt": "refund requests",
                "dataset": "conversation",
                "compiled_prompt": SeerDecisionPrompt.parse_obj(self.compiled_prompt),
                "name": "Refund requested",
                "result_attribute": "refund_requested",
                **overrides,
            }
        )
        return save_compiled_classifier(compiled, self.project)

    def test_creates_from_compile_id(self) -> None:
        payload = self.payload(
            compileId=self.compile(), name="Refunds", resultAttribute="refunds.asked"
        )

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, **payload, status_code=201)

        classifier = TelemetryClassifier.objects.get(id=response.data["id"])
        assert classifier.name == "Refunds"
        assert classifier.result_attribute == "refunds.asked"
        assert classifier.natural_language_prompt == "refund requests"
        assert classifier.compiled_prompt == self.compiled_prompt
        assert classifier.output_type == TelemetryClassifierOutputType.BINARY
        assert classifier.prebuilt_classifier_key is None
        assert classifier.created_by_id == self.user.id
        assert response.data["naturalLanguagePrompt"] == "refund requests"
        assert "Did the user ask for a refund?" not in str(response.data)
        self.run_oneshot.assert_not_called()

    def test_compiles_custom_prompt_on_demand(self) -> None:
        payload = self.payload(naturalLanguagePrompt="refund requests")

        with self.feature(self.features):
            response = self.get_success_response(self.organization.slug, **payload, status_code=201)

        classifier = TelemetryClassifier.objects.get(id=response.data["id"])
        assert classifier.name == "Refund requested"
        assert classifier.result_attribute == "refund_requested"
        assert classifier.natural_language_prompt == "refund requests"
        assert classifier.compiled_prompt == self.compiled_prompt
        self.run_oneshot.assert_called_once()

    def test_returns_the_same_rejection_as_the_compile_endpoint(self) -> None:
        self.run_oneshot.return_value = {
            "status": "rejected",
            "reason": "too_vague",
            "explanation": "It isn't clear what counts as good.",
            "fitting_output_type": None,
        }
        payload = self.payload(naturalLanguagePrompt="good chats")

        with self.feature(self.features):
            created = self.get_error_response(self.organization.slug, **payload, status_code=400)
            compiled = self.client.post(
                f"/api/0/organizations/{self.organization.slug}/classifiers/compile/",
                payload,
                format="json",
            )

        assert compiled.status_code == 400
        assert created.data == compiled.data
        assert not TelemetryClassifier.objects.exists()

    @patch("sentry.telemetry_classifiers.compile.USER_COMPILES_PER_MINUTE", 0)
    def test_limits_on_demand_compiles(self) -> None:
        with self.feature(self.features):
            self.get_error_response(
                self.organization.slug,
                **self.payload(naturalLanguagePrompt="refund requests"),
                status_code=429,
            )
            self.get_success_response(
                self.organization.slug, **self.payload(compileId=self.compile()), status_code=201
            )

        self.run_oneshot.assert_not_called()

    def test_rejects_unusable_compile_ids(self) -> None:
        other_project = self.create_project(organization=self.organization, teams=[self.team])
        compile_id = self.compile()

        with self.feature(self.features):
            for payload in (
                self.payload(compileId="unknown"),
                self.payload(compileId=compile_id, project=other_project.id),
            ):
                response = self.get_error_response(
                    self.organization.slug, **payload, status_code=400
                )
                assert response.data == {
                    "compileId": ["This compiled prompt doesn't exist or has expired."]
                }

        self.run_oneshot.assert_not_called()

    def test_requires_exactly_one_source(self) -> None:
        with self.feature(self.features):
            for sources in (
                {},
                {"compileId": self.compile(), "naturalLanguagePrompt": "refund requests"},
                {
                    "prebuiltClassifierKey": "conversation_refusal",
                    "naturalLanguagePrompt": "refund requests",
                },
            ):
                response = self.get_error_response(
                    self.organization.slug, **self.payload(**sources), status_code=400
                )
                assert "nonFieldErrors" in response.data

    def test_rejects_invalid_requests_before_compiling(self) -> None:
        self.create_telemetry_classifier(project=self.project, result_attribute="refunds")

        with self.feature(self.features):
            for field, value in [
                ("dataset", "trace_spans"),
                ("filterQuery", "(gen_ai.agent.name:support"),
                ("resultAttribute", "refunds"),
                ("naturalLanguagePrompt", ""),
            ]:
                payload = self.payload(**{"naturalLanguagePrompt": "refund requests", field: value})
                response = self.get_error_response(
                    self.organization.slug, **payload, status_code=400
                )
                assert field in response.data

        self.run_oneshot.assert_not_called()

    def test_rejects_unusable_suggested_result_attribute(self) -> None:
        self.create_telemetry_classifier(project=self.project, result_attribute="refund_requested")

        with self.feature(self.features):
            taken = self.get_error_response(
                self.organization.slug, **self.payload(compileId=self.compile()), status_code=400
            )
            empty = self.get_error_response(
                self.organization.slug,
                **self.payload(compileId=self.compile(result_attribute="")),
                status_code=400,
            )

        assert taken.data == {
            "resultAttribute": ["Another classifier in this project uses this attribute."]
        }
        assert empty.data == {"resultAttribute": ["This field is required."]}

    def test_respects_hidden_ai_features(self) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)

        with self.feature(self.features):
            self.get_error_response(
                self.organization.slug,
                **self.payload(naturalLanguagePrompt="refund requests"),
                status_code=403,
            )

        self.run_oneshot.assert_not_called()
