import multiprocessing
import queue
from datetime import timedelta
from typing import Any
from unittest.mock import ANY, MagicMock, Mock, call, patch
from uuid import uuid4

import meteorjson as orjson
import pytest
import sentry_sdk
from django.test import override_settings
from django.utils import timezone
from sentry_protos.taskbroker.v1.taskbroker_pb2 import TASK_ACTIVATION_STATUS_RETRY
from sentry_sdk.types import Event, Hint
from taskbroker_client.types import InflightTaskActivation, ProcessingResult
from taskbroker_client.worker.childtiming import new_slot
from taskbroker_client.worker.workerchild import child_process
from urllib3.exceptions import ReadTimeoutError
from urllib3.response import HTTPResponse

from sentry.models.organization import Organization
from sentry.seer.autofix.constants import SeerAutomationSource
from sentry.seer.autofix.exceptions import IssueSummaryUnavailable
from sentry.seer.autofix.issue_summary import (
    fixability_connection_pool,
    get_issue_summary_cache_key,
)
from sentry.seer.autofix.utils import get_seer_seat_based_tier_cache_key
from sentry.seer.models import (
    IssueSummary,
    SummarizeIssueResponse,
    SummarizeIssueScores,
)
from sentry.seer.models.project_repository import SeerProjectRepository
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowRun,
    SeerWorkflowStrategy,
)
from sentry.tasks.seer.autofix import (
    configure_seer_for_existing_org,
    generate_issue_summary_only,
    generate_summary_and_run_automation,
    summarize_issue,
)
from sentry.tasks.seer.autofix_issue_data import (
    FEATURE_FLAG,
    _select_candidates,
    judge_issue_data,
    schedule_judging,
    schedule_judging_for_org,
)
from sentry.testutils.cases import TestCase as SentryTestCase
from sentry.testutils.cases import TransactionTestCase
from sentry.utils.cache import cache
from sentry.utils.locking import UnableToAcquireLock
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    decode_viewer_context,
    get_viewer_context,
    viewer_context_scope,
)


class TestGenerateIssueSummaryOnly(SentryTestCase):
    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    @patch("sentry.tasks.seer.autofix.get_or_generate_issue_summary")
    def test_generates_fixability_score_after_summary(
        self, mock_get_issue_summary: MagicMock, mock_generate_fixability: MagicMock
    ) -> None:
        """Test that fixability score is generated after issue summary is fetched."""
        group = self.create_group(project=self.project)

        mock_get_issue_summary.return_value = IssueSummary(
            group_id=str(group.id),
            headline="Test Headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test cause",
            event_id="event-id",
        )
        mock_generate_fixability.return_value = SummarizeIssueResponse(
            group_id=str(group.id),
            headline="Test",
            whats_wrong="Test",
            trace="Test",
            possible_cause="Test",
            scores=SummarizeIssueScores(fixability_score=0.75),
        )

        generate_issue_summary_only(group.id)

        mock_get_issue_summary.assert_called_once_with(
            group=group, source=SeerAutomationSource.POST_PROCESS
        )
        mock_generate_fixability.assert_called_once()

        group.refresh_from_db()
        assert group.seer_fixability_score == 0.75

    @patch("sentry.tasks.seer.autofix.get_and_update_group_fixability_score")
    @patch(
        "sentry.tasks.seer.autofix.get_or_generate_issue_summary",
        side_effect=IssueSummaryUnavailable,
    )
    def test_does_not_score_when_summary_is_unavailable(
        self,
        mock_get_summary: MagicMock,
        mock_get_score: MagicMock,
    ) -> None:
        group = self.create_group(project=self.project)

        generate_issue_summary_only(group.id)

        mock_get_summary.assert_called_once_with(
            group=group,
            source=SeerAutomationSource.POST_PROCESS,
        )
        mock_get_score.assert_not_called()

    @patch("sentry.tasks.seer.autofix.get_and_update_group_fixability_score")
    @patch(
        "sentry.tasks.seer.autofix.get_or_generate_issue_summary", side_effect=UnableToAcquireLock
    )
    def test_propagates_transient_summary_failure(
        self,
        mock_get_summary: MagicMock,
        mock_get_score: MagicMock,
    ) -> None:
        group = self.create_group(project=self.project)

        with pytest.raises(UnableToAcquireLock):
            generate_issue_summary_only(group.id)

        mock_get_summary.assert_called_once_with(
            group=group,
            source=SeerAutomationSource.POST_PROCESS,
        )
        mock_get_score.assert_not_called()


@override_settings(SENTRY_SELF_HOSTED=False, SEER_API_SHARED_SECRET="seer-api-shared-secret")
class TestGenerateIssueSummaryOnlyRetries(TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        summary = IssueSummary(
            group_id=str(self.group.id),
            headline="Test Headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test cause",
            event_id="event-id",
        )
        cache.set(get_issue_summary_cache_key(self.group.id), summary.dict(), timeout=60)

    def _run_in_worker(self) -> list[Event]:
        """
        Run the task in taskbroker's worker, handing it back for each retry as the broker
        does. Return the events that the worker reported to Sentry.
        """
        reported: list[Event] = []

        def record_event(event: Event, hint: Hint) -> None:
            reported.append(event)

        client = sentry_sdk.Client(
            dsn="https://key@sentry.invalid/1",
            before_send=record_event,
            default_integrations=False,
            send_client_reports=False,
        )
        with viewer_context_scope(
            ViewerContext(
                actor=Actor(type=ActorType.SYSTEM), organization_id=self.group.organization.id
            )
        ):
            activation = generate_issue_summary_only.create_activation([self.group.id], {})
        tasks: queue.Queue[InflightTaskActivation] = queue.Queue()
        results: queue.Queue[ProcessingResult] = queue.Queue()
        parent_release = multiprocessing.Event()
        parent_release.set()

        with (
            sentry_sdk.isolation_scope() as scope,
            # Only the main thread can set signal handlers, and xdist may use another.
            patch("taskbroker_client.worker.workerchild.signal"),
        ):
            scope.set_client(client)
            status = TASK_ACTIVATION_STATUS_RETRY
            while status == TASK_ACTIVATION_STATUS_RETRY:
                tasks.put(InflightTaskActivation(activation, host="broker", receive_timestamp=0))
                child_process(
                    child_id=uuid4(),
                    app_module="sentry.taskworker.runtime:app",
                    child_tasks=tasks,
                    processed_tasks=results,
                    shutdown_event=multiprocessing.Event(),
                    max_task_count=1,
                    processing_pool_name="test",
                    process_type="fork",
                    skip_awaiting_futures=False,
                    future_checking_frequency=0.01,
                    messages=Mock(),
                    parent_release=parent_release,
                    timing_shm=new_slot(multiprocessing.get_context("fork")),
                )
                status = results.get_nowait().status
                activation.retry_state.attempts += 1
        return reported

    def test_retry_after_fixability_read_timeout_saves_score(self) -> None:
        timeout = ReadTimeoutError(fixability_connection_pool, "/", "Read timed out.")
        scored = HTTPResponse(
            body=orjson.dumps(
                {
                    "group_id": str(self.group.id),
                    "headline": "Test Headline",
                    "scores": {"fixability_score": 0.75},
                }
            ),
            status=200,
        )

        with patch.object(fixability_connection_pool, "urlopen", side_effect=[timeout, scored]):
            self._run_in_worker()

        self.group.refresh_from_db()
        assert self.group.seer_fixability_score == 0.75

    def test_exhausted_fixability_read_timeout_is_not_reported(self) -> None:
        timeout = ReadTimeoutError(fixability_connection_pool, "/", "Read timed out.")

        with patch.object(fixability_connection_pool, "urlopen", side_effect=timeout):
            assert self._run_in_worker() == []

    def test_exhausted_fixability_server_error_is_reported(self) -> None:
        with patch.object(
            fixability_connection_pool, "urlopen", return_value=HTTPResponse(status=503)
        ):
            [event] = self._run_in_worker()

        assert "503" in event["exception"]["values"][0]["value"]


class TestGenerateSummaryAndRunAutomation(SentryTestCase):
    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.tasks.seer.autofix.run_automation")
    @patch("sentry.tasks.seer.autofix.eventstore.backend.get_event_by_id")
    def test_runs_automation_for_cached_summary(
        self, mock_event: MagicMock, mock_run: MagicMock
    ) -> None:
        summary = IssueSummary(
            group_id=str(self.group.id), event_id="cached-event", headline="Summary"
        )
        cache.set(f"ai-group-summary-v2:{self.group.id}", summary.dict(), timeout=60)

        generate_summary_and_run_automation(self.group.id)

        mock_event.assert_called_once_with(
            self.group.project_id, summary.event_id, group_id=self.group.id
        )
        mock_run.assert_called_once_with(
            self.group, ANY, mock_event.return_value, SeerAutomationSource.POST_PROCESS
        )

    @patch("sentry.tasks.seer.autofix.run_automation")
    @patch("sentry.tasks.seer.autofix.eventstore.backend.get_event_by_id")
    @patch("sentry.tasks.seer.autofix.get_or_generate_issue_summary")
    def test_runs_automation_after_obtaining_summary(
        self, mock_summary: MagicMock, mock_event: MagicMock, mock_run: MagicMock
    ) -> None:
        group = self.create_group(project=self.project)
        mock_summary.return_value = IssueSummary(
            group_id=str(group.id), event_id="summarized-event", headline="Summary"
        )
        calls = Mock()
        calls.attach_mock(mock_summary, "summary")
        calls.attach_mock(mock_event, "event")
        calls.attach_mock(mock_run, "automation")

        generate_summary_and_run_automation(group.id)

        assert calls.mock_calls == [
            call.summary(group=group, source=SeerAutomationSource.POST_PROCESS),
            call.event(group.project_id, "summarized-event", group_id=group.id),
            call.automation(group, ANY, mock_event.return_value, SeerAutomationSource.POST_PROCESS),
        ]

    @patch("sentry.tasks.seer.autofix.run_automation")
    @patch("sentry.tasks.seer.autofix.eventstore.backend.get_event_by_id", return_value=None)
    @patch("sentry.tasks.seer.autofix.get_or_generate_issue_summary")
    def test_does_not_run_automation_when_summarized_event_is_missing(
        self, mock_summary: MagicMock, mock_event: MagicMock, mock_run: MagicMock
    ) -> None:
        mock_summary.return_value = IssueSummary(
            group_id=str(self.group.id), event_id="missing-event", headline="Summary"
        )

        generate_summary_and_run_automation(self.group.id)

        mock_event.assert_called_once_with(
            self.group.project_id, "missing-event", group_id=self.group.id
        )
        mock_run.assert_not_called()

    @patch("sentry.tasks.seer.autofix.run_automation", side_effect=RuntimeError("failed"))
    @patch("sentry.tasks.seer.autofix.eventstore.backend.get_event_by_id")
    @patch("sentry.tasks.seer.autofix.get_or_generate_issue_summary")
    def test_preserves_automation_failure_handling(
        self, mock_summary: MagicMock, mock_event: MagicMock, mock_run: MagicMock
    ) -> None:
        mock_summary.return_value = IssueSummary(
            group_id=str(self.group.id), event_id="event", headline="Summary"
        )

        generate_summary_and_run_automation(self.group.id)

        mock_run.assert_called_once_with(
            self.group, ANY, mock_event.return_value, SeerAutomationSource.POST_PROCESS
        )

    @patch(
        "sentry.tasks.seer.autofix.get_or_generate_issue_summary",
        side_effect=IssueSummaryUnavailable,
    )
    def test_stops_when_summary_is_unavailable(self, mock_get_summary: MagicMock) -> None:
        group = self.create_group(project=self.project)

        generate_summary_and_run_automation(group.id)

        mock_get_summary.assert_called_once_with(
            group=group,
            source=SeerAutomationSource.POST_PROCESS,
        )

    @patch(
        "sentry.tasks.seer.autofix.get_or_generate_issue_summary", side_effect=UnableToAcquireLock
    )
    def test_propagates_transient_summary_failure(self, mock_get_summary: MagicMock) -> None:
        group = self.create_group(project=self.project)

        with pytest.raises(UnableToAcquireLock):
            generate_summary_and_run_automation(group.id)

        mock_get_summary.assert_called_once_with(
            group=group,
            source=SeerAutomationSource.POST_PROCESS,
        )


class TestSummarizeIssue(SentryTestCase):
    @patch("sentry.tasks.seer.autofix.run_automation")
    @patch("sentry.tasks.seer.autofix.get_and_update_group_fixability_score")
    @patch("sentry.tasks.seer.autofix.get_or_generate_issue_summary")
    def test_forwards_source_without_scoring_or_automation(
        self, mock_summary: MagicMock, mock_score: MagicMock, mock_automation: MagicMock
    ) -> None:
        summarize_issue(self.group.id, source=SeerAutomationSource.FIRST_ASSIGNMENT.value)

        mock_summary.assert_called_once_with(
            group=self.group, source=SeerAutomationSource.FIRST_ASSIGNMENT
        )
        mock_score.assert_not_called()
        mock_automation.assert_not_called()

    @patch(
        "sentry.tasks.seer.autofix.get_or_generate_issue_summary",
        side_effect=IssueSummaryUnavailable,
    )
    def test_summary_unavailable(self, mock_summary: MagicMock) -> None:
        summarize_issue(self.group.id, source=SeerAutomationSource.ISSUE_DETAILS.value)

        mock_summary.assert_called_once_with(
            group=self.group, source=SeerAutomationSource.ISSUE_DETAILS
        )


class TestAutofixIssueDataJudge(SentryTestCase):
    def _create_agentic_triage_run(
        self,
        organization: Organization,
        **kwargs: Any,
    ) -> SeerWorkflowRun:
        config = SeerWorkflowConfig.get_or_create_for_strategy(
            organization.id, SeerWorkflowStrategy.AGENTIC_TRIAGE
        )
        run = SeerWorkflowRun.objects.create(organization=organization, workflow_config=config)
        if kwargs:
            run.update(**kwargs)
        return run

    @patch("sentry.tasks.seer.autofix_issue_data.schedule_judging_for_org.apply_async")
    def test_schedule_judging_dispatches_recent_agentic_triage_orgs(
        self, mock_apply_async: MagicMock
    ) -> None:
        recent_org = self.create_organization()
        stale_org = self.create_organization()
        unflagged_org = self.create_organization()
        self._create_agentic_triage_run(recent_org)
        self._create_agentic_triage_run(stale_org, date_added=timezone.now() - timedelta(hours=49))
        self._create_agentic_triage_run(unflagged_org)

        with self.feature({FEATURE_FLAG: [recent_org.slug, stale_org.slug]}):
            schedule_judging()

        assert mock_apply_async.call_count == 1
        call_kwargs = mock_apply_async.call_args.kwargs
        assert call_kwargs["args"] == [recent_org.id]
        assert call_kwargs["headers"] == {"sentry-propagate-traces": False}
        assert 0 <= call_kwargs["countdown"] < 3600

    def test_selects_bottom_half(self) -> None:
        for index in range(11):
            group = self.create_group(
                project=self.project,
                seer_fixability_score=index / 10,
            )
            self.create_seer_autofix_issue_data(group)

        candidates = _select_candidates(self.organization.id)
        scores = [candidate.group.seer_fixability_score for candidate in candidates]

        assert len(scores) == 6
        assert all(score is not None and score <= 0.5 for score in scores)

    @patch("sentry.tasks.seer.autofix_issue_data.judge_issue_data.apply_async")
    @patch("sentry.tasks.seer.autofix_issue_data.ratelimiter.is_limited")
    @patch("sentry.tasks.seer.autofix_issue_data._select_candidates")
    def test_limits_dispatches_to_twenty_per_organization(
        self,
        mock_select_candidates: MagicMock,
        mock_rate_limited: MagicMock,
        mock_apply_async: MagicMock,
    ) -> None:
        mock_select_candidates.return_value = [
            Mock(id=index, raw_issue_data={"event_id": str(index)}) for index in range(21)
        ]
        mock_rate_limited.side_effect = [False] * 20 + [True]

        with self.feature(FEATURE_FLAG):
            schedule_judging_for_org(self.organization.id)

        assert [len(call.kwargs["args"][0]) for call in mock_apply_async.call_args_list] == [
            10,
            10,
        ]

    @override_settings(SEER_API_SHARED_SECRET="viewer-context-test-secret")
    @patch("sentry.seer.signed_seer_api.seer_autofix_default_connection_pool.urlopen")
    def test_judges_blinded_issue_data_and_records_verdict(
        self,
        mock_urlopen: MagicMock,
    ) -> None:
        verdict = "not_fixable"
        event_id = "b" * 32
        group = self.create_group(project=self.project, seer_fixability_score=0.1)
        issue_data = self.create_seer_autofix_issue_data(
            group,
            raw_issue_data={
                "event_id": event_id,
                "event": {"entries": []},
                "issue": {"title": "Example"},
                "status": "skip",
                "reason": "hidden",
            },
        )
        mock_urlopen.return_value = HTTPResponse(
            orjson.dumps(
                {
                    "result": {
                        "verdict": verdict,
                        "confidence": "high",
                        "reason": "Evidence",
                        "model": "claude-opus-4-8@default",
                    }
                }
            ),
            status=200,
        )

        with self.feature(FEATURE_FLAG):
            judge_issue_data([(issue_data.id, event_id)])

        viewer_context = decode_viewer_context(
            mock_urlopen.call_args.kwargs["headers"]["X-Viewer-Context"],
            key="viewer-context-test-secret",
        )
        assert viewer_context == ViewerContext(
            actor=Actor(type=ActorType.SYSTEM), organization_id=self.organization.id
        )
        assert get_viewer_context() is None
        request_body = orjson.loads(mock_urlopen.call_args.kwargs["body"])
        assert request_body == {
            "oneshot_id": "autofix_issue_data_judge",
            "payload": {
                "issue_data": {
                    "event_id": event_id,
                    "event": {"entries": []},
                    "issue": {"title": "Example"},
                    "status": "skip",
                    "reason": "hidden",
                }
            },
        }

        issue_data.refresh_from_db()
        assert issue_data.judge_review is not None
        assert issue_data.judge_review["verdict"] == verdict
        assert issue_data.judge_review["confidence"] == "high"
        assert issue_data.judge_review["reviewed_event_id"] == event_id
        assert issue_data.judge_review["model"] == "claude-opus-4-8@default"
        assert issue_data.judge_review["prompt_version"] == "2"

    @patch("sentry.tasks.seer.autofix_issue_data.run_oneshot")
    def test_skips_stale_event(self, mock_request: MagicMock) -> None:
        group = self.create_group(project=self.project, seer_fixability_score=0.1)
        issue_data = self.create_seer_autofix_issue_data(group)

        with self.feature(FEATURE_FLAG):
            judge_issue_data([(issue_data.id, "stale-event")])

        mock_request.assert_not_called()
        issue_data.refresh_from_db()
        assert issue_data.judge_review is None

    @patch("sentry.tasks.seer.autofix_issue_data._judge_issue")
    def test_continues_batch_after_failure_then_raises(self, mock_judge: MagicMock) -> None:
        mock_judge.side_effect = [ValueError("bad json"), None]

        with pytest.raises(RuntimeError):
            judge_issue_data([(1, "a"), (2, "b")])

        assert mock_judge.call_args_list == [call(1, "a"), call(2, "b")]


class TestConfigureSeerForExistingOrg(SentryTestCase):
    @patch("sentry.tasks.seer.autofix.logger")
    def test_missing_organization_returns_without_retry(self, mock_logger: MagicMock) -> None:
        configure_seer_for_existing_org(organization_id=0)

        mock_logger.warning.assert_called_once_with(
            "configure_seer_for_existing_org.organization_not_found",
            extra={"organization_id": 0},
        )

    def test_configures_org_and_project_settings(self) -> None:
        """Test that org and project settings are configured correctly."""
        project1 = self.create_project(organization=self.organization)
        project2 = self.create_project(organization=self.organization)
        # Set to non-off value so we can verify it gets changed to medium
        project1.update_option("sentry:autofix_automation_tuning", "low")
        project2.update_option("sentry:autofix_automation_tuning", "high")

        configure_seer_for_existing_org(organization_id=self.organization.id)

        # Check org-level options
        assert self.organization.get_option("sentry:default_autofix_automation_tuning") == "medium"

        # Check project-level options
        assert project1.get_option("sentry:seer_scanner_automation") is True
        assert project1.get_option("sentry:autofix_automation_tuning") == "medium"
        assert project2.get_option("sentry:seer_scanner_automation") is True
        assert project2.get_option("sentry:autofix_automation_tuning") == "medium"
        # Check Seer project preferences (valid stopping point + no org-default handoff means no change)
        assert project1.get_option("sentry:seer_automation_handoff_point") is None
        assert project1.get_option("sentry:seer_automation_handoff_target") is None
        assert project2.get_option("sentry:seer_automation_handoff_point") is None
        assert project2.get_option("sentry:seer_automation_handoff_target") is None

    def test_clears_free_cohort_repository_configuration(self) -> None:
        repository = self.create_repo(project=self.project)
        self.create_seer_project_repository(project=self.project, repository=repository)

        other_organization = self.create_organization()
        other_project = self.create_project(organization=other_organization)
        other_repository = self.create_repo(project=other_project)
        other_seer_repository = self.create_seer_project_repository(
            project=other_project, repository=other_repository
        )
        self.organization.update_option("agentic-triage-free-cohort", True)

        configure_seer_for_existing_org(organization_id=self.organization.id)

        assert not SeerProjectRepository.objects.filter(
            project_repository__project__organization=self.organization
        ).exists()
        assert SeerProjectRepository.objects.filter(id=other_seer_repository.id).exists()
        assert self.organization.get_option("agentic-triage-free-cohort", False) is False

    def test_preserves_non_cohort_repository_configuration(self) -> None:
        repository = self.create_repo(project=self.project)
        seer_repository = self.create_seer_project_repository(
            project=self.project, repository=repository
        )

        configure_seer_for_existing_org(organization_id=self.organization.id)

        assert SeerProjectRepository.objects.filter(id=seer_repository.id).exists()

    def test_preserves_autofix_off(self) -> None:
        project = self.create_project(organization=self.organization)
        project.update_option("sentry:autofix_automation_tuning", "off")

        configure_seer_for_existing_org(organization_id=self.organization.id)

        assert project.get_option("sentry:autofix_automation_tuning") == "off"
        assert project.get_option("sentry:seer_scanner_automation") is True

    def test_skips_project_with_valid_stopping_point_and_no_default_handoff(self) -> None:
        """Project is skipped when it has a valid stopping point and the org has no default handoff (seer agent)."""
        project = self.create_project(organization=self.organization)
        project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")

        configure_seer_for_existing_org(organization_id=self.organization.id)

        # Existing stopping point is unchanged and no handoff is written.
        assert project.get_option("sentry:seer_automated_run_stopping_point") == "open_pr"
        assert project.get_option("sentry:seer_automation_handoff_point") is None

    def test_skips_project_with_valid_stopping_point_and_existing_handoff(self) -> None:
        """Project is skipped when it has a valid stopping point and an existing handoff configured."""
        project = self.create_project(organization=self.organization)
        self.organization.update_option(
            "sentry:seer_default_coding_agent", "cursor_background_agent"
        )
        self.organization.update_option("sentry:seer_default_coding_agent_integration_id", 42)

        project.update_option("sentry:seer_automated_run_stopping_point", "code_changes")
        project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        project.update_option("sentry:seer_automation_handoff_target", "claude_code_agent")
        project.update_option("sentry:seer_automation_handoff_integration_id", 99)
        project.update_option("sentry:seer_automation_handoff_auto_create_pr", False)

        configure_seer_for_existing_org(organization_id=self.organization.id)

        # Existing stopping point and handoff preserved instead of being backfilled from org defaults.
        assert project.get_option("sentry:seer_automated_run_stopping_point") == "code_changes"
        assert project.get_option("sentry:seer_automation_handoff_point") == "root_cause"
        assert project.get_option("sentry:seer_automation_handoff_target") == "claude_code_agent"
        assert project.get_option("sentry:seer_automation_handoff_integration_id") == 99
        assert project.get_option("sentry:seer_automation_handoff_auto_create_pr") is False

    def test_project_with_valid_stopping_point_gets_handoff_from_org_defaults(self) -> None:
        """Project with valid stopping point but no handoff gets org default handoff applied.
        Existing stopping point is preserved, and auto_open_prs does not override it for external agents."""
        project = self.create_project(organization=self.organization)
        self.organization.update_option(
            "sentry:seer_default_coding_agent", "cursor_background_agent"
        )
        self.organization.update_option("sentry:seer_default_coding_agent_integration_id", 42)
        self.organization.update_option("sentry:auto_open_prs", True)

        project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")

        configure_seer_for_existing_org(organization_id=self.organization.id)

        # Stopping point preserved.
        assert project.get_option("sentry:seer_automated_run_stopping_point") == "open_pr"
        # New handoff from org defaults.
        assert project.get_option("sentry:seer_automation_handoff_point") == "root_cause"
        assert (
            project.get_option("sentry:seer_automation_handoff_target") == "cursor_background_agent"
        )
        assert project.get_option("sentry:seer_automation_handoff_integration_id") == 42
        assert project.get_option("sentry:seer_automation_handoff_auto_create_pr") is True

    def test_project_with_invalid_stopping_point_gets_org_default_stopping_point(self) -> None:
        """Project with unrecognized stopping point gets org default stopping point applied.
        Existing handoff (if any) is preserved."""
        project = self.create_project(organization=self.organization)
        self.organization.update_option(
            "sentry:seer_default_coding_agent", "cursor_background_agent"
        )
        self.organization.update_option("sentry:seer_default_coding_agent_integration_id", 42)
        self.organization.update_option("sentry:default_automated_run_stopping_point", "open_pr")

        # "solution" is not in the valid set for seat-based orgs.
        project.update_option("sentry:seer_automated_run_stopping_point", "solution")
        project.update_option("sentry:seer_automation_handoff_point", "root_cause")
        project.update_option("sentry:seer_automation_handoff_target", "claude_code_agent")
        project.update_option("sentry:seer_automation_handoff_integration_id", 99)
        project.update_option("sentry:seer_automation_handoff_auto_create_pr", False)

        configure_seer_for_existing_org(organization_id=self.organization.id)

        # Stopping point changed to org default.
        assert project.get_option("sentry:seer_automated_run_stopping_point") == "open_pr"
        # Existing handoff preserved.
        assert project.get_option("sentry:seer_automation_handoff_target") == "claude_code_agent"
        assert project.get_option("sentry:seer_automation_handoff_integration_id") == 99

    def test_sets_seat_based_tier_cache_to_true(self) -> None:
        """Test that the seat-based tier cache is set to True after configuring org."""
        self.create_project(organization=self.organization)

        # Set a cached value before running the task
        cache_key = get_seer_seat_based_tier_cache_key(self.organization.id)
        cache.set(cache_key, False, timeout=60 * 60 * 4)
        assert cache.get(cache_key) is False

        configure_seer_for_existing_org(organization_id=self.organization.id)

        # Cache should be set to True to prevent race conditions
        assert cache.get(cache_key) is True

    def test_token_billed_org_keeps_repo_config(self) -> None:
        repository = self.create_repo(project=self.project)
        seer_repository = self.create_seer_project_repository(
            project=self.project, repository=repository
        )
        self.organization.update_option("agentic-triage-free-cohort", True)

        with self.feature("organizations:token-billed-seer-enabled"):
            configure_seer_for_existing_org(organization_id=self.organization.id)

        assert SeerProjectRepository.objects.filter(id=seer_repository.id).exists()
        assert self.organization.get_option("agentic-triage-free-cohort", False) is True

    def test_token_billed_does_not_set_seat_based_tier_cache(self) -> None:
        self.create_project(organization=self.organization)
        cache_key = get_seer_seat_based_tier_cache_key(self.organization.id)
        cache.delete(cache_key)

        with self.feature("organizations:token-billed-seer-enabled"):
            configure_seer_for_existing_org(organization_id=self.organization.id)

        assert cache.get(cache_key) is None
