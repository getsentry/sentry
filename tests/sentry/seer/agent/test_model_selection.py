from sentry.seer.agent.model_selection import (
    DEFAULT_CHAT_MODEL_SELECTION,
    LAST_CHAT_MODEL_SELECTION_KEY,
    get_chat_model_selection,
    get_last_chat_model_selection,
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
            get_chat_model_selection(self.organization.id, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_starts_on_last_pick(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "haiku-5.5", "reasoning_effort": "low"}
        )

        assert get_chat_model_selection(self.organization.id, self.user.id) == {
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
            get_chat_model_selection(self.organization.id, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_last_pick_is_per_organization(self) -> None:
        other_organization = self.create_organization(owner=self.user)
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        assert (
            get_chat_model_selection(other_organization.id, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_last_pick_is_per_user(self) -> None:
        other_user = self.create_user()
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        assert (
            get_chat_model_selection(self.organization.id, other_user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_last_pick_chat_no_longer_offers_falls_back_to_default(self) -> None:
        user_option_service.set_option(
            user_id=self.user.id,
            organization_id=self.organization.id,
            key=LAST_CHAT_MODEL_SELECTION_KEY,
            value={"model": "sonnet-4.6", "reasoning_effort": "medium"},
        )

        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert (
            get_chat_model_selection(self.organization.id, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )
