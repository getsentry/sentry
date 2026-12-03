from sentry.seer.agent.model_selection import (
    ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
    set_last_chat_model_selection,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class OrganizationSeerChatModelSelectionTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-chat-model-selection"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_requires_token_billing(self) -> None:
        self.get_error_response(self.organization.slug, status_code=404)

    @with_feature("organizations:token-billed-seer-enabled")
    def test_returns_default_without_last_pick(self) -> None:
        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "model_selection": {"model": "sonnet-5.5", "reasoning_effort": "medium"}
        }

    @with_feature("organizations:token-billed-seer-enabled")
    def test_returns_org_default_without_last_pick(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "haiku-5.5", "reasoning_effort": "high"},
        )

        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "model_selection": {"model": "haiku-5.5", "reasoning_effort": "high"}
        }

    @with_feature("organizations:token-billed-seer-enabled")
    def test_returns_last_pick(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "xhigh"}
        )

        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "model_selection": {"model": "opus-5.5", "reasoning_effort": "xhigh"}
        }

    @with_feature("organizations:token-billed-seer-enabled")
    def test_member_gets_their_own_last_pick(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "xhigh"}
        )
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member")
        self.login_as(member)

        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "model_selection": {"model": "sonnet-5.5", "reasoning_effort": "medium"}
        }
