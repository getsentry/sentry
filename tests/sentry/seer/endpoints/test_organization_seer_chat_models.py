from sentry.seer.agent.model_selection import ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import cell_silo_test

ALL_EFFORTS = ["low", "medium", "high", "xhigh", "max"]


@cell_silo_test
class OrganizationSeerChatModelsTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-chat-models"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_requires_token_billing(self) -> None:
        self.get_error_response(self.organization.slug, status_code=404)

    @with_feature("organizations:token-billed-seer-enabled")
    def test_returns_launch_models(self) -> None:
        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "models": [
                {
                    "alias": alias,
                    "label": label,
                    "efforts": ALL_EFFORTS,
                    "default_effort": "medium",
                }
                for alias, label in (
                    ("opus-5.5", "Opus 5.5"),
                    ("sonnet-5.5", "Sonnet 5.5"),
                    ("haiku-5.5", "Haiku 5.5"),
                )
            ],
            "default_selection": {"model": "sonnet-5.5", "reasoning_effort": "medium"},
        }

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options(
        {
            "seer.chat.models": [
                {
                    "alias": "opus-6",
                    "label": "Opus 6",
                    "efforts": ["medium", "high"],
                    "default_effort": "high",
                    "replaces": ["opus-5.5"],
                },
                {"alias": "bad-1", "label": "Bad", "efforts": ["turbo"], "default_effort": "turbo"},
            ],
            "seer.chat.default-selection": {"model": "opus-5.5", "reasoning_effort": "medium"},
        }
    )
    def test_returns_valid_models_from_option(self) -> None:
        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "models": [
                {
                    "alias": "opus-6",
                    "label": "Opus 6",
                    "efforts": ["medium", "high"],
                    "default_effort": "high",
                }
            ],
            "default_selection": {"model": "opus-6", "reasoning_effort": "medium"},
        }

    @with_feature("organizations:token-billed-seer-enabled")
    def test_default_selection_ignores_org_default(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "haiku-5.5", "reasoning_effort": "high"},
        )

        response = self.get_success_response(self.organization.slug)

        assert response.data["default_selection"] == {
            "model": "sonnet-5.5",
            "reasoning_effort": "medium",
        }

    @with_feature("organizations:token-billed-seer-enabled")
    def test_members_can_read(self) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)

        self.get_success_response(self.organization.slug)
