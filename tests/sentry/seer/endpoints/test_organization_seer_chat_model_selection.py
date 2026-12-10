from sentry.seer.agent.model_selection import (
    ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
    get_last_chat_model_selection,
    set_last_chat_model_selection,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.seer_chat_models import (
    CHAT_MODEL_OPTIONS,
)
from sentry.testutils.helpers.seer_chat_models import (
    DEFAULT_CHAT_MODEL_SELECTION as DEFAULT,
)
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class OrganizationSeerChatModelSelectionTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-chat-model-selection"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.enterContext(override_options(CHAT_MODEL_OPTIONS))

    def test_requires_token_billing(self) -> None:
        self.get_error_response(self.organization.slug, status_code=404)
        self.get_error_response(
            self.organization.slug,
            method="put",
            model_selection={"model": "opus-5.5", "reasoning_effort": "max"},
            status_code=404,
        )
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None

    @with_feature("organizations:token-billed-seer-enabled")
    def test_returns_default_without_last_pick(self) -> None:
        response = self.get_success_response(self.organization.slug)

        assert response.data == {"last_model_selection": None, "default_model_selection": DEFAULT}

    @with_feature("organizations:token-billed-seer-enabled")
    def test_returns_org_default_without_last_pick(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "haiku-5.5", "reasoning_effort": "high"},
        )

        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "last_model_selection": None,
            "default_model_selection": {"model": "haiku-5.5", "reasoning_effort": "high"},
        }

    @with_feature("organizations:token-billed-seer-enabled")
    def test_returns_last_pick(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "xhigh"}
        )

        response = self.get_success_response(self.organization.slug)

        assert response.data == {
            "last_model_selection": {"model": "opus-5.5", "reasoning_effort": "xhigh"},
            "default_model_selection": DEFAULT,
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

        assert response.data["last_model_selection"] is None

    @with_feature("organizations:token-billed-seer-enabled")
    def test_member_stores_their_pick(self) -> None:
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member")
        self.login_as(member)
        pick = {"model": "haiku-5.5", "reasoning_effort": "low"}

        response = self.get_success_response(
            self.organization.slug, method="put", model_selection=pick
        )

        assert response.data == {"last_model_selection": pick, "default_model_selection": DEFAULT}
        assert get_last_chat_model_selection(self.organization.id, member.id) == pick
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None

    @with_feature("organizations:token-billed-seer-enabled")
    def test_null_clears_the_pick(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "xhigh"}
        )

        response = self.get_success_response(
            self.organization.slug, method="put", model_selection=None
        )

        assert response.data == {"last_model_selection": None, "default_model_selection": DEFAULT}
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None

    @with_feature("organizations:token-billed-seer-enabled")
    def test_rejects_model_chat_does_not_offer(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            method="put",
            model_selection={"model": "gpt-6", "reasoning_effort": "low"},
            status_code=400,
        )

        assert "model" in response.data["model_selection"]
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None

    @with_feature("organizations:token-billed-seer-enabled")
    def test_requires_model_selection(self) -> None:
        response = self.get_error_response(self.organization.slug, method="put", status_code=400)

        assert "model_selection" in response.data

    @with_feature("organizations:token-billed-seer-enabled")
    @override_options({"seer.chat.models": [], "seer.chat.default-selection": {}})
    def test_no_default_without_models(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "xhigh"}
        )

        response = self.get_success_response(self.organization.slug)

        assert response.data == {"last_model_selection": None, "default_model_selection": None}
