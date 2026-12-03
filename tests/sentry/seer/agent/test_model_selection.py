from sentry.seer.agent.model_selection import (
    DEFAULT_CHAT_MODEL_SELECTION,
    LAST_CHAT_MODEL_SELECTION_KEY,
    ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
    get_chat_model_selection,
    get_last_chat_model_selection,
    get_org_default_chat_model_selection,
    set_last_chat_model_selection,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test
from sentry.users.services.user_option import user_option_service


@cell_silo_test
class ChatModelSelectionTest(TestCase):
    def test_new_user_starts_on_default(self) -> None:
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert (
            get_chat_model_selection(self.organization, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_new_user_starts_on_org_default(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        assert get_chat_model_selection(self.organization, self.user.id) == {
            "model": "opus-5.5",
            "reasoning_effort": "high",
        }

    def test_last_pick_beats_org_default(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "haiku-5.5", "reasoning_effort": "low"}
        )

        assert get_chat_model_selection(self.organization, self.user.id) == {
            "model": "haiku-5.5",
            "reasoning_effort": "low",
        }

    def test_clearing_last_pick_starts_on_default(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        set_last_chat_model_selection(self.organization.id, self.user.id, None)
        set_last_chat_model_selection(self.organization.id, self.user.id, None)

        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert (
            get_chat_model_selection(self.organization, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_last_pick_is_per_organization(self) -> None:
        other_organization = self.create_organization(owner=self.user)
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        assert (
            get_chat_model_selection(other_organization, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_last_pick_is_per_user(self) -> None:
        other_user = self.create_user()
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        assert (
            get_chat_model_selection(self.organization, other_user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_last_pick_chat_no_longer_offers_falls_back_to_org_default(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "haiku-5.5", "reasoning_effort": "medium"},
        )
        user_option_service.set_option(
            user_id=self.user.id,
            organization_id=self.organization.id,
            key=LAST_CHAT_MODEL_SELECTION_KEY,
            value={"model": "sonnet-4.6", "reasoning_effort": "medium"},
        )

        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert get_chat_model_selection(self.organization, self.user.id) == {
            "model": "haiku-5.5",
            "reasoning_effort": "medium",
        }

    def test_org_default_chat_no_longer_offers_falls_back_to_default(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "sonnet-4.6", "reasoning_effort": "medium"},
        )

        assert get_org_default_chat_model_selection(self.organization) == (
            DEFAULT_CHAT_MODEL_SELECTION
        )
        assert (
            get_chat_model_selection(self.organization, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_org_default_effort_the_model_dropped_falls_back_to_default(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "minimal"},
        )

        assert get_org_default_chat_model_selection(self.organization) == (
            DEFAULT_CHAT_MODEL_SELECTION
        )
