from unittest.mock import MagicMock, patch

from sentry.seer.agent.model_selection import (
    LAST_CHAT_MODEL_SELECTION_KEY,
    ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
    ModelSelectionSerializer,
    can_pick_chat_model,
    get_chat_model_selection,
    get_default_chat_model_selection,
    get_last_chat_model_selection,
    get_org_default_chat_model_selection,
    get_seer_models,
    set_last_chat_model_selection,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.seer_chat_models import (
    CHAT_MODEL_CREDIT_ESTIMATE_OPTIONS,
    CHAT_MODEL_OPTIONS,
    DEFAULT_CHAT_MODEL_SELECTION,
    OPUS_6_REPLACES_OPUS_5_5,
)
from sentry.testutils.silo import cell_silo_test
from sentry.users.services.user_option import user_option_service


def _model(alias: str, **overrides: object) -> dict[str, object]:
    return {
        "alias": alias,
        "label": alias.title(),
        "efforts": ["low", "medium"],
        "default_effort": "medium",
        **overrides,
    }


class SeerModelsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        # We report a mistake once per option value, so each test starts without that memory.
        self.enterContext(
            patch("sentry.seer.agent.model_selection._parsed_chat_model_options", None)
        )

    def test_offers_no_models_by_default(self) -> None:
        assert get_seer_models().models == ()
        assert get_default_chat_model_selection() is None

    @override_options(CHAT_MODEL_OPTIONS)
    def test_reads_models_from_option(self) -> None:
        seer_models = get_seer_models()

        assert [(model.alias, model.label) for model in seer_models.models] == [
            ("opus-5.5", "Opus 5.5"),
            ("sonnet-5.5", "Sonnet 5.5"),
            ("haiku-5.5", "Haiku 5.5"),
        ]
        assert {model.efforts for model in seer_models.models} == {
            ("low", "medium", "high", "xhigh", "max")
        }
        assert {model.default_effort for model in seer_models.models} == {"medium"}
        assert get_default_chat_model_selection() == DEFAULT_CHAT_MODEL_SELECTION

    @override_options(CHAT_MODEL_CREDIT_ESTIMATE_OPTIONS)
    def test_reads_credit_estimates_from_option(self) -> None:
        seer_models = get_seer_models()

        assert [(model.alias, model.credit_estimate) for model in seer_models.models] == [
            ("opus-5.5", 55),
            ("sonnet-5.5", None),
            ("haiku-5.5", 3),
        ]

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
            seer_models = get_seer_models()

        assert [model.alias for model in seer_models.models] == ["good-1"]
        assert seer_models.models[0].label == "Good-1"
        assert mock_logger.error.call_count == len(entries) - 1
        assert {call.args[0] for call in mock_logger.error.call_args_list} == {
            "seer.chat_models.invalid_entry"
        }

    @patch("sentry.seer.agent.model_selection.logger")
    def test_ignores_and_logs_invalid_credit_estimates(self, mock_logger: MagicMock) -> None:
        entries = [
            _model("zero-1", credit_estimate=0),
            _model("text-1", credit_estimate="55"),
            _model("bool-1", credit_estimate=True),
        ]

        with override_options({"seer.chat.models": entries}):
            seer_models = get_seer_models()

        assert [(model.alias, model.credit_estimate) for model in seer_models.models] == [
            ("zero-1", None),
            ("text-1", None),
            ("bool-1", None),
        ]
        assert mock_logger.error.call_count == len(entries)
        assert {call.args[0] for call in mock_logger.error.call_args_list} == {
            "seer.chat_models.invalid_credit_estimate"
        }

    def test_entry_without_replaces_replaces_nothing(self) -> None:
        with override_options(
            {"seer.chat.models": [_model("good-1"), _model("good-2", replaces=None)]}
        ):
            seer_models = get_seer_models()

        assert [model.replaces for model in seer_models.models] == [(), ()]
        assert seer_models.successors == {}

    @patch("sentry.seer.agent.model_selection.logger")
    def test_model_listing_an_alias_twice_takes_it_over(self, mock_logger: MagicMock) -> None:
        with override_options(
            {"seer.chat.models": [_model("new-1", replaces=["old-1", "old-2", "old-1"])]}
        ):
            seer_models = get_seer_models()

        assert seer_models.resolve({"model": "old-1", "reasoning_effort": "low"}) == {
            "model": "new-1",
            "reasoning_effort": "low",
        }
        mock_logger.error.assert_not_called()

    @patch("sentry.seer.agent.model_selection.logger")
    def test_first_model_to_replace_an_alias_takes_it_over(self, mock_logger: MagicMock) -> None:
        with override_options(
            {
                "seer.chat.models": [
                    _model("new-1", replaces=["old-1"]),
                    _model("new-2", replaces=["old-1"]),
                ]
            }
        ):
            seer_models = get_seer_models()

        assert seer_models.resolve({"model": "old-1", "reasoning_effort": "low"}) == {
            "model": "new-1",
            "reasoning_effort": "low",
        }
        mock_logger.error.assert_called_once_with(
            "seer.chat_models.duplicate_successor",
            extra={"alias": "old-1", "option": "seer.chat.models"},
        )

    @patch("sentry.seer.agent.model_selection.logger")
    def test_reports_each_mistake_once_per_option_value(self, mock_logger: MagicMock) -> None:
        with override_options(
            {
                "seer.chat.models": [_model("good-1"), "not-an-entry"],
                "seer.chat.default-selection": {"model": "gone-1", "reasoning_effort": "low"},
            }
        ):
            for _ in range(3):
                get_seer_models()
                get_default_chat_model_selection()
        assert [call.args[0] for call in mock_logger.error.call_args_list] == [
            "seer.chat_models.invalid_entry",
            "seer.chat_models.default_not_offered",
        ]

        with override_options({"seer.chat.models": [_model("good-1"), "another-bad-entry"]}):
            get_seer_models()
        assert mock_logger.error.call_count == 3

    def test_default_selection_comes_from_its_option(self) -> None:
        with override_options(
            {
                **CHAT_MODEL_OPTIONS,
                "seer.chat.default-selection": {"model": "opus-5.5", "reasoning_effort": "high"},
            }
        ):
            assert get_default_chat_model_selection() == {
                "model": "opus-5.5",
                "reasoning_effort": "high",
            }

    @patch("sentry.seer.agent.model_selection.logger")
    def test_default_selection_chat_does_not_offer_uses_first_model(
        self, mock_logger: MagicMock
    ) -> None:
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
        mock_logger.error.assert_called_once_with(
            "seer.chat_models.default_not_offered",
            extra={"option": "seer.chat.default-selection"},
        )

    @patch("sentry.seer.agent.model_selection.logger")
    @override_options({"seer.chat.models": [_model("first-1", default_effort="low")]})
    def test_unset_default_selection_uses_first_model(self, mock_logger: MagicMock) -> None:
        assert get_default_chat_model_selection() == {
            "model": "first-1",
            "reasoning_effort": "low",
        }
        mock_logger.error.assert_not_called()

    def test_resolve(self) -> None:
        with override_options({"seer.chat.models": [_model("haiku-5.5", default_effort="low")]}):
            seer_models = get_seer_models()

        assert seer_models.resolve({"model": "haiku-5.5", "reasoning_effort": "medium"}) == {
            "model": "haiku-5.5",
            "reasoning_effort": "medium",
        }
        # A stored effort the model dropped runs on the model's default effort.
        assert seer_models.resolve({"model": "haiku-5.5", "reasoning_effort": "max"}) == {
            "model": "haiku-5.5",
            "reasoning_effort": "low",
        }
        assert seer_models.resolve({"model": "sonnet-5.5", "reasoning_effort": "low"}) is None
        assert seer_models.resolve(None) is None

    def test_resolve_moves_retired_model_to_successor(self) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            seer_models = get_seer_models()

        # The successor keeps an effort it accepts, else runs on its default effort.
        assert seer_models.resolve({"model": "opus-5.5", "reasoning_effort": "medium"}) == {
            "model": "opus-6",
            "reasoning_effort": "medium",
        }
        assert seer_models.resolve({"model": "opus-5.5", "reasoning_effort": "max"}) == {
            "model": "opus-6",
            "reasoning_effort": "high",
        }

    def test_replacement(self) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            seer_models = get_seer_models()

        assert seer_models.replacement({"model": "opus-5.5", "reasoning_effort": "max"}) == {
            "model": "opus-6",
            "reasoning_effort": "high",
        }
        assert seer_models.replacement({"model": "haiku-5.5", "reasoning_effort": "max"}) == {
            "model": "haiku-5.5",
            "reasoning_effort": "low",
        }
        assert seer_models.replacement({"model": "haiku-5.5", "reasoning_effort": "low"}) is None
        assert seer_models.replacement({"model": "gone-1", "reasoning_effort": "low"}) is None
        assert seer_models.replacement(None) is None

    def test_offered_model_is_not_replaced(self) -> None:
        with override_options(
            {"seer.chat.models": [_model("new-1", replaces=["old-1"]), _model("old-1")]}
        ):
            seer_models = get_seer_models()

        assert seer_models.resolve({"model": "old-1", "reasoning_effort": "low"}) == {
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

    def test_serializer_rejects_models_chat_does_not_offer(self) -> None:
        selection = {"model": "sonnet-5.5", "reasoning_effort": "medium"}

        assert not ModelSelectionSerializer(data=selection).is_valid()
        with override_options(CHAT_MODEL_OPTIONS):
            assert ModelSelectionSerializer(data=selection).is_valid()

    @with_feature(
        ["organizations:token-billed-seer-enabled", "organizations:seer-chat-model-selection"]
    )
    def test_picking_needs_models(self) -> None:
        assert not can_pick_chat_model(self.organization, self.user)
        with override_options(CHAT_MODEL_OPTIONS):
            assert can_pick_chat_model(self.organization, self.user)


@cell_silo_test
class ChatModelSelectionTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options(CHAT_MODEL_OPTIONS))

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

    def test_last_pick_on_retired_model_runs_on_successor(self) -> None:
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            assert get_chat_model_selection(self.organization, self.user.id) == {
                "model": "opus-6",
                "reasoning_effort": "high",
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

    def test_org_default_chat_no_longer_offers_falls_back_to_default(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "sonnet-4.6", "reasoning_effort": "medium"},
        )

        assert (
            get_org_default_chat_model_selection(self.organization) == DEFAULT_CHAT_MODEL_SELECTION
        )
        assert (
            get_chat_model_selection(self.organization, self.user.id)
            == DEFAULT_CHAT_MODEL_SELECTION
        )

    def test_org_default_effort_the_model_dropped_runs_on_model_default_effort(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "minimal"},
        )

        assert get_org_default_chat_model_selection(self.organization) == {
            "model": "opus-5.5",
            "reasoning_effort": "medium",
        }

    def test_no_selection_without_models(self) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "max"}
        )

        with override_options({"seer.chat.models": [], "seer.chat.default-selection": {}}):
            assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
            assert get_org_default_chat_model_selection(self.organization) is None
            assert get_chat_model_selection(self.organization, self.user.id) is None
