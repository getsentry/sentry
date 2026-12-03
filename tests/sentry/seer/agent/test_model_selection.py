from unittest.mock import MagicMock, patch

from sentry.seer.agent.model_selection import (
    LAST_CHAT_MODEL_SELECTION_KEY,
    ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
    ModelSelectionSerializer,
    get_chat_model_selection,
    get_chat_models,
    get_default_chat_model_selection,
    get_last_chat_model_selection,
    get_org_default_chat_model_selection,
    set_last_chat_model_selection,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import cell_silo_test
from sentry.users.services.user_option import user_option_service

LAUNCH_DEFAULT = {"model": "sonnet-5.5", "reasoning_effort": "medium"}

# Opus 6 took over the retired opus-5.5 and accepts fewer efforts.
OPUS_6_REPLACES_OPUS_5_5 = {
    "seer.chat.models": [
        {
            "alias": "opus-6",
            "label": "Opus 6",
            "efforts": ["medium", "high"],
            "default_effort": "high",
            "replaces": ["opus-5.5"],
        },
        {
            "alias": "haiku-5.5",
            "label": "Haiku 5.5",
            "efforts": ["low", "medium"],
            "default_effort": "low",
            "replaces": [],
        },
    ],
    "seer.chat.default-selection": {"model": "haiku-5.5", "reasoning_effort": "low"},
}


def _model(alias: str, **overrides: object) -> dict[str, object]:
    return {
        "alias": alias,
        "label": alias.title(),
        "efforts": ["low", "medium"],
        "default_effort": "medium",
        "replaces": [],
        **overrides,
    }


class ChatModelsTest(TestCase):
    def test_default_offers_launch_models(self) -> None:
        chat_models = get_chat_models()

        assert [(model.alias, model.label) for model in chat_models.models] == [
            ("opus-5.5", "Opus 5.5"),
            ("sonnet-5.5", "Sonnet 5.5"),
            ("haiku-5.5", "Haiku 5.5"),
        ]
        assert {model.efforts for model in chat_models.models} == {
            ("low", "medium", "high", "xhigh", "max")
        }
        assert {model.default_effort for model in chat_models.models} == {"medium"}
        assert get_default_chat_model_selection() == LAUNCH_DEFAULT

    @patch("sentry.seer.agent.model_selection.logger")
    def test_drops_and_logs_invalid_entries(self, mock_logger: MagicMock) -> None:
        entries = [
            _model("good-1"),
            _model("effort-chat-lacks", efforts=["low", "turbo"]),
            _model("default-effort-not-offered", default_effort="high"),
            _model("good-1", label="Duplicate"),
            _model("efforts-as-text", efforts="low", default_effort="low"),
            _model("no-efforts", efforts=[]),
            _model("replaces-as-text", replaces="old-1"),
            {"alias": "no-label", "efforts": ["low"], "default_effort": "low"},
            "not-an-entry",
        ]

        with override_options({"seer.chat.models": entries}):
            chat_models = get_chat_models()

        assert [model.alias for model in chat_models.models] == ["good-1"]
        assert chat_models.models[0].label == "Good-1"
        assert mock_logger.error.call_count == len(entries) - 1
        assert {call.args[0] for call in mock_logger.error.call_args_list} == {
            "seer.chat_models.invalid_entry"
        }

    def test_entry_without_replaces_replaces_nothing(self) -> None:
        entry = _model("good-1")
        del entry["replaces"]

        with override_options({"seer.chat.models": [entry]}):
            chat_models = get_chat_models()

        assert [model.alias for model in chat_models.models] == ["good-1"]
        assert chat_models.models[0].replaces == ()

    @patch("sentry.seer.agent.model_selection.logger")
    def test_no_valid_entry_falls_back_to_launch_models(self, mock_logger: MagicMock) -> None:
        with override_options({"seer.chat.models": [_model("bad-1", efforts=["turbo"])]}):
            chat_models = get_chat_models()

        assert [model.alias for model in chat_models.models] == [
            "opus-5.5",
            "sonnet-5.5",
            "haiku-5.5",
        ]
        mock_logger.error.assert_any_call(
            "seer.chat_models.none_valid", extra={"option": "seer.chat.models"}
        )

    def test_default_selection_comes_from_its_option(self) -> None:
        with override_options(
            {"seer.chat.default-selection": {"model": "opus-5.5", "reasoning_effort": "high"}}
        ):
            assert get_default_chat_model_selection() == {
                "model": "opus-5.5",
                "reasoning_effort": "high",
            }

    def test_default_selection_chat_does_not_offer_uses_first_model(self) -> None:
        with override_options(
            {
                "seer.chat.models": [_model("first-1", default_effort="low"), _model("second-1")],
                "seer.chat.default-selection": {"model": "gone-1", "reasoning_effort": "medium"},
            }
        ):
            assert get_default_chat_model_selection() == {
                "model": "first-1",
                "reasoning_effort": "low",
            }

    def test_default_selection_on_retired_model_runs_on_successor(self) -> None:
        with override_options(
            {
                **OPUS_6_REPLACES_OPUS_5_5,
                "seer.chat.default-selection": {"model": "opus-5.5", "reasoning_effort": "medium"},
            }
        ):
            assert get_default_chat_model_selection() == {
                "model": "opus-6",
                "reasoning_effort": "medium",
            }

    def test_resolve(self) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            chat_models = get_chat_models()

        # The successor keeps an effort it accepts, else runs on its default effort.
        assert chat_models.resolve({"model": "opus-5.5", "reasoning_effort": "medium"}) == {
            "model": "opus-6",
            "reasoning_effort": "medium",
        }
        assert chat_models.resolve({"model": "opus-5.5", "reasoning_effort": "max"}) == {
            "model": "opus-6",
            "reasoning_effort": "high",
        }
        assert chat_models.resolve({"model": "haiku-5.5", "reasoning_effort": "max"}) == {
            "model": "haiku-5.5",
            "reasoning_effort": "low",
        }
        assert chat_models.resolve({"model": "sonnet-5.5", "reasoning_effort": "low"}) is None
        assert chat_models.resolve(None) is None

    def test_replacement(self) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            chat_models = get_chat_models()

        assert chat_models.replacement({"model": "opus-5.5", "reasoning_effort": "max"}) == {
            "model": "opus-6",
            "reasoning_effort": "high",
        }
        assert chat_models.replacement({"model": "haiku-5.5", "reasoning_effort": "max"}) == {
            "model": "haiku-5.5",
            "reasoning_effort": "low",
        }
        assert chat_models.replacement({"model": "haiku-5.5", "reasoning_effort": "low"}) is None
        assert chat_models.replacement({"model": "gone-1", "reasoning_effort": "low"}) is None
        assert chat_models.replacement(None) is None

    def test_offered_model_is_not_replaced(self) -> None:
        with override_options(
            {"seer.chat.models": [_model("new-1", replaces=["old-1"]), _model("old-1")]}
        ):
            chat_models = get_chat_models()

        assert chat_models.resolve({"model": "old-1", "reasoning_effort": "low"}) == {
            "model": "old-1",
            "reasoning_effort": "low",
        }

    def test_serializer_rejects_retired_model(self) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            serializer = ModelSelectionSerializer(
                data={"model": "opus-5.5", "reasoning_effort": "medium"}
            )

            assert not serializer.is_valid()
        assert "model" in serializer.errors


@cell_silo_test
class ChatModelSelectionTest(TestCase):
    def test_new_user_starts_on_default(self) -> None:
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert get_chat_model_selection(self.organization, self.user.id) == LAUNCH_DEFAULT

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
        assert get_chat_model_selection(self.organization, self.user.id) == LAUNCH_DEFAULT

    def test_last_pick_is_per_organization(self) -> None:
        other_organization = self.create_organization(owner=self.user)
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        assert get_chat_model_selection(other_organization, self.user.id) == LAUNCH_DEFAULT

    def test_last_pick_is_per_user(self) -> None:
        other_user = self.create_user()
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        assert get_chat_model_selection(self.organization, other_user.id) == LAUNCH_DEFAULT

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

    def test_last_pick_on_retired_model_runs_on_successor(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            assert get_chat_model_selection(self.organization, self.user.id) == {
                "model": "opus-6",
                "reasoning_effort": "high",
            }

    def test_org_default_chat_no_longer_offers_falls_back_to_default(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "sonnet-4.6", "reasoning_effort": "medium"},
        )

        assert get_org_default_chat_model_selection(self.organization) == LAUNCH_DEFAULT
        assert get_chat_model_selection(self.organization, self.user.id) == LAUNCH_DEFAULT

    def test_org_default_effort_the_model_dropped_runs_on_model_default_effort(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "minimal"},
        )

        assert get_org_default_chat_model_selection(self.organization) == {
            "model": "opus-5.5",
            "reasoning_effort": "medium",
        }

    def test_org_default_on_retired_model_runs_on_successor(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            assert get_org_default_chat_model_selection(self.organization) == {
                "model": "opus-6",
                "reasoning_effort": "high",
            }
