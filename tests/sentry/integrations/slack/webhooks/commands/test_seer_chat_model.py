from unittest.mock import MagicMock, patch

from sentry.identity.slack.provider import PREFERRED_ORGANIZATION_ID_KEY
from sentry.integrations.messaging.metrics import MessageCommandHaltReason
from sentry.integrations.slack.webhooks.command import (
    LINK_USER_FIRST_MESSAGE,
    SEER_MODEL_NO_ORG_MESSAGE,
    SEER_MODEL_SAVED_MESSAGE,
    SEER_MODEL_UNAVAILABLE_MESSAGE,
)
from sentry.integrations.types import EventLifecycleOutcome
from sentry.seer.agent.model_selection import (
    ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
    get_last_chat_model_selection,
    set_last_chat_model_selection,
)
from sentry.seer.agent.slack_model_picker import (
    SEER_MODEL_AMBIGUOUS_MESSAGE,
    SEER_MODEL_INVALID_EFFORT_MESSAGE,
    SEER_MODEL_INVALID_MESSAGE,
)
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_halt_metric, assert_slo_metric
from sentry.testutils.helpers import get_response_text
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.seer_chat_models import (
    CHAT_MODEL_OPTIONS,
    OPUS_6_REPLACES_OPUS_5_5,
    PICK_MODEL_FEATURES,
)
from sentry.testutils.silo import assume_test_silo_mode
from sentry.users.models.identity import Identity
from tests.sentry.integrations.slack.webhooks.commands import SlackCommandsTest


@patch("sentry.integrations.slack.requests.event.SeerAgentOperator.has_access", return_value=True)
@patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
class SlackCommandsSeerChatModelTest(SlackCommandsTest):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options(CHAT_MODEL_OPTIONS))

    @with_feature(PICK_MODEL_FEATURES)
    def test_saves_model_and_effort(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()

        data = self.send_slack_message("model opus-5.5 high")

        assert SEER_MODEL_SAVED_MESSAGE.format(
            slug=self.organization.slug, current="*Opus 5.5* at high effort"
        ) in get_response_text(data)
        assert get_last_chat_model_selection(self.organization.id, self.user.id) == {
            "model": "opus-5.5",
            "reasoning_effort": "high",
        }
        assert_slo_metric(mock_record, EventLifecycleOutcome.SUCCESS)

    @with_feature(PICK_MODEL_FEATURES)
    def test_saves_models_default_effort(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()

        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            self.send_slack_message("model Opus-6")
            selection = get_last_chat_model_selection(self.organization.id, self.user.id)

        assert selection == {"model": "opus-6", "reasoning_effort": "high"}

    @with_feature(PICK_MODEL_FEATURES)
    def test_saves_only_model_matching_partial_name(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        self.link_user()

        data = self.send_slack_message("model sonnet high")

        assert SEER_MODEL_SAVED_MESSAGE.format(
            slug=self.organization.slug, current="*Sonnet 5.5* at high effort"
        ) in get_response_text(data)
        assert get_last_chat_model_selection(self.organization.id, self.user.id) == {
            "model": "sonnet-5.5",
            "reasoning_effort": "high",
        }
        assert_slo_metric(mock_record, EventLifecycleOutcome.SUCCESS)

    @with_feature(PICK_MODEL_FEATURES)
    def test_exact_alias_wins_over_partial_matches(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        self.link_user()
        models = [
            {"alias": alias, "label": alias, "efforts": ["low"], "default_effort": "low"}
            for alias in ("opus", "opus-6")
        ]

        with override_options({"seer.chat.models": models}):
            self.send_slack_message("model opus")
            selection = get_last_chat_model_selection(self.organization.id, self.user.id)

        assert selection == {"model": "opus", "reasoning_effort": "low"}

    @with_feature(PICK_MODEL_FEATURES)
    def test_halts_on_partial_name_matching_several_models(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        self.link_user()

        data = self.send_slack_message("model 5.5")

        assert SEER_MODEL_AMBIGUOUS_MESSAGE.format(
            aliases="`opus-5.5`, `sonnet-5.5`, `haiku-5.5`"
        ) in get_response_text(data)
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert_halt_metric(mock_record, MessageCommandHaltReason.INVALID_MODEL_SELECTION)

    @with_feature(PICK_MODEL_FEATURES)
    def test_halts_on_unsupported_effort_for_partial_name(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        self.link_user()

        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            data = self.send_slack_message("model opus low")

        assert SEER_MODEL_INVALID_EFFORT_MESSAGE.format(
            slash_command="/sentry"
        ) in get_response_text(data)
        assert_halt_metric(mock_record, MessageCommandHaltReason.INVALID_MODEL_SELECTION)

    @with_feature(PICK_MODEL_FEATURES)
    def test_default_clears_pick(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "haiku-5.5", "reasoning_effort": "low"}
        )

        data = self.send_slack_message("model default")

        assert SEER_MODEL_SAVED_MESSAGE.format(
            slug=self.organization.slug, current="the org default, *Opus 5.5* at high effort"
        ) in get_response_text(data)
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert_slo_metric(mock_record, EventLifecycleOutcome.SUCCESS)

    @with_feature(PICK_MODEL_FEATURES)
    def test_reset_without_pick_uses_org_default(
        self, mock_record: MagicMock, _: MagicMock
    ) -> None:
        self.link_user()
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        data = self.send_slack_message("model reset")

        assert SEER_MODEL_SAVED_MESSAGE.format(
            slug=self.organization.slug, current="the org default, *Opus 5.5* at high effort"
        ) in get_response_text(data)
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert_slo_metric(mock_record, EventLifecycleOutcome.SUCCESS)

    @with_feature(PICK_MODEL_FEATURES)
    def test_lists_models_and_users_pick(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "haiku-5.5", "reasoning_effort": "low"}
        )

        text = get_response_text(self.send_slack_message("model"))

        assert "run on *Haiku 5.5* at low effort, your choice." in text
        assert "• `opus-5.5` Opus 5.5: low, medium (default), high, xhigh, max" in text
        assert "• `sonnet-5.5` Sonnet 5.5:" in text
        assert "Type `/sentry model <model> [effort]` to choose one" in text
        assert "sentry-staging" not in text
        assert_slo_metric(mock_record, EventLifecycleOutcome.SUCCESS)

    @with_feature(PICK_MODEL_FEATURES)
    def test_lists_org_default_without_pick(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()

        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        text = get_response_text(self.send_slack_message("model"))

        assert (
            f"New Seer Agent threads in `{self.organization.slug}` run on *Opus 5.5* at high "
            "effort, the org default." in text
        )

    @with_feature(PICK_MODEL_FEATURES)
    def test_lists_successor_of_retired_pick(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "opus-5.5", "reasoning_effort": "low"}
        )

        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            text = get_response_text(self.send_slack_message("model"))

        assert "run on *Opus 6* at high effort, your choice." in text

    @with_feature(PICK_MODEL_FEATURES)
    def test_halts_on_unknown_model(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()

        data = self.send_slack_message("model gpt-9")

        assert SEER_MODEL_INVALID_MESSAGE.format(slash_command="/sentry") in get_response_text(data)
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert_halt_metric(mock_record, MessageCommandHaltReason.INVALID_MODEL_SELECTION)

    @with_feature(PICK_MODEL_FEATURES)
    def test_halts_on_unsupported_effort(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()

        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            data = self.send_slack_message("model opus-6 low")

        assert SEER_MODEL_INVALID_EFFORT_MESSAGE.format(
            slash_command="/sentry"
        ) in get_response_text(data)
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
        assert_halt_metric(mock_record, MessageCommandHaltReason.INVALID_MODEL_SELECTION)

    @with_feature(PICK_MODEL_FEATURES)
    def test_halts_on_extra_arguments(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()

        data = self.send_slack_message("model opus-5.5 high please")

        assert SEER_MODEL_INVALID_MESSAGE.format(slash_command="/sentry") in get_response_text(data)
        assert_halt_metric(mock_record, MessageCommandHaltReason.INVALID_MODEL_SELECTION)

    @with_feature(PICK_MODEL_FEATURES)
    def test_halts_without_models(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()

        with override_options({"seer.chat.models": [], "seer.chat.default-selection": None}):
            data = self.send_slack_message("model")

        assert SEER_MODEL_UNAVAILABLE_MESSAGE in get_response_text(data)
        assert_halt_metric(mock_record, MessageCommandHaltReason.MODEL_SELECTION_UNAVAILABLE)

    @with_feature(PICK_MODEL_FEATURES)
    def test_halts_when_identity_not_linked(self, mock_record: MagicMock, _: MagicMock) -> None:
        data = self.send_slack_message("model opus-5.5")

        assert LINK_USER_FIRST_MESSAGE.format(slash_command="/sentry") in get_response_text(data)
        assert_halt_metric(mock_record, MessageCommandHaltReason.LINK_USER_FIRST)

    @with_feature(PICK_MODEL_FEATURES)
    def test_halts_without_seer_access(
        self, mock_record: MagicMock, mock_has_access: MagicMock
    ) -> None:
        self.link_user()
        mock_has_access.return_value = False

        data = self.send_slack_message("model opus-5.5")

        assert SEER_MODEL_NO_ORG_MESSAGE in get_response_text(data)
        assert_halt_metric(mock_record, MessageCommandHaltReason.NO_SEER_ORG)

    @with_feature(PICK_MODEL_FEATURES)
    def test_saves_in_preferred_org(self, mock_record: MagicMock, _: MagicMock) -> None:
        self.link_user()
        other = self.create_organization(slug="other-org", owner=self.user)
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.create_organization_integration(
                organization_id=other.id, integration=self.integration
            )
            Identity.objects.filter(external_id=self.slack_id).update(
                data={PREFERRED_ORGANIZATION_ID_KEY: other.id}
            )

        data = self.send_slack_message("model opus-5.5")

        assert "`other-org`" in get_response_text(data)
        assert get_last_chat_model_selection(other.id, self.user.id) == {
            "model": "opus-5.5",
            "reasoning_effort": "medium",
        }
        assert get_last_chat_model_selection(self.organization.id, self.user.id) is None
