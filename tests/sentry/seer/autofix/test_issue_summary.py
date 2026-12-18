import datetime
import threading
import time
from unittest.mock import MagicMock, Mock, call, patch

import meteorjson as orjson
import pytest
from django.test import override_settings
from sentry_protos.billing.v1.common.v1.seer_billing_feature_pb2 import (
    SEER_BILLING_FEATURE_AUTOFIX_POST_PROCESS,
)

from sentry.issues.action_log.types import SYSTEM_ACTOR, ActionSource, TriggerAutofixAction
from sentry.issues.grouptype import WebVitalsGroup
from sentry.issues.ingest import save_issue_occurrence
from sentry.locks import locks
from sentry.models.activity import Activity
from sentry.seer.autofix.constants import SeerAutomationSource
from sentry.seer.autofix.exceptions import IssueSummaryEventNotFound, IssueSummarySelfHosted
from sentry.seer.autofix.issue_summary import (
    _apply_user_preference_upper_bound,
    _call_seer,
    _get_event,
    _get_stopping_point_from_fixability,
    _trigger_autofix_task,
    get_and_update_group_fixability_score,
    get_automation_stopping_point,
    get_issue_summary_cache_key,
    get_or_generate_issue_summary,
    is_group_eligible_for_automation,
    run_automation,
)
from sentry.seer.autofix.utils import AutofixStoppingPoint
from sentry.seer.models import IssueSummary, SummarizeIssueResponse, SummarizeIssueScores
from sentry.testutils.cases import APITestCase, SnubaTestCase, TestCase
from sentry.testutils.helpers.action_log import capture_action_log
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.skips import requires_snuba
from sentry.types.activity import ActivityType
from sentry.utils.cache import cache
from sentry.utils.locking import UnableToAcquireLock
from sentry.utils.samples import load_data
from tests.sentry.issues.test_utils import OccurrenceTestMixin

pytestmark = [requires_snuba]


class TriggerAutofixTaskTest(TestCase):
    @patch("sentry.seer.autofix.issue_summary.SeerAutofixOperator.has_access", return_value=False)
    @patch("sentry.seer.autofix.issue_summary.trigger_autofix_agent", return_value=123)
    def test_post_process_kickoff_creates_system_activity(
        self, mock_trigger_autofix: MagicMock, _mock_operator_access: MagicMock
    ) -> None:
        group = self.create_group()

        with capture_action_log() as action_log:
            _trigger_autofix_task(
                group_id=group.id,
                event_id="event-id",
                user_id=self.user.id,
                auto_run_source="issue_summary_on_post_process_fixability",
                referrer="issue_summary.post_process_fixability",
            )

        assert (
            mock_trigger_autofix.call_args.kwargs["billing_feature"]
            == SEER_BILLING_FEATURE_AUTOFIX_POST_PROCESS
        )
        activity = Activity.objects.get(group=group, type=ActivityType.TRIGGER_AUTOFIX.value)
        assert activity.user_id is None
        assert activity.data == {"referrer": "issue_summary.post_process_fixability"}
        action_log.assert_logged(
            TriggerAutofixAction,
            group_id=group.id,
            source=ActionSource.SYSTEM,
            actor=SYSTEM_ACTOR,
            referrer="issue_summary.post_process_fixability",
        )


@override_settings(SENTRY_SELF_HOSTED=False)
class IssueSummaryTest(APITestCase, SnubaTestCase, OccurrenceTestMixin):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group()
        self.login_as(user=self.user)

    def tearDown(self) -> None:
        super().tearDown()
        # Clear the cache after each test
        cache.delete(f"ai-group-summary-v2:{self.group.id}")

    @patch("sentry.quotas.backend.record_seer_run")
    @patch("sentry.seer.autofix.issue_summary._generate_summary")
    def test_first_assignment_does_not_record_scanner_usage(
        self, mock_generate_summary: MagicMock, mock_record_seer_run: MagicMock
    ) -> None:
        summary = IssueSummary(group_id=str(self.group.id), event_id="event", headline="Summary")
        mock_generate_summary.return_value = summary

        result = get_or_generate_issue_summary(
            self.group, source=SeerAutomationSource.FIRST_ASSIGNMENT
        )

        assert result == summary
        mock_generate_summary.assert_called_once()
        mock_record_seer_run.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary._call_seer")
    def test_get_issue_summary_with_existing_summary(self, mock_call_seer: MagicMock) -> None:
        existing_summary = {
            "group_id": str(self.group.id),
            "event_id": "existing-event",
            "headline": "Existing headline",
            "whats_wrong": "Existing whats wrong",
            "trace": "Existing trace",
            "possible_cause": "Existing possible cause",
            "scores": {
                "possible_cause_confidence": 0.9,
                "possible_cause_novelty": 0.8,
            },
        }

        # Set the cache with the existing summary
        cache.set(
            f"ai-group-summary-v2:{self.group.id}", existing_summary, timeout=60 * 60 * 24 * 7
        )

        summary_data = get_or_generate_issue_summary(self.group, self.user)

        assert summary_data == IssueSummary.validate(existing_summary)
        mock_call_seer.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_get_issue_summary_without_event(self, mock_get_event: MagicMock) -> None:
        mock_get_event.return_value = [None, None]

        with pytest.raises(
            IssueSummaryEventNotFound, match="Could not find an event for the issue"
        ):
            get_or_generate_issue_summary(self.group, self.user)

        assert cache.get(f"ai-group-summary-v2:{self.group.id}") is None

    @override_settings(SENTRY_SELF_HOSTED=True)
    def test_get_issue_summary_is_unavailable_when_self_hosted(self) -> None:
        with pytest.raises(
            IssueSummarySelfHosted,
            match="Seer is not available on this installation",
        ):
            get_or_generate_issue_summary(self.group, self.user)

    @patch("sentry.seer.autofix.issue_summary.get_trace_tree_for_event")
    @patch("sentry.seer.autofix.issue_summary._call_seer")
    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_get_issue_summary_without_existing_summary(
        self, mock_get_event: MagicMock, mock_call_seer: MagicMock, mock_get_trace_tree: MagicMock
    ) -> None:
        event = Mock(
            event_id="test_event_id",
            data="test_event_data",
            trace_id="test_trace",
            datetime=datetime.datetime.now(),
        )
        serialized_event = {"event_id": "test_event_id", "data": "test_event_data"}
        mock_get_event.return_value = [serialized_event, event]
        mock_summary = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test possible cause",
            scores=SummarizeIssueScores(
                possible_cause_confidence=0.0,
                possible_cause_novelty=0.0,
            ),
        )
        mock_call_seer.return_value = mock_summary
        mock_get_trace_tree.return_value = {"trace": "tree"}

        expected_summary = IssueSummary(**mock_summary.dict(), event_id=event.event_id)

        summary_data = get_or_generate_issue_summary(self.group, self.user)

        assert summary_data == expected_summary
        mock_get_event.assert_called_once_with(self.group, self.user, provided_event_id=None)
        mock_get_trace_tree.assert_called_once()
        mock_call_seer.assert_called_once_with(
            self.group, serialized_event, {"trace": "tree"}, experiment_variant=None
        )

        # Check if the cache was set correctly
        cached_summary = cache.get(f"ai-group-summary-v2:{self.group.id}")
        assert cached_summary == expected_summary.dict()

    @patch("sentry.seer.autofix.issue_summary.make_summarize_issue_request")
    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_call_seer_integration(
        self, mock_get_event: MagicMock, mock_request: MagicMock
    ) -> None:
        event = Mock(
            event_id="test_event_id",
            data="test_event_data",
            trace_id=None,
            datetime=datetime.datetime.now(),
        )
        serialized_event = {"event_id": "test_event_id", "data": "test_event_data"}
        mock_get_event.return_value = [serialized_event, event]
        mock_response = Mock()
        mock_response.status = 200
        mock_response.json.return_value = {
            "group_id": str(self.group.id),
            "whats_wrong": "Test whats wrong",
            "trace": "Test trace",
            "possible_cause": "Test possible cause",
            "headline": "Test headline",
            "scores": {
                "possible_cause_confidence": 0.9,
                "possible_cause_novelty": 0.8,
                "fixability_score": 0.5,
            },
        }
        mock_request.return_value = mock_response

        expected_summary = IssueSummary(
            **mock_response.json.return_value,
            event_id=event.event_id,
        )

        summary_data = get_or_generate_issue_summary(self.group, self.user)

        assert summary_data == expected_summary
        mock_request.assert_called_once()
        # Body is the first positional argument (a TypedDict)
        payload = mock_request.call_args_list[0][0][0]
        assert payload["trace_tree"] is None

        assert cache.get(f"ai-group-summary-v2:{self.group.id}") == expected_summary.dict()

    @patch("sentry.seer.autofix.issue_summary.get_or_generate_issue_summary")
    def test_get_issue_summary_cache_write_read(self, mock_get_issue_summary: MagicMock) -> None:
        # First request to populate the cache
        mock_get_event = Mock()
        mock_call_seer = Mock()

        event = Mock(
            event_id="test_event_id",
            data="test_event_data",
            trace_id=None,
            datetime=datetime.datetime.now(),
        )
        serialized_event = {"event_id": "test_event_id", "data": "test_event_data"}
        mock_get_event.return_value = [serialized_event, event]

        mock_summary = SummarizeIssueResponse(
            group_id=str(self.group.id),
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test possible cause",
            headline="Test headline",
        )
        mock_call_seer.return_value = mock_summary

        # Set up the cache with the test data
        expected_summary = IssueSummary(**mock_summary.dict(), event_id=event.event_id)

        cache.set(
            f"ai-group-summary-v2:{self.group.id}",
            expected_summary.dict(),
            timeout=60 * 60 * 24 * 7,
        )

        # Test the cache hit
        with (
            patch("sentry.seer.autofix.issue_summary._get_event") as mock_get_event,
            patch("sentry.seer.autofix.issue_summary._call_seer") as mock_call_seer,
        ):
            summary_data = get_or_generate_issue_summary(self.group, self.user)

            assert summary_data == expected_summary

            # Verify that _get_event and _call_seer were not called due to cache hit
            mock_get_event.assert_not_called()
            mock_call_seer.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary._generate_summary")
    def test_get_issue_summary_concurrent_wait_for_lock(
        self, mock_generate_summary: MagicMock
    ) -> None:
        """Test that a second request waits for the lock and reads from cache."""
        cache_key = f"ai-group-summary-v2:{self.group.id}"

        # Mock summary generation to take time and cache the result
        generated_summary = IssueSummary(
            group_id=str(self.group.id),
            headline="Generated Summary",
            event_id="gen_event",
        )
        cache_key = f"ai-group-summary-v2:{self.group.id}"

        def side_effect_generate(*args: object, **kwargs: object) -> IssueSummary:
            # Simulate work
            time.sleep(0.3)
            # Write to cache before returning (simulates behavior after lock release)
            cache.set(cache_key, generated_summary.dict(), timeout=60)
            return generated_summary

        mock_generate_summary.side_effect = side_effect_generate

        results = {}
        exceptions = {}

        def target(req_id: int) -> None:
            try:
                results[req_id] = get_or_generate_issue_summary(self.group, self.user)
            except Exception as e:
                exceptions[req_id] = e

        # Start two threads concurrently
        thread1 = threading.Thread(target=target, args=(1,))
        thread2 = threading.Thread(target=target, args=(2,))

        thread1.start()
        # Give thread1 a slight head start, but the lock should handle the race
        time.sleep(0.01)
        thread2.start()

        # Wait for both threads to complete
        thread1.join(timeout=5)
        thread2.join(timeout=5)

        # Assertions
        if exceptions:
            raise AssertionError(f"Threads raised exceptions: {exceptions}")

        assert 1 in results, "Thread 1 did not complete in time"
        assert 2 in results, "Thread 2 did not complete in time"

        # Both should succeed and get the same summary
        assert results[1] == generated_summary, "Thread 1 returned wrong summary"
        assert results[2] == generated_summary, "Thread 2 returned wrong summary"

        # Check that _generate_summary was only called once
        # (by the thread that acquired the lock)
        mock_generate_summary.assert_called_once()

        # Ensure the cache contains the final result
        assert cache.get(cache_key) == generated_summary.dict()

    @patch("sentry.seer.autofix.issue_summary._generate_summary")
    def test_get_issue_summary_concurrent_force_event_id_bypasses_lock(
        self, mock_generate_summary: MagicMock
    ) -> None:
        """Test that force_event_id bypasses lock waiting."""
        # Mock summary generation
        forced_summary = IssueSummary(
            group_id=str(self.group.id),
            headline="Forced Summary",
            event_id="force_event",
        )
        mock_generate_summary.return_value = forced_summary

        # Ensure cache is empty and lock *could* be acquired if attempted
        cache_key = f"ai-group-summary-v2:{self.group.id}"
        lock_key = f"ai-group-summary-v2-lock:{self.group.id}"
        cache.delete(cache_key)

        locks.get(lock_key, duration=1).release()  # Ensure lock isn't held

        # Call with force_event_id=True
        summary_data = get_or_generate_issue_summary(
            self.group, self.user, force_event_id="some_event"
        )

        assert summary_data == forced_summary

        # Ensure generation was called directly
        mock_generate_summary.assert_called_once()

    @patch("sentry.seer.autofix.issue_summary.make_summarize_issue_request")
    def test_call_seer_routes_to_summarization_url(self, mock_request: MagicMock) -> None:
        resp = Mock()
        resp.status = 200
        resp.json.return_value = {
            "group_id": str(self.group.id),
            "whats_wrong": "w",
            "trace": "t",
            "possible_cause": "c",
            "headline": "h",
            "scores": {},
        }
        mock_request.return_value = resp

        result = _call_seer(self.group, {"event_id": "e1"}, {"trace": "tree"})

        assert result.group_id == str(self.group.id)
        assert mock_request.call_count == 1
        # Verify body payload (first argument, a TypedDict)
        payload = mock_request.call_args_list[0][0][0]
        assert payload["trace_tree"] == {"trace": "tree"}

    @patch(
        "sentry.seer.autofix.issue_summary.make_summarize_issue_request",
        side_effect=Exception("primary error"),
    )
    def test_call_seer_raises_exception_when_endpoint_fails(self, mock_request: MagicMock) -> None:
        with pytest.raises(Exception):
            _call_seer(self.group, {"event_id": "e1"}, None)

    @patch("sentry.seer.autofix.issue_summary.cache.get")
    @patch("sentry.seer.autofix.issue_summary._generate_summary")
    @patch("sentry.utils.locking.lock.Lock.blocking_acquire")
    def test_get_issue_summary_lock_timeout(
        self,
        mock_blocking_acquire: MagicMock,
        mock_generate_summary_core: MagicMock,
        mock_cache_get: MagicMock,
    ) -> None:
        """A lock timeout remains a domain exception for background-task retries."""
        # Simulate lock acquisition always failing with the specific exception
        mock_blocking_acquire.side_effect = UnableToAcquireLock
        # Simulate cache miss even after timeout
        mock_cache_get.return_value = None

        with pytest.raises(UnableToAcquireLock):
            get_or_generate_issue_summary(self.group, self.user)
        # Ensure lock acquisition was attempted
        mock_blocking_acquire.assert_called_once()
        # Ensure generation was NOT called
        mock_generate_summary_core.assert_not_called()
        summary_key = get_issue_summary_cache_key(self.group.id)
        assert mock_cache_get.call_args_list.count(call(summary_key)) == 2

    @patch("sentry.seer.autofix.issue_summary.eventstore.backend.get_event_by_id")
    @patch("sentry.seer.autofix.issue_summary.serialize")
    def test_get_event_no_recommended(
        self, mock_serialize: MagicMock, mock_get_event_by_id: MagicMock
    ) -> None:
        mock_group = Mock()
        mock_event = Mock()
        mock_user = Mock()
        mock_event.event_id = "test_event_id"
        mock_group.get_recommended_event_for_environments.return_value = None
        mock_group.get_latest_event.return_value = mock_event
        mock_group.project.id = "test_project_id"
        mock_group.id = "test_group_id"

        mock_ready_event = Mock()
        mock_get_event_by_id.return_value = mock_ready_event

        mock_serialized_event = {"serialized": "event"}
        mock_serialize.return_value = mock_serialized_event

        result = _get_event(mock_group, mock_user)

        assert result == (mock_serialized_event, mock_event)
        mock_group.get_recommended_event_for_environments.assert_called_once()
        mock_group.get_latest_event.assert_called_once()
        mock_get_event_by_id.assert_called_once_with(
            "test_project_id", "test_event_id", group_id="test_group_id"
        )
        mock_serialize.assert_called_once()

    @patch("sentry.seer.autofix.issue_summary.eventstore.backend.get_event_by_id")
    def test_get_event_recommended_first(self, mock_get_event_by_id: MagicMock) -> None:
        mock_group = Mock()
        mock_event = Mock()
        mock_user = Mock()
        mock_event.event_id = "test_event_id"
        mock_group.get_recommended_event_for_environments.return_value = mock_event
        mock_group.project.id = "test_project_id"
        mock_group.id = "test_group_id"

        mock_get_event_by_id.return_value = None

        result = _get_event(mock_group, mock_user)

        assert result == (None, None)
        mock_group.get_recommended_event_for_environments.assert_called_once()
        mock_group.get_latest_event.assert_not_called()
        mock_get_event_by_id.assert_called_once_with(
            "test_project_id", "test_event_id", group_id="test_group_id"
        )

    @patch("sentry.seer.autofix.issue_summary.eventstore.backend.get_event_by_id")
    def test_get_event_none_found(self, mock_get_event_by_id: MagicMock) -> None:
        mock_group = Mock()
        mock_user = Mock()
        mock_group.get_recommended_event_for_environments.return_value = None
        mock_group.get_latest_event.return_value = None
        mock_group.project.id = "test_project_id"
        mock_group.id = "test_group_id"

        mock_get_event_by_id.return_value = None

        result = _get_event(mock_group, mock_user)

        assert result == (None, None)
        mock_group.get_recommended_event_for_environments.assert_called_once()
        mock_group.get_latest_event.assert_called_once()
        mock_get_event_by_id.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary.eventstore.backend.get_event_by_id")
    @patch("sentry.seer.autofix.issue_summary.serialize")
    def test_get_event_provided(
        self, mock_serialize: MagicMock, mock_get_event_by_id: MagicMock
    ) -> None:
        mock_group = Mock()
        mock_event = Mock()
        mock_user = Mock()
        mock_event.event_id = "test_event_id"
        mock_group.project.id = "test_project_id"
        mock_group.id = "test_group_id"

        mock_get_event_by_id.return_value = mock_event

        mock_serialized_event = {"serialized": "event"}
        mock_serialize.return_value = mock_serialized_event

        result = _get_event(mock_group, mock_user, provided_event_id="test_event_id")

        assert result == (mock_serialized_event, mock_event)
        mock_group.get_recommended_event_for_environments.assert_not_called()
        mock_group.get_latest_event.assert_not_called()
        mock_get_event_by_id.assert_has_calls(
            [
                call(
                    "test_project_id",
                    "test_event_id",
                    group_id="test_group_id",
                ),
                call(
                    "test_project_id",
                    "test_event_id",
                    group_id="test_group_id",
                ),
            ]
        )
        mock_serialize.assert_called_once()

    @patch("sentry.seer.autofix.issue_summary._trigger_autofix_task.delay")
    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    @patch("sentry.quotas.backend.record_seer_run")
    @patch("sentry.seer.autofix.issue_summary.get_trace_tree_for_event")
    @patch("sentry.seer.autofix.issue_summary._call_seer")
    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_summary_and_automation_for_web_vitals_issue(
        self,
        mock_get_event: MagicMock,
        mock_call_seer: MagicMock,
        mock_get_trace_tree: MagicMock,
        mock_record_seer_run: MagicMock,
        mock_generate_fixability_score: MagicMock,
        mock_trigger_autofix_task: MagicMock,
    ) -> None:
        mock_fixability_response = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="some headline",
            whats_wrong="some whats wrong",
            trace="some trace",
            possible_cause="some possible cause",
            scores=SummarizeIssueScores(
                fixability_score=0.5,
            ),
        )
        mock_generate_fixability_score.return_value = mock_fixability_response
        summarized_event = Mock(
            event_id="test_event_id",
            data="test_event_data",
            trace_id="test_trace",
            datetime=datetime.datetime.now(),
        )
        serialized_event = {"event_id": "test_event_id", "data": "test_event_data"}
        mock_get_event.return_value = [serialized_event, summarized_event]
        mock_summary = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test possible cause",
            scores=SummarizeIssueScores(
                possible_cause_confidence=0.0,
                possible_cause_novelty=0.0,
            ),
        )
        mock_call_seer.return_value = mock_summary
        mock_get_trace_tree.return_value = {"trace": "tree"}
        # Create an event
        data = load_data("javascript", timestamp=before_now(minutes=1))
        event = self.store_event(data=data, project_id=self.project.id)
        # Create an occurrence to obtain a WebVitalsGroup group
        occurrence_data = self.build_occurrence_data(
            event_id=event.event_id,
            project_id=self.project.id,
            type=WebVitalsGroup.type_id,
            issue_title="LCP score needs improvement",
            subtitle="/test-transaction has an LCP score of 75",
            culprit="/test-transaction",
            evidence_data={
                "transaction": "/test-transaction",
                "vital": "lcp",
                "score": 75,
                "trace_id": "1234567890",
            },
            level="info",
        )

        _, group_info = save_issue_occurrence(occurrence_data, event)
        assert group_info is not None
        self.group = group_info.group

        get_or_generate_issue_summary(
            self.group,
            self.user,
            source=SeerAutomationSource.POST_PROCESS,
        )
        mock_trigger_autofix_task.assert_not_called()
        run_automation(self.group, self.user, summarized_event, SeerAutomationSource.POST_PROCESS)

        mock_record_seer_run.assert_called_once()
        mock_trigger_autofix_task.assert_called_once()

    @patch("sentry.seer.autofix.issue_summary.get_trace_tree_for_event")
    def test_get_issue_summary_handles_trace_tree_errors(
        self,
        mock_get_trace_tree: MagicMock,
    ) -> None:
        mock_get_trace_tree.side_effect = Exception("boom")

        event = Mock(event_id="test_event_id", datetime=datetime.datetime.now())
        serialized_event = {"event_id": "test_event_id", "data": "test_event_data"}

        with (
            patch(
                "sentry.seer.autofix.issue_summary._get_event",
                return_value=[serialized_event, event],
            ),
            patch(
                "sentry.seer.autofix.issue_summary._call_seer",
                return_value=SummarizeIssueResponse(
                    group_id=str(self.group.id),
                    headline="headline",
                    whats_wrong="what",
                    trace="trace",
                    possible_cause="cause",
                ),
            ) as mock_call_seer,
        ):
            get_or_generate_issue_summary(self.group, self.user)

        mock_call_seer.assert_called_once_with(
            self.group, serialized_event, None, experiment_variant=None
        )

    @patch("sentry.seer.autofix.issue_summary.run_automation")
    @patch("sentry.seer.autofix.issue_summary.get_trace_tree_for_event")
    @patch("sentry.seer.autofix.issue_summary._call_seer")
    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_get_issue_summary_caches_without_running_automation(
        self,
        mock_get_event: MagicMock,
        mock_call_seer: MagicMock,
        mock_get_trace_tree: MagicMock,
        mock_run_automation: MagicMock,
    ) -> None:
        event = Mock(
            event_id="test_event_id",
            data="test_event_data",
            trace_id="test_trace",
            datetime=datetime.datetime.now(),
        )
        serialized_event = {"event_id": "test_event_id", "data": "test_event_data"}
        mock_get_event.return_value = [serialized_event, event]
        mock_summary = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test possible cause",
            scores=SummarizeIssueScores(
                possible_cause_confidence=0.0,
                possible_cause_novelty=0.0,
            ),
        )
        mock_call_seer.return_value = mock_summary
        mock_get_trace_tree.return_value = {"trace": "tree"}

        expected_summary = IssueSummary(**mock_summary.dict(), event_id=event.event_id)

        summary_data = get_or_generate_issue_summary(
            self.group,
            self.user,
        )

        assert summary_data == expected_summary
        mock_get_event.assert_called_once_with(self.group, self.user, provided_event_id=None)
        mock_get_trace_tree.assert_called_once()
        mock_call_seer.assert_called_once_with(
            self.group, serialized_event, {"trace": "tree"}, experiment_variant=None
        )

        # Verify that run_automation was NOT called
        mock_run_automation.assert_not_called()

        # Check if the cache was set correctly
        cached_summary = cache.get(f"ai-group-summary-v2:{self.group.id}")
        assert cached_summary == expected_summary.dict()

    @patch("sentry.seer.autofix.issue_summary.run_automation")
    @patch("sentry.seer.autofix.issue_summary.get_trace_tree_for_event")
    @patch("sentry.seer.autofix.issue_summary._call_seer")
    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_get_issue_summary_does_not_run_post_process_automation(
        self,
        mock_get_event: MagicMock,
        mock_call_seer: MagicMock,
        mock_get_trace_tree: MagicMock,
        mock_run_automation: MagicMock,
    ) -> None:
        event = Mock(event_id="test_event_id", datetime=datetime.datetime.now())
        serialized_event = {"event_id": event.event_id, "data": "test_event_data"}
        mock_get_event.return_value = [serialized_event, event]
        mock_get_trace_tree.return_value = None
        mock_summary = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test possible cause",
        )
        mock_call_seer.return_value = mock_summary
        mock_run_automation.side_effect = Exception("Automation failed")

        summary = get_or_generate_issue_summary(
            self.group, self.user, source=SeerAutomationSource.POST_PROCESS
        )

        assert summary == IssueSummary(**mock_summary.dict(), event_id=event.event_id)
        mock_run_automation.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary.run_automation")
    @patch("sentry.seer.autofix.issue_summary.get_trace_tree_for_event")
    @patch("sentry.seer.autofix.issue_summary._call_seer")
    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_experiment_flag_calls_seer_twice(
        self,
        mock_get_event: MagicMock,
        mock_call_seer: MagicMock,
        mock_get_trace_tree: MagicMock,
        mock_run_automation: MagicMock,
    ) -> None:
        """When the experiment flag is on, _call_seer is called twice: control and experimental."""
        event = Mock(
            event_id="test_event_id",
            data="test_event_data",
            trace_id="test_trace",
            datetime=datetime.datetime.now(),
        )
        serialized_event = {
            "event_id": "test_event_id",
            "entries": [
                {"type": "exception", "data": {}},
                {"type": "breadcrumbs", "data": {"values": []}},
            ],
        }
        mock_get_event.return_value = [serialized_event, event]
        mock_summary = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test possible cause",
        )
        mock_call_seer.return_value = mock_summary
        mock_get_trace_tree.return_value = {"trace": "tree"}

        with self.feature("organizations:issue-summary-experimental"):
            get_or_generate_issue_summary(self.group, self.user)

        assert mock_call_seer.call_count == 2

        # First call: control with full data
        control_call = mock_call_seer.call_args_list[0]
        assert control_call == call(
            self.group, serialized_event, {"trace": "tree"}, experiment_variant="control"
        )

        # Second call: experimental without breadcrumbs and without trace
        experimental_call = mock_call_seer.call_args_list[1]
        experimental_event = experimental_call[0][1]
        assert all(e["type"] != "breadcrumbs" for e in experimental_event["entries"])
        assert experimental_call[0][2] is None  # trace_tree is None
        assert experimental_call[1]["experiment_variant"] == "experimental"

    @patch("sentry.seer.autofix.issue_summary.run_automation")
    @patch("sentry.seer.autofix.issue_summary.get_trace_tree_for_event")
    @patch("sentry.seer.autofix.issue_summary._call_seer")
    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_experiment_flag_off_calls_seer_once(
        self,
        mock_get_event: MagicMock,
        mock_call_seer: MagicMock,
        mock_get_trace_tree: MagicMock,
        mock_run_automation: MagicMock,
    ) -> None:
        """When the experiment flag is off, only one call to _call_seer is made."""
        event = Mock(
            event_id="test_event_id",
            trace_id="test_trace",
            datetime=datetime.datetime.now(),
        )
        serialized_event = {
            "event_id": "test_event_id",
            "entries": [
                {"type": "exception", "data": {}},
                {"type": "breadcrumbs", "data": {"values": []}},
            ],
        }
        mock_get_event.return_value = [serialized_event, event]
        mock_summary = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test possible cause",
        )
        mock_call_seer.return_value = mock_summary
        mock_get_trace_tree.return_value = {"trace": "tree"}

        get_or_generate_issue_summary(self.group, self.user)

        mock_call_seer.assert_called_once_with(
            self.group, serialized_event, {"trace": "tree"}, experiment_variant=None
        )

    @patch("sentry.seer.autofix.issue_summary.run_automation")
    @patch("sentry.seer.autofix.issue_summary.get_trace_tree_for_event")
    @patch("sentry.seer.autofix.issue_summary._call_seer")
    @patch("sentry.seer.autofix.issue_summary._get_event")
    def test_experiment_failure_does_not_affect_regular_flow(
        self,
        mock_get_event: MagicMock,
        mock_call_seer: MagicMock,
        mock_get_trace_tree: MagicMock,
        mock_run_automation: MagicMock,
    ) -> None:
        """If the experimental call fails, the control result is still cached and returned."""
        event = Mock(
            event_id="test_event_id",
            trace_id="test_trace",
            datetime=datetime.datetime.now(),
        )
        serialized_event = {
            "event_id": "test_event_id",
            "entries": [{"type": "breadcrumbs", "data": {"values": []}}],
        }
        mock_get_event.return_value = [serialized_event, event]
        mock_summary = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test headline",
            whats_wrong="Test whats wrong",
            trace="Test trace",
            possible_cause="Test possible cause",
        )
        # First call (control) succeeds, second call (experimental) raises
        mock_call_seer.side_effect = [mock_summary, Exception("experimental failed")]
        mock_get_trace_tree.return_value = {"trace": "tree"}

        with self.feature("organizations:issue-summary-experimental"):
            summary_data = get_or_generate_issue_summary(self.group, self.user)

        assert summary_data.headline == "Test headline"

        # Cache should still be set from the control result
        cached = cache.get(f"ai-group-summary-v2:{self.group.id}")
        assert cached is not None
        assert cached["headline"] == "Test headline"


class TestGetStoppingPointFromFixability:
    @pytest.mark.parametrize(
        "score,expected",
        [
            (0.0, None),
            (0.39, None),
            (0.40, AutofixStoppingPoint.ROOT_CAUSE),
            (0.65, AutofixStoppingPoint.ROOT_CAUSE),
            (0.66, AutofixStoppingPoint.CODE_CHANGES),
            (0.77, AutofixStoppingPoint.CODE_CHANGES),
            (0.78, AutofixStoppingPoint.OPEN_PR),
            (0.79, AutofixStoppingPoint.OPEN_PR),
            (1.0, AutofixStoppingPoint.OPEN_PR),
        ],
    )
    def test_stopping_point_mapping(self, score: float, expected: AutofixStoppingPoint) -> None:
        assert _get_stopping_point_from_fixability(score) == expected


@override_settings(SENTRY_SELF_HOSTED=False)
@patch("sentry.seer.autofix.issue_summary.is_seer_seat_or_token_billed_enabled", return_value=True)
class TestRunAutomationStoppingPoint(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group()
        event_data = load_data("python")
        self.event = self.store_event(data=event_data, project_id=self.project.id)

    @patch("sentry.seer.autofix.issue_summary._trigger_autofix_task.delay")
    @patch(
        "sentry.seer.autofix.issue_summary.is_seer_autotriggered_autofix_rate_limited_and_increment",
        return_value=False,
    )
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    def test_high_fixability_code_changes(
        self,
        mock_gen: MagicMock,
        mock_budget: MagicMock,
        mock_rate: MagicMock,
        mock_trigger: MagicMock,
        mock_seat_based_tier: MagicMock,
    ) -> None:
        self.project.update_option("sentry:autofix_automation_tuning", "always")
        mock_gen.return_value = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="h",
            whats_wrong="w",
            trace="t",
            possible_cause="c",
            scores=SummarizeIssueScores(fixability_score=0.70),
        )
        run_automation(self.group, self.user, self.event, SeerAutomationSource.POST_PROCESS)
        mock_trigger.assert_called_once()
        assert mock_trigger.call_args[1]["stopping_point"] == AutofixStoppingPoint.CODE_CHANGES

    @patch("sentry.seer.autofix.issue_summary._trigger_autofix_task.delay")
    @patch(
        "sentry.seer.autofix.issue_summary.is_seer_autotriggered_autofix_rate_limited_and_increment",
        return_value=False,
    )
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    def test_medium_fixability_solution(
        self,
        mock_gen: MagicMock,
        mock_budget: MagicMock,
        mock_rate: MagicMock,
        mock_trigger: MagicMock,
        mock_seat_based_tier: MagicMock,
    ) -> None:
        self.project.update_option("sentry:autofix_automation_tuning", "always")
        mock_gen.return_value = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="h",
            whats_wrong="w",
            trace="t",
            possible_cause="c",
            scores=SummarizeIssueScores(fixability_score=0.50),
        )
        run_automation(self.group, self.user, self.event, SeerAutomationSource.POST_PROCESS)
        mock_trigger.assert_called_once()
        assert mock_trigger.call_args[1]["stopping_point"] == AutofixStoppingPoint.ROOT_CAUSE

    @patch("sentry.seer.autofix.issue_summary._trigger_autofix_task.delay")
    @patch(
        "sentry.seer.autofix.issue_summary.is_seer_autotriggered_autofix_rate_limited_and_increment",
        return_value=False,
    )
    @patch("sentry.seer.autofix.issue_summary.is_group_eligible_for_automation", return_value=True)
    def test_without_seat_based_tier(
        self,
        mock_triggering: MagicMock,
        mock_rate: MagicMock,
        mock_trigger: MagicMock,
        mock_seat_based_tier: MagicMock,
    ) -> None:
        mock_seat_based_tier.return_value = False
        run_automation(self.group, self.user, self.event, SeerAutomationSource.POST_PROCESS)

        mock_trigger.assert_called_once()
        assert mock_trigger.call_args[1]["stopping_point"] == AutofixStoppingPoint.CODE_CHANGES

    @patch("sentry.seer.autofix.issue_summary._trigger_autofix_task.delay")
    @patch("sentry.seer.autofix.issue_summary.is_group_eligible_for_automation", return_value=False)
    def test_skips_when_group_is_ineligible(
        self, mock_eligible: MagicMock, mock_trigger: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        run_automation(self.group, self.user, self.event, SeerAutomationSource.POST_PROCESS)

        mock_trigger.assert_not_called()


class TestApplyUserPreferenceUpperBound:
    @pytest.mark.parametrize(
        "fixability,user_pref,expected",
        [
            # Fixability is None - return user preference if available, otherwise ROOT_CAUSE
            (None, "open_pr", AutofixStoppingPoint.OPEN_PR),
            (None, "code_changes", AutofixStoppingPoint.CODE_CHANGES),
            (None, "solution", AutofixStoppingPoint.SOLUTION),
            (None, "root_cause", AutofixStoppingPoint.ROOT_CAUSE),
            (None, None, AutofixStoppingPoint.ROOT_CAUSE),
            # User preference is None - return fixability suggestion
            (AutofixStoppingPoint.OPEN_PR, None, AutofixStoppingPoint.OPEN_PR),
            (AutofixStoppingPoint.CODE_CHANGES, None, AutofixStoppingPoint.CODE_CHANGES),
            (AutofixStoppingPoint.SOLUTION, None, AutofixStoppingPoint.SOLUTION),
            (AutofixStoppingPoint.ROOT_CAUSE, None, AutofixStoppingPoint.ROOT_CAUSE),
            # User preference limits automation (user is more conservative)
            (
                AutofixStoppingPoint.OPEN_PR,
                "code_changes",
                AutofixStoppingPoint.CODE_CHANGES,
            ),
            (AutofixStoppingPoint.OPEN_PR, "solution", AutofixStoppingPoint.SOLUTION),
            (AutofixStoppingPoint.OPEN_PR, "root_cause", AutofixStoppingPoint.ROOT_CAUSE),
            (AutofixStoppingPoint.CODE_CHANGES, "solution", AutofixStoppingPoint.SOLUTION),
            (
                AutofixStoppingPoint.CODE_CHANGES,
                "root_cause",
                AutofixStoppingPoint.ROOT_CAUSE,
            ),
            (AutofixStoppingPoint.SOLUTION, "root_cause", AutofixStoppingPoint.ROOT_CAUSE),
            # Fixability is more conservative (fixability limits automation)
            (AutofixStoppingPoint.SOLUTION, "open_pr", AutofixStoppingPoint.SOLUTION),
            (
                AutofixStoppingPoint.SOLUTION,
                "code_changes",
                AutofixStoppingPoint.SOLUTION,
            ),
            (AutofixStoppingPoint.ROOT_CAUSE, "open_pr", AutofixStoppingPoint.ROOT_CAUSE),
            (
                AutofixStoppingPoint.ROOT_CAUSE,
                "code_changes",
                AutofixStoppingPoint.ROOT_CAUSE,
            ),
            (AutofixStoppingPoint.ROOT_CAUSE, "solution", AutofixStoppingPoint.ROOT_CAUSE),
            # Same level - return fixability
            (AutofixStoppingPoint.OPEN_PR, "open_pr", AutofixStoppingPoint.OPEN_PR),
            (
                AutofixStoppingPoint.CODE_CHANGES,
                "code_changes",
                AutofixStoppingPoint.CODE_CHANGES,
            ),
            (AutofixStoppingPoint.SOLUTION, "solution", AutofixStoppingPoint.SOLUTION),
            (
                AutofixStoppingPoint.ROOT_CAUSE,
                "root_cause",
                AutofixStoppingPoint.ROOT_CAUSE,
            ),
        ],
    )
    def test_upper_bound_combinations(
        self,
        fixability: AutofixStoppingPoint | None,
        user_pref: str | None,
        expected: AutofixStoppingPoint,
    ) -> None:
        result = _apply_user_preference_upper_bound(fixability, user_pref)
        assert result == expected


@override_settings(SENTRY_SELF_HOSTED=False)
@patch("sentry.seer.autofix.issue_summary.is_seer_seat_or_token_billed_enabled", return_value=True)
class TestRunAutomationWithUpperBound(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group()
        event_data = load_data("python")
        self.event = self.store_event(data=event_data, project_id=self.project.id)

    @patch("sentry.seer.autofix.issue_summary._trigger_autofix_task.delay")
    @patch(
        "sentry.seer.autofix.issue_summary.is_seer_autotriggered_autofix_rate_limited_and_increment",
        return_value=False,
    )
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    def test_user_preference_limits_high_fixability(
        self,
        mock_gen: MagicMock,
        mock_budget: MagicMock,
        mock_rate: MagicMock,
        mock_trigger: MagicMock,
        mock_seat_based_tier: MagicMock,
    ) -> None:
        """High fixability (OPEN_PR) limited by user preference (SOLUTION)"""
        self.project.update_option("sentry:autofix_automation_tuning", "always")
        self.project.update_option("sentry:seer_automated_run_stopping_point", "solution")
        mock_gen.return_value = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="h",
            whats_wrong="w",
            trace="t",
            possible_cause="c",
            scores=SummarizeIssueScores(fixability_score=0.80),  # High = OPEN_PR
        )

        run_automation(self.group, self.user, self.event, SeerAutomationSource.POST_PROCESS)

        mock_trigger.assert_called_once()
        # Should be limited to SOLUTION by user preference
        assert mock_trigger.call_args[1]["stopping_point"] == AutofixStoppingPoint.SOLUTION

    @patch("sentry.seer.autofix.issue_summary._trigger_autofix_task.delay")
    @patch(
        "sentry.seer.autofix.issue_summary.is_seer_autotriggered_autofix_rate_limited_and_increment",
        return_value=False,
    )
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    def test_fixability_limits_permissive_user_preference(
        self,
        mock_gen: MagicMock,
        mock_budget: MagicMock,
        mock_rate: MagicMock,
        mock_trigger: MagicMock,
        mock_seat_based_tier: MagicMock,
    ) -> None:
        """Medium fixability (ROOT_CAUSE) used despite user allowing OPEN_PR"""
        self.project.update_option("sentry:autofix_automation_tuning", "always")
        self.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")
        mock_gen.return_value = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="h",
            whats_wrong="w",
            trace="t",
            possible_cause="c",
            scores=SummarizeIssueScores(fixability_score=0.50),  # Medium = ROOT_CAUSE
        )

        run_automation(self.group, self.user, self.event, SeerAutomationSource.POST_PROCESS)

        mock_trigger.assert_called_once()
        # Should use ROOT_CAUSE from fixability, not OPEN_PR from user
        assert mock_trigger.call_args[1]["stopping_point"] == AutofixStoppingPoint.ROOT_CAUSE


@override_settings(SENTRY_SELF_HOSTED=False)
class TestGetAndUpdateGroupFixabilityScore(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group()

    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    def test_returns_existing_score_without_regenerating(self, mock_generate: MagicMock) -> None:
        """Test that existing fixability score is returned without calling Seer."""
        # Set an existing fixability score
        self.group.update(seer_fixability_score=0.75)

        result = get_and_update_group_fixability_score(self.group)

        assert result == 0.75
        # Seer should not be called when score exists
        mock_generate.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    def test_generates_and_updates_score_when_missing(self, mock_generate: MagicMock) -> None:
        """Test that fixability score is generated and saved when missing."""
        mock_generate.return_value = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test",
            whats_wrong="Something",
            trace="Trace",
            possible_cause="Cause",
            scores=SummarizeIssueScores(fixability_score=0.85),
        )

        result = get_and_update_group_fixability_score(self.group)

        assert result == 0.85
        # Verify group was updated with the new score
        self.group.refresh_from_db()
        assert self.group.seer_fixability_score == 0.85
        mock_generate.assert_called_once()

    @patch("sentry.seer.autofix.issue_summary._generate_fixability_score")
    def test_force_generate_regenerates_existing_score(self, mock_generate: MagicMock) -> None:
        """Test that force_generate=True regenerates score even if one exists."""
        # Set an existing score
        self.group.update(seer_fixability_score=0.50)

        mock_generate.return_value = SummarizeIssueResponse(
            group_id=str(self.group.id),
            headline="Test",
            whats_wrong="Something",
            trace="Trace",
            possible_cause="Cause",
            scores=SummarizeIssueScores(fixability_score=0.90),
        )

        result = get_and_update_group_fixability_score(self.group, force_generate=True)

        assert result == 0.90
        # Verify the score was updated
        self.group.refresh_from_db()
        assert self.group.seer_fixability_score == 0.90
        mock_generate.assert_called_once()

    @patch("sentry.seer.autofix.issue_summary.make_signed_seer_api_request")
    def test_reads_summary_from_cache_and_passes_to_seer(self, mock_request: MagicMock) -> None:
        """Test that summary is read from cache and included in the API payload sent to Seer."""
        mock_response = Mock()
        mock_response.status = 200
        mock_response.data = orjson.dumps(
            {
                "group_id": str(self.group.id),
                "headline": "Test",
                "whats_wrong": "Something",
                "trace": "Trace",
                "possible_cause": "Cause",
                "scores": {"fixability_score": 0.80},
            }
        )
        mock_request.return_value = mock_response

        # Populate the cache with a summary (snake_case, as stored by _generate_summary)
        from sentry.seer.autofix.issue_summary import get_issue_summary_cache_key
        from sentry.utils.cache import cache

        cache.set(
            get_issue_summary_cache_key(self.group.id),
            {
                "headline": "Test Headline",
                "whats_wrong": "Test whats wrong",
                "trace": "Test trace",
                "possible_cause": "Test cause",
            },
        )

        result = get_and_update_group_fixability_score(self.group, force_generate=True)

        assert result == 0.80
        mock_request.assert_called_once()
        call_args = mock_request.call_args
        payload = orjson.loads(call_args.kwargs["body"])

        # Verify outer request fields match Seer's GetFixabilityScoreRequest
        assert payload["group_id"] == self.group.id
        assert "organization_slug" in payload
        assert "project_id" in payload

        # Verify summary structure matches Seer's SummarizeIssueResponse
        assert "summary" in payload
        summary_payload = payload["summary"]
        assert summary_payload["group_id"] == self.group.id
        assert summary_payload["headline"] == "Test Headline"
        assert summary_payload["whats_wrong"] == "Test whats wrong"
        assert summary_payload["trace"] == "Test trace"
        assert summary_payload["possible_cause"] == "Test cause"

    @patch("sentry.seer.autofix.issue_summary.make_signed_seer_api_request")
    def test_no_summary_in_cache_calls_seer_without_summary(self, mock_request: MagicMock) -> None:
        """Test that when cache is empty, fixability is called without summary (Seer DB fallback)."""
        mock_response = Mock()
        mock_response.status = 200
        mock_response.data = orjson.dumps(
            {
                "group_id": str(self.group.id),
                "headline": "Test",
                "whats_wrong": "Something",
                "trace": "Trace",
                "possible_cause": "Cause",
                "scores": {"fixability_score": 0.70},
            }
        )
        mock_request.return_value = mock_response

        result = get_and_update_group_fixability_score(self.group, force_generate=True)

        assert result == 0.70
        mock_request.assert_called_once()
        call_args = mock_request.call_args
        payload = orjson.loads(call_args.kwargs["body"])

        # Summary should NOT be in payload when cache is empty
        assert "summary" not in payload


@override_settings(SENTRY_SELF_HOSTED=False)
class TestIsGroupEligibleForAutomation(APITestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group()
        self.project.update_option("sentry:autofix_automation_tuning", "always")

    @patch("sentry.seer.autofix.issue_summary.is_seer_autotriggered_autofix_rate_limited")
    @patch("sentry.quotas.backend.check_seer_quota")
    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_returns_true_when_all_checks_pass(
        self, mock_fixability: MagicMock, mock_quota: MagicMock, mock_rate_limit: MagicMock
    ) -> None:
        mock_fixability.return_value = 0.80
        mock_quota.return_value = True
        mock_rate_limit.return_value = False
        self.group.times_seen = 10
        self.group.times_seen_pending = 0

        assert is_group_eligible_for_automation(self.group) is True

    @override_settings(SENTRY_SELF_HOSTED=True)
    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_returns_false_without_seer_access(self, mock_fixability: MagicMock) -> None:
        assert is_group_eligible_for_automation(self.group) is False

        mock_fixability.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_returns_false_when_live_autofix_run_exists(self, mock_fixability: MagicMock) -> None:
        run = self.create_seer_run(
            organization=self.organization,
            mirror_status="live",
            seer_run_state_id=1,
        )
        self.create_seer_agent_run(run, source="autofix", group=self.group)
        assert is_group_eligible_for_automation(self.group) is False

        mock_fixability.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_returns_false_when_live_single_run_exists(self, mock_fixability: MagicMock) -> None:
        run = self.create_seer_run(
            organization=self.organization,
            mirror_status="live",
            seer_run_state_id=1,
        )
        self.create_seer_agent_run(run, source="autofix_single_run", group=self.group)
        assert is_group_eligible_for_automation(self.group) is False

        mock_fixability.assert_not_called()

    @patch("sentry.seer.autofix.issue_summary.is_seer_autotriggered_autofix_rate_limited")
    @patch("sentry.quotas.backend.check_seer_quota")
    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_returns_true_when_only_failed_autofix_run_exists(
        self, mock_fixability: MagicMock, mock_quota: MagicMock, mock_rate_limit: MagicMock
    ) -> None:
        run = self.create_seer_run(
            organization=self.organization,
            mirror_status="failed",
            seer_run_state_id=2,
        )
        self.create_seer_agent_run(run, source="autofix", group=self.group)
        mock_fixability.return_value = 0.80
        mock_quota.return_value = True
        mock_rate_limit.return_value = False

        assert is_group_eligible_for_automation(self.group) is True

    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_returns_false_when_not_fixable(self, mock_fixability: MagicMock) -> None:
        mock_fixability.return_value = 0.20
        self.group.times_seen = 10
        self.group.times_seen_pending = 0
        # Set automation tuning to "never" to ensure fixability check triggers rejection
        self.project.update_option("sentry:autofix_automation_tuning", "never")

        assert is_group_eligible_for_automation(self.group) is False

    @patch("sentry.quotas.backend.check_seer_quota")
    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_returns_false_when_no_budget(
        self, mock_fixability: MagicMock, mock_quota: MagicMock
    ) -> None:
        mock_fixability.return_value = 0.80
        mock_quota.return_value = False
        self.group.times_seen = 10
        self.group.times_seen_pending = 0

        assert is_group_eligible_for_automation(self.group) is False

    @patch("sentry.seer.autofix.issue_summary.is_seer_autotriggered_autofix_rate_limited")
    @patch("sentry.quotas.backend.check_seer_quota")
    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_returns_false_when_rate_limited(
        self, mock_fixability: MagicMock, mock_quota: MagicMock, mock_rate_limit: MagicMock
    ) -> None:
        mock_fixability.return_value = 0.80
        mock_quota.return_value = True
        mock_rate_limit.return_value = True
        self.group.times_seen = 10
        self.group.times_seen_pending = 0

        assert is_group_eligible_for_automation(self.group) is False


@patch("sentry.seer.autofix.issue_summary.is_seer_seat_or_token_billed_enabled", return_value=True)
@override_settings(SENTRY_SELF_HOSTED=False)
class TestGetAutomationStoppingPoint(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.group = self.create_group()

    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_default_preference_limits_stopping_point(
        self, mock_fixability: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        """Unset preference falls back to the well-known default (code_changes)."""
        mock_fixability.return_value = 0.80

        assert get_automation_stopping_point(self.group) == AutofixStoppingPoint.CODE_CHANGES

    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_user_preference_limits_stopping_point(
        self, mock_fixability: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        mock_fixability.return_value = 0.80
        self.group.project.update_option("sentry:seer_automated_run_stopping_point", "solution")

        assert get_automation_stopping_point(self.group) == AutofixStoppingPoint.SOLUTION

    @patch("sentry.seer.autofix.issue_summary.get_and_update_group_fixability_score")
    def test_low_fixability_returns_root_cause(
        self, mock_fixability: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        mock_fixability.return_value = 0.50
        self.group.project.update_option("sentry:seer_automated_run_stopping_point", "open_pr")

        assert get_automation_stopping_point(self.group) == AutofixStoppingPoint.ROOT_CAUSE
