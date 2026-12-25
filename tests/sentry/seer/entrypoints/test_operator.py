import uuid
from datetime import datetime, timedelta
from typing import Any, TypedDict, cast
from unittest.mock import MagicMock, Mock, patch

import pytest
from django.test import override_settings
from django.utils import timezone
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
    SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS,
    SEER_BILLING_FEATURE_SEER_AGENT_SLACK,
)
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsResponse,
)

from fixtures.seer.webhooks import MOCK_RUN_ID
from sentry.integrations.types import EventLifecycleOutcome, ExternalProviders
from sentry.issues.action_log.types import (
    SYSTEM_ACTOR,
    ActionSource,
    GroupActionActor,
    SeerIterationStartedAction,
    TriggerAutofixAction,
)
from sentry.locks import locks
from sentry.models.activity import Activity
from sentry.models.organization import Organization
from sentry.notebooks.models.notebook import NotebookSourceType
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.seer.agent.client_models import (
    CodingAgentState,
    MemoryBlock,
    Message,
    PendingUserInput,
    RepoPRState,
    RunModelSelection,
    SeerRunState,
)
from sentry.seer.agent.client_utils import SlackThread
from sentry.seer.agent.model_selection import (
    ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
    set_last_chat_model_selection,
)
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.exceptions import SeerOutOfCreditsException
from sentry.seer.autofix.feature.models import SINGLE_RUN_FEATURE_ID
from sentry.seer.autofix.utils import (
    AutofixStoppingPoint,
    CodingAgentProviderType,
)
from sentry.seer.credits import SeerCreditDenialReason
from sentry.seer.entrypoints.cache import SeerOperatorInvestigationCache
from sentry.seer.entrypoints.metrics import (
    SeerOperatorEventLifecycleMetric,
    SeerOperatorInteractionType,
)
from sentry.seer.entrypoints.operator import (
    SEER_EVENT_TO_ACTIVITY_TYPE,
    SeerAgentOperator,
    SeerAutofixOperator,
    SeerInvestigationOperator,
    SeerOperatorCompletionHook,
    _create_seer_activity,
    get_autofix_explorer_status,
    process_autofix_updates,
    process_investigation_updates,
    refresh_agent_run,
)
from sentry.seer.entrypoints.registry import autofix_entrypoint_registry
from sentry.seer.entrypoints.types import (
    SeerAgentEntrypoint,
    SeerAutofixEntrypoint,
    SeerEntrypointKey,
    SeerInvestigationEntrypoint,
    SeerOperatorCacheResult,
)
from sentry.seer.models import SeerApiError
from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.testutils.asserts import assert_failure_metric, assert_halt_metric
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.action_log import capture_action_log
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.seer_chat_models import (
    CHAT_MODEL_OPTIONS,
    OPUS_6_REPLACES_OPUS_5_5,
    PICK_MODEL_FEATURES,
)
from sentry.types.activity import ActivityType
from sentry.utils.locking import UnableToAcquireLock


class MockCachePayload(TypedDict):
    thread_id: str


class MockAutofixEntrypoint(SeerAutofixEntrypoint[MockCachePayload]):
    """Mock entrypoint implementation for testing. Stores function calls similar to a mock."""

    key = cast(SeerEntrypointKey, "MOCK")

    def __init__(self) -> None:
        self.thread_id = str(uuid.uuid4())
        self.autofix_errors: list[str] = []
        self.autofix_out_of_credits: list[tuple[bool, SeerCreditDenialReason | None]] = []
        self.autofix_run_ids: list[int] = []
        self.autofix_update_cache_payloads: list[object] = []
        self.autofix_already_exists_states: list[tuple[int, bool]] = []
        self.handoff_errors: list[str] = []
        self.handoff_successes: list[tuple[int, CodingAgentProviderType]] = []
        self.handoff_already_exists: list[tuple[int, CodingAgentProviderType, bool]] = []

    @staticmethod
    def has_access(organization: Organization) -> bool:
        return True

    def on_trigger_autofix_already_exists(self, *, run_id: int, has_complete_stage: bool) -> None:
        self.autofix_already_exists_states.append((run_id, has_complete_stage))

    def on_trigger_autofix_error(self, *, error: str) -> None:
        self.autofix_errors.append(error)

    def on_trigger_autofix_out_of_credits(
        self, *, started: bool, denial_reason: SeerCreditDenialReason | None
    ) -> None:
        self.autofix_out_of_credits.append((started, denial_reason))

    def on_trigger_autofix_success(self, *, run_id: int) -> None:
        self.autofix_run_ids.append(run_id)

    def on_trigger_handoff_already_exists(
        self, *, run_id: int, target: CodingAgentProviderType, has_complete_stage: bool
    ) -> None:
        self.handoff_already_exists.append((run_id, target, has_complete_stage))

    def on_trigger_handoff_error(self, *, error: str) -> None:
        self.handoff_errors.append(error)

    def on_trigger_handoff_success(self, *, run_id: int, target: CodingAgentProviderType) -> None:
        self.handoff_successes.append((run_id, target))

    def create_autofix_cache_payload(self) -> MockCachePayload:
        return {"thread_id": self.thread_id}

    @staticmethod
    def on_autofix_update(
        event_type: SentryAppEventType,
        event_payload: dict[str, Any],
        cache_payload: MockCachePayload,
    ) -> None:
        MockCachePayload(**cache_payload)


@override_settings(SENTRY_SELF_HOSTED=False)
class SeerOperatorTest(TestCase):
    def setUp(self) -> None:
        self.entrypoint = MockAutofixEntrypoint()
        self.operator = SeerAutofixOperator(self.entrypoint)

    def _set_automation_handoff(
        self, target: CodingAgentProviderType = CodingAgentProviderType.CURSOR_BACKGROUND_AGENT
    ) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option("sentry:seer_automation_handoff_target", target.value)
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 789)

    @patch("sentry.seer.entrypoints.operator.has_seer_access", return_value=True)
    def test_has_access_with_seer(self, _mock_has_seer_access: MagicMock) -> None:
        MockNoAccessEntrypoint = Mock(spec=SeerAutofixEntrypoint)
        MockNoAccessEntrypoint.key = cast(SeerEntrypointKey, "MOCK_NO_ACCESS")
        MockNoAccessEntrypoint.has_access.return_value = False
        with (
            patch.dict(
                "sentry.seer.entrypoints.operator.autofix_entrypoint_registry.registrations",
                {
                    MockAutofixEntrypoint.key: MockAutofixEntrypoint,
                    MockNoAccessEntrypoint.key: MockNoAccessEntrypoint,
                },
                clear=True,
            ),
        ):
            assert SeerAutofixOperator.has_access(organization=self.group.project.organization)
            assert SeerAutofixOperator.has_access(
                organization=self.group.project.organization,
                entrypoint_key=MockAutofixEntrypoint.key,
            )
            assert not SeerAutofixOperator.has_access(
                organization=self.group.project.organization,
                entrypoint_key=MockNoAccessEntrypoint.key,
            )

    @patch("sentry.seer.entrypoints.operator.has_seer_access", return_value=False)
    def test_has_access_without_seer(self, _mock_has_seer_access: MagicMock) -> None:
        assert not SeerAutofixOperator.has_access(organization=self.group.project.organization)
        for entrypoint_key in autofix_entrypoint_registry.registrations.keys():
            assert not SeerAutofixOperator.has_access(
                organization=self.group.project.organization,
                entrypoint_key=cast(SeerEntrypointKey, entrypoint_key),
            )

    @patch("sentry.seer.autofix.autofix_agent.get_autofix_agent_state", return_value=None)
    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_agent")
    def test_slack_autofix_kickoff_creates_activity(
        self, mock_trigger_autofix: MagicMock, _mock_get_autofix_state: MagicMock
    ) -> None:
        mock_trigger_autofix.return_value = self.create_seer_run(
            organization=self.organization,
            seer_run_state_id=MOCK_RUN_ID,
        )

        with capture_action_log() as action_log:
            self.operator.trigger_autofix(
                group=self.group,
                user=self.user,
                stopping_point=AutofixStoppingPoint.ROOT_CAUSE,
            )

        assert (
            mock_trigger_autofix.call_args.kwargs["billing_feature"]
            == SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS
        )
        activity = Activity.objects.get(group=self.group, type=ActivityType.TRIGGER_AUTOFIX.value)
        assert activity.user_id == self.user.id
        assert activity.data == {"referrer": AutofixReferrer.SLACK.value}
        action_log.assert_logged(
            TriggerAutofixAction,
            group_id=self.group.id,
            source=ActionSource.SLACK,
            actor=GroupActionActor.user(self.user.id),
            referrer=AutofixReferrer.SLACK.value,
        )

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_agent")
    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_slack_does_not_start_another_run_when_a_single_run_exists(
        self, mock_get_run: MagicMock, mock_trigger_autofix: MagicMock
    ) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=2)
        self.create_seer_agent_run(run=run, source=SINGLE_RUN_FEATURE_ID, group=self.group)

        for status, has_complete_stage in (("processing", False), ("completed", True)):
            self.entrypoint.autofix_already_exists_states = []
            mock_get_run.return_value = SeerRunState(
                run_id=2, blocks=[], status=status, updated_at="2024-01-01T00:00:00Z"
            )

            self.operator.trigger_autofix(
                group=self.group, user=self.user, stopping_point=AutofixStoppingPoint.ROOT_CAUSE
            )

            assert self.entrypoint.autofix_already_exists_states == [(2, has_complete_stage)]
        mock_trigger_autofix.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_agent")
    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_slack_blocks_on_a_single_run_when_a_step_run_never_reached_the_step(
        self, mock_get_run: MagicMock, mock_trigger_autofix: MagicMock
    ) -> None:
        for state_id, source, minutes_ago in ((1, "autofix", 10), (2, SINGLE_RUN_FEATURE_ID, 1)):
            run = self.create_seer_run(
                organization=self.organization,
                seer_run_state_id=state_id,
                last_triggered_at=timezone.now() - timedelta(minutes=minutes_ago),
            )
            self.create_seer_agent_run(run=run, source=source, group=self.group)
        mock_get_run.side_effect = lambda run_id, **_: SeerRunState(
            run_id=run_id,
            blocks=[],
            status="error" if run_id == 1 else "processing",
            updated_at="2024-01-01T00:00:00Z",
        )

        self.operator.trigger_autofix(
            group=self.group, user=self.user, stopping_point=AutofixStoppingPoint.ROOT_CAUSE
        )

        assert self.entrypoint.autofix_already_exists_states == [(2, False)]
        mock_trigger_autofix.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_agent")
    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_slack_starts_a_new_run_when_the_single_run_failed(
        self, mock_get_run: MagicMock, mock_trigger_autofix: MagicMock
    ) -> None:
        run = self.create_seer_run(organization=self.organization, seer_run_state_id=2)
        self.create_seer_agent_run(run=run, source=SINGLE_RUN_FEATURE_ID, group=self.group)
        mock_get_run.return_value = SeerRunState(
            run_id=2, blocks=[], status="error", updated_at="2024-01-01T00:00:00Z"
        )
        mock_trigger_autofix.return_value = self.create_seer_run(
            organization=self.organization, seer_run_state_id=3
        )

        self.operator.trigger_autofix(
            group=self.group, user=self.user, stopping_point=AutofixStoppingPoint.ROOT_CAUSE
        )

        assert self.entrypoint.autofix_already_exists_states == []
        mock_trigger_autofix.assert_called_once()

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_agent")
    @patch("sentry.seer.agent.client.SeerAgentClient.get_run")
    def test_slack_ignores_a_newer_single_run_when_a_step_run_finished(
        self, mock_get_run: MagicMock, mock_trigger_autofix: MagicMock
    ) -> None:
        for state_id, source, minutes_ago in ((1, "autofix", 10), (2, SINGLE_RUN_FEATURE_ID, 1)):
            run = self.create_seer_run(
                organization=self.organization,
                seer_run_state_id=state_id,
                last_triggered_at=timezone.now() - timedelta(minutes=minutes_ago),
            )
            self.create_seer_agent_run(run=run, source=source, group=self.group)
        step_block = MemoryBlock(
            id="1",
            message=Message(role="assistant", metadata={"step": "root_cause"}),
            timestamp="2024-01-01T00:00:00Z",
        )
        mock_get_run.side_effect = lambda run_id, **_: SeerRunState(
            run_id=run_id,
            blocks=[step_block] if run_id == 1 else [],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        self.operator.trigger_autofix(
            group=self.group, user=self.user, stopping_point=AutofixStoppingPoint.ROOT_CAUSE
        )

        assert self.entrypoint.autofix_already_exists_states == [(1, True)]
        mock_trigger_autofix.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.trigger_autofix_agent")
    @patch("sentry.seer.autofix.autofix_agent.get_autofix_run_state")
    @patch("sentry.seer.autofix.autofix_agent.get_autofix_agent_state")
    def test_slack_continuation_reads_billing_feature_from_requested_run(
        self, mock_get_latest: MagicMock, mock_get_requested: MagicMock, mock_trigger: MagicMock
    ) -> None:
        mock_get_latest.return_value = SeerRunState(
            run_id=2,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS,
        )
        mock_get_requested.return_value = SeerRunState(
            run_id=1,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
        )

        self.operator.trigger_autofix(
            group=self.group,
            user=self.user,
            stopping_point=AutofixStoppingPoint.SOLUTION,
            run_id=1,
        )

        mock_get_requested.assert_called_once_with(self.group, 1)
        assert mock_trigger.call_args.kwargs["run_id"] == 1
        assert mock_trigger.call_args.kwargs["billing_feature"] == (
            SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE
        )

    @patch("sentry.seer.autofix.autofix_agent.get_autofix_agent_state")
    @patch("sentry.seer.autofix.autofix_agent.trigger_push_changes")
    def test_slack_open_pr_passes_commit_author(
        self, mock_push_changes: MagicMock, mock_get_autofix_state: MagicMock
    ) -> None:
        mock_get_autofix_state.return_value = SeerRunState(
            run_id=MOCK_RUN_ID,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        def open_pr() -> None:
            self.operator.trigger_autofix(
                group=self.group,
                user=self.user,
                stopping_point=AutofixStoppingPoint.OPEN_PR,
                run_id=MOCK_RUN_ID,
            )

        open_pr()
        assert mock_push_changes.call_args.kwargs["author"] is None

        self.create_external_user(
            user=self.user,
            organization=self.organization,
            provider=ExternalProviders.GITHUB.value,
            external_name="@octocat",
            external_id="583231",
            integration=self.create_integration(
                organization=self.organization, provider="github", external_id="gh:1"
            ),
        )

        open_pr()
        assert mock_push_changes.call_args.kwargs["author"] == {
            "name": self.user.get_display_name(),
            "email": "583231+octocat@users.noreply.github.com",
            "scm_login": "octocat",
        }

    @patch("sentry.seer.autofix.autofix_agent.get_autofix_agent_state", return_value=None)
    @patch(
        "sentry.seer.autofix.autofix_agent.trigger_autofix_agent",
        side_effect=SeerOutOfCreditsException(),
    )
    def test_trigger_autofix_out_of_credits_before_the_run_started(
        self, _mock_trigger_autofix: MagicMock, _mock_get_autofix_state: MagicMock
    ) -> None:
        with patch(
            "sentry.seer.entrypoints.operator.SeerOperatorEventLifecycleMetric",
            wraps=SeerOperatorEventLifecycleMetric,
        ) as mock_metric:
            self.operator.trigger_autofix(
                group=self.group, user=self.user, stopping_point=AutofixStoppingPoint.ROOT_CAUSE
            )

        assert self.entrypoint.autofix_out_of_credits == [(False, None)]
        assert self.entrypoint.autofix_errors == []
        assert self.entrypoint.autofix_run_ids == []
        # Running out of credits is not counted as a trigger error.
        assert [call.kwargs["interaction_type"] for call in mock_metric.call_args_list] == [
            SeerOperatorInteractionType.OPERATOR_TRIGGER_AUTOFIX,
            SeerOperatorInteractionType.ENTRYPOINT_ON_TRIGGER_AUTOFIX_OUT_OF_CREDITS,
        ]

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.seer.autofix.autofix_agent.get_autofix_run_state")
    @patch("sentry.seer.autofix.autofix_agent.get_autofix_agent_state", return_value=None)
    @patch(
        "sentry.seer.autofix.autofix_agent.trigger_autofix_agent",
        side_effect=SeerOutOfCreditsException("daily_cap_exceeded"),
    )
    def test_trigger_autofix_out_of_credits_after_the_run_started(
        self,
        _mock_trigger_autofix: MagicMock,
        _mock_get_autofix_state: MagicMock,
        mock_get_requested_run: MagicMock,
        mock_record: MagicMock,
    ) -> None:
        mock_get_requested_run.return_value = SeerRunState(
            run_id=MOCK_RUN_ID,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        self.operator.trigger_autofix(
            group=self.group,
            user=self.user,
            stopping_point=AutofixStoppingPoint.SOLUTION,
            run_id=MOCK_RUN_ID,
        )

        assert self.entrypoint.autofix_out_of_credits == [(True, "daily_cap_exceeded")]
        assert self.entrypoint.autofix_errors == []
        assert self.entrypoint.autofix_run_ids == []
        assert_halt_metric(mock_record, "not_enough_seer_credits")

    @patch(
        "sentry.seer.autofix.autofix_agent.trigger_autofix_agent",
        side_effect=SeerOutOfCreditsException(),
    )
    @patch("sentry.seer.autofix.autofix_agent.get_autofix_agent_state")
    def test_trigger_autofix_out_of_credits_still_points_at_an_existing_run(
        self, mock_get_autofix_state: MagicMock, mock_trigger_autofix: MagicMock
    ) -> None:
        mock_get_autofix_state.return_value = SeerRunState(
            run_id=MOCK_RUN_ID,
            blocks=[
                MemoryBlock(
                    id="1",
                    message=Message(role="assistant", metadata={"step": "root_cause"}),
                    timestamp="2024-01-01T00:00:00Z",
                )
            ],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
        )

        self.operator.trigger_autofix(
            group=self.group, user=self.user, stopping_point=AutofixStoppingPoint.ROOT_CAUSE
        )

        assert self.entrypoint.autofix_already_exists_states == [(MOCK_RUN_ID, True)]
        assert self.entrypoint.autofix_out_of_credits == []
        mock_trigger_autofix.assert_not_called()

    @patch("sentry.seer.autofix.autofix_agent.trigger_coding_agent_handoff")
    def test_trigger_handoff_no_config_is_silent_halt(
        self, mock_trigger_handoff_helper: MagicMock
    ) -> None:
        self.operator.trigger_handoff(group=self.group, run_id=MOCK_RUN_ID)
        mock_trigger_handoff_helper.assert_not_called()
        assert self.entrypoint.handoff_successes == []
        assert self.entrypoint.handoff_already_exists == []
        assert self.entrypoint.handoff_errors == []

    @patch("sentry.seer.entrypoints.operator.fetch_run_status", return_value=None)
    @patch(
        "sentry.seer.autofix.autofix_agent.trigger_coding_agent_handoff",
        side_effect=RuntimeError("boom"),
    )
    def test_trigger_handoff_launch_error_calls_error_hook(
        self, mock_trigger_handoff_helper: MagicMock, mock_fetch_status: MagicMock
    ) -> None:
        self._set_automation_handoff()
        mock_fetch_status.return_value = self._build_explorer_state_with_agents({})
        self.operator.trigger_handoff(group=self.group, run_id=MOCK_RUN_ID)
        assert self.entrypoint.handoff_errors == [
            "Encountered an error while launching the coding agent"
        ]
        assert self.entrypoint.handoff_successes == []

    def _build_explorer_state_with_agents(
        self, agents: dict[str, CodingAgentState]
    ) -> SeerRunState:
        return SeerRunState(
            run_id=MOCK_RUN_ID,
            blocks=[],
            status="completed",
            updated_at="2024-01-01T00:00:00Z",
            coding_agents=agents,
        )

    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    @patch("sentry.seer.autofix.autofix_agent.trigger_coding_agent_handoff")
    def test_trigger_handoff_success(
        self, mock_trigger_handoff_helper: MagicMock, mock_fetch_status: MagicMock
    ) -> None:
        self._set_automation_handoff()
        mock_fetch_status.return_value = self._build_explorer_state_with_agents({})
        self.operator.trigger_handoff(group=self.group, run_id=MOCK_RUN_ID)
        mock_trigger_handoff_helper.assert_called_once()
        assert mock_trigger_handoff_helper.call_args.kwargs["referrer"] == AutofixReferrer.SLACK
        assert self.entrypoint.handoff_successes == [
            (MOCK_RUN_ID, CodingAgentProviderType.CURSOR_BACKGROUND_AGENT)
        ]
        assert self.entrypoint.handoff_already_exists == []
        assert self.entrypoint.handoff_errors == []

    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    @patch("sentry.seer.autofix.autofix_agent.trigger_coding_agent_handoff")
    def test_trigger_handoff_already_exists_running(
        self, mock_trigger_handoff_helper: MagicMock, mock_fetch_status: MagicMock
    ) -> None:
        self._set_automation_handoff()
        mock_fetch_status.return_value = self._build_explorer_state_with_agents(
            {
                "agent-1": CodingAgentState(
                    id="agent-1",
                    status="running",
                    provider="cursor_background_agent",
                    name="Cursor",
                    started_at=datetime.now(),
                )
            }
        )
        self.operator.trigger_handoff(group=self.group, run_id=MOCK_RUN_ID)
        mock_trigger_handoff_helper.assert_not_called()
        assert self.entrypoint.handoff_already_exists == [
            (MOCK_RUN_ID, CodingAgentProviderType.CURSOR_BACKGROUND_AGENT, False)
        ]

    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    @patch("sentry.seer.autofix.autofix_agent.trigger_coding_agent_handoff")
    def test_trigger_handoff_already_exists_completed(
        self, mock_trigger_handoff_helper: MagicMock, mock_fetch_status: MagicMock
    ) -> None:
        self._set_automation_handoff()
        mock_fetch_status.return_value = self._build_explorer_state_with_agents(
            {
                "agent-1": CodingAgentState(
                    id="agent-1",
                    status="completed",
                    provider="cursor_background_agent",
                    name="Cursor",
                    started_at=datetime.now(),
                )
            }
        )
        self.operator.trigger_handoff(group=self.group, run_id=MOCK_RUN_ID)
        mock_trigger_handoff_helper.assert_not_called()
        assert self.entrypoint.handoff_already_exists == [
            (MOCK_RUN_ID, CodingAgentProviderType.CURSOR_BACKGROUND_AGENT, True)
        ]

    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    @patch("sentry.seer.autofix.autofix_agent.trigger_coding_agent_handoff")
    def test_trigger_handoff_proceeds_when_all_agents_failed(
        self, mock_trigger_handoff_helper: MagicMock, mock_fetch_status: MagicMock
    ) -> None:
        self._set_automation_handoff()
        mock_fetch_status.return_value = self._build_explorer_state_with_agents(
            {
                "agent-1": CodingAgentState(
                    id="agent-1",
                    status="failed",
                    provider="cursor_background_agent",
                    name="Cursor",
                    started_at=datetime.now(),
                )
            }
        )
        self.operator.trigger_handoff(group=self.group, run_id=MOCK_RUN_ID)
        mock_trigger_handoff_helper.assert_called_once()
        assert self.entrypoint.handoff_successes == [
            (MOCK_RUN_ID, CodingAgentProviderType.CURSOR_BACKGROUND_AGENT)
        ]
        assert self.entrypoint.handoff_already_exists == []

    @patch(
        "sentry.seer.entrypoints.operator.fetch_run_status",
        side_effect=Exception("seer down"),
    )
    @patch("sentry.seer.autofix.autofix_agent.trigger_coding_agent_handoff")
    def test_trigger_handoff_state_fetch_error_calls_error_hook(
        self, mock_trigger_handoff_helper: MagicMock, mock_fetch_status: MagicMock
    ) -> None:
        self._set_automation_handoff()
        self.operator.trigger_handoff(group=self.group, run_id=MOCK_RUN_ID)
        mock_trigger_handoff_helper.assert_not_called()
        assert self.entrypoint.handoff_errors == ["Encountered an error while talking to Seer"]
        assert self.entrypoint.handoff_successes == []

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch.dict(
        "sentry.seer.entrypoints.operator.autofix_entrypoint_registry.registrations",
        {MockAutofixEntrypoint.key: MockAutofixEntrypoint},
        clear=True,
    )
    def test_process_autofix_updates_early_exits(self, _mock_has_access: MagicMock) -> None:
        with patch.object(MockAutofixEntrypoint, "on_autofix_update") as mock_on_autofix_update:
            # Missing group_id/run_id
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED,
                event_payload={},
                organization_id=self.organization.id,
            )
            mock_on_autofix_update.assert_not_called()

            # Invalid event type
            process_autofix_updates(
                event_type=SentryAppEventType.ISSUE_CREATED,
                event_payload={"run_id": MOCK_RUN_ID, "group_id": self.group.id},
                organization_id=self.organization.id,
            )
            mock_on_autofix_update.assert_not_called()

            # Group not found
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ROOT_CAUSE_STARTED,
                event_payload={"run_id": MOCK_RUN_ID, "group_id": -1},
                organization_id=self.organization.id,
            )
            mock_on_autofix_update.assert_not_called()

            # Cache miss
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED,
                event_payload={"run_id": MOCK_RUN_ID, "group_id": self.group.id},
                organization_id=self.organization.id,
            )
            mock_on_autofix_update.assert_not_called()

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch("sentry.seer.entrypoints.cache.SeerOperatorAutofixCache.get")
    def test_process_autofix_updates(
        self, mock_autofix_cache_get: MagicMock, _mock_has_access: MagicMock
    ) -> None:
        cache_payload = self.entrypoint.create_autofix_cache_payload()
        mock_autofix_cache_get.side_effect = lambda **kwargs: SeerOperatorCacheResult(
            payload=cache_payload, source="run_id", key="abc"
        )
        mock_entrypoint_cls = Mock(spec=SeerAutofixEntrypoint)
        mock_entrypoint_cls.has_access.return_value = True
        event_type = SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED
        event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}

        with patch.dict(
            "sentry.seer.entrypoints.operator.autofix_entrypoint_registry.registrations",
            {MockAutofixEntrypoint.key: mock_entrypoint_cls},
            clear=True,
        ):
            process_autofix_updates(
                event_type=event_type,
                event_payload=event_payload,
                organization_id=self.organization.id,
            )

        mock_entrypoint_cls.on_autofix_update.assert_called_once_with(
            event_type=event_type,
            event_payload=event_payload,
            cache_payload=cache_payload,
        )

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch("sentry.seer.entrypoints.cache.SeerOperatorAutofixCache.get")
    def test_process_autofix_updates_with_activity_already_recorded(
        self, mock_autofix_cache_get: MagicMock, _mock_has_access: MagicMock
    ) -> None:
        cache_payload = self.entrypoint.create_autofix_cache_payload()
        mock_autofix_cache_get.return_value = SeerOperatorCacheResult(
            payload=cache_payload, source="run_id", key="abc"
        )
        mock_entrypoint_cls = Mock(spec=SeerAutofixEntrypoint)
        mock_entrypoint_cls.has_access.return_value = True
        event_type = SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED
        event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}

        with patch.dict(
            "sentry.seer.entrypoints.operator.autofix_entrypoint_registry.registrations",
            {MockAutofixEntrypoint.key: mock_entrypoint_cls},
            clear=True,
        ):
            process_autofix_updates(
                event_type=event_type,
                event_payload=event_payload,
                organization_id=self.organization.id,
                activity_already_recorded=True,
            )

        assert not Activity.objects.filter(
            group=self.group, type=ActivityType.SEER_RCA_COMPLETED.value
        ).exists()
        mock_entrypoint_cls.on_autofix_update.assert_called_once_with(
            event_type=event_type,
            event_payload=event_payload,
            cache_payload=cache_payload,
        )

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch("sentry.seer.entrypoints.cache.SeerOperatorAutofixCache.get")
    def test_process_autofix_updates_errored_reaches_entrypoints_without_activity(
        self, mock_autofix_cache_get: MagicMock, _mock_has_access: MagicMock
    ) -> None:
        cache_payload = self.entrypoint.create_autofix_cache_payload()
        mock_autofix_cache_get.return_value = SeerOperatorCacheResult(
            payload=cache_payload, source="run_id", key="abc"
        )
        mock_entrypoint_cls = Mock(spec=SeerAutofixEntrypoint)
        mock_entrypoint_cls.has_access.return_value = True
        event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}
        activity_count = Activity.objects.filter(group=self.group).count()

        with (
            override_options({"issues.record-seer-actions-as-activities": True}),
            patch.dict(
                "sentry.seer.entrypoints.operator.autofix_entrypoint_registry.registrations",
                {MockAutofixEntrypoint.key: mock_entrypoint_cls},
                clear=True,
            ),
        ):
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ERRORED,
                event_payload=event_payload,
                organization_id=self.organization.id,
            )

        mock_entrypoint_cls.on_autofix_update.assert_called_once_with(
            event_type=SentryAppEventType.SEER_ERRORED,
            event_payload=event_payload,
            cache_payload=cache_payload,
        )
        assert Activity.objects.filter(group=self.group).count() == activity_count

    def test_process_autofix_updates_no_operator_access(self) -> None:
        mock_entrypoint_cls = Mock(spec=SeerAutofixEntrypoint)
        event_type = SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED
        event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}

        with (
            patch.object(SeerAutofixOperator, "has_access", return_value=False),
            patch.dict(
                "sentry.seer.entrypoints.operator.autofix_entrypoint_registry.registrations",
                {MockAutofixEntrypoint.key: mock_entrypoint_cls},
                clear=True,
            ),
        ):
            process_autofix_updates(
                event_type=event_type,
                event_payload=event_payload,
                organization_id=self.organization.id,
            )

        mock_entrypoint_cls.has_access.assert_not_called()
        mock_entrypoint_cls.on_autofix_update.assert_not_called()

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    @patch("sentry.seer.entrypoints.cache.SeerOperatorAutofixCache.get")
    def test_process_autofix_updates_skips_entrypoint_without_access(
        self, mock_autofix_cache_get: MagicMock, _mock_has_access: MagicMock
    ) -> None:
        cache_payload = self.entrypoint.create_autofix_cache_payload()
        mock_autofix_cache_get.side_effect = lambda **kwargs: SeerOperatorCacheResult(
            payload=cache_payload, source="run_id", key="abc"
        )
        mock_no_access_cls = Mock(spec=SeerAutofixEntrypoint)
        mock_no_access_cls.has_access.return_value = False
        mock_has_access_cls = Mock(spec=SeerAutofixEntrypoint)
        mock_has_access_cls.has_access.return_value = True
        event_type = SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED
        event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}

        with patch.dict(
            "sentry.seer.entrypoints.operator.autofix_entrypoint_registry.registrations",
            {
                "NO_ACCESS": mock_no_access_cls,
                "HAS_ACCESS": mock_has_access_cls,
            },
            clear=True,
        ):
            process_autofix_updates(
                event_type=event_type,
                event_payload=event_payload,
                organization_id=self.organization.id,
            )

        mock_no_access_cls.on_autofix_update.assert_not_called()
        mock_has_access_cls.on_autofix_update.assert_called_once_with(
            event_type=event_type,
            event_payload=event_payload,
            cache_payload=cache_payload,
        )

    def test_can_trigger_autofix_returns_false_without_seer_access(self) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)
        assert SeerAutofixOperator.can_trigger_autofix(group=self.group) is False

    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    def test_can_trigger_autofix_returns_true_when_all_conditions_met(
        self, mock_quota: MagicMock
    ) -> None:
        assert SeerAutofixOperator.can_trigger_autofix(group=self.group) is True

    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    def test_can_trigger_autofix_returns_false_for_ineligible_category(
        self, mock_quota: MagicMock
    ) -> None:
        from sentry.issues.grouptype import FeedbackGroup

        feedback_group = self.create_group(project=self.project, type=FeedbackGroup.type_id)
        assert SeerAutofixOperator.can_trigger_autofix(group=feedback_group) is False

    @patch("sentry.quotas.backend.check_seer_quota", return_value=False)
    def test_can_trigger_autofix_returns_false_without_quota(self, mock_quota: MagicMock) -> None:
        assert SeerAutofixOperator.can_trigger_autofix(group=self.group) is False

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    def test_can_trigger_autofix_returns_false_without_root_cause_credits(
        self, _mock_quota: MagicMock, mock_check_seer_credits: MagicMock
    ) -> None:
        assert SeerAutofixOperator.can_trigger_autofix(group=self.group) is False
        mock_check_seer_credits.assert_called_once()

    @with_feature(
        {"organizations:token-billed-seer-enabled": True, "organizations:autofix-single-run": True}
    )
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_can_trigger_autofix_checks_single_run_estimate(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        SeerAutofixOperator.can_trigger_autofix(group=self.group)
        self.organization.update_option("sentry:enable_seer_coding", False)
        SeerAutofixOperator.can_trigger_autofix(group=self.group)

        estimates = [
            c.args[0].predicted_credit_usage for c in mock_check_seer_credits.call_args_list
        ]
        assert estimates == [165, 75]

    @patch("sentry.seer_credit.backend.check_seer_credits")
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    def test_can_trigger_autofix_skips_credit_check_when_not_token_billed(
        self, _mock_quota: MagicMock, mock_check_seer_credits: MagicMock
    ) -> None:
        assert SeerAutofixOperator.can_trigger_autofix(group=self.group) is True
        mock_check_seer_credits.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    @patch("sentry.quotas.backend.check_seer_quota", return_value=False)
    def test_can_trigger_autofix_skips_quota_check_for_token_billed_orgs(
        self, mock_quota: MagicMock, mock_check_seer_credits: MagicMock
    ) -> None:
        assert SeerAutofixOperator.can_trigger_autofix(group=self.group) is True
        mock_check_seer_credits.assert_called_once()
        mock_quota.assert_not_called()

    @patch("sentry.seer.autofix.feature.dispatch.is_free_cohort_org", return_value=True)
    @patch("sentry.quotas.backend.check_seer_quota", return_value=False)
    def test_can_trigger_autofix_skips_quota_check_for_free_cohort_orgs(
        self, mock_quota: MagicMock, _mock_free_cohort: MagicMock
    ) -> None:
        assert SeerAutofixOperator.can_trigger_autofix(group=self.group) is True
        mock_quota.assert_not_called()

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_seer_event_creates_activity_rca_completed(self, _mock_has_access: MagicMock) -> None:
        event_payload = {
            "run_id": MOCK_RUN_ID,
            "group_id": self.group.id,
            "root_cause": {
                "one_line_description": "Test root cause summary",
                "five_whys": ["why1", "why2"],
                "reproduction_steps": ["step1"],
                "relevant_repo": "getsentry/sentry",
            },
        }

        process_autofix_updates(
            event_type=SentryAppEventType.SEER_ROOT_CAUSE_COMPLETED,
            event_payload=event_payload,
            organization_id=self.organization.id,
        )

        activity = Activity.objects.get(
            group=self.group, type=ActivityType.SEER_RCA_COMPLETED.value
        )
        assert activity.data["run_id"] == MOCK_RUN_ID
        assert activity.data["summary"] == "Test root cause summary"
        assert "root_cause" not in activity.data
        assert "five_whys" not in activity.data

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_seer_event_creates_activity_solution_completed(
        self, _mock_has_access: MagicMock
    ) -> None:
        activity_datetime = datetime.fromisoformat("2024-01-15T10:30:00+00:00")
        event_payload = {
            "run_id": MOCK_RUN_ID,
            "group_id": self.group.id,
            "solution": {
                "one_line_summary": "Test solution summary",
                "steps": [{"title": "Fix the bug", "description": "Change X to Y"}],
            },
        }

        process_autofix_updates(
            event_type=SentryAppEventType.SEER_SOLUTION_COMPLETED,
            event_payload=event_payload,
            organization_id=self.organization.id,
            activity_datetime=activity_datetime.isoformat(),
        )

        activity = Activity.objects.get(
            group=self.group, type=ActivityType.SEER_SOLUTION_COMPLETED.value
        )
        assert activity.data["run_id"] == MOCK_RUN_ID
        assert activity.data["summary"] == "Test solution summary"
        assert "solution" not in activity.data
        assert "steps" not in activity.data
        assert activity.datetime > activity_datetime

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_seer_event_creates_activity_coding_completed(
        self, _mock_has_access: MagicMock
    ) -> None:
        event_payload = {
            "run_id": MOCK_RUN_ID,
            "group_id": self.group.id,
            "code_changes": {"getsentry/sentry": [{"diff": "...", "path": "foo.py"}]},
        }

        process_autofix_updates(
            event_type=SentryAppEventType.SEER_CODING_COMPLETED,
            event_payload=event_payload,
            organization_id=self.organization.id,
        )

        activity = Activity.objects.get(
            group=self.group, type=ActivityType.SEER_CODING_COMPLETED.value
        )
        assert activity.data["run_id"] == MOCK_RUN_ID
        assert "changes" not in activity.data
        assert "code_changes" not in activity.data

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_create_seer_activity_all_mapped_event_types(self, _mock_has_access: MagicMock) -> None:
        with capture_action_log() as action_log:
            for seer_event, expected_activity_type in SEER_EVENT_TO_ACTIVITY_TYPE.items():
                event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}
                process_autofix_updates(
                    event_type=seer_event,
                    event_payload=event_payload,
                    organization_id=self.organization.id,
                    activity_attribution={"referrer": AutofixReferrer.GITHUB_PR_COMMENT},
                )
                assert Activity.objects.filter(
                    group=self.group, type=expected_activity_type.value
                ).exists(), f"Activity not created for {seer_event}"

            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ITERATION_STARTED,
                event_payload={"run_id": MOCK_RUN_ID, "group_id": self.group.id},
                organization_id=self.organization.id,
                activity_attribution={
                    "referrer": AutofixReferrer.WEB,
                    "actor_user_id": self.user.id,
                },
            )
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ITERATION_STARTED,
                event_payload={"run_id": MOCK_RUN_ID, "group_id": self.group.id},
                organization_id=self.organization.id,
                activity_attribution={"referrer": AutofixReferrer.UNKNOWN},
            )

        action_log.assert_logged(
            SeerIterationStartedAction,
            group_id=self.group.id,
            source=ActionSource.GITHUB,
            actor=SYSTEM_ACTOR,
            run_id=MOCK_RUN_ID,
            referrer=AutofixReferrer.GITHUB_PR_COMMENT.value,
        )
        action_log.assert_logged(
            SeerIterationStartedAction,
            group_id=self.group.id,
            source=ActionSource.WEB,
            actor=GroupActionActor.user(self.user.id),
            run_id=MOCK_RUN_ID,
            referrer=AutofixReferrer.WEB.value,
        )
        action_log.assert_logged(
            SeerIterationStartedAction,
            group_id=self.group.id,
            source=ActionSource.UNKNOWN,
            actor=SYSTEM_ACTOR,
            run_id=MOCK_RUN_ID,
            referrer=AutofixReferrer.UNKNOWN.value,
        )
        assert Activity.objects.filter(
            group=self.group,
            type=ActivityType.SEER_ITERATION_STARTED.value,
            user_id=self.user.id,
        ).exists()

    def test_create_seer_activity_seer_stopped(self) -> None:
        _create_seer_activity(
            self.group,
            SentryAppEventType.SEER_STOPPED,
            {
                "run_id": 1,
                "group_id": self.group.id,
                "stop": {"reason": "R", "suggestion": "S"},
            },
        )

        activity = Activity.objects.get(group=self.group, type=ActivityType.SEER_STOPPED.value)
        assert activity.data == {"run_id": 1, "reason": "R", "suggestion": "S"}

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_create_seer_activity_skips_non_seer_events(self, _mock_has_access: MagicMock) -> None:
        event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}

        process_autofix_updates(
            event_type=SentryAppEventType.ISSUE_CREATED,
            event_payload=event_payload,
            organization_id=self.organization.id,
        )

        seer_type_values = [t.value for t in SEER_EVENT_TO_ACTIVITY_TYPE.values()]
        assert not Activity.objects.filter(group=self.group, type__in=seer_type_values).exists()

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_create_seer_activity_option_disabled(self, _mock_has_access: MagicMock) -> None:
        event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}

        with override_options({"issues.record-seer-actions-as-activities": False}):
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_ROOT_CAUSE_STARTED,
                event_payload=event_payload,
                organization_id=self.organization.id,
            )

        seer_type_values = [t.value for t in SEER_EVENT_TO_ACTIVITY_TYPE.values()]
        assert not Activity.objects.filter(group=self.group, type__in=seer_type_values).exists()

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_create_seer_activity_pr_created_with_pull_requests(
        self, _mock_has_access: MagicMock
    ) -> None:
        event_payload = {
            "run_id": MOCK_RUN_ID,
            "group_id": self.group.id,
            "pull_requests": [
                {
                    "pull_request": {
                        "pr_number": 42,
                        "pr_url": "https://github.com/owner/repo/pull/42",
                    },
                    "repo_name": "owner/repo",
                    "provider": "github",
                }
            ],
        }

        process_autofix_updates(
            event_type=SentryAppEventType.SEER_PR_CREATED,
            event_payload=event_payload,
            organization_id=self.organization.id,
            activity_attribution={
                "referrer": AutofixReferrer.WEB,
                "actor_user_id": self.user.id,
            },
        )

        activity = Activity.objects.get(group=self.group, type=ActivityType.SEER_PR_CREATED.value)
        assert activity.user_id == self.user.id
        assert activity.data["pull_requests"][0]["repo_name"] == "owner/repo"
        assert (
            activity.data["pull_requests"][0]["pull_request"]["pr_url"]
            == "https://github.com/owner/repo/pull/42"
        )

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_create_seer_activity_pr_ready_records_each_pull_request_once(
        self, _mock_has_access: MagicMock
    ) -> None:
        def report(run_id: int, pr_numbers: list[int]) -> None:
            process_autofix_updates(
                event_type=SentryAppEventType.SEER_PR_READY_FOR_REVIEW,
                event_payload={
                    "run_id": run_id,
                    "group_id": self.group.id,
                    "pull_requests": [
                        {"pull_request": {"pr_url": f"https://github.com/owner/repo/pull/{n}"}}
                        for n in pr_numbers
                    ],
                },
                organization_id=self.organization.id,
            )

        report(MOCK_RUN_ID, [1])
        report(MOCK_RUN_ID, [1])
        report(MOCK_RUN_ID, [1, 2])
        report(MOCK_RUN_ID + 1, [1])

        activities = Activity.objects.filter(
            group=self.group, type=ActivityType.SEER_PR_READY_FOR_REVIEW.value
        ).order_by("id")
        assert [
            (
                activity.data["run_id"],
                [pr["pull_request"]["pr_url"] for pr in activity.data["pull_requests"]],
            )
            for activity in activities
        ] == [
            (MOCK_RUN_ID, ["https://github.com/owner/repo/pull/1"]),
            (MOCK_RUN_ID, ["https://github.com/owner/repo/pull/2"]),
            (MOCK_RUN_ID + 1, ["https://github.com/owner/repo/pull/1"]),
        ]

    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_create_seer_activity_iteration_completed(self, _mock_has_access: MagicMock) -> None:
        event_payload = {
            "run_id": MOCK_RUN_ID,
            "group_id": self.group.id,
            "code_changes": {"owner/repo": [{"diff": "...", "path": "foo.py"}]},
            "pull_requests": [
                {
                    "pull_request": {
                        "pr_number": 42,
                        "pr_url": "https://github.com/owner/repo/pull/42",
                    },
                    "repo_name": "owner/repo",
                    "provider": "github",
                }
            ],
        }

        process_autofix_updates(
            event_type=SentryAppEventType.SEER_ITERATION_COMPLETED,
            event_payload=event_payload,
            organization_id=self.organization.id,
        )

        activity = Activity.objects.get(
            group=self.group, type=ActivityType.SEER_ITERATION_COMPLETED.value
        )
        assert activity.data["pull_requests"][0]["repo_name"] == "owner/repo"
        assert activity.data["code_changes"]["owner/repo"][0]["path"] == "foo.py"

    @patch("sentry.models.activity.invoke_workflow_activity_handlers")
    @patch.object(SeerAutofixOperator, "has_access", return_value=True)
    def test_create_seer_activity_invokes_workflow_activity_handlers(
        self, _mock_has_access: MagicMock, mock_invoke: MagicMock
    ) -> None:
        event_payload = {"run_id": MOCK_RUN_ID, "group_id": self.group.id}

        process_autofix_updates(
            event_type=SentryAppEventType.SEER_ROOT_CAUSE_STARTED,
            event_payload=event_payload,
            organization_id=self.organization.id,
        )

        mock_invoke.assert_called_once()
        group, activity = mock_invoke.call_args[0][:2]
        assert group == self.group
        assert activity.type == ActivityType.SEER_RCA_STARTED.value


class TestGetAutofixExplorerStatus(TestCase):
    @staticmethod
    def _make_block(step: str, block_id: str = "1") -> MemoryBlock:
        return MemoryBlock(
            id=block_id,
            message=Message(role="assistant", metadata={"step": step}),
            timestamp="2024-01-01T00:00:00Z",
        )

    @staticmethod
    def _make_state(
        blocks: list[MemoryBlock],
        status: str = "completed",
        repo_pr_states: dict[str, RepoPRState] | None = None,
    ) -> SeerRunState:
        return SeerRunState(
            run_id=1,
            blocks=blocks,
            status=status,
            updated_at="2024-01-01T00:00:00Z",
            repo_pr_states=repo_pr_states or {},
        )

    def test_no_blocks_returns_none(self) -> None:
        state = self._make_state(blocks=[])
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is None

    def test_blocks_with_no_metadata_returns_none(self) -> None:
        block = MemoryBlock(
            id="1",
            message=Message(role="assistant", metadata=None),
            timestamp="2024-01-01T00:00:00Z",
        )
        state = self._make_state(blocks=[block])
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is None

    def test_blocks_with_metadata_but_no_step_key_returns_none(self) -> None:
        block = MemoryBlock(
            id="1",
            message=Message(role="assistant", metadata={"other": "value"}),
            timestamp="2024-01-01T00:00:00Z",
        )
        state = self._make_state(blocks=[block])
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is None

    def test_block_with_invalid_step_value_returns_none(self) -> None:
        block = MemoryBlock(
            id="1",
            message=Message(role="assistant", metadata={"step": "not_a_real_step"}),
            timestamp="2024-01-01T00:00:00Z",
        )
        state = self._make_state(blocks=[block])
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is None

    def test_matching_last_block_processing_returns_false(self) -> None:
        block = self._make_block("root_cause")
        state = self._make_state(blocks=[block], status="processing")
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is False

    def test_matching_last_block_completed_returns_true(self) -> None:
        block = self._make_block("root_cause")
        state = self._make_state(blocks=[block], status="completed")
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is True

    def test_matching_last_block_error_returns_true(self) -> None:
        block = self._make_block("root_cause")
        state = self._make_state(blocks=[block], status="error")
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is True

    def test_matching_block_not_last_returns_true(self) -> None:
        root_cause_block = self._make_block("root_cause", block_id="1")
        solution_block = self._make_block("solution", block_id="2")
        state = self._make_state(blocks=[root_cause_block, solution_block], status="processing")
        # root_cause is not the last block, so it's already completed
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is True

    def test_open_pr_no_repo_pr_states_returns_false(self) -> None:
        block = self._make_block("code_changes")
        state = self._make_state(blocks=[block], repo_pr_states={})
        assert get_autofix_explorer_status(AutofixStoppingPoint.OPEN_PR, state) is None

    def test_open_pr_all_prs_completed_returns_true(self) -> None:
        block = self._make_block("code_changes")
        pr_states = {
            "repo1": RepoPRState(repo_name="repo1", pr_creation_status="completed"),
            "repo2": RepoPRState(repo_name="repo2", pr_creation_status="completed"),
        }
        state = self._make_state(blocks=[block], repo_pr_states=pr_states)
        assert get_autofix_explorer_status(AutofixStoppingPoint.OPEN_PR, state) is True

    def test_open_pr_some_prs_still_creating_returns_false(self) -> None:
        block = self._make_block("code_changes")
        pr_states = {
            "repo1": RepoPRState(repo_name="repo1", pr_creation_status="completed"),
            "repo2": RepoPRState(repo_name="repo2", pr_creation_status="creating"),
        }
        state = self._make_state(blocks=[block], repo_pr_states=pr_states)
        assert get_autofix_explorer_status(AutofixStoppingPoint.OPEN_PR, state) is False

    def test_multiple_stopping_points(self) -> None:
        """Verify from_autofix_stopping_point mapping works for various stopping points."""
        root_cause_block = self._make_block("root_cause", block_id="1")
        solution_block = self._make_block("solution", block_id="2")
        code_changes_block = self._make_block("code_changes", block_id="3")
        state = self._make_state(
            blocks=[root_cause_block, solution_block, code_changes_block],
            status="processing",
        )

        # root_cause and solution are not the last block → True
        assert get_autofix_explorer_status(AutofixStoppingPoint.ROOT_CAUSE, state) is True
        assert get_autofix_explorer_status(AutofixStoppingPoint.SOLUTION, state) is True
        # code_changes is the last block and status is processing → False
        assert get_autofix_explorer_status(AutofixStoppingPoint.CODE_CHANGES, state) is False


class MockAgentEntrypoint(SeerAgentEntrypoint[MockCachePayload]):
    """Mock agent entrypoint for testing."""

    key = cast(SeerEntrypointKey, "MOCK_AGENT")

    def __init__(self) -> None:
        self.thread_id = str(uuid.uuid4())
        self.agent_errors: list[str] = []
        self.agent_run_ids: list[int] = []

    @staticmethod
    def has_access(organization: Organization | RpcOrganization) -> bool:
        return True

    def on_trigger_agent_error(self, *, error: str) -> None:
        self.agent_errors.append(error)

    def on_trigger_agent_success(self, *, run_id: int) -> None:
        self.agent_run_ids.append(run_id)

    def create_agent_cache_payload(self) -> MockCachePayload:
        return {"thread_id": self.thread_id}

    @staticmethod
    def on_agent_update(cache_payload: MockCachePayload, run_id: int, state: SeerRunState) -> None:
        return None


@override_settings(SENTRY_SELF_HOSTED=False)
class TestSeerAgentOperatorAccess(TestCase):
    def setUp(self) -> None:
        self.entrypoint = MockAgentEntrypoint()
        self.operator = SeerAgentOperator(self.entrypoint)

    def test_has_access_with_seer_agent(self) -> None:
        MockNoAccessEntrypoint = Mock(spec=SeerAgentEntrypoint)
        MockNoAccessEntrypoint.key = cast(SeerEntrypointKey, "MOCK_NO_ACCESS")
        MockNoAccessEntrypoint.has_access.return_value = False
        with (
            self.feature(
                {
                    "organizations:seer-explorer": True,
                }
            ),
            patch.dict(
                "sentry.seer.entrypoints.operator.agent_entrypoint_registry.registrations",
                {
                    MockAgentEntrypoint.key: MockAgentEntrypoint,
                    MockNoAccessEntrypoint.key: MockNoAccessEntrypoint,
                },
                clear=True,
            ),
        ):
            assert SeerAgentOperator.has_access(organization=self.organization)
            assert SeerAgentOperator.has_access(
                organization=self.organization,
                entrypoint_key=MockAgentEntrypoint.key,
            )
            assert not SeerAgentOperator.has_access(
                organization=self.organization,
                entrypoint_key=MockNoAccessEntrypoint.key,
            )

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_has_access_without_seer_agent(self) -> None:
        assert not SeerAgentOperator.has_access(organization=self.organization)


class TestSeerOperatorCompletionHook(TestCase):
    @patch("sentry.seer.entrypoints.operator.refresh_agent_run.apply_async")
    def test_execute_only_queues_a_refresh(self, mock_apply_async: MagicMock) -> None:
        SeerOperatorCompletionHook.execute(self.organization, MOCK_RUN_ID)

        mock_apply_async.assert_called_once_with(
            kwargs={"organization_id": self.organization.id, "run_id": MOCK_RUN_ID}
        )


class TestRefreshAgentRun(TestCase):
    def _refresh(self) -> None:
        refresh_agent_run(organization_id=self.organization.id, run_id=MOCK_RUN_ID)

    def _make_state(
        self,
        blocks: list[MemoryBlock],
        status: str = "completed",
        pending_user_input: PendingUserInput | None = None,
    ) -> SeerRunState:
        return SeerRunState(
            run_id=MOCK_RUN_ID,
            blocks=blocks,
            status=status,
            updated_at="2024-01-01T00:00:00Z",
            pending_user_input=pending_user_input,
        )

    _SENTINEL = object()

    def _execute_with_mock_entrypoint(
        self,
        mock_fetch: Mock,
        state: SeerRunState,
        *,
        cache_return_value: object = _SENTINEL,
        registrations: dict[str, Mock] | None = None,
    ) -> Mock:
        """Execute the hook with a standard mock entrypoint setup.

        Returns the mock entrypoint class so callers can assert on it.
        """
        if cache_return_value is self._SENTINEL:
            cache_return_value = {"thread_id": "abc", "organization_id": self.organization.id}

        mock_fetch.return_value = state
        mock_entrypoint_cls = Mock(spec=SeerAgentEntrypoint)
        mock_entrypoint_cls.has_access.return_value = True

        if registrations is None:
            registrations = {MockAgentEntrypoint.key: mock_entrypoint_cls}

        with (
            patch.dict(
                "sentry.seer.entrypoints.operator.agent_entrypoint_registry.registrations",
                registrations,
                clear=True,
            ),
            patch(
                "sentry.seer.entrypoints.operator.SeerOperatorAgentCache.get",
                return_value=cache_return_value,
            ),
            patch(
                "sentry.seer.entrypoints.operator.SeerAgentOperator.has_access",
                return_value=True,
            ),
        ):
            self._refresh()

        return mock_entrypoint_cls

    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    def test_execute_passes_the_run_state(self, mock_fetch: MagicMock) -> None:
        state = self._make_state(
            blocks=[
                MemoryBlock(
                    id="1",
                    message=Message(role="assistant", content="summary"),
                    timestamp="2024-01-01T00:00:00Z",
                ),
            ]
        )
        mock_entrypoint_cls = self._execute_with_mock_entrypoint(mock_fetch, state)

        mock_entrypoint_cls.on_agent_update.assert_called_once_with(
            cache_payload={"thread_id": "abc", "organization_id": self.organization.id},
            run_id=MOCK_RUN_ID,
            state=state,
        )

    @patch("sentry.seer.entrypoints.operator.SeerAgentOperator.has_access", return_value=True)
    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    def test_execute_returns_early_on_fetch_error(
        self, mock_fetch: MagicMock, _mock_access: MagicMock
    ) -> None:
        mock_fetch.side_effect = Exception("Seer is down")
        mock_entrypoint_cls = Mock(spec=SeerAgentEntrypoint)

        with patch.dict(
            "sentry.seer.entrypoints.operator.agent_entrypoint_registry.registrations",
            {MockAgentEntrypoint.key: mock_entrypoint_cls},
            clear=True,
        ):
            self._refresh()

        mock_entrypoint_cls.on_agent_update.assert_not_called()

    @patch("sentry.seer.entrypoints.operator.SeerAgentOperator.has_access", return_value=True)
    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    def test_execute_skips_entrypoint_without_access(
        self, mock_fetch: MagicMock, _mock_access: MagicMock
    ) -> None:
        state = self._make_state(
            blocks=[
                MemoryBlock(
                    id="1",
                    message=Message(role="assistant", content="summary"),
                    timestamp="2024-01-01T00:00:00Z",
                ),
            ]
        )
        mock_fetch.return_value = state
        mock_no_access = Mock(spec=SeerAgentEntrypoint)
        mock_no_access.has_access.return_value = False
        mock_has_access = Mock(spec=SeerAgentEntrypoint)
        mock_has_access.has_access.return_value = True
        cache_payload = {"thread_id": "abc", "organization_id": self.organization.id}

        with (
            patch.dict(
                "sentry.seer.entrypoints.operator.agent_entrypoint_registry.registrations",
                {
                    "NO_ACCESS": mock_no_access,
                    "HAS_ACCESS": mock_has_access,
                },
                clear=True,
            ),
            patch(
                "sentry.seer.entrypoints.operator.SeerOperatorAgentCache.get",
                return_value=cache_payload,
            ),
        ):
            self._refresh()

        mock_no_access.on_agent_update.assert_not_called()
        mock_has_access.on_agent_update.assert_called_once_with(
            cache_payload=cache_payload, run_id=MOCK_RUN_ID, state=state
        )

    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    def test_execute_skips_entrypoint_without_cache(self, mock_fetch: MagicMock) -> None:
        state = self._make_state(
            blocks=[
                MemoryBlock(
                    id="1",
                    message=Message(role="assistant", content="summary"),
                    timestamp="2024-01-01T00:00:00Z",
                ),
            ]
        )
        mock_entrypoint_cls = self._execute_with_mock_entrypoint(
            mock_fetch, state, cache_return_value=None
        )

        mock_entrypoint_cls.on_agent_update.assert_not_called()

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    def test_execute_records_failure_on_org_mismatch(
        self, mock_fetch: MagicMock, mock_record: MagicMock
    ) -> None:
        state = self._make_state(
            blocks=[
                MemoryBlock(
                    id="1",
                    message=Message(role="assistant", content="summary"),
                    timestamp="2024-01-01T00:00:00Z",
                ),
            ]
        )
        other_org = self.create_organization()
        mock_entrypoint_cls = self._execute_with_mock_entrypoint(
            mock_fetch,
            state,
            cache_return_value={"thread_id": "abc", "organization_id": other_org.id},
        )

        mock_entrypoint_cls.on_agent_update.assert_not_called()
        assert_failure_metric(mock_record, "org_mismatch")

    @patch("sentry.seer.entrypoints.operator.SeerAgentOperator.has_access", return_value=True)
    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    def test_execute_propagates_retryable_entrypoint_failure(
        self, mock_fetch: MagicMock, _mock_access: MagicMock
    ) -> None:
        mock_fetch.return_value = self._make_state(blocks=[])
        mock_entrypoint_cls = Mock(spec=SeerAgentEntrypoint)
        mock_entrypoint_cls.has_access.return_value = True
        mock_entrypoint_cls.on_agent_update.side_effect = IntegrationError("Slack unavailable")

        with (
            patch.dict(
                "sentry.seer.entrypoints.operator.agent_entrypoint_registry.registrations",
                {MockAgentEntrypoint.key: mock_entrypoint_cls},
                clear=True,
            ),
            patch(
                "sentry.seer.entrypoints.operator.SeerOperatorAgentCache.get",
                return_value={"thread_id": "abc", "organization_id": self.organization.id},
            ),
            pytest.raises(IntegrationError),
        ):
            self._refresh()

    @patch("sentry.seer.entrypoints.operator.fetch_run_status")
    def test_raises_when_another_refresh_holds_the_lock(self, mock_fetch: MagicMock) -> None:
        lock = locks.get(
            f"seer:operator:agent-refresh:{MOCK_RUN_ID}",
            duration=10,
            name="seer_operator_agent_refresh",
        )

        with lock.acquire(), pytest.raises(UnableToAcquireLock):
            self._refresh()

        mock_fetch.assert_not_called()


class TestSeerAgentOperatorCodeMode(TestCase):
    def setUp(self) -> None:
        self.entrypoint = MockAgentEntrypoint()
        self.operator = SeerAgentOperator(self.entrypoint)

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_slack_thread_uses_code_mode(self, mock_client_cls: MagicMock) -> None:
        mock_client = Mock()
        mock_client.start_run.return_value = Mock(seer_run_state_id=1)
        mock_client.latest_run.return_value = None
        mock_client_cls.return_value = mock_client

        self.operator.trigger_agent(
            organization=self.organization,
            user=self.user,
            prompt="hi",
            category_key="slack_thread",
            category_value="thread-123",
            enable_turn_queue=True,
        )

        mock_client_cls.assert_called_once()
        assert mock_client_cls.call_args.kwargs["enable_code_mode_tools"] == "only"
        assert mock_client_cls.call_args.kwargs["enable_investigation_tools"] is True
        assert mock_client_cls.call_args.kwargs["enable_automation_tools"] is True
        mock_client.latest_run.assert_called_once_with(only_current_user=False)
        assert mock_client.start_run.call_args.kwargs["enable_turn_queue"] is True

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_non_slack_category_does_not_use_code_mode(self, mock_client_cls: MagicMock) -> None:
        self.entrypoint.key = SeerEntrypointKey.SLACK
        mock_client = Mock()
        mock_client.start_run.return_value = Mock(seer_run_state_id=1)
        mock_client.latest_run.return_value = None
        mock_client_cls.return_value = mock_client

        self.operator.trigger_agent(
            organization=self.organization,
            user=self.user,
            prompt="hi",
            category_key="other_category",
            category_value="val-123",
        )

        mock_client_cls.assert_called_once()
        assert mock_client_cls.call_args.kwargs["enable_code_mode_tools"] == "off"
        assert mock_client_cls.call_args.kwargs["enable_investigation_tools"] is False
        assert mock_client_cls.call_args.kwargs["enable_automation_tools"] is False
        assert (
            mock_client.start_run.call_args.kwargs["billing_feature"]
            == SEER_BILLING_FEATURE_SEER_AGENT_SLACK
        )

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_start_run_gets_prompt_metadata(self, mock_client_cls: MagicMock) -> None:
        mock_client = Mock()
        mock_client.start_run.return_value = Mock(seer_run_state_id=1)
        mock_client.latest_run.return_value = None
        mock_client_cls.return_value = mock_client

        self.operator.trigger_agent(
            organization=self.organization,
            user=self.user,
            prompt="hi",
            prompt_metadata={"slack_message_ts": "1.1"},
            category_key="slack_thread",
            category_value="thread-123",
        )

        assert mock_client.start_run.call_args.kwargs["prompt_metadata"] == {
            "slack_message_ts": "1.1"
        }

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_continue_run_gets_prompt_metadata(self, mock_client_cls: MagicMock) -> None:
        mock_client = Mock()
        mock_client.latest_run.return_value = Mock(run=Mock(seer_run_state_id=7))
        mock_client.continue_run.return_value = Mock(seer_run_state_id=7)
        mock_client_cls.return_value = mock_client

        run_id = self.operator.trigger_agent(
            organization=self.organization,
            user=self.user,
            prompt="hi again",
            prompt_metadata={"slack_message_ts": "2.2"},
            category_key="slack_thread",
            category_value="thread-123",
        )

        assert run_id == 7
        assert mock_client.continue_run.call_args.kwargs["prompt_metadata"] == {
            "slack_message_ts": "2.2"
        }

    def _trigger_slack(self, mock_client_cls: Mock) -> None:
        mock_client = Mock()
        mock_client.start_run.return_value = Mock(seer_run_state_id=1)
        mock_client.latest_run.return_value = None
        mock_client_cls.return_value = mock_client
        self.operator.trigger_agent(
            organization=self.organization,
            user=self.user,
            prompt="hi",
            category_key="slack_thread",
            category_value="thread-123",
        )

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_slack_thread_reaches_new_and_continued_runs(self, mock_client_cls: MagicMock) -> None:
        slack_thread = SlackThread(integration_id=1, channel_id="C1", thread_ts="1700000000.1")
        mock_client = Mock()
        mock_client.start_run.return_value = Mock(seer_run_state_id=1)
        mock_client.continue_run.return_value = Mock(seer_run_state_id=1)
        mock_client_cls.return_value = mock_client

        for latest_run in (None, Mock(run=Mock(seer_run_state_id=1))):
            mock_client.latest_run.return_value = latest_run
            self.operator.trigger_agent(
                organization=self.organization,
                user=self.user,
                prompt="hi",
                slack_thread=slack_thread,
                category_key="slack_thread",
                category_value="C1:1700000000.1",
            )

        assert mock_client.start_run.call_args.kwargs["slack_thread"] == slack_thread
        assert mock_client.continue_run.call_args.kwargs["slack_thread"] == slack_thread

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_slack_create_pr_turns_on_pull_requests(self, mock_client_cls: MagicMock) -> None:
        self.organization.update_option("sentry:enable_seer_coding", True)

        with self.feature("organizations:scm-git-endpoint"):
            self._trigger_slack(mock_client_cls)

        kwargs = mock_client_cls.call_args.kwargs
        assert kwargs["enable_coding"] is True
        assert kwargs["enable_write_pull_request"] is True

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_slack_create_pr_defaults_coding_on_when_option_unset(
        self, mock_client_cls: MagicMock
    ) -> None:
        with self.feature("organizations:scm-git-endpoint"):
            self._trigger_slack(mock_client_cls)

        kwargs = mock_client_cls.call_args.kwargs
        assert kwargs["enable_coding"] is True
        assert kwargs["enable_write_pull_request"] is True

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_slack_create_pr_needs_the_coding_option(self, mock_client_cls: MagicMock) -> None:
        self.organization.update_option("sentry:enable_seer_coding", False)

        with self.feature("organizations:scm-git-endpoint"):
            self._trigger_slack(mock_client_cls)

        kwargs = mock_client_cls.call_args.kwargs
        assert kwargs["enable_coding"] is False
        assert kwargs["enable_write_pull_request"] is False

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_completion_hook_also_runs_when_the_run_fails(self, mock_client_cls: MagicMock) -> None:
        self._trigger_slack(mock_client_cls)

        kwargs = mock_client_cls.call_args.kwargs
        assert kwargs["on_completion_hook"] is SeerOperatorCompletionHook
        assert kwargs["hook_call_on_failure"] is True


class TestSeerAgentOperatorModelSelection(TestCase):
    def setUp(self) -> None:
        self.operator = SeerAgentOperator(MockAgentEntrypoint())
        self.enterContext(override_options(CHAT_MODEL_OPTIONS))

    def _trigger(
        self,
        mock_client_cls: MagicMock,
        *,
        latest_run: Mock | None = None,
        category_key: str = "slack_thread",
        thread_model: RunModelSelection | None = None,
        get_run_error: Exception | None = None,
    ) -> Mock:
        mock_client = Mock()
        mock_client.latest_run.return_value = latest_run
        mock_client.get_run.return_value = Mock(model_selection=thread_model)
        mock_client.get_run.side_effect = get_run_error
        mock_client.start_run.return_value = Mock(seer_run_state_id=1)
        mock_client.continue_run.return_value = Mock(seer_run_state_id=5)
        mock_client_cls.return_value = mock_client
        self.operator.trigger_agent(
            organization=self.organization,
            user=self.user,
            prompt="hi",
            category_key=category_key,
            category_value="thread-123",
        )
        return mock_client

    @with_feature(PICK_MODEL_FEATURES)
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_new_conversation_runs_on_starters_pick(self, mock_client_cls: MagicMock) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )
        set_last_chat_model_selection(
            self.organization.id, self.user.id, {"model": "haiku-5.5", "reasoning_effort": "low"}
        )

        mock_client = self._trigger(mock_client_cls)

        assert mock_client.start_run.call_args.kwargs["model_selection"] == {
            "model": "haiku-5.5",
            "reasoning_effort": "low",
        }

    @with_feature(PICK_MODEL_FEATURES)
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_new_conversation_without_pick_runs_on_org_default(
        self, mock_client_cls: MagicMock
    ) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        mock_client = self._trigger(mock_client_cls)

        assert mock_client.start_run.call_args.kwargs["model_selection"] == {
            "model": "opus-5.5",
            "reasoning_effort": "high",
        }

    @with_feature(PICK_MODEL_FEATURES)
    @patch(
        "sentry.seer.agent.model_selection.get_last_chat_model_selection",
        side_effect=RuntimeError("control silo unavailable"),
    )
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_new_conversation_runs_on_org_default_when_reading_pick_fails(
        self, mock_client_cls: MagicMock, mock_get_last: MagicMock
    ) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        mock_client = self._trigger(mock_client_cls)

        mock_get_last.assert_called_once()
        assert mock_client.start_run.call_args.kwargs["model_selection"] == {
            "model": "opus-5.5",
            "reasoning_effort": "high",
        }

    @with_feature(PICK_MODEL_FEATURES)
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_new_conversation_without_org_default_runs_on_default(
        self, mock_client_cls: MagicMock
    ) -> None:
        mock_client = self._trigger(mock_client_cls)

        assert mock_client.start_run.call_args.kwargs["model_selection"] == {
            "model": "sonnet-5.5",
            "reasoning_effort": "medium",
        }

    @with_feature(PICK_MODEL_FEATURES)
    @override_options({"seer.chat.models": [], "seer.chat.default-selection": {}})
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_new_conversation_without_models_keeps_seer_default(
        self, mock_client_cls: MagicMock
    ) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        mock_client = self._trigger(mock_client_cls)

        assert mock_client.start_run.call_args.kwargs["model_selection"] is None

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_continued_conversation_keeps_its_model(self, mock_client_cls: MagicMock) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        mock_client = self._trigger(mock_client_cls, latest_run=Mock(run=Mock(seer_run_state_id=5)))

        mock_client.start_run.assert_not_called()
        mock_client.continue_run.assert_called_once()
        assert mock_client.continue_run.call_args.kwargs["model_selection"] is None
        # Without a retired model there's nothing to replace, so we don't read the thread.
        mock_client.get_run.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_continued_conversation_on_retired_model_moves_to_its_successor(
        self, mock_client_cls: MagicMock
    ) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            mock_client = self._trigger(
                mock_client_cls,
                latest_run=Mock(run=Mock(seer_run_state_id=5)),
                thread_model=RunModelSelection(model="opus-5.5", reasoning_effort="max"),
            )

        mock_client.get_run.assert_called_once_with(5)
        assert mock_client.continue_run.call_args.kwargs["model_selection"] == {
            "model": "opus-6",
            "reasoning_effort": "high",
        }

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_continued_conversation_on_offered_model_keeps_it(
        self, mock_client_cls: MagicMock
    ) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            mock_client = self._trigger(
                mock_client_cls,
                latest_run=Mock(run=Mock(seer_run_state_id=5)),
                thread_model=RunModelSelection(model="haiku-5.5", reasoning_effort="low"),
            )

        assert mock_client.continue_run.call_args.kwargs["model_selection"] is None

    @with_feature("organizations:token-billed-seer-enabled")
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_continued_conversation_still_sends_when_reading_its_model_fails(
        self, mock_client_cls: MagicMock
    ) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            mock_client = self._trigger(
                mock_client_cls,
                latest_run=Mock(run=Mock(seer_run_state_id=5)),
                get_run_error=SeerApiError("Seer request failed", 500),
            )

        assert mock_client.continue_run.call_args.kwargs["model_selection"] is None

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_continued_conversation_without_token_billing_reads_no_model(
        self, mock_client_cls: MagicMock
    ) -> None:
        with override_options(OPUS_6_REPLACES_OPUS_5_5):
            mock_client = self._trigger(
                mock_client_cls,
                latest_run=Mock(run=Mock(seer_run_state_id=5)),
                thread_model=RunModelSelection(model="opus-5.5", reasoning_effort="max"),
            )

        mock_client.get_run.assert_not_called()
        assert mock_client.continue_run.call_args.kwargs["model_selection"] is None

    @with_feature(PICK_MODEL_FEATURES)
    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_run_that_is_not_a_chat_keeps_its_model(self, mock_client_cls: MagicMock) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        mock_client = self._trigger(mock_client_cls, category_key="night_shift")

        assert mock_client.start_run.call_args.kwargs["model_selection"] is None

    @patch("sentry.seer.entrypoints.operator.SeerAgentClient")
    def test_sends_no_model_or_effort_without_token_billing(
        self, mock_client_cls: MagicMock
    ) -> None:
        self.organization.update_option(
            ORG_DEFAULT_CHAT_MODEL_SELECTION_OPTION,
            {"model": "opus-5.5", "reasoning_effort": "high"},
        )

        mock_client = self._trigger(mock_client_cls)

        assert mock_client.start_run.call_args.kwargs["model_selection"] is None
        assert "reasoning_effort" not in mock_client_cls.call_args.kwargs


class TestSeerInvestigationOperatorAccess(TestCase):
    def _has_access(self) -> bool:
        entrypoint_cls = Mock(spec=SeerInvestigationEntrypoint)
        entrypoint_cls.has_access.return_value = True
        with patch.dict(
            "sentry.seer.entrypoints.operator.investigation_entrypoint_registry.registrations",
            {SeerEntrypointKey.SLACK: entrypoint_cls},
            clear=True,
        ):
            return SeerInvestigationOperator.has_access(
                organization=self.organization, entrypoint_key=SeerEntrypointKey.SLACK
            )

    def set_open_membership(self, enabled: bool) -> None:
        self.organization.flags.allow_joinleave = enabled
        self.organization.save()

    def test_has_access_with_the_feature_and_open_membership(self) -> None:
        self.set_open_membership(True)

        with self.feature("organizations:investigations"):
            assert self._has_access()

    def test_no_access_without_the_feature(self) -> None:
        self.set_open_membership(True)

        assert not self._has_access()

    def test_no_access_without_open_membership(self) -> None:
        self.set_open_membership(False)

        with self.feature("organizations:investigations"):
            assert not self._has_access()


class TestProcessInvestigationUpdates(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.investigation = self.create_notebook(
            organization=self.organization,
            source_type=NotebookSourceType.METRIC_OPEN_PERIOD,
            source={"type": "metric_open_period", "ref": {"groupId": "1", "openPeriodId": "2"}},
            source_key="v2:metric_open_period:1:2",
            source_revision=1,
        )
        self.cache_payload = {"organization_id": self.organization.id}

    def _make_entrypoint(self, *, has_access: bool = True) -> Mock:
        entrypoint_cls = Mock(spec=SeerInvestigationEntrypoint)
        entrypoint_cls.has_access.return_value = has_access
        return entrypoint_cls

    def _set_cache(self, entrypoint_key: str, cache_payload: dict[str, Any]) -> None:
        SeerOperatorInvestigationCache.set(
            entrypoint_key=entrypoint_key,
            investigation_id=self.investigation.id,
            cache_payload=cache_payload,
        )

    def _process(self, registrations: dict[str, Mock]) -> None:
        with (
            self.feature("organizations:investigations"),
            patch.dict(
                "sentry.seer.entrypoints.operator.investigation_entrypoint_registry.registrations",
                registrations,
                clear=True,
            ),
        ):
            process_investigation_updates(investigation_id=self.investigation.id)

    def test_calls_entrypoint_on_cache_hit(self) -> None:
        entrypoint_cls = self._make_entrypoint()
        self._set_cache("slack", self.cache_payload)

        self._process({"slack": entrypoint_cls})

        entrypoint_cls.on_investigation_update.assert_called_once_with(
            cache_payload=self.cache_payload, investigation=self.investigation
        )

    def test_calls_entrypoint_without_cache(self) -> None:
        entrypoint_cls = self._make_entrypoint()

        self._process({"slack": entrypoint_cls})

        entrypoint_cls.on_investigation_update.assert_called_once_with(
            cache_payload=None, investigation=self.investigation
        )

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_halts_without_operator_access(self, mock_record: Mock) -> None:
        entrypoint_cls = self._make_entrypoint()
        self._set_cache("slack", self.cache_payload)

        with patch.dict(
            "sentry.seer.entrypoints.operator.investigation_entrypoint_registry.registrations",
            {"slack": entrypoint_cls},
            clear=True,
        ):
            process_investigation_updates(investigation_id=self.investigation.id)

        entrypoint_cls.on_investigation_update.assert_not_called()
        assert_halt_metric(mock_record, "no_operator_access")

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_halts_for_a_closed_membership_organization(self, mock_record: Mock) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        entrypoint_cls = self._make_entrypoint()
        self._set_cache("slack", self.cache_payload)

        self._process({"slack": entrypoint_cls})

        entrypoint_cls.on_investigation_update.assert_not_called()
        assert_halt_metric(mock_record, "no_operator_access")

    def test_skips_entrypoint_without_access(self) -> None:
        entrypoint_cls = self._make_entrypoint(has_access=False)
        self._set_cache("slack", self.cache_payload)

        self._process({"slack": entrypoint_cls})

        entrypoint_cls.on_investigation_update.assert_not_called()

    def test_each_entrypoint_gets_its_own_cache_payload(self) -> None:
        missing_cls = self._make_entrypoint()
        cached_cls = self._make_entrypoint()
        self._set_cache("cached", self.cache_payload)

        self._process({"missing": missing_cls, "cached": cached_cls})

        missing_cls.on_investigation_update.assert_called_once_with(
            cache_payload=None, investigation=self.investigation
        )
        cached_cls.on_investigation_update.assert_called_once_with(
            cache_payload=self.cache_payload, investigation=self.investigation
        )

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_records_failure_on_org_mismatch(self, mock_record: Mock) -> None:
        entrypoint_cls = self._make_entrypoint()
        other_org = self.create_organization()
        self._set_cache("slack", {"organization_id": other_org.id})

        self._process({"slack": entrypoint_cls})

        entrypoint_cls.on_investigation_update.assert_not_called()
        assert_failure_metric(mock_record, "org_mismatch")

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_records_failure_for_a_notebook_without_a_metric_workflow(
        self, mock_record: Mock
    ) -> None:
        entrypoint_cls = self._make_entrypoint()
        investigation = self.create_notebook(organization=self.organization)

        with (
            self.feature("organizations:investigations"),
            patch.dict(
                "sentry.seer.entrypoints.operator.investigation_entrypoint_registry.registrations",
                {"slack": entrypoint_cls},
                clear=True,
            ),
        ):
            process_investigation_updates(investigation_id=investigation.id)

        entrypoint_cls.on_investigation_update.assert_not_called()
        assert_failure_metric(mock_record, "run_not_found")

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @patch(
        "sentry.seer.entrypoints.operator.Organization.objects.get_from_cache",
        side_effect=Organization.DoesNotExist,
    )
    def test_records_failure_when_organization_is_missing(
        self, mock_get_from_cache: Mock, mock_record: Mock
    ) -> None:
        entrypoint_cls = self._make_entrypoint()
        self._set_cache("slack", self.cache_payload)

        self._process({"slack": entrypoint_cls})

        entrypoint_cls.on_investigation_update.assert_not_called()
        assert_failure_metric(mock_record, "organization_not_found")

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_busy_lock_raises_for_task_retry(self, mock_record: Mock) -> None:
        entrypoint_cls = self._make_entrypoint()
        entrypoint_cls.on_investigation_update.side_effect = UnableToAcquireLock("locked")
        self._set_cache("slack", self.cache_payload)

        with pytest.raises(UnableToAcquireLock):
            self._process({"slack": entrypoint_cls})

        outcomes = [call.args[0] for call in mock_record.mock_calls]
        assert outcomes.count(EventLifecycleOutcome.HALTED) == 2
        assert EventLifecycleOutcome.FAILURE not in outcomes

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_entrypoint_failure_does_not_stop_others(self, mock_record: Mock) -> None:
        failing_cls = self._make_entrypoint()
        failing_cls.on_investigation_update.side_effect = Exception("boom")
        other_cls = self._make_entrypoint()
        self._set_cache("failing", self.cache_payload)
        self._set_cache("other", self.cache_payload)

        self._process({"failing": failing_cls, "other": other_cls})

        other_cls.on_investigation_update.assert_called_once_with(
            cache_payload=self.cache_payload, investigation=self.investigation
        )
        assert_failure_metric(mock_record, Exception("boom"))
