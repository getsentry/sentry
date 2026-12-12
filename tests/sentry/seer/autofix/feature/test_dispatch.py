from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from sentry_protos.billing.v1.common.v1 import seer_billing_feature_pb2 as billing
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
    SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
)
from sentry_protos.billing.v1.services.seer_feature_billing.v1.endpoint_check_seer_credits_pb2 import (
    CheckSeerCreditsResponse,
)

from sentry.constants import DataCategory
from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.autofix.commit_author import SeerCommitAuthor
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.exceptions import NoSeerQuotaException, SeerOutOfCreditsException
from sentry.seer.autofix.feature.dispatch import (
    AutofixFeatureArgs,
    continue_single_run,
    continue_single_run_from_pr_feedback,
    get_run_billing_feature,
    trigger_autofix_feature,
)
from sentry.seer.autofix.feature.models import (
    FEATURE_ID,
    LEGACY_FEATURE_ID,
    SINGLE_RUN_FEATURE_ID,
    CodeChangesStepArgs,
    PrIterationStepArgs,
    RCAStepArgs,
    SolutionStepArgs,
)
from sentry.seer.autofix.on_completion_hook import AutofixOnCompletionHook
from sentry.seer.autofix.pr_iteration.feedback import Feedback, serialize_feedback
from sentry.seer.autofix.pr_iteration.feedback_sources.github_comment import (
    GithubPrCommentFeedbackSource,
)
from sentry.seer.autofix.single_run import CODING_AGENT_HANDOFF_KEY, SINGLE_RUN_ENABLE_CODING_KEY
from sentry.seer.autofix.steps import AutofixStep
from sentry.seer.autofix.utils import AGENTIC_TRIAGE_COHORT_OPTION, AutofixStoppingPoint
from sentry.seer.credits import SeerOperation
from sentry.seer.models import SeerPermissionError
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.pytest.fixtures import django_db_all


@django_db_all
class TestTriggerAutofixFeature(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)

    def test_continues_feature_run(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=fake_run,
            source=LEGACY_FEATURE_ID,
            group=self.group,
            project=self.group.project,
        )

        with (
            patch(
                "sentry.seer.autofix.feature.dispatch.SeerAgentClient", autospec=True
            ) as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            mock_quotas.backend.check_seer_quota.return_value = True
            client = MockClient.return_value
            client.continue_feature_run.return_value = fake_run

            run = trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    billing_feature=SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    existing_run_id=123,
                    insert_index=4,
                    user_context="an upstream triage summary",
                    stopping_point=AutofixStoppingPoint.OPEN_PR,
                    step_args=RCAStepArgs(
                        intelligence_level="high",
                        reasoning_effort="low",
                        repo_pins={
                            "owner/repo": {
                                "sha": "abc123",
                                "branch": "main",
                                "base_sha": "abc123",
                                "base_branch": "main",
                            }
                        },
                    ),
                ),
            )

        assert run is fake_run

        # Client scoped to the issue's org/project/group.
        client_kwargs = MockClient.call_args.kwargs
        assert client_kwargs["organization"] == self.group.organization
        assert client_kwargs["project"] == self.group.project
        assert client_kwargs["group"] == self.group

        # A rerun uses the existing mirror rather than creating another one.
        run_kwargs = client.continue_feature_run.call_args.kwargs
        assert run_kwargs["billing_feature"] == SEER_BILLING_FEATURE_AUTOFIX_HEADLESS
        assert run_kwargs["existing_agent_run"].run == fake_run
        assert run_kwargs["existing_agent_run"].source == LEGACY_FEATURE_ID
        assert "flush" not in run_kwargs
        payload = run_kwargs["payload"]
        assert payload["group_id"] == self.group.id
        assert payload["project_id"] == self.group.project_id
        assert payload["step"] == AutofixStep.ROOT_CAUSE
        assert payload["existing_run_id"] == 123
        assert payload["insert_index"] == 4
        assert payload["short_id"] == (self.group.qualified_short_id or str(self.group.id))
        assert payload["title"] == self.group.title
        assert payload["user_context"] == "an upstream triage summary"
        assert payload["stopping_point"] == AutofixStoppingPoint.OPEN_PR.value
        assert "repo_pins" not in payload
        assert "tweaks" not in payload
        assert payload["step_args"] == {
            "intelligence_level": "high",
            "reasoning_effort": "low",
            "repo_pins": {
                "owner/repo": {
                    "sha": "abc123",
                    "branch": "main",
                    "base_sha": "abc123",
                    "base_branch": "main",
                }
            },
        }
        # Seer persists this hook on the Explorer run so later PR iteration
        # completions continue through the Autofix completion flow.
        assert payload["on_completion_hook"] == {
            "module_path": AutofixOnCompletionHook.get_module_path(),
            "call_on_failure": True,
        }
        assert run_kwargs["referrer"] == AutofixReferrer.AGENTIC_TRIAGE.value

        client.start_feature_run.assert_not_called()
        mock_quotas.backend.check_seer_quota.assert_not_called()
        mock_quotas.backend.record_seer_run.assert_not_called()

    def test_refuses_run_from_another_project(self) -> None:
        other_project = self.create_project(organization=self.organization)
        other_group = self.create_group(project=other_project)
        foreign_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=foreign_run,
            source=LEGACY_FEATURE_ID,
            group=other_group,
            project=other_project,
        )

        with (
            patch(
                "sentry.seer.autofix.feature.dispatch.SeerAgentClient", autospec=True
            ) as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            mock_quotas.backend.check_seer_quota.return_value = True

            with pytest.raises(SeerPermissionError, match="Unknown run id for group"):
                trigger_autofix_feature(
                    self.group,
                    AutofixFeatureArgs(
                        billing_feature=SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
                        referrer=AutofixReferrer.AGENTIC_TRIAGE,
                        step=AutofixStep.SOLUTION,
                        existing_run_id=123,
                        user_context="Find a solution",
                        step_args=SolutionStepArgs(),
                    ),
                )

        MockClient.return_value.continue_feature_run.assert_not_called()
        MockClient.return_value.start_feature_run.assert_not_called()

    def test_refuses_run_without_project(self) -> None:
        unbound_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=unbound_run,
            source=LEGACY_FEATURE_ID,
            group=self.group,
        )

        with (
            patch(
                "sentry.seer.autofix.feature.dispatch.SeerAgentClient", autospec=True
            ) as MockClient,
            pytest.raises(SeerPermissionError, match="Unknown run id for group"),
        ):
            trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    billing_feature=SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.SOLUTION,
                    existing_run_id=123,
                    user_context="Find a solution",
                    step_args=SolutionStepArgs(),
                ),
            )

        MockClient.return_value.continue_feature_run.assert_not_called()

    def test_starts_feature_run_and_records_quota(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
            patch("sentry.seer.autofix.feature.dispatch.logger.warning") as warn,
        ):
            mock_quotas.backend.check_seer_quota.return_value = True
            mock_client_cls.return_value.start_feature_run.return_value = fake_run

            run = trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                    stopping_point=AutofixStoppingPoint.OPEN_PR,
                ),
            )

        assert run is fake_run
        warn.assert_called_once()
        assert warn.call_args.args == ("autofix_feature.dispatch.missing_billing_feature",)
        mock_quotas.backend.check_seer_quota.assert_called_once_with(
            org_id=self.organization.id,
            data_category=DataCategory.SEER_AUTOFIX,
        )
        mock_quotas.backend.record_seer_run.assert_called_once_with(
            self.organization.id,
            self.project.id,
            DataCategory.SEER_AUTOFIX,
        )
        mock_client_cls.return_value.continue_feature_run.assert_not_called()
        start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
        assert start_kwargs["billing_feature"] == SEER_BILLING_FEATURE_AUTOFIX_HEADLESS
        assert start_kwargs["title"] == (
            f"Autofix RCA — {self.group.qualified_short_id or self.group.id}"
        )
        assert start_kwargs["flush"] is True
        assert start_kwargs["extras"] == {
            "referrer": AutofixReferrer.AGENTIC_TRIAGE.value,
            "stopping_point": AutofixStoppingPoint.OPEN_PR.value,
        }
        assert start_kwargs["enable_turn_queue"] is False

    @with_feature("organizations:seer-explorer-turn-queue")
    def test_new_run_enables_turn_queue_with_flag(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            mock_quotas.backend.check_seer_quota.return_value = True
            mock_client_cls.return_value.start_feature_run.return_value = fake_run

            trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                ),
            )

        start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
        assert start_kwargs["enable_turn_queue"] is True

    def test_raises_when_out_of_budget(self) -> None:
        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            mock_quotas.backend.check_seer_quota.return_value = False

            with pytest.raises(NoSeerQuotaException):
                trigger_autofix_feature(
                    self.group,
                    AutofixFeatureArgs(
                        referrer=AutofixReferrer.AGENTIC_TRIAGE,
                        step=AutofixStep.ROOT_CAUSE,
                        step_args=RCAStepArgs(),
                    ),
                )

        MockClient.return_value.start_feature_run.assert_not_called()
        mock_quotas.backend.record_seer_run.assert_not_called()

    def test_free_cohort_skips_quota_check_and_usage_recording(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
            patch("sentry.seer.autofix.feature.dispatch.is_free_cohort_org", return_value=True),
        ):
            MockClient.return_value.start_feature_run.return_value = fake_run

            run = trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                    allow_free_cohort=True,
                    billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
                ),
            )

        assert run is fake_run
        start_kwargs = MockClient.return_value.start_feature_run.call_args.kwargs
        assert start_kwargs["billing_feature"] == SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE
        mock_quotas.backend.check_seer_quota.assert_not_called()
        mock_quotas.backend.record_seer_run.assert_not_called()

    @with_feature("organizations:seer-agentic-triage-cohort-gating")
    def test_cohort_gating_free_cohort_skips_quota_check(self) -> None:
        self.organization.update_option(AGENTIC_TRIAGE_COHORT_OPTION, "free")
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            MockClient.return_value.start_feature_run.return_value = fake_run

            run = trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                    allow_free_cohort=True,
                ),
            )

        assert run is fake_run
        mock_quotas.backend.check_seer_quota.assert_not_called()

    def test_non_free_cohort_org_checks_quota_and_records_usage(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
            patch("sentry.seer.autofix.feature.dispatch.is_free_cohort_org", return_value=False),
        ):
            mock_quotas.backend.check_seer_quota.return_value = True
            MockClient.return_value.start_feature_run.return_value = fake_run

            run = trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                    allow_free_cohort=True,
                ),
            )

        assert run is fake_run
        mock_quotas.backend.check_seer_quota.assert_called_once()
        mock_quotas.backend.record_seer_run.assert_called_once()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_token_billed_checks_credits_and_skips_quota_and_usage_recording(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            MockClient.return_value.start_feature_run.return_value = fake_run

            run = trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                ),
            )

        assert run is fake_run
        mock_check_seer_credits.assert_called_once()
        mock_quotas.backend.check_seer_quota.assert_not_called()
        mock_quotas.backend.record_seer_run.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(
            has_enough_credits=False,
            denial_reason=CheckSeerCreditsResponse.DENIAL_REASON_DAILY_CAP_EXCEEDED,
        ),
    )
    def test_raises_when_out_of_credits(self, mock_check_seer_credits: MagicMock) -> None:
        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            mock_quotas.backend.check_seer_quota.return_value = True

            with pytest.raises(SeerOutOfCreditsException) as excinfo:
                trigger_autofix_feature(
                    self.group,
                    AutofixFeatureArgs(
                        referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
                        step=AutofixStep.ROOT_CAUSE,
                        step_args=RCAStepArgs(),
                    ),
                )

        assert excinfo.value.denial_reason == "daily_cap_exceeded"
        assert mock_check_seer_credits.call_args.args[0].feature_id == "autofix_headless"
        MockClient.return_value.start_feature_run.assert_not_called()
        mock_quotas.backend.check_seer_quota.assert_not_called()
        mock_quotas.backend.record_seer_run.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    def test_raises_when_out_of_credits_for_a_continued_step(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        """Unlike quota, credits are checked for every step, not only new runs."""
        fake_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=fake_run, source=FEATURE_ID, group=self.group, project=self.group.project
        )
        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas"),
        ):
            with pytest.raises(SeerOutOfCreditsException):
                trigger_autofix_feature(
                    self.group,
                    AutofixFeatureArgs(
                        billing_feature=SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
                        referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
                        step=AutofixStep.SOLUTION,
                        existing_run_id=123,
                        step_args=SolutionStepArgs(),
                    ),
                )

        MockClient.return_value.continue_feature_run.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_starts_agentic_triage_run_under_its_billing_feature(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas"),
        ):
            MockClient.return_value.start_feature_run.return_value = fake_run

            run = trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                    billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
                ),
            )

        assert run is fake_run
        assert mock_check_seer_credits.call_args.args[0].feature_id == "autofix_agentic_triage"
        start_kwargs = MockClient.return_value.start_feature_run.call_args.kwargs
        assert start_kwargs["billing_feature"] == SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_continues_agentic_triage_run_under_its_billing_feature(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        fake_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=fake_run,
            source=FEATURE_ID,
            group=self.group,
            project=self.group.project,
        )

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas"),
        ):
            MockClient.return_value.continue_feature_run.return_value = fake_run

            run = trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.GROUP_AUTOFIX_ENDPOINT,
                    step=AutofixStep.SOLUTION,
                    existing_run_id=123,
                    step_args=SolutionStepArgs(),
                    billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
                ),
            )

        assert run is fake_run
        assert mock_check_seer_credits.call_args.args[0].feature_id == "autofix_agentic_triage"

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_continuation_without_billing_feature_is_rejected(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        fake_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=fake_run,
            source=FEATURE_ID,
            group=self.group,
            project=self.group.project,
        )

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as MockClient,
            patch("sentry.seer.autofix.feature.dispatch.quotas"),
            pytest.raises(ValueError, match="concrete billing"),
        ):
            trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.SLACK,
                    step=AutofixStep.SOLUTION,
                    existing_run_id=123,
                    step_args=SolutionStepArgs(),
                ),
            )

        mock_check_seer_credits.assert_not_called()
        MockClient.assert_not_called()

    def test_allows_async_dispatch(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            mock_quotas.backend.check_seer_quota.return_value = True
            mock_client_cls.return_value.start_feature_run.return_value = fake_run

            trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                    flush=False,
                ),
            )

        assert mock_client_cls.return_value.start_feature_run.call_args.kwargs["flush"] is False

    def test_forwards_run_options_to_client(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")
        user = self.create_user()

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            mock_quotas.backend.check_seer_quota.return_value = True
            mock_client_cls.return_value.start_feature_run.return_value = fake_run

            trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.AGENTIC_TRIAGE,
                    step=AutofixStep.ROOT_CAUSE,
                    step_args=RCAStepArgs(),
                    user=user,
                ),
            )

        client_kwargs = mock_client_cls.call_args.kwargs
        assert client_kwargs["user"] == user
        assert client_kwargs["enable_coding"] is False

    def test_code_changes_enables_coding(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
        ):
            mock_quotas.backend.check_seer_quota.return_value = True
            mock_client_cls.return_value.start_feature_run.return_value = fake_run

            trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    referrer=AutofixReferrer.UNKNOWN,
                    step=AutofixStep.CODE_CHANGES,
                    step_args=CodeChangesStepArgs(),
                ),
            )

        client_kwargs = mock_client_cls.call_args.kwargs
        assert client_kwargs["enable_coding"] is True
        agent_run_options = mock_client_cls.return_value.start_feature_run.call_args.kwargs[
            "agent_run_options"
        ]
        assert agent_run_options["enable_coding"] is True

    def test_pr_iteration_enables_coding_and_sends_its_step_args(self) -> None:
        fake_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=fake_run,
            source=LEGACY_FEATURE_ID,
            group=self.group,
            project=self.group.project,
        )

        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch("sentry.seer.autofix.feature.dispatch.quotas"),
        ):
            mock_client_cls.return_value.continue_feature_run.return_value = fake_run

            trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    billing_feature=SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
                    referrer=AutofixReferrer.GITHUB_PR_COMMENT,
                    step=AutofixStep.PR_ITERATION,
                    existing_run_id=123,
                    step_args=PrIterationStepArgs(
                        iteration_index=2,
                        iteration_id=41,
                        feedback="[]",
                        pr_urls={"owner/repo": "https://example.com/pull/7"},
                    ),
                ),
            )

        assert mock_client_cls.call_args.kwargs["enable_coding"] is True
        continue_kwargs = mock_client_cls.return_value.continue_feature_run.call_args.kwargs
        assert continue_kwargs["agent_run_options"]["enable_coding"] is True
        assert continue_kwargs["payload"]["step_args"] == {
            "iteration_index": 2,
            "iteration_id": 41,
            "feedback": "[]",
            "commit_author": None,
            "pr_urls": {"owner/repo": "https://example.com/pull/7"},
        }

    def test_code_changes_rejected_when_coding_disabled(self) -> None:
        self.organization.update_option("sentry:enable_seer_coding", False)
        fake_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.create_seer_agent_run(
            run=fake_run, source=FEATURE_ID, group=self.group, project=self.group.project
        )

        with pytest.raises(
            SeerPermissionError, match="Seer coding is not enabled for this organization"
        ):
            trigger_autofix_feature(
                self.group,
                AutofixFeatureArgs(
                    billing_feature=SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
                    referrer=AutofixReferrer.UNKNOWN,
                    step=AutofixStep.CODE_CHANGES,
                    step_args=CodeChangesStepArgs(),
                    existing_run_id=123,
                ),
            )


@django_db_all
class TestSingleRunStart(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)

    def _start(self, **kwargs: Any) -> MagicMock:
        args = {
            "billing_feature": SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            "referrer": AutofixReferrer.AGENTIC_TRIAGE,
            "step": AutofixStep.ROOT_CAUSE,
            "step_args": RCAStepArgs(),
            **kwargs,
        }
        fake_run = self.create_seer_run(organization=self.organization, type="feature_run")
        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            patch("sentry.seer.autofix.feature.dispatch.quotas") as mock_quotas,
            patch("sentry.seer.autofix.feature.dispatch.require_autofix_run_for_group"),
        ):
            mock_quotas.backend.check_seer_quota.return_value = True
            mock_client_cls.return_value.start_feature_run.return_value = fake_run
            mock_client_cls.return_value.continue_feature_run.return_value = fake_run
            trigger_autofix_feature(self.group, AutofixFeatureArgs(**args))
        return mock_client_cls

    def _started_feature_id(self, mock_client_cls: MagicMock) -> str:
        return mock_client_cls.return_value.start_feature_run.call_args.kwargs["feature_id"]

    def _set_handoff(self) -> None:
        self.project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        self.project.update_option(
            "sentry:seer_automation_handoff_target", "cursor_background_agent"
        )
        self.project.update_option("sentry:seer_automation_handoff_integration_id", 456)

    def test_flagged_org_starts_single_run(self) -> None:
        with self.feature("organizations:autofix-single-run"):
            mock_client_cls = self._start()

        assert self._started_feature_id(mock_client_cls) == SINGLE_RUN_FEATURE_ID
        payload = mock_client_cls.return_value.start_feature_run.call_args.kwargs["payload"]
        assert payload["group_id"] == self.group.id
        assert "step" not in payload

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_single_run_checks_credits_for_the_whole_run(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        self._start(single_run=True)
        self._start(single_run=True, stopping_point=AutofixStoppingPoint.ROOT_CAUSE)
        self.organization.update_option("sentry:enable_seer_coding", False)
        self._start(single_run=True)
        self.organization.update_option("sentry:enable_seer_coding", True)
        self._set_handoff()
        self._start(single_run=True, stopping_point=AutofixStoppingPoint.OPEN_PR)

        estimates = [
            c.args[0].predicted_credit_usage for c in mock_check_seer_credits.call_args_list
        ]
        assert estimates == [165, 75, 75, 75]

    def test_unflagged_org_starts_steps(self) -> None:
        mock_client_cls = self._start()

        assert self._started_feature_id(mock_client_cls) == FEATURE_ID

    def test_caller_can_ask_for_single_run(self) -> None:
        mock_client_cls = self._start(single_run=True)

        assert self._started_feature_id(mock_client_cls) == SINGLE_RUN_FEATURE_ID

    def test_handoff_project_starts_single_run(self) -> None:
        self._set_handoff()
        with self.feature("organizations:autofix-single-run"):
            mock_client_cls = self._start()

        assert self._started_feature_id(mock_client_cls) == SINGLE_RUN_FEATURE_ID

    def test_handoff_project_gets_no_code_tools_and_records_the_handoff(self) -> None:
        self._set_handoff()
        self.organization.update_option("sentry:enable_seer_coding", True)
        for stopping_point in (AutofixStoppingPoint.CODE_CHANGES, AutofixStoppingPoint.OPEN_PR):
            with self.subTest(stopping_point=stopping_point):
                mock_client_cls = self._start(single_run=True, stopping_point=stopping_point)

                assert mock_client_cls.call_args.kwargs["enable_coding"] is False
                start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
                assert start_kwargs["agent_run_options"]["enable_coding"] is False
                assert "enable_write_pull_request" not in start_kwargs["agent_run_options"]
                assert start_kwargs["payload"]["pr_internal_settings"] is None
                assert start_kwargs["payload"]["coding_agent_handoff"] is True
                assert start_kwargs["extras"][CODING_AGENT_HANDOFF_KEY] is True

    def test_handoff_project_manual_run_opens_pr_without_handing_off(self) -> None:
        self._set_handoff()
        self.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        self.project.update_option("sentry:autofix_automation_tuning", "medium")
        self.organization.update_option("sentry:enable_seer_coding", True)

        mock_client_cls = self._start(single_run=True)

        start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
        assert start_kwargs["agent_run_options"]["enable_coding"] is True
        assert start_kwargs["agent_run_options"]["enable_write_pull_request"] is True
        assert start_kwargs["extras"]["stopping_point"] == AutofixStoppingPoint.OPEN_PR.value
        assert start_kwargs["payload"]["coding_agent_handoff"] is False
        assert CODING_AGENT_HANDOFF_KEY not in start_kwargs["extras"]

    def test_handoff_project_stopping_at_root_cause_does_not_hand_off(self) -> None:
        self._set_handoff()

        mock_client_cls = self._start(
            single_run=True, stopping_point=AutofixStoppingPoint.ROOT_CAUSE
        )

        start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
        assert CODING_AGENT_HANDOFF_KEY not in start_kwargs["extras"]

    def test_project_without_handoff_records_no_handoff(self) -> None:
        self.organization.update_option("sentry:enable_seer_coding", True)

        mock_client_cls = self._start(single_run=True, stopping_point=AutofixStoppingPoint.OPEN_PR)

        start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
        assert start_kwargs["agent_run_options"]["enable_coding"] is True
        assert start_kwargs["payload"]["coding_agent_handoff"] is False
        assert CODING_AGENT_HANDOFF_KEY not in start_kwargs["extras"]

    def test_retry_never_single_run(self) -> None:
        with self.feature("organizations:autofix-single-run"):
            mock_client_cls = self._start(single_run=True, existing_run_id=5)

        mock_client_cls.return_value.start_feature_run.assert_not_called()
        mock_client_cls.return_value.continue_feature_run.assert_called_once()

    def test_single_run_stopping_point_sets_coding(self) -> None:
        cases = [
            (None, "code_changes", True, True),
            (None, "root_cause", True, True),
            (AutofixStoppingPoint.ROOT_CAUSE, "open_pr", True, False),
            (AutofixStoppingPoint.SOLUTION, "open_pr", True, False),
            (AutofixStoppingPoint.OPEN_PR, "root_cause", True, True),
            (AutofixStoppingPoint.OPEN_PR, "open_pr", False, False),
        ]
        for caller_stopping_point, project_stopping_point, org_coding, expected in cases:
            with self.subTest(caller=caller_stopping_point, project=project_stopping_point):
                self.project.update_option(
                    "sentry:seer_automated_run_stopping_point", project_stopping_point
                )
                self.organization.update_option("sentry:enable_seer_coding", org_coding)

                mock_client_cls = self._start(single_run=True, stopping_point=caller_stopping_point)

                assert mock_client_cls.call_args.kwargs["enable_coding"] is expected
                start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
                assert start_kwargs["agent_run_options"]["enable_coding"] is expected

    def test_records_whether_the_run_codes(self) -> None:
        self.organization.update_option("sentry:enable_seer_coding", True)
        for stopping_point, expected in (
            (AutofixStoppingPoint.ROOT_CAUSE, False),
            (AutofixStoppingPoint.CODE_CHANGES, True),
        ):
            with self.subTest(stopping_point=stopping_point):
                mock_client_cls = self._start(single_run=True, stopping_point=stopping_point)

                start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
                assert start_kwargs["extras"][SINGLE_RUN_ENABLE_CODING_KEY] is expected

    def test_only_open_pr_with_coding_gets_the_pr_tool(self) -> None:
        cases = [
            (AutofixStoppingPoint.OPEN_PR, True, True),
            (AutofixStoppingPoint.OPEN_PR, False, False),
            (AutofixStoppingPoint.CODE_CHANGES, True, False),
            (AutofixStoppingPoint.ROOT_CAUSE, True, False),
        ]
        self.project.update_option("sentry:seer_open_prs", True)
        for stopping_point, org_coding, expected in cases:
            with self.subTest(stopping_point=stopping_point, coding=org_coding):
                self.organization.update_option("sentry:enable_seer_coding", org_coding)

                mock_client_cls = self._start(single_run=True, stopping_point=stopping_point)

                start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
                options = start_kwargs["agent_run_options"]
                assert options.get("enable_write_pull_request", False) is expected
                assert (start_kwargs["payload"]["pr_internal_settings"] is not None) is expected

    def test_manual_single_run_follows_project_open_prs(self) -> None:
        cases = [
            ("open_pr", "medium", True, "open_pr"),
            ("open_pr", "off", False, "code_changes"),
            ("code_changes", "medium", False, "code_changes"),
            ("root_cause", "medium", False, "code_changes"),
        ]
        self.organization.update_option("sentry:enable_seer_coding", True)
        for stored, tuning, expect_pr, expected_stopping_point in cases:
            with self.subTest(stored=stored, tuning=tuning):
                self.project.update_option("sentry:seer_automated_run_stopping_point", stored)
                self.project.update_option("sentry:autofix_automation_tuning", tuning)

                mock_client_cls = self._start(single_run=True)

                start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
                options = start_kwargs["agent_run_options"]
                assert options["enable_coding"] is True
                assert options.get("enable_write_pull_request", False) is expect_pr
                assert (start_kwargs["payload"]["pr_internal_settings"] is not None) is expect_pr
                assert start_kwargs["extras"]["stopping_point"] == expected_stopping_point

    def test_open_prs_off_keeps_any_single_run_from_opening_a_pr(self) -> None:
        self.organization.update_option("sentry:enable_seer_coding", True)
        self.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        self.project.update_option("sentry:autofix_automation_tuning", "medium")
        self.project.update_option("sentry:seer_open_prs", False)

        for stopping_point in (None, AutofixStoppingPoint.OPEN_PR):
            with self.subTest(stopping_point=stopping_point):
                mock_client_cls = self._start(single_run=True, stopping_point=stopping_point)

                start_kwargs = mock_client_cls.return_value.start_feature_run.call_args.kwargs
                assert start_kwargs["agent_run_options"]["enable_coding"] is True
                assert "enable_write_pull_request" not in start_kwargs["agent_run_options"]
                assert start_kwargs["payload"]["pr_internal_settings"] is None
                assert start_kwargs["extras"]["stopping_point"] == "code_changes"

    def test_single_run_pr_internal_settings_match_the_pipeline_push(self) -> None:
        self.organization.update_option("sentry:enable_seer_coding", True)
        self.project.update_option("sentry:seer_open_prs", True)
        with self.feature("organizations:autofix-pr-iteration-review-request"):
            mock_client_cls = self._start(
                single_run=True, stopping_point=AutofixStoppingPoint.OPEN_PR
            )

        pr_internal_settings = mock_client_cls.return_value.start_feature_run.call_args.kwargs[
            "payload"
        ]["pr_internal_settings"]
        assert pr_internal_settings["ready_for_review"] is False
        assert (
            f"Fixes [{self.group.qualified_short_id}]" in pr_internal_settings["description_suffix"]
        )
        assert "automatically generated by Sentry" in pr_internal_settings["description_suffix"]

    def test_step_by_step_start_never_gets_the_pr_tool(self) -> None:
        mock_client_cls = self._start(stopping_point=AutofixStoppingPoint.OPEN_PR)

        options = mock_client_cls.return_value.start_feature_run.call_args.kwargs[
            "agent_run_options"
        ]
        assert "enable_write_pull_request" not in options


@django_db_all
class TestContinueSingleRun(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)
        self.seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.agent_run = self.create_seer_agent_run(
            run=self.seer_run,
            source=SINGLE_RUN_FEATURE_ID,
            group=self.group,
            project=self.group.project,
        )
        self.project.update_option("sentry:seer_automated_run_stopping_point", "root_cause")
        self.organization.update_option("sentry:enable_seer_coding", True)

    def _reply(
        self,
        *,
        can_publish: bool = True,
        billing_feature: int = SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
    ) -> MagicMock:
        with patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls:
            mock_client_cls.return_value.continue_feature_run.return_value = self.seer_run
            continue_single_run(
                self.agent_run,
                self.group,
                "make a code fix",
                user=self.user,
                can_publish=can_publish,
                referrer=AutofixReferrer.SEER_EXPLORER,
                billing_feature=billing_feature,
            )
        return mock_client_cls

    def _continue_kwargs(self, mock_client_cls: MagicMock) -> dict[str, Any]:
        return mock_client_cls.return_value.continue_feature_run.call_args.kwargs

    def test_sends_reply_and_run_id(self) -> None:
        kwargs = self._continue_kwargs(self._reply())

        assert kwargs["payload"]["reply"] == "make a code fix"
        assert kwargs["payload"]["existing_run_id"] == 123
        assert kwargs["existing_agent_run"] == self.agent_run

    def test_unlocks_code_and_pr_past_the_stopping_point(self) -> None:
        mock_client_cls = self._reply()
        kwargs = self._continue_kwargs(mock_client_cls)

        assert mock_client_cls.call_args.kwargs["enable_coding"] is True
        assert kwargs["agent_run_options"]["enable_coding"] is True
        assert kwargs["agent_run_options"]["enable_write_pull_request"] is True
        assert kwargs["payload"]["pr_internal_settings"] is not None

    def test_without_publish_gets_no_pr_tool(self) -> None:
        kwargs = self._continue_kwargs(self._reply(can_publish=False))

        assert kwargs["agent_run_options"]["enable_coding"] is True
        assert kwargs["agent_run_options"]["enable_write_pull_request"] is False
        assert kwargs["payload"]["pr_internal_settings"] is None

    def test_handoff_run_gets_no_code_tools(self) -> None:
        self.agent_run.update(extras={CODING_AGENT_HANDOFF_KEY: True})

        mock_client_cls = self._reply()
        kwargs = self._continue_kwargs(mock_client_cls)

        assert mock_client_cls.call_args.kwargs["enable_coding"] is False
        assert kwargs["agent_run_options"]["enable_coding"] is False
        assert kwargs["agent_run_options"]["enable_write_pull_request"] is False
        assert kwargs["payload"]["pr_internal_settings"] is None
        assert kwargs["payload"]["coding_agent_handoff"] is True

    def test_reply_without_handoff_does_not_send_the_flag(self) -> None:
        kwargs = self._continue_kwargs(self._reply())

        assert kwargs["payload"]["coding_agent_handoff"] is False

    def test_reply_that_codes_records_coding_on(self) -> None:
        self.agent_run.update(
            extras={"stopping_point": "root_cause", SINGLE_RUN_ENABLE_CODING_KEY: False}
        )

        self._reply()

        self.agent_run.refresh_from_db()
        assert self.agent_run.extras == {
            "stopping_point": "root_cause",
            SINGLE_RUN_ENABLE_CODING_KEY: True,
        }

    def test_reply_without_coding_keeps_coding_on(self) -> None:
        self.agent_run.update(extras={SINGLE_RUN_ENABLE_CODING_KEY: True})
        self.organization.update_option("sentry:enable_seer_coding", False)

        self._reply()

        self.agent_run.refresh_from_db()
        assert self.agent_run.extras[SINGLE_RUN_ENABLE_CODING_KEY] is True

    def test_respects_org_coding_opt_out(self) -> None:
        self.organization.update_option("sentry:enable_seer_coding", False)

        kwargs = self._continue_kwargs(self._reply())

        assert kwargs["agent_run_options"]["enable_coding"] is False
        assert kwargs["agent_run_options"]["enable_write_pull_request"] is False
        assert kwargs["payload"]["pr_internal_settings"] is None

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=False),
    )
    def test_raises_when_out_of_credits(self, mock_check_seer_credits: MagicMock) -> None:
        with (
            patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls,
            pytest.raises(SeerOutOfCreditsException),
        ):
            continue_single_run(
                self.agent_run,
                self.group,
                "make a code fix",
                user=self.user,
                can_publish=True,
                referrer=AutofixReferrer.SEER_EXPLORER,
                billing_feature=SEER_BILLING_FEATURE_AUTOFIX_HEADLESS,
            )

        mock_client_cls.return_value.continue_feature_run.assert_not_called()

    @with_feature("organizations:token-billed-seer-enabled")
    @patch(
        "sentry.seer_credit.backend.check_seer_credits",
        return_value=CheckSeerCreditsResponse(has_enough_credits=True),
    )
    def test_checks_credits_under_the_run_billing_feature(
        self, mock_check_seer_credits: MagicMock
    ) -> None:
        self._reply(billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE)

        assert mock_check_seer_credits.call_args.args[0].feature_id == "autofix_agentic_triage"


@django_db_all
class TestContinueSingleRunFromPrFeedback(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group(project=self.project)
        self.seer_run = self.create_seer_run(organization=self.organization, seer_run_state_id=123)
        self.agent_run = self.create_seer_agent_run(
            run=self.seer_run,
            source=SINGLE_RUN_FEATURE_ID,
            group=self.group,
            project=self.group.project,
        )
        self.organization.update_option("sentry:enable_seer_coding", True)
        self.feedback = [
            Feedback(
                source=GithubPrCommentFeedbackSource(
                    comment={"id": 1, "body": "@sentry rename it", "user": {"login": "octo"}}
                )
            )
        ]
        self.author: SeerCommitAuthor = {"name": "Octo", "email": "octo@example.com"}

    def _send(self) -> MagicMock:
        with patch("sentry.seer.autofix.feature.dispatch.SeerAgentClient") as mock_client_cls:
            mock_client_cls.return_value.continue_feature_run.return_value = self.seer_run
            continue_single_run_from_pr_feedback(
                self.agent_run,
                self.group,
                reply="rename it",
                feedback=self.feedback,
                iteration_index=2,
                iteration_id=7,
                commit_author=self.author,
                referrer=AutofixReferrer.GITHUB_PR_COMMENT,
                billing_feature=SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
            )
        return mock_client_cls

    def test_sends_feedback_and_pr_settings(self) -> None:
        mock_client_cls = self._send()
        kwargs = mock_client_cls.return_value.continue_feature_run.call_args.kwargs
        payload = kwargs["payload"]

        assert payload["reply"] == "rename it"
        assert payload["existing_run_id"] == 123
        assert payload["pr_feedback"]["iteration_index"] == 2
        assert payload["pr_feedback"]["iteration_id"] == 7
        assert payload["pr_feedback"]["feedback"] == serialize_feedback(self.feedback)
        assert payload["pr_internal_settings"]["commit_author"] == self.author
        assert kwargs["agent_run_options"]["enable_write_pull_request"] is True
        assert mock_client_cls.call_args.kwargs["user"] is None

    def test_bills_as_pr_iteration(self) -> None:
        with patch("sentry.seer.autofix.feature.dispatch.check_autofix_billing") as mock_billing:
            self._send()

        mock_billing.assert_called_once_with(
            self.group.organization,
            SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE,
            SeerOperation.AUTOFIX_PR_ITERATION,
            is_new_run=False,
        )


@pytest.mark.parametrize("saved_feature", [None, 0, SEER_BILLING_FEATURE_AUTOFIX_AGENTIC_TRIAGE])
@pytest.mark.parametrize("incoming_feature", [f for f in billing.SeerBillingFeature.values() if f])
def test_legacy_billing_uses_the_entry_point_and_preserves_concrete_attribution(
    saved_feature: int | None,
    incoming_feature: int,
) -> None:
    state = SeerRunState(
        run_id=123, blocks=[], status="completed", updated_at="", billing_feature=saved_feature
    )
    assert get_run_billing_feature(state, legacy_feature=incoming_feature) == (
        saved_feature or incoming_feature
    )
