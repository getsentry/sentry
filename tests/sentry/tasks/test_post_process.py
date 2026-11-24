from __future__ import annotations

import abc
import time
import uuid
from datetime import datetime, timedelta
from hashlib import md5
from typing import Any, cast
from unittest import mock
from unittest.mock import ANY, MagicMock, Mock, PropertyMock, patch

import pytest
from django.db import connections, router
from django.db.utils import OperationalError
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from google.api_core.exceptions import ServiceUnavailable

from sentry import buffer, killswitches, nodestore
from sentry.analytics.events.first_flag_sent import FirstFlagSentEvent
from sentry.constants import ObjectStatus
from sentry.eventstream.types import EventStreamEventType
from sentry.feedback.lib.utils import FeedbackCreationSource
from sentry.integrations.models.data_forwarder import DataForwarder
from sentry.integrations.models.data_forwarder_project import DataForwarderProject
from sentry.integrations.models.integration import Integration
from sentry.integrations.source_code_management.commit_context import CommitInfo, FileBlameInfo
from sentry.integrations.types import DataForwarderProviderSlug
from sentry.issues.auto_source_code_config.utils.platform import get_supported_platforms
from sentry.issues.grouptype import (
    FeedbackGroup,
    GroupCategory,
    PerformanceNPlusOneGroupType,
    PerformanceP95EndpointRegressionGroupType,
)
from sentry.issues.ingest import save_issue_occurrence
from sentry.issues.issue_occurrence import IssueOccurrence
from sentry.issues.occurrence_consumer import EventLookupError
from sentry.issues.ownership.grammar import Matcher, Owner, Rule, dump_schema
from sentry.models.activity import Activity, ActivityIntegration
from sentry.models.commit import Commit
from sentry.models.environment import Environment
from sentry.models.eventattachment import EventAttachment, PendingEventAttachment
from sentry.models.group import GROUP_SUBSTATUS_TO_STATUS_MAP, Group, GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.models.groupowner import (
    ASSIGNEE_EXISTS_DURATION,
    ASSIGNEE_EXISTS_KEY,
    ISSUE_OWNERS_DEBOUNCE_KEY,
    GroupOwner,
    GroupOwnerType,
)
from sentry.models.groupsnooze import GroupSnooze
from sentry.models.organization import Organization
from sentry.models.projectownership import ProjectOwnership
from sentry.models.projectteam import ProjectTeam
from sentry.models.userreport import UserReport
from sentry.seer.autofix.utils import AGENTIC_TRIAGE_COHORT_OPTION, AgenticTriageCohort
from sentry.services import eventstore
from sentry.services.eventstore.models import Event, GroupEvent
from sentry.services.eventstore.processing import event_processing_store
from sentry.silo.base import SiloMode
from sentry.silo.safety import unguarded_write
from sentry.tasks import post_process as post_process_module
from sentry.tasks.merge import merge_groups
from sentry.tasks.post_process import (
    GENERIC_POST_PROCESS_PIPELINE,
    GROUP_CATEGORY_POST_PROCESS_PIPELINE,
    HIGHER_ISSUE_OWNERS_PER_PROJECT_PER_MIN_RATELIMIT,
    ISSUE_OWNERS_PER_PROJECT_PER_MIN_RATELIMIT,
    EventLinkProbe,
    PostProcessJob,
    _get_event_link_probe,
    _probe_event_links,
    feedback_filter_decorator,
    locks,
    post_process_group,
    process_siem_security_logging,
    run_post_process_job,
    set_siem_security_log_hook,
)
from sentry.testutils.cases import BaseTestCase, PerformanceIssueTestCase, SnubaTestCase, TestCase
from sentry.testutils.helpers import with_feature
from sentry.testutils.helpers.analytics import assert_last_analytics_event
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.helpers.redis import mock_redis_buffer
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba
from sentry.types.activity import ActivityType
from sentry.types.group import GroupSubStatus, PriorityLevel
from sentry.uptime.autodetect.ranking import get_organization_bucket_key
from sentry.uptime.utils import get_cluster
from sentry.users.services.user.service import user_service
from sentry.utils import json
from sentry.utils.cache import cache, cache_key_for_event
from sentry.utils.sdk_crashes.sdk_crash_detection_config import SdkName
from tests.sentry.issues.test_utils import OccurrenceTestMixin

pytestmark = [requires_snuba]

CONSOLIDATED_LINK_PROBE = {"post_process.consolidated-link-probe.rollout-rate": 1.0}
LINK_PROBE_TABLES = (
    "sentry_pendingeventattachment",
    "sentry_eventattachment",
    "sentry_userreport",
)


def link_probe_table_statements(queries: CaptureQueriesContext) -> list[str]:
    """The captured statements that touch a table the consolidated link probe reads."""
    return [
        query["sql"]
        for query in queries.captured_queries
        if any(table in query["sql"] for table in LINK_PROBE_TABLES)
    ]


def create_pending_attachment(project_id: int, event_id: str) -> PendingEventAttachment:
    return PendingEventAttachment.objects.create(
        project_id=project_id,
        event_id=event_id,
        type="event.attachment",
        name="hello.txt",
        content_type="text/plain",
        size=5,
        blob_path=":hello",
        date_expires=timezone.now() + timedelta(hours=1),
        date_expires_retention=timezone.now() + timedelta(days=30),
    )


def require_group(event: Event | GroupEvent) -> Group:
    assert event.group is not None
    return event.group


def require_occurrence(event: Event) -> IssueOccurrence:
    group_event = cast(GroupEvent, event)
    assert group_event.occurrence is not None
    return group_event.occurrence


class ProcessWorkflowsKwargsMatcher:
    """
    Matcher for process_workflows_event.apply_async kwargs.

    Usage:
        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(event=event, group=group),
            headers=ANY,
        )
    """

    def __init__(
        self,
        event: Event | None = None,
        group: Group | None = None,
        is_new: bool | None = None,
        is_regression: bool | None = None,
        is_new_group_environment: bool | None = None,
        has_reappeared: bool | None = None,
        has_escalated: bool | None = None,
    ):
        self.event = event
        self.group = group
        self.is_new = is_new
        self.is_regression = is_regression
        self.is_new_group_environment = is_new_group_environment
        self.has_reappeared = has_reappeared
        self.has_escalated = has_escalated

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, dict):
            return False

        # Match event_id
        if self.event is not None and other.get("event_id") != self.event.event_id:
            return False

        # Match group_id
        if self.group is not None and other.get("group_id") != self.group.id:
            return False

        # Match group_state fields
        group_state = other.get("group_state", {})
        if self.group is not None and group_state.get("id") != self.group.id:
            return False
        if self.is_new is not None and group_state.get("is_new") != self.is_new:
            return False
        if (
            self.is_regression is not None
            and group_state.get("is_regression") != self.is_regression
        ):
            return False
        if (
            self.is_new_group_environment is not None
            and group_state.get("is_new_group_environment") != self.is_new_group_environment
        ):
            return False

        # Match top-level flags
        if self.has_reappeared is not None and other.get("has_reappeared") != self.has_reappeared:
            return False
        if self.has_escalated is not None and other.get("has_escalated") != self.has_escalated:
            return False

        return True


class SiemSecurityLoggingTest(TestCase):
    def test_registered_in_error_pipeline(self) -> None:
        assert (
            process_siem_security_logging
            in GROUP_CATEGORY_POST_PROCESS_PIPELINE[GroupCategory.ERROR]
        )

    def test_noop(self) -> None:
        # Default hook is a no-op: the call must complete without touching the job.
        process_siem_security_logging({})

    def test_hook_swap_takes_effect(self) -> None:
        original = post_process_module._siem_security_log_hook
        calls = []
        try:
            set_siem_security_log_hook(lambda job: calls.append(job))
            process_siem_security_logging({})
        finally:
            set_siem_security_log_hook(original)

        assert calls == [{}]


class PipelineStepNamesTest(TestCase):
    def test_step_names_are_usable_as_killswitch_keys(self) -> None:
        # post_process.disable-pipeline-steps addresses steps by function name, and
        # so do the pipeline metric tags and span names. A decorator that forgets
        # functools.wraps would silently make its steps unaddressable.
        for pipeline in [
            *GROUP_CATEGORY_POST_PROCESS_PIPELINE.values(),
            GENERIC_POST_PROCESS_PIPELINE,
        ]:
            names = [step.__name__ for step in pipeline]
            assert "wrapper" not in names
            assert len(names) == len(set(names))


class EventLinkProbeTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        event = self.store_event(data={"message": "testing"}, project_id=self.project.id)
        self.group_event = event.for_group(require_group(event))
        self.other_event_id = "b" * 32

    def job(self, is_reprocessed: bool = False) -> PostProcessJob:
        return {"event": self.group_event, "is_reprocessed": is_reprocessed}

    def create_attachment(self, event_id: str, group_id: int | None) -> EventAttachment:
        return EventAttachment.objects.create(
            project_id=self.project.id,
            event_id=event_id,
            group_id=group_id,
            type="event.attachment",
            name="hello.txt",
            content_type="text/plain",
            size=5,
            blob_path=":hello",
        )

    def create_user_report(self, event_id: str, group_id: int | None) -> UserReport:
        return UserReport.objects.create(
            project_id=self.project.id,
            event_id=event_id,
            group_id=group_id,
            name="foo",
            email="bar@example.com",
            comments="It Broke!!!",
        )

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_finds_nothing_for_an_event_without_links(self) -> None:
        assert _get_event_link_probe(self.job()) == EventLinkProbe(
            has_pending_attachments=False,
            has_attachments_to_relink=False,
            has_user_reports_to_link=False,
        )

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_finds_pending_attachment(self) -> None:
        create_pending_attachment(self.project.id, self.group_event.event_id)

        assert _get_event_link_probe(self.job()) == EventLinkProbe(
            has_pending_attachments=True,
            has_attachments_to_relink=False,
            has_user_reports_to_link=False,
        )

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_finds_attachment_without_group(self) -> None:
        self.create_attachment(self.group_event.event_id, group_id=None)

        assert _get_event_link_probe(self.job()) == EventLinkProbe(
            has_pending_attachments=False,
            has_attachments_to_relink=True,
            has_user_reports_to_link=False,
        )

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_finds_attachment_in_a_different_group(self) -> None:
        other_group = self.create_group(project=self.project)
        self.create_attachment(self.group_event.event_id, group_id=other_group.id)

        assert _get_event_link_probe(self.job()) == EventLinkProbe(
            has_pending_attachments=False,
            has_attachments_to_relink=True,
            has_user_reports_to_link=False,
        )

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_finds_user_report_without_group(self) -> None:
        self.create_user_report(self.group_event.event_id, group_id=None)

        assert _get_event_link_probe(self.job()) == EventLinkProbe(
            has_pending_attachments=False,
            has_attachments_to_relink=False,
            has_user_reports_to_link=True,
        )

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_ignores_rows_that_are_already_linked(self) -> None:
        self.create_attachment(self.group_event.event_id, group_id=self.group_event.group_id)
        self.create_user_report(self.group_event.event_id, group_id=self.group_event.group_id)

        assert _get_event_link_probe(self.job()) == EventLinkProbe(
            has_pending_attachments=False,
            has_attachments_to_relink=False,
            has_user_reports_to_link=False,
        )

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_ignores_rows_of_other_events(self) -> None:
        create_pending_attachment(self.project.id, self.other_event_id)
        self.create_attachment(self.other_event_id, group_id=None)
        self.create_user_report(self.other_event_id, group_id=None)

        assert _get_event_link_probe(self.job()) == EventLinkProbe(
            has_pending_attachments=False,
            has_attachments_to_relink=False,
            has_user_reports_to_link=False,
        )

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_reads_all_three_tables_in_one_statement(self) -> None:
        with CaptureQueriesContext(connections[router.db_for_read(EventAttachment)]) as queries:
            _get_event_link_probe(self.job())

        (statement,) = link_probe_table_statements(queries)
        assert all(table in statement for table in LINK_PROBE_TABLES)

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_result_is_shared_through_the_job(self) -> None:
        job = self.job()
        first = _get_event_link_probe(job)

        with CaptureQueriesContext(connections[router.db_for_read(EventAttachment)]) as queries:
            second = _get_event_link_probe(job)

        assert first is not None
        assert second is first
        assert link_probe_table_statements(queries) == []

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_failed_probe_is_not_stored(self) -> None:
        job = self.job()
        found = EventLinkProbe(
            has_pending_attachments=False,
            has_attachments_to_relink=False,
            has_user_reports_to_link=True,
        )

        with patch(
            "sentry.tasks.post_process._probe_event_links",
            side_effect=[OperationalError("nope"), found],
        ):
            with pytest.raises(OperationalError):
                _get_event_link_probe(job)
            assert "event_link_probe" not in job

            assert _get_event_link_probe(job) is found

    def test_event_is_not_probed_while_the_rollout_is_off(self) -> None:
        job = self.job()

        with CaptureQueriesContext(connections[router.db_for_read(EventAttachment)]) as queries:
            assert _get_event_link_probe(job) is None

        assert job["event_link_probe"] is None
        assert link_probe_table_statements(queries) == []

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_reprocessed_event_is_not_probed(self) -> None:
        with CaptureQueriesContext(connections[router.db_for_read(EventAttachment)]) as queries:
            assert _get_event_link_probe(self.job(is_reprocessed=True)) is None

        assert link_probe_table_statements(queries) == []

    def test_tables_in_different_databases_are_not_probed(self) -> None:
        with (
            CaptureQueriesContext(connections[router.db_for_read(EventAttachment)]) as queries,
            patch(
                "sentry.tasks.post_process.router.db_for_read",
                side_effect=lambda model, **hints: model._meta.db_table,
            ),
        ):
            assert _probe_event_links(self.group_event) is None

        assert link_probe_table_statements(queries) == []


class BasePostProcessGroupMixin(BaseTestCase, metaclass=abc.ABCMeta):
    @abc.abstractmethod
    def create_event(
        self, data: dict[str, object], project_id: int, assert_no_errors: bool = True
    ) -> Event:
        pass

    @abc.abstractmethod
    def call_post_process_group(
        self, is_new: bool, is_regression: bool, is_new_group_environment: bool, event: Event
    ) -> None:
        pass


class CorePostProcessGroupTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    @patch("sentry.sentry_apps.tasks.service_hooks.process_service_hook")
    @patch("sentry.sentry_apps.tasks.sentry_apps.process_resource_change_bound.delay")
    @patch("sentry.signals.event_processed.send_robust")
    def test_issueless(
        self,
        mock_signal: MagicMock,
        mock_process_resource_change_bound: MagicMock,
        mock_process_service_hook: MagicMock,
        mock_process_workflows_event: MagicMock,
    ) -> None:
        min_ago = before_now(minutes=1).isoformat()
        event = self.store_event(
            data={
                "type": "transaction",
                "timestamp": min_ago,
                "start_timestamp": min_ago,
                "contexts": {"trace": {"trace_id": "b" * 32, "span_id": "c" * 16, "op": ""}},
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        assert mock_process_workflows_event.apply_async.call_count == 0
        assert mock_process_service_hook.call_count == 0
        assert mock_process_resource_change_bound.call_count == 0

        # transaction events do not call event.processed
        assert mock_signal.call_count == 0


class DeriveCodeMappingsProcessGroupTestMixin(BasePostProcessGroupMixin):
    def _create_event(
        self,
        data: dict[str, Any],
        project_id: int | None = None,
    ) -> Event:
        data.setdefault("platform", "javascript")
        return self.store_event(data=data, project_id=project_id or self.project.id)

    def _generate_node_data(self, filename: str) -> dict[str, Any]:
        return {
            "stacktrace": {"frames": [{"filename": f"src/{filename}.py", "in_app": True}]},
            "platform": "python",
        }

    def _call_post_process_group(self, event: Event) -> None:
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

    @patch("sentry.tasks.auto_source_code_config.auto_source_code_config")
    def test_derive_invalid_platform(self, mock_derive_code_mappings: MagicMock) -> None:
        event = self._create_event({"platform": "elixir"})
        self._call_post_process_group(event)

        assert mock_derive_code_mappings.delay.call_count == 0

    @patch("sentry.tasks.auto_source_code_config.auto_source_code_config")
    def test_derive_supported_languages(self, mock_derive_code_mappings: MagicMock) -> None:
        for platform in get_supported_platforms():
            event = self._create_event(self._generate_node_data("foo"))
            self._call_post_process_group(event)

            assert mock_derive_code_mappings.delay.call_count == 1

    @patch("sentry.tasks.auto_source_code_config.auto_source_code_config")
    def test_only_maps_a_given_project_once_per_hour(
        self, mock_derive_code_mappings: MagicMock
    ) -> None:
        dogs_project = self.create_project()
        maisey_event = self._create_event(self._generate_node_data("themaiseydog"), dogs_project.id)
        charlie_event = self._create_event(self._generate_node_data("charliebear"), dogs_project.id)
        cory_event = self._create_event(self._generate_node_data("thenudge"), dogs_project.id)
        bodhi_event = self._create_event(self._generate_node_data("escapeartist"), dogs_project.id)

        self._call_post_process_group(maisey_event)
        assert mock_derive_code_mappings.delay.call_count == 1

        # second event from project should bail (no increase in call count)
        self._call_post_process_group(charlie_event)
        assert mock_derive_code_mappings.delay.call_count == 1

        # advance the clock 59 minutes, and it should still bail
        with patch("time.time", return_value=time.time() + 60 * 59):
            self._call_post_process_group(cory_event)
            assert mock_derive_code_mappings.delay.call_count == 1

        # now advance the clock 61 minutes, and this time it should go through
        with patch("time.time", return_value=time.time() + 60 * 61):
            self._call_post_process_group(bodhi_event)
            assert mock_derive_code_mappings.delay.call_count == 2

    @patch("sentry.tasks.auto_source_code_config.auto_source_code_config")
    def test_only_maps_a_given_issue_once_per_day(
        self, mock_derive_code_mappings: MagicMock
    ) -> None:
        dogs_project = self.create_project()
        data = {
            "stacktrace": {"frames": [{"filename": "src/app/example.py", "in_app": True}]},
            "platform": "python",
        }
        maisey_event1 = self._create_event(data, dogs_project.id)
        maisey_event2 = self._create_event(data, dogs_project.id)
        maisey_event3 = self._create_event(data, dogs_project.id)
        maisey_event4 = self._create_event(data, dogs_project.id)
        # because of the fingerprint, the events should always end up in the same group,
        # but the rest of the test is bogus if they aren't, so let's be sure
        assert maisey_event1.group_id == maisey_event2.group_id
        assert maisey_event2.group_id == maisey_event3.group_id
        assert maisey_event3.group_id == maisey_event4.group_id

        self._call_post_process_group(maisey_event1)
        assert mock_derive_code_mappings.delay.call_count == 1

        # second event from group should bail (no increase in call count)
        self._call_post_process_group(maisey_event2)
        assert mock_derive_code_mappings.delay.call_count == 1

        # advance the clock 23 hours and 59 minutes, and it should still bail
        with patch("time.time", return_value=time.time() + (60 * 60 * 23) + (60 * 59)):
            self._call_post_process_group(maisey_event3)
            assert mock_derive_code_mappings.delay.call_count == 1

        # now advance the clock 24 hours and 1 minute, and this time it should go through
        with patch("time.time", return_value=time.time() + (60 * 60 * 24) + (60 * 1)):
            self._call_post_process_group(maisey_event4)
            assert mock_derive_code_mappings.delay.call_count == 2

    @patch("sentry.tasks.auto_source_code_config.auto_source_code_config")
    def test_skipping_an_issue_doesnt_mark_it_processed(
        self, mock_derive_code_mappings: MagicMock
    ) -> None:
        dogs_project = self.create_project()
        maisey_event = self._create_event(self._generate_node_data("themaiseydog"), dogs_project.id)
        charlie_event1 = self._create_event(
            self._generate_node_data("charliebear"), dogs_project.id
        )
        charlie_event2 = self._create_event(
            self._generate_node_data("charliebear"), dogs_project.id
        )
        # because of the fingerprint, the two Charlie events should always end up in the same group,
        # but the rest of the test is bogus if they aren't, so let's be sure
        assert charlie_event1.group_id == charlie_event2.group_id

        self._call_post_process_group(maisey_event)
        assert mock_derive_code_mappings.delay.call_count == 1

        # second event from project should bail (no increase in call count)
        self._call_post_process_group(charlie_event1)
        assert mock_derive_code_mappings.delay.call_count == 1

        # now advance the clock 61 minutes (so the project should clear the cache), and another
        # event from the Charlie group should go through
        with patch("time.time", return_value=time.time() + 60 * 61):
            self._call_post_process_group(charlie_event2)
            assert mock_derive_code_mappings.delay.call_count == 2


class WorkflowEngineTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    def test_workflow_engine(self, mock_process_workflows_event: MagicMock) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        assert mock_process_workflows_event.apply_async.call_count == 1

    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    def test_group_refresh(self, mock_process_workflows_event: MagicMock) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        group1 = require_group(event)
        group2 = self.create_group(project=self.project)

        assert event.group_id == group1.id
        assert event.group == group1

        with self.tasks():
            merge_groups([group1.id], group2.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        # Ensure that rule processing sees the merged group.
        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(
                event=event,
                group=group2,
                has_reappeared=False,
                has_escalated=False,
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
            ),
            headers=ANY,
        )


class ResourceChangeBoundsTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.sentry_apps.tasks.sentry_apps.process_resource_change_bound.delay")
    def test_processes_resource_change_task_on_new_group(self, delay: MagicMock) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        delay.assert_called_once_with(action="created", sender="Group", instance_id=str(group.id))

    @with_feature("organizations:integrations-event-hooks")
    @patch("sentry.sentry_apps.tasks.sentry_apps.process_resource_change_bound.delay")
    def test_processes_resource_change_task_on_error_events(self, delay: MagicMock) -> None:
        event = self.create_event(
            data={
                "message": "Foo bar",
                "exception": {"type": "Foo", "value": "oh no"},
                "level": "error",
                "timestamp": timezone.now().isoformat(),
            },
            project_id=self.project.id,
            assert_no_errors=False,
        )

        self.create_service_hook(
            project=self.project,
            organization=self.project.organization,
            actor=self.user,
            events=["error.created"],
        )

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        delay.assert_called_once_with(
            action="created",
            sender="Error",
            instance_id=event.event_id,
            group_id=event.group_id,
            project_id=self.project.id,
        )

    @with_feature("organizations:integrations-event-hooks")
    @patch("sentry.sentry_apps.tasks.sentry_apps.process_resource_change_bound.delay")
    def test_processes_resource_change_task_not_called_for_non_errors(
        self, delay: MagicMock
    ) -> None:
        event = self.create_event(
            data={
                "message": "Foo bar",
                "level": "info",
                "timestamp": timezone.now().isoformat(),
            },
            project_id=self.project.id,
            assert_no_errors=False,
        )

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assert not delay.called

    @patch("sentry.sentry_apps.tasks.sentry_apps.process_resource_change_bound.delay")
    def test_processes_resource_change_task_not_called_without_feature_flag(
        self, delay: MagicMock
    ) -> None:
        event = self.create_event(
            data={
                "message": "Foo bar",
                "level": "info",
                "timestamp": timezone.now().isoformat(),
            },
            project_id=self.project.id,
            assert_no_errors=False,
        )

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assert not delay.called

    @with_feature("organizations:integrations-event-hooks")
    @patch("sentry.sentry_apps.tasks.sentry_apps.process_resource_change_bound.delay")
    def test_processes_resource_change_task_not_called_without_error_created(
        self, delay: MagicMock
    ) -> None:
        event = self.create_event(
            data={
                "message": "Foo bar",
                "level": "error",
                "exception": {"type": "Foo", "value": "oh no"},
                "timestamp": timezone.now().isoformat(),
            },
            project_id=self.project.id,
            assert_no_errors=False,
        )
        self.create_service_hook(
            project=self.project, organization=self.project.organization, actor=self.user, events=[]
        )

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assert not delay.called


class MaliciousIssueDetectionTestMixin(BasePostProcessGroupMixin):
    def test_malicious_issue_detection_calls_registered_processor(self) -> None:
        from sentry.tasks.post_process import (
            _noop_malicious_issue_detection_hook,
            set_malicious_issue_detection_hook,
        )

        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        calls = []

        def hook(job: Any) -> bool:
            calls.append(
                (job["event"].event_id, job["group_state"]["is_new"], job["is_reprocessed"])
            )
            return False

        set_malicious_issue_detection_hook(hook)
        try:
            self.call_post_process_group(
                is_new=False,
                is_regression=False,
                is_new_group_environment=False,
                event=event,
            )
        finally:
            set_malicious_issue_detection_hook(_noop_malicious_issue_detection_hook)

        assert calls == [(event.event_id, False, False)]
        require_group(event).refresh_from_db()
        assert require_group(event).status == GroupStatus.UNRESOLVED

    def test_malicious_issue_detection_halts_when_processor_returns_true(self) -> None:
        from sentry.tasks.post_process import (
            _noop_malicious_issue_detection_hook,
            set_malicious_issue_detection_hook,
        )

        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        def hook(job: Any) -> bool:
            return True

        set_malicious_issue_detection_hook(hook)
        try:
            with (
                patch(
                    "sentry.sentry_apps.tasks.sentry_apps.process_resource_change_bound.delay"
                ) as mock_resource_change,
                patch(
                    "sentry.workflow_engine.tasks.workflows.process_workflows_event"
                ) as mock_process_workflows_event,
            ):
                self.call_post_process_group(
                    is_new=True,
                    is_regression=False,
                    is_new_group_environment=True,
                    event=event,
                )
        finally:
            set_malicious_issue_detection_hook(_noop_malicious_issue_detection_hook)

        mock_resource_change.assert_not_called()
        mock_process_workflows_event.apply_async.assert_not_called()


class RegressionTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    def test_issue_regression(self, mock_process_workflows_event: MagicMock) -> None:
        new_event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        group = require_group(new_event)
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.NEW

        self.call_post_process_group(
            is_new=True,
            is_regression=True,
            is_new_group_environment=False,
            event=new_event,
        )
        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.NEW

        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(
                event=new_event,
                group=group,
                has_reappeared=False,
                has_escalated=False,
                is_new=True,
                is_regression=True,
                is_new_group_environment=False,
            ),
            headers=ANY,
        )

        # resolve the new issue so regression actually happens
        group.status = GroupStatus.RESOLVED
        group.substatus = None
        assert group.active_at is not None
        group.active_at = group.active_at - timedelta(minutes=1)
        group.save(update_fields=["status", "substatus", "active_at"])

        # trigger a transition from resolved to regressed by firing an event that groups to that issue
        regressed_event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        assert regressed_event.group == require_group(new_event)

        group = require_group(regressed_event)
        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.REGRESSED
        self.call_post_process_group(
            is_new=False,
            is_regression=True,
            is_new_group_environment=False,
            event=regressed_event,
        )

        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(
                event=regressed_event,
                group=group,
                has_reappeared=False,
                has_escalated=False,
                is_new=False,
                is_regression=True,
                is_new_group_environment=False,
            ),
            headers=ANY,
        )

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.REGRESSED


class AssignmentTestMixin(BasePostProcessGroupMixin):
    def make_ownership(self, extra_rules: list[Rule] | None = None) -> None:
        self.user_2 = self.create_user()
        self.create_team_membership(team=self.team, user=self.user_2)
        rules = [
            Rule(Matcher("path", "src/app/*"), [Owner("team", self.team.name)]),
            Rule(Matcher("path", "src/*"), [Owner("user", self.user.email)]),
            Rule(Matcher("path", "tests/*"), [Owner("user", self.user_2.email)]),
        ]

        if extra_rules:
            rules.extend(extra_rules)

        self.prj_ownership = ProjectOwnership.objects.create(
            project_id=self.project.id,
            schema=dump_schema(rules),
            fallthrough=True,
            auto_assignment=True,
        )

    def test_owner_assignment_order_precedence(self) -> None:
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id == self.user.id
        assert assignee.team is None

        owners = list(GroupOwner.objects.filter(group=require_group(event)))
        assert len(owners) == 2
        assert {(self.user.id, None), (None, self.team.id)} == {
            (o.user_id, o.team_id) for o in owners
        }
        activity = Activity.objects.get(group=require_group(event))
        assert activity.data == {
            "assignee": str(self.user.id),
            "assigneeEmail": self.user.email,
            "assigneeName": self.user.name,
            "assigneeType": "user",
            "integration": ActivityIntegration.PROJECT_OWNERSHIP.value,
            "rule": str(Rule(Matcher("path", "src/*"), [Owner("user", self.user.email)])),
        }

    def test_owner_assignment_extra_groups(self) -> None:
        extra_user = self.create_user()
        self.create_team_membership(self.team, user=extra_user)
        self.make_ownership(
            [Rule(Matcher("path", "src/app/things/in/*"), [Owner("user", extra_user.email)])],
        )
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/things/in/a/path/example2.py"}]},
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id == extra_user.id
        assert assignee.team is None

        owners = list(GroupOwner.objects.filter(group=require_group(event)))
        assert len(owners) == 2
        assert {(extra_user.id, None), (self.user.id, None)} == {
            (o.user_id, cast(int | None, o.team_id)) for o in owners
        }

    def test_owner_assignment_existing_owners(self) -> None:
        extra_team = self.create_team()
        ProjectTeam.objects.create(team=extra_team, project=self.project)

        self.make_ownership(
            [Rule(Matcher("path", "src/app/things/in/*"), [Owner("team", extra_team.slug)])],
        )
        GroupOwner.objects.create(
            group=self.group,
            project=self.project,
            organization=self.organization,
            user_id=self.user.id,
            type=GroupOwnerType.OWNERSHIP_RULE.value,
        )
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/things/in/a/path/example2.py"}]},
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id is None
        assert assignee.team == extra_team

        owners = list(GroupOwner.objects.filter(group=require_group(event)))
        assert {(None, extra_team.id), (self.user.id, None)} == {
            (o.user_id, o.team_id) for o in owners
        }

    def test_owner_assignment_existing_assignee_preserved(self) -> None:
        """
        Tests that if a group already has an assignee, post-processing won't reassign it
        even if ownership rules change in the interim.
        """
        other_team = self.create_team()
        ProjectTeam.objects.create(team=other_team, project=self.project)

        rules = [
            Rule(Matcher("path", "src/*"), [Owner("team", self.team.slug)]),
            Rule(Matcher("path", "src/app/*"), [Owner("team", other_team.slug)]),
        ]
        self.prj_ownership = ProjectOwnership.objects.create(
            project_id=self.project.id,
            schema=dump_schema(rules),
            fallthrough=True,
            auto_assignment=True,
        )

        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
            },
            project_id=self.project.id,
        )

        # No assignee should exist prior to post processing
        assert not require_group(event).assignee_set.exists()

        # First post-processing - should assign to other_team (last matching rule)
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.team == other_team

        new_rules = [
            Rule(Matcher("path", "src/app/*"), [Owner("team", other_team.slug)]),
            Rule(Matcher("path", "src/*"), [Owner("team", self.team.slug)]),
        ]
        self.prj_ownership.schema = dump_schema(new_rules)
        self.prj_ownership.save()

        # Run post-processing again - assignee should NOT change
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.team == other_team

        # If we had a completely new group, it would get assigned to self.team (new last matching rule)
        fresh_event = self.create_event(
            data={
                "message": "fresh event",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/fresh.py"}]},
            },
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=fresh_event,
        )

        fresh_assignee = require_group(fresh_event).assignee_set.first()
        assert fresh_assignee is not None
        assert fresh_assignee.team == self.team

    def test_owner_assignment_assign_user(self) -> None:
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id == self.user.id
        assert assignee.team is None

    def test_owner_assignment_ownership_no_matching_owners(self) -> None:
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assert not require_group(event).assignee_set.exists()

    def test_owner_assignment_existing_assignment(self) -> None:
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
            },
            project_id=self.project.id,
        )
        require_group(event).assignee_set.create(team=self.team, project=self.project)
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id is None
        assert assignee.team == self.team

    def test_only_first_assignment_works(self) -> None:
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
                "fingerprint": ["group1"],
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id == self.user.id
        assert assignee.team is None

        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "tests/src/app/test_example.py"}]},
                "fingerprint": ["group1"],
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        # Assignment shouldn't change.
        assert assignee.user_id == self.user.id
        assert assignee.team is None

    def test_owner_assignment_owner_is_gone(self) -> None:
        self.make_ownership()
        # Remove the team so the rule match will fail to resolve
        self.team.delete()

        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is None

    def test_suspect_committer_affect_cache_debouncing_issue_owners_calculations(self) -> None:
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/things/in/a/path/example2.py"}]},
            },
            project_id=self.project.id,
        )

        committer = GroupOwner(
            group=require_group(event),
            project=event.project,
            organization=event.project.organization,
            type=GroupOwnerType.SUSPECT_COMMIT.value,
        )
        committer.save()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
            },
            project_id=self.project.id,
        )
        require_group(event).assignee_set.create(team=self.team, project=self.project)
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id is None
        assert assignee.team == self.team

    def test_owner_assignment_when_owners_have_been_unassigned(self) -> None:
        """
        Test that ensures that if certain assignees get unassigned, and project rules are changed
        then the new group assignees should be re-calculated and re-assigned
        """
        # Create rules and check assignees
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py", "in_app": True}]},
            },
            project_id=self.project.id,
        )
        event_2 = self.create_event(
            data={
                "message": "Exception",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/integration.py", "in_app": True}]},
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event_2,
        )
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id == self.user.id

        user_3 = self.create_user()
        self.create_team_membership(self.team, user=user_3)

        # De-assign group assignees
        GroupAssignee.objects.deassign(require_group(event), self.user)
        assert require_group(event).assignee_set.first() is None

        # Change ProjectOwnership rules
        rules = [
            Rule(Matcher("path", "src/*"), [Owner("user", user_3.email)]),
        ]
        self.prj_ownership.schema = dump_schema(rules)
        self.prj_ownership.save()

        event = self.create_event(
            data={
                "logentry": event.data["logentry"],
                "platform": event.platform,
                "stacktrace": event.data["stacktrace"],
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        event_2 = self.create_event(
            data={
                "logentry": event_2.data["logentry"],
                "platform": event_2.platform,
                "stacktrace": event_2.data["stacktrace"],
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event_2,
        )

        # Group should be re-assigned to the new group owner
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id == user_3.id
        assert assignee.user_id is not None

        # De-assign group assignees
        GroupAssignee.objects.deassign(
            require_group(event), user_service.get_user(user_id=assignee.user_id)
        )
        assert require_group(event).assignee_set.first() is None

        user_4 = self.create_user()
        self.create_team_membership(self.team, user=user_4)
        self.prj_ownership.schema = dump_schema([])
        self.prj_ownership.save()

        code_owners_rule = Rule(
            Matcher("codeowners", "*.py"),
            [Owner("user", user_4.email)],
        )

        self.code_mapping = self.create_code_mapping(project=self.project)
        self.code_owners = self.create_codeowners(
            self.project,
            self.code_mapping,
            schema=dump_schema([code_owners_rule]),
        )

        event = self.create_event(
            data={
                "logentry": event.data["logentry"],
                "platform": event.platform,
                "stacktrace": event.data["stacktrace"],
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        event_2 = self.create_event(
            data={
                "logentry": event_2.data["logentry"],
                "platform": event_2.platform,
                "stacktrace": event_2.data["stacktrace"],
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event_2,
        )

        # Group should be re-assigned to the new group owner
        assignee = require_group(event).assignee_set.first()
        assert assignee is not None
        assert assignee.user_id == user_4.id

    def test_auto_assignment_when_owners_have_been_unassigned(self) -> None:
        """
        Test that ensures that if assignee gets unassigned and project rules are changed,
        then the new group assignees should be re-calculated and re-assigned
        """
        # Create rules and check assignees
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
            },
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assignee = (
            GroupOwner.objects.filter()
            .exclude(user_id__isnull=True, team_id__isnull=True)
            .order_by("type")[0]
        )
        assert assignee.user_id == self.user.id

        user_3 = self.create_user()
        self.create_team_membership(self.team, user=user_3)

        # Set assignee_exists cache (should be invalidated when ownership changes)
        cache.set(
            ASSIGNEE_EXISTS_KEY(require_group(event).id),
            (True, timezone.now().timestamp()),
            ASSIGNEE_EXISTS_DURATION,
        )
        # De-assign group assignees
        GroupAssignee.objects.deassign(require_group(event), self.user)
        assert require_group(event).assignee_set.first() is None

        # Change ProjectOwnership rules
        rules = [
            Rule(Matcher("path", "src/*"), [Owner("user", user_3.email)]),
        ]
        self.prj_ownership.schema = dump_schema(rules)
        self.prj_ownership.save()

        event = self.create_event(
            data={
                "logentry": event.data["logentry"],
                "platform": event.platform,
                "stacktrace": event.data["stacktrace"],
            },
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        # Mimic filter used in get_autoassigned_owner_cached to get the issue owner to be
        # auto-assigned
        assignee = (
            GroupOwner.objects.filter().exclude(user_id__isnull=True, team_id__isnull=True).get()
        )
        # Group should be re-assigned to the new group owner
        assert assignee.user_id == user_3.id

    def test_ensure_when_assignees_and_owners_are_cached_does_not_cause_unbound_errors(
        self,
    ) -> None:
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )

        cache.set(ASSIGNEE_EXISTS_KEY(require_group(event).id), (True, timezone.now().timestamp()))
        cache.set(ISSUE_OWNERS_DEBOUNCE_KEY(require_group(event).id), timezone.now().timestamp())

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

    def test_auto_assignment_when_owners_are_invalid(self) -> None:
        """
        Test that invalid group owners (that exist due to bugs) are deleted and not assigned
        when no valid issue owner exists
        """
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app/example.py"}]},
            },
            project_id=self.project.id,
        )
        # Hard code an invalid group owner
        invalid_codeowner = GroupOwner(
            group=require_group(event),
            project=event.project,
            organization=event.project.organization,
            type=GroupOwnerType.CODEOWNERS.value,
            context={"rule": "codeowners:/**/*.css " + self.user.email},
            user_id=self.user.id,
        )
        invalid_codeowner.save()

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assignee = require_group(event).assignee_set.first()
        assert assignee is None
        assert len(GroupOwner.objects.filter(group=require_group(event))) == 0

    @patch("sentry.utils.metrics.incr")
    def test_debounces_handle_owner_assignments(self, mock_incr: MagicMock) -> None:
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )
        debounce_time = cache.get(ISSUE_OWNERS_DEBOUNCE_KEY(require_group(event).id))
        assert debounce_time is None

        cache.set(ISSUE_OWNERS_DEBOUNCE_KEY(require_group(event).id), timezone.now().timestamp())

        # Should debounce because no ownership change occurred and the debounce cache is set
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        mock_incr.assert_any_call("sentry.tasks.post_process.handle_owner_assignment.debounce")

    @patch("sentry.utils.metrics.incr")
    def test_no_issue_owners_debounce_when_ownership_changes(self, mock_incr: MagicMock) -> None:
        self.make_ownership()
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )
        debounce_time = cache.get(ISSUE_OWNERS_DEBOUNCE_KEY(require_group(event).id))
        assert debounce_time is None

        cache.set(ISSUE_OWNERS_DEBOUNCE_KEY(require_group(event).id), timezone.now().timestamp())

        # Simulate ownership rules changing
        GroupOwner.set_project_ownership_version(self.project.id)

        # Should NOT debounce because ownership changed after debounce was set
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assert (
            mock.call("sentry.tasks.post_process.handle_owner_assignment.debounce")
            not in mock_incr.call_args_list
        )

    @patch("sentry.utils.metrics.incr")
    def test_debounces_assignee_existence_check(self, mock_incr: MagicMock) -> None:
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )
        GroupAssignee.objects.assign(require_group(event), self.user)

        assignee_cache_value = cache.get(ASSIGNEE_EXISTS_KEY(require_group(event).id))
        assert assignee_cache_value is None

        # First event: should check DB, find assignee exists, cache result with timestamp
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        assignee_cache_value = cache.get(ASSIGNEE_EXISTS_KEY(require_group(event).id))
        assert assignee_cache_value is not None
        assert isinstance(assignee_cache_value, tuple)
        cached_assignee_exists, cached_timestamp = assignee_cache_value
        assert cached_assignee_exists is True
        assert isinstance(cached_timestamp, float)

        # Should return early due to assignee existing
        mock_incr.assert_any_call(
            "sentry.task.post_process.handle_owner_assignment.assignee_exists"
        )

    @patch("sentry.utils.metrics.incr")
    def test_no_assignee_exists_debounce_when_ownership_changes(self, mock_incr: MagicMock) -> None:
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )
        GroupAssignee.objects.assign(require_group(event), self.user)

        old_timestamp = timezone.now().timestamp()
        cache.set(
            ASSIGNEE_EXISTS_KEY(require_group(event).id),
            (True, old_timestamp),
            ASSIGNEE_EXISTS_DURATION,
        )

        # Simulate ownership rules changing
        GroupOwner.set_project_ownership_version(self.project.id)

        mock_incr.reset_mock()

        # Process event: cache should be invalidated because ownership changed after cache timestamp
        # The code should re-query DB, find assignee exists, and return early
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        new_cache_value = cache.get(ASSIGNEE_EXISTS_KEY(require_group(event).id))
        assert new_cache_value is not None
        new_assignee_exists, new_timestamp = new_cache_value
        assert new_assignee_exists is True
        assert new_timestamp > old_timestamp

    @patch("sentry.utils.metrics.incr")
    def test_debounces_assignee_existence_check_when_ownership_older(
        self, mock_incr: MagicMock
    ) -> None:
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )
        GroupAssignee.objects.assign(require_group(event), self.user)

        # Ownership changed in the past (before cache is set)
        GroupOwner.set_project_ownership_version(self.project.id)

        cache.set(
            ASSIGNEE_EXISTS_KEY(require_group(event).id),
            (True, timezone.now().timestamp()),
            ASSIGNEE_EXISTS_DURATION,
        )

        mock_incr.reset_mock()

        # Process event: cache should be valid because ownership change is older than cache timestamp
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        mock_incr.assert_any_call(
            "sentry.task.post_process.handle_owner_assignment.assignee_exists"
        )

    @patch("sentry.utils.metrics.incr")
    def test_caches_assignee_does_not_exist(self, mock_incr: MagicMock) -> None:
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )
        # No assignee for this group

        assignee_cache_value = cache.get(ASSIGNEE_EXISTS_KEY(require_group(event).id))
        assert assignee_cache_value is None

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        # Cache should store (False, timestamp)
        assignee_cache_value = cache.get(ASSIGNEE_EXISTS_KEY(require_group(event).id))
        assert assignee_cache_value is not None
        assert isinstance(assignee_cache_value, tuple)
        cached_assignee_exists, cached_timestamp = assignee_cache_value
        assert cached_assignee_exists is False
        assert isinstance(cached_timestamp, float)

        # Should NOT return early - proceeds to ownership evaluation
        assert (
            mock.call("sentry.task.post_process.handle_owner_assignment.assignee_exists")
            not in mock_incr.call_args_list
        )

    @freeze_time()
    @patch("sentry.utils.metrics.incr")
    def test_issue_owners_should_ratelimit(self, mock_incr: MagicMock) -> None:
        cache.set(
            f"issue_owner_assignment_ratelimiter:{self.project.id}",
            (
                set(range(1_000_000, 1_000_000 + ISSUE_OWNERS_PER_PROJECT_PER_MIN_RATELIMIT)),
                datetime.now(),
            ),
        )
        event = self.create_event(
            data={
                "message": "oh no",
                "platform": "python",
                "stacktrace": {"frames": [{"filename": "src/app.py"}]},
            },
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        mock_incr.assert_any_call("sentry.task.post_process.handle_owner_assignment.ratelimited")
        mock_incr.reset_mock()

        # Raise this organization's ratelimit
        with self.feature("organizations:increased-issue-owners-rate-limit"):
            # Create a new event to avoid debouncing
            event2 = self.create_event(
                data={
                    "message": "oh no again",
                    "platform": "python",
                    "stacktrace": {"frames": [{"filename": "src/app2.py"}]},
                },
                project_id=self.project.id,
            )
            self.call_post_process_group(
                is_new=False,
                is_regression=False,
                is_new_group_environment=False,
                event=event2,
            )
            with pytest.raises(AssertionError):
                mock_incr.assert_any_call(
                    "sentry.task.post_process.handle_owner_assignment.ratelimited"
                )
        mock_incr.reset_mock()
        cache.set(
            f"issue_owner_assignment_ratelimiter:{self.project.id}",
            (
                set(
                    range(
                        1_000_000,
                        1_000_000 + HIGHER_ISSUE_OWNERS_PER_PROJECT_PER_MIN_RATELIMIT,
                    )
                ),
                datetime.now(),
            ),
        )
        with self.feature("organizations:increased-issue-owners-rate-limit"):
            # Create a new event to avoid debouncing
            event3 = self.create_event(
                data={
                    "message": "oh no yet again",
                    "platform": "python",
                    "stacktrace": {"frames": [{"filename": "src/app3.py"}]},
                },
                project_id=self.project.id,
            )
            self.call_post_process_group(
                is_new=False,
                is_regression=False,
                is_new_group_environment=False,
                event=event3,
            )
            mock_incr.assert_any_call(
                "sentry.task.post_process.handle_owner_assignment.ratelimited"
            )


class ProcessCommitsTestMixin(BasePostProcessGroupMixin):
    github_blame_return_value = {
        "commitId": "asdfwreqr",
        "committedDate": (timezone.now() - timedelta(days=2)),
        "commitMessage": "placeholder commit message",
        "commitAuthorName": "",
        "commitAuthorEmail": "admin@localhost",
    }

    def setUp(self) -> None:
        self.created_event = self.create_event(
            data={
                "message": "Kaboom!",
                "platform": "python",
                "timestamp": before_now(seconds=10).isoformat(),
                "stacktrace": {
                    "frames": [
                        {
                            "function": "handle_set_commits",
                            "abs_path": "/usr/src/sentry/src/sentry/tasks.py",
                            "module": "sentry.tasks",
                            "in_app": False,
                            "lineno": 30,
                            "filename": "sentry/tasks.py",
                        },
                        {
                            "function": "set_commits",
                            "abs_path": "/usr/src/sentry/src/sentry/models/release.py",
                            "module": "sentry.models.release",
                            "in_app": True,
                            "lineno": 39,
                            "filename": "sentry/models/release.py",
                        },
                    ]
                },
                "fingerprint": ["put-me-in-the-control-group"],
            },
            project_id=self.project.id,
        )
        self.repo = self.create_repo(
            name="org/example", integration_id=self.integration.id, provider="integrations:github"
        )
        self.code_mapping = self.create_code_mapping(
            repo=self.repo, project=self.project, stack_root="sentry/", source_root="sentry/"
        )
        self.commit_author = self.create_commit_author(project=self.project, user=self.user)
        self.commit = self.create_commit(
            project=self.project,
            repo=self.repo,
            author=self.commit_author,
            key="asdfwreqr",
            message="placeholder commit message",
        )

        self.github_blame_all_files_return_value = [
            FileBlameInfo(
                code_mapping=self.code_mapping,
                lineno=39,
                path="sentry/models/release.py",
                ref="master",
                repo=self.repo,
                commit=CommitInfo(
                    commitId="asdfwreqr",
                    committedDate=(timezone.now() - timedelta(days=2)),
                    commitMessage="placeholder commit message",
                    commitAuthorName="",
                    commitAuthorEmail="admin@localhost",
                ),
            )
        ]

    @patch("sentry.tasks.groupowner.process_suspect_commits.delay")
    @patch("sentry.tasks.commit_context.process_commit_context.delay")
    def test_release_fallback_when_project_has_no_code_mapping(
        self,
        mock_process_commit_context: MagicMock,
        mock_process_suspect_commits: MagicMock,
    ) -> None:
        other_project = self.create_project(organization=self.organization)
        other_event = self.create_event(
            data={
                "message": "Kaboom!",
                "platform": "python",
                "stacktrace": {
                    "frames": [
                        {
                            "filename": "sentry/models/release.py",
                            "in_app": True,
                            "lineno": 39,
                        }
                    ]
                },
            },
            project_id=other_project.id,
        )

        # Blame uses the integration on the mapping, not the repository.
        self.repo.update(integration_id=None)
        with patch(
            "sentry.integrations.services.integration.integration_service.get_integrations",
            return_value=[Mock(id=self.integration.id)],
        ) as mock_get_integrations:
            assert post_process_module._project_has_usable_code_mapping(self.project)
            assert not post_process_module._project_has_usable_code_mapping(other_project)

        # Projects share the organization-level integration lookup.
        mock_get_integrations.assert_called_once()

        with self.tasks():
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=other_event,
            )

        mock_process_commit_context.assert_not_called()
        mock_process_suspect_commits.assert_called_once()

    @patch("sentry.tasks.groupowner.process_suspect_commits.delay")
    @patch("sentry.tasks.commit_context.process_commit_context.delay")
    def test_release_fallback_when_code_mapping_integration_is_inactive(
        self,
        mock_process_commit_context: MagicMock,
        mock_process_suspect_commits: MagicMock,
    ) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert self.organization_integration is not None
            self.organization_integration.update(status=ObjectStatus.DISABLED)

        with self.tasks():
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=self.created_event,
            )

        mock_process_commit_context.assert_not_called()
        mock_process_suspect_commits.assert_called_once()

    @patch(
        "sentry.integrations.github_enterprise.integration.GitHubEnterpriseIntegration.get_commit_context_all_frames",
    )
    def test_github_enterprise(self, mock_get_commit_context: MagicMock) -> None:
        mock_get_commit_context.return_value = self.github_blame_all_files_return_value
        with assume_test_silo_mode(SiloMode.CONTROL):
            with unguarded_write(using=router.db_for_write(Integration)):
                Integration.objects.all().delete()
            integration = self.create_provider_integration(
                external_id="35.232.149.196:12345",
                provider="github_enterprise",
                metadata={
                    "domain_name": "35.232.149.196/baxterthehacker",
                    "installation_id": "12345",
                    "installation": {"id": "2", "private_key": "private_key", "verify_ssl": True},
                },
            )
            organization_integration = integration.add_organization(self.organization)
        assert organization_integration is not None

        self.repo.update(integration_id=integration.id, provider="integrations:github_enterprise")
        self.code_mapping.update(
            integration_id=integration.id,
            organization_integration_id=organization_integration.id,
        )

        with self.tasks():
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=self.created_event,
            )
        assert GroupOwner.objects.get(
            group=self.created_event.group,
            project=self.created_event.project,
            organization=self.created_event.project.organization,
            type=GroupOwnerType.SUSPECT_COMMIT.value,
        )

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_commit_context_all_frames")
    def test_skip_when_not_is_new(self, mock_get_commit_context: MagicMock) -> None:
        """
        Tests that we do not process commit context if the group isn't new.
        """
        with self.tasks():
            self.call_post_process_group(
                is_new=False,
                is_regression=False,
                is_new_group_environment=True,
                event=self.created_event,
            )
        assert not mock_get_commit_context.called
        assert not GroupOwner.objects.filter(
            group=self.created_event.group,
            project=self.created_event.project,
            organization=self.created_event.project.organization,
            type=GroupOwnerType.SUSPECT_COMMIT.value,
        ).exists()

    @patch(
        "sentry.integrations.github.integration.GitHubIntegration.get_commit_context_all_frames",
    )
    def test_git_blame_when_is_new_without_stored_commits(
        self, mock_get_commit_context: MagicMock
    ) -> None:
        Commit.objects.filter(organization_id=self.organization.id).delete()
        cache.set(f"w-o:{self.organization.id}-h-c", False, 3600)
        mock_get_commit_context.return_value = self.github_blame_all_files_return_value

        with self.tasks():
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=self.created_event,
            )

        assert mock_get_commit_context.called
        assert Commit.objects.filter(key="asdfwreqr").exists()
        assert GroupOwner.objects.get(
            group=self.created_event.group,
            project=self.created_event.project,
            organization=self.created_event.project.organization,
            type=GroupOwnerType.SUSPECT_COMMIT.value,
        )


class SnoozeTestSkipSnoozeMixin(BasePostProcessGroupMixin):
    @patch("sentry.signals.issue_unignored.send_robust")
    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    def test_invalidates_snooze_issue_platform(
        self, mock_process_workflows_event: MagicMock, mock_send_unignored_robust: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        group = require_group(event)
        should_detect_escalation = group.issue_type.should_detect_escalation()

        # Check for has_reappeared=False if is_new=True
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        Activity.objects.filter(group=group).delete()
        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(
                event=event,
                group=group,
                has_reappeared=False,
                has_escalated=False,
            ),
            headers=ANY,
        )

        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        group.status = GroupStatus.IGNORED
        group.substatus = GroupSubStatus.UNTIL_CONDITION_MET
        group.save(update_fields=["status", "substatus"])
        snooze = GroupSnooze.objects.create(group=group, until=timezone.now() - timedelta(hours=1))

        # Check for has_reappeared=True if is_new=False
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(
                event=event, group=require_group(event), has_reappeared=True, has_escalated=False
            ),
            headers=ANY,
        )

        if should_detect_escalation:
            assert not GroupSnooze.objects.filter(id=snooze.id).exists()
        else:
            assert GroupSnooze.objects.filter(id=snooze.id).exists()

        group.refresh_from_db()
        if should_detect_escalation:
            assert group.status == GroupStatus.UNRESOLVED
            assert group.substatus == GroupSubStatus.ONGOING
            assert Activity.objects.filter(
                group=group, project=group.project, type=ActivityType.SET_UNRESOLVED.value
            ).exists()
            assert mock_send_unignored_robust.called
        else:
            assert group.status == GroupStatus.IGNORED
            assert group.substatus == GroupSubStatus.UNTIL_CONDITION_MET
            assert not Activity.objects.filter(
                group=group, project=group.project, type=ActivityType.SET_ESCALATING.value
            ).exists()
            assert not mock_send_unignored_robust.called


class SnoozeTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.signals.issue_unignored.send_robust")
    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    def test_invalidates_snooze(
        self, mock_process_workflows_event: MagicMock, mock_send_unignored_robust: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        group = require_group(event)

        # Check for has_reappeared=False if is_new=True
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        Activity.objects.filter(group=group).delete()

        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(
                event=event,
                group=group,
                has_reappeared=False,
                has_escalated=False,
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
            ),
            headers=ANY,
        )

        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        group.status = GroupStatus.IGNORED
        group.substatus = GroupSubStatus.UNTIL_CONDITION_MET
        group.save(update_fields=["status", "substatus"])
        snooze = GroupSnooze.objects.create(group=group, until=timezone.now() - timedelta(hours=1))

        # Check for has_reappeared=True if is_new=False
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(
                event=event,
                group=group,
                has_reappeared=True,
                has_escalated=False,
                is_new=False,
                is_regression=False,
                is_new_group_environment=True,
            ),
            headers=ANY,
        )
        assert not GroupSnooze.objects.filter(id=snooze.id).exists()

        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.ONGOING
        assert Activity.objects.filter(
            group=group, project=group.project, type=ActivityType.SET_UNRESOLVED.value
        ).exists()
        assert mock_send_unignored_robust.called

    @mock_redis_buffer()
    @override_settings(SENTRY_BUFFER="sentry.buffer.redis.RedisBuffer")
    @patch("sentry.signals.issue_unignored.send_robust")
    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    def test_invalidates_snooze_with_buffers(
        self, mock_process_workflows_event: MagicMock, send_robust: MagicMock
    ) -> None:
        with (
            mock.patch("sentry.buffer.backend.get", buffer.backend.get),
            mock.patch("sentry.buffer.backend.incr", buffer.backend.incr),
        ):
            event = self.create_event(
                data={"message": "testing", "fingerprint": ["group-1"]}, project_id=self.project.id
            )
            event_2 = self.create_event(
                data={"message": "testing", "fingerprint": ["group-1"]}, project_id=self.project.id
            )
            group = require_group(event)
            group.times_seen = 50
            group.status = GroupStatus.IGNORED
            group.substatus = GroupSubStatus.UNTIL_CONDITION_MET
            group.save(update_fields=["times_seen", "status", "substatus"])
            snooze = GroupSnooze.objects.create(group=group, count=100, state={"times_seen": 0})

            self.call_post_process_group(
                is_new=False,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
            assert GroupSnooze.objects.filter(id=snooze.id).exists()

            buffer.backend.incr(Group, {"times_seen": 60}, filters={"id": require_group(event).id})
            self.call_post_process_group(
                is_new=False,
                is_regression=False,
                is_new_group_environment=True,
                event=event_2,
            )
            assert not GroupSnooze.objects.filter(id=snooze.id).exists()

            mock_process_workflows_event.apply_async.assert_called_with(
                kwargs=ProcessWorkflowsKwargsMatcher(
                    event=event_2,
                    group=group,
                    has_reappeared=True,
                    has_escalated=True,
                    is_new=False,
                    is_regression=False,
                    is_new_group_environment=True,
                ),
                headers=ANY,
            )

            group.refresh_from_db()
            assert group.status == GroupStatus.UNRESOLVED
            assert group.substatus == GroupSubStatus.ESCALATING

    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    def test_maintains_valid_snooze(self, mock_process_workflows_event: MagicMock) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.NEW
        snooze = GroupSnooze.objects.create(group=group, until=timezone.now() + timedelta(hours=1))

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_process_workflows_event.apply_async.assert_called_with(
            kwargs=ProcessWorkflowsKwargsMatcher(
                event=event,
                group=group,
                has_reappeared=False,
                has_escalated=False,
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
            ),
            headers=ANY,
        )

        assert GroupSnooze.objects.filter(id=snooze.id).exists()
        group.refresh_from_db()
        assert group.status == GroupStatus.UNRESOLVED
        assert group.substatus == GroupSubStatus.NEW

    @patch("sentry.issues.escalating.escalating.is_escalating", return_value=(True, 0))
    def test_forecast_in_activity(self, mock_is_escalating: MagicMock) -> None:
        """
        Test that the forecast is added to the activity for escalating issues that were
        previously ignored until_escalating.
        """
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        group = require_group(event)
        group.update(
            first_seen=timezone.now() - timedelta(days=1),
            status=GroupStatus.IGNORED,
            substatus=GroupSubStatus.UNTIL_ESCALATING,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        assert Activity.objects.filter(
            group=group,
            project=group.project,
            type=ActivityType.SET_ESCALATING.value,
            data={"event_id": event.event_id, "forecast": 0},
        ).exists()

    @patch("sentry.issues.escalating.escalating.is_escalating")
    def test_skip_escalation_logic_for_new_groups(self, mock_is_escalating: MagicMock) -> None:
        """
        Test that we skip checking escalation in the process_snoozes job if the group is less than
        a day old.
        """
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        group = require_group(event)
        group.status = GroupStatus.IGNORED
        group.substatus = GroupSubStatus.UNTIL_ESCALATING
        group.update(first_seen=timezone.now() - timedelta(hours=1))
        group.save()
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_is_escalating.assert_not_called()


@patch("sentry.utils.sdk_crashes.sdk_crash_detection.sdk_crash_detection")
class SDKCrashMonitoringTestMixin(BasePostProcessGroupMixin):
    @with_feature("organizations:sdk-crash-detection")
    @override_options(
        {
            "issues.sdk_crash_detection.cocoa.project_id": 1234,
            "issues.sdk_crash_detection.cocoa.sample_rate": 1.0,
            "issues.sdk_crash_detection.react-native.project_id": 12345,
            "issues.sdk_crash_detection.react-native.sample_rate": 1.0,
            "issues.sdk_crash_detection.react-native.organization_allowlist": [1],
        }
    )
    def test_sdk_crash_monitoring_is_called(self, mock_sdk_crash_detection: MagicMock) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_sdk_crash_detection.detect_sdk_crash.assert_called_once()

        args = mock_sdk_crash_detection.detect_sdk_crash.call_args[-1]
        assert args["event"].project.id == event.project.id

        assert len(args["configs"]) == 2
        cocoa_config = args["configs"][0]
        assert cocoa_config.sdk_name == SdkName.Cocoa
        assert cocoa_config.project_id == 1234
        assert cocoa_config.sample_rate == 1.0
        assert cocoa_config.organization_allowlist == []

        react_native_config = args["configs"][1]
        assert react_native_config.sdk_name == SdkName.ReactNative
        assert react_native_config.project_id == 12345
        assert react_native_config.sample_rate == 1.0
        assert react_native_config.organization_allowlist == [1]

    @with_feature("organizations:sdk-crash-detection")
    @override_options(
        {
            "issues.sdk_crash_detection.cocoa.project_id": 1234,
            "issues.sdk_crash_detection.cocoa.sample_rate": 0.0,
        }
    )
    def test_sdk_crash_monitoring_not_called_without_sample_rate(
        self, mock_sdk_crash_detection: MagicMock
    ) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_sdk_crash_detection.detect_sdk_crash.assert_not_called()

    def test_sdk_crash_monitoring_is_not_called_with_disabled_feature(
        self, mock_sdk_crash_detection: MagicMock
    ) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_sdk_crash_detection.detect_sdk_crash.assert_not_called()

    @override_options(
        {
            "issues.sdk_crash_detection.cocoa.project_id": None,
        }
    )
    @with_feature("organizations:sdk-crash-detection")
    def test_sdk_crash_monitoring_is_not_called_without_project_id(
        self, mock_sdk_crash_detection: MagicMock
    ) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_sdk_crash_detection.detect_sdk_crash.assert_not_called()


@patch("sentry.processing_errors.eap.producer.produce_processing_errors_to_eap")
class ProcessingErrorsEAPTestMixin(BasePostProcessGroupMixin):
    def test_processing_errors_eap_called_with_errors(self, mock_produce: MagicMock) -> None:
        event = self.create_event(
            data={
                "message": "testing",
                "exception": {"values": [{"type": "Error", "value": "test"}]},
            },
            project_id=self.project.id,
            assert_no_errors=False,
        )
        # Ensure the event has processing errors
        event.data["errors"] = [{"type": "js_no_source", "symbolicator_type": "missing_sourcemap"}]
        event.data.save()

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_produce.assert_called_once()
        args = mock_produce.call_args[0]
        assert args[0].id == self.project.id
        assert args[2] == [{"type": "js_no_source", "symbolicator_type": "missing_sourcemap"}]

    def test_processing_errors_eap_not_called_without_errors(self, mock_produce: MagicMock) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_produce.assert_not_called()


@mock.patch("sentry.tasks.post_process.publish_replay_event")
@mock.patch("sentry.utils.metrics.incr")
class ReplayLinkageTestMixin(BasePostProcessGroupMixin):
    def test_replay_linkage(self, incr: MagicMock, publish_replay_event: MagicMock) -> None:
        replay_id = uuid.uuid4().hex
        event = self.create_event(
            data={"message": "testing", "contexts": {"replay": {"replay_id": replay_id}}},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        assert publish_replay_event.call_count == 1

        ret_value = json.loads(publish_replay_event.call_args[0][0])

        assert ret_value["type"] == "replay_event"
        assert ret_value["start_time"]
        assert ret_value["replay_id"] == replay_id
        assert ret_value["project_id"] == self.project.id
        assert ret_value["segment_id"] is None
        assert ret_value["retention_days"] == 90
        assert ret_value["payload"] == {
            "type": "event_link",
            "replay_id": replay_id,
            "error_id": event.event_id,
            "timestamp": int(event.datetime.timestamp()),
            "event_hash": str(uuid.UUID(md5((event.event_id).encode("utf-8")).hexdigest())),
        }

        incr.assert_any_call("post_process.process_replay_link.id_sampled")
        incr.assert_any_call("post_process.process_replay_link.id_exists")

    def test_replay_linkage_with_tag(
        self, incr: MagicMock, publish_replay_event: MagicMock
    ) -> None:
        replay_id = uuid.uuid4().hex
        event = self.create_event(
            data={"message": "testing", "tags": {"replayId": replay_id}},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        assert publish_replay_event.call_count == 1

        ret_value = json.loads(publish_replay_event.call_args[0][0])

        assert ret_value["type"] == "replay_event"
        assert ret_value["start_time"]
        assert ret_value["replay_id"] == replay_id
        assert ret_value["project_id"] == self.project.id
        assert ret_value["segment_id"] is None
        assert ret_value["retention_days"] == 90
        assert ret_value["payload"] == {
            "type": "event_link",
            "replay_id": replay_id,
            "error_id": event.event_id,
            "timestamp": int(event.datetime.timestamp()),
            "event_hash": str(uuid.UUID(md5((event.event_id).encode("utf-8")).hexdigest())),
        }

        incr.assert_any_call("post_process.process_replay_link.id_sampled")
        incr.assert_any_call("post_process.process_replay_link.id_exists")

    def test_replay_linkage_with_tag_pii_scrubbed(
        self, incr: MagicMock, publish_replay_event: MagicMock
    ) -> None:
        event = self.create_event(
            data={"message": "testing", "tags": {"replayId": "***"}},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        assert publish_replay_event.call_count == 0

    def test_no_replay(self, incr: MagicMock, publish_replay_event: MagicMock) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        assert publish_replay_event.call_count == 0
        incr.assert_any_call("post_process.process_replay_link.id_sampled")


class UserReportEventLinkTestMixin(BasePostProcessGroupMixin):
    def test_user_report_gets_environment(self) -> None:
        project = self.create_project()
        environment = Environment.objects.create(
            organization_id=project.organization_id, name="production"
        )
        environment.add_project(project)

        event_id = "a" * 32

        event = self.create_event(
            data={"environment": environment.name, "event_id": event_id},
            project_id=project.id,
        )
        UserReport.objects.create(
            project_id=project.id,
            event_id=event_id,
            name="foo",
            email="bar@example.com",
            comments="It Broke!!!",
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        assert UserReport.objects.get(event_id=event_id).environment_id == environment.id

    def test_user_report_gets_environment_with_new_link_features(self) -> None:
        project = self.create_project()
        environment = Environment.objects.create(
            organization_id=project.organization_id, name="production"
        )
        environment.add_project(project)

        event_id = "a" * 32
        event = self.store_event(
            data={"environment": environment.name, "event_id": event_id},
            project_id=project.id,
        )
        UserReport.objects.create(
            project_id=project.id,
            event_id=event_id,
            name="foo",
            email="bar@example.com",
            comments="It Broke!!!",
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        assert UserReport.objects.get(event_id=event_id).environment_id == environment.id

    @patch("sentry.feedback.usecases.ingest.create_feedback.produce_occurrence_to_kafka")
    def test_user_report_shims_to_feedback(
        self, mock_produce_occurrence_to_kafka: MagicMock
    ) -> None:
        project = self.create_project()
        environment = Environment.objects.create(
            organization_id=project.organization_id, name="production"
        )
        environment.add_project(project)

        event_id = "a" * 32

        UserReport.objects.create(
            project_id=project.id,
            event_id=event_id,
            name="Foo Bar",
            email="bar@example.com",
            comments="It Broke!!!",
        )

        event = self.store_event(
            data={"environment": environment.name, "event_id": event_id},
            project_id=project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        report1 = UserReport.objects.get(project_id=project.id, event_id=event.event_id)
        assert report1.group_id == event.group_id
        assert report1.environment_id == event.get_environment().id

        assert len(mock_produce_occurrence_to_kafka.mock_calls) == 1
        mock_event_data = mock_produce_occurrence_to_kafka.call_args_list[0][1]["event_data"]

        assert mock_event_data["contexts"]["feedback"]["contact_email"] == "bar@example.com"
        assert mock_event_data["contexts"]["feedback"]["message"] == "It Broke!!!"
        assert mock_event_data["contexts"]["feedback"]["name"] == "Foo Bar"
        assert mock_event_data["environment"] == environment.name
        assert mock_event_data["tags"]["environment"] == environment.name
        assert mock_event_data["tags"]["level"] == "error"
        assert mock_event_data["tags"]["user.email"] == "bar@example.com"

        assert mock_event_data["platform"] == "other"
        assert mock_event_data["contexts"]["feedback"]["associated_event_id"] == event.event_id
        assert mock_event_data["level"] == "error"

    @patch("sentry.feedback.usecases.ingest.create_feedback.produce_occurrence_to_kafka")
    def test_user_reports_no_shim_if_group_exists_on_report(
        self, mock_produce_occurrence_to_kafka: MagicMock
    ) -> None:
        project = self.create_project()
        environment = Environment.objects.create(
            organization_id=project.organization_id, name="production"
        )
        environment.add_project(project)

        event_id = "a" * 32

        UserReport.objects.create(
            project_id=project.id,
            event_id=event_id,
            name="Foo Bar",
            email="bar@example.com",
            comments="It Broke!!!",
            environment_id=environment.id,
        )

        event = self.store_event(
            data={"environment": environment.name, "event_id": event_id},
            project_id=project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        # since the environment already exists on this user report, we know that
        # the report and the event have already been linked, so no feedback shim should be produced
        report1 = UserReport.objects.get(project_id=project.id, event_id=event.event_id)
        assert report1.group_id == event.group_id
        assert report1.environment_id == event.get_environment().id
        assert len(mock_produce_occurrence_to_kafka.mock_calls) == 0

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_user_report_gets_environment_with_link_probe(self) -> None:
        self.test_user_report_gets_environment()

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_user_report_shims_to_feedback_with_link_probe(self) -> None:
        self.test_user_report_shims_to_feedback()

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_user_reports_no_shim_if_group_exists_on_report_with_link_probe(self) -> None:
        self.test_user_reports_no_shim_if_group_exists_on_report()

    @override_options(
        {
            **CONSOLIDATED_LINK_PROBE,
            "post_process.disable-pipeline-steps": [
                {"pipeline_step": "update_existing_attachments"}
            ],
        }
    )
    def test_user_report_is_linked_when_attachment_step_is_disabled_with_link_probe(
        self,
    ) -> None:
        """
        `update_existing_attachments` normally runs the probe that
        `link_event_to_user_report` reuses. With that step switched off, the user report
        step has to run the probe itself.
        """
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        report = UserReport.objects.create(
            project_id=self.project.id,
            event_id=event.event_id,
            name="foo",
            email="bar@example.com",
            comments="It Broke!!!",
        )

        self.call_post_process_group(
            is_new=True, is_regression=False, is_new_group_environment=True, event=event
        )

        report.refresh_from_db()
        assert report.group_id == event.group_id


class UpdateExistingAttachmentsTestMixin(BasePostProcessGroupMixin):
    def create_attachment(self, event_id: str, group_id: int | None) -> EventAttachment:
        return EventAttachment.objects.create(
            project_id=self.project.id,
            event_id=event_id,
            group_id=group_id,
            type="event.attachment",
            name="hello.txt",
            content_type="text/plain",
            size=5,
            blob_path=":hello",
        )

    def test_links_attachment_ingested_before_event(self) -> None:
        """
        An attachment sent to the standalone endpoint before its event is stored with a
        null `group_id`. Post-processing must link it to the group.

        This pins the NULL semantics of the `.exclude(group_id=...)` in
        `update_existing_attachments`: Django renders it as
        `NOT (group_id = %s AND group_id IS NOT NULL)`, which matches null rows. A bare
        `NOT (group_id = %s)` would silently skip them and leave the attachment unlinked.
        """
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        attachment = self.create_attachment(event.event_id, group_id=None)

        self.call_post_process_group(
            is_new=True, is_regression=False, is_new_group_environment=True, event=event
        )

        attachment.refresh_from_db()
        assert attachment.group_id == event.group_id

    def test_relinks_attachment_from_a_different_group(self) -> None:
        """Reprocessing moves an event to a new group; its attachments must follow."""
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        other_group = self.create_group(project=self.project)
        assert other_group.id != event.group_id
        attachment = self.create_attachment(event.event_id, group_id=other_group.id)

        self.call_post_process_group(
            is_new=True, is_regression=False, is_new_group_environment=True, event=event
        )

        attachment.refresh_from_db()
        assert attachment.group_id == event.group_id

    def test_leaves_other_events_attachments_alone(self) -> None:
        """The update is scoped to the event being processed."""
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        unrelated = self.create_attachment("b" * 32, group_id=None)

        self.call_post_process_group(
            is_new=True, is_regression=False, is_new_group_environment=True, event=event
        )

        unrelated.refresh_from_db()
        assert unrelated.group_id is None

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_links_attachment_ingested_before_event_with_link_probe(self) -> None:
        self.test_links_attachment_ingested_before_event()

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_relinks_attachment_from_a_different_group_with_link_probe(self) -> None:
        self.test_relinks_attachment_from_a_different_group()

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_leaves_other_events_attachments_alone_with_link_probe(self) -> None:
        self.test_leaves_other_events_attachments_alone()

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_promotes_pending_attachment_with_link_probe(self) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        # Parked after the event was saved, so only post-processing can promote it.
        pending = create_pending_attachment(self.project.id, event.event_id)

        self.call_post_process_group(
            is_new=True, is_regression=False, is_new_group_environment=True, event=event
        )

        attachment = EventAttachment.objects.get(
            project_id=self.project.id, event_id=event.event_id
        )
        assert attachment.group_id == event.group_id
        assert not PendingEventAttachment.objects.filter(id=pending.id).exists()

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_skips_promotion_without_pending_attachment_with_link_probe(self) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        with patch("sentry.event_manager.save_pending_attachments") as promote:
            self.call_post_process_group(
                is_new=True, is_regression=False, is_new_group_environment=True, event=event
            )

        promote.assert_not_called()

    @override_options(CONSOLIDATED_LINK_PROBE)
    def test_event_without_links_costs_one_statement_with_link_probe(self) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        with CaptureQueriesContext(connections[router.db_for_read(EventAttachment)]) as queries:
            self.call_post_process_group(
                is_new=True, is_regression=False, is_new_group_environment=True, event=event
            )

        (statement,) = link_probe_table_statements(queries)
        assert all(table in statement for table in LINK_PROBE_TABLES)


class DetectBaseUrlsForUptimeTestMixin(BasePostProcessGroupMixin):
    def assert_organization_key(self, organization: Organization, exists: bool) -> None:
        key = get_organization_bucket_key(organization)
        cluster = get_cluster()
        assert exists == cluster.sismember(key, str(organization.id))

    def test_uptime_detection_feature_url(self) -> None:
        event = self.create_event(
            data={"request": {"url": "http://sentry.io"}},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        self.assert_organization_key(self.organization, True)

    def test_uptime_detection_feature_no_url(self) -> None:
        event = self.create_event(
            data={},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        self.assert_organization_key(self.organization, False)

    @override_options({"uptime.automatic-hostname-detection": False})
    def test_uptime_detection_no_option(self) -> None:
        event = self.create_event(
            data={"request": {"url": "http://sentry.io"}},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        self.assert_organization_key(self.organization, False)


@patch("sentry.analytics.record")
@patch("sentry.utils.metrics.incr")
@patch("sentry.utils.metrics.distribution")
class CheckIfFlagsSentTestMixin(BasePostProcessGroupMixin):
    def test_set_has_flags(
        self, mock_dist: MagicMock, mock_incr: MagicMock, mock_record: MagicMock
    ) -> None:
        project = self.create_project(platform="other")
        event_id = "a" * 32
        event = self.create_event(
            data={
                "event_id": event_id,
                "contexts": {
                    "flags": {
                        "values": [
                            {
                                "flag": "test-flag-1",
                                "result": False,
                            },
                            {
                                "flag": "test-flag-2",
                                "result": True,
                            },
                        ]
                    }
                },
            },
            project_id=project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        project.refresh_from_db()
        assert project.flags.has_flags

        mock_incr.assert_any_call("feature_flags.event_has_flags_context")
        mock_dist.assert_any_call("feature_flags.num_flags_sent", 2)
        assert_last_analytics_event(
            mock_record,
            FirstFlagSentEvent(
                organization_id=self.organization.id,
                project_id=project.id,
                platform=project.platform,
            ),
        )


class DetectNewEscalationTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_has_escalated(self, mock_run_post_process_job: MagicMock) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        group.update(
            first_seen=timezone.now() - timedelta(hours=1),
            times_seen=10,
            priority=PriorityLevel.LOW,
        )
        event.group = Group.objects.get(id=group.id)

        with patch("sentry.issues.escalating.issue_velocity.calculate_threshold", return_value=9):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        job = mock_run_post_process_job.call_args[0][0]
        assert job["has_escalated"]
        group.refresh_from_db()
        assert group.substatus == GroupSubStatus.ESCALATING
        assert group.priority == PriorityLevel.MEDIUM

    @patch("sentry.issues.escalating.issue_velocity.get_latest_threshold")
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_has_escalated_old(
        self, mock_run_post_process_job: MagicMock, mock_threshold: MagicMock
    ) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        group.update(first_seen=timezone.now() - timedelta(days=2), times_seen=10000)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        mock_threshold.assert_not_called()
        job = mock_run_post_process_job.call_args[0][0]
        assert not job["has_escalated"]
        group.refresh_from_db()
        assert group.substatus == GroupSubStatus.NEW
        assert group.priority == PriorityLevel.HIGH

    @patch("sentry.issues.escalating.issue_velocity.get_latest_threshold", return_value=11)
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_has_not_escalated(
        self, mock_run_post_process_job: MagicMock, mock_threshold: MagicMock
    ) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        group.update(
            first_seen=timezone.now() - timedelta(hours=1),
            times_seen=10,
            priority=PriorityLevel.LOW,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        mock_threshold.assert_called()
        job = mock_run_post_process_job.call_args[0][0]
        assert not job["has_escalated"]
        group.refresh_from_db()
        assert group.substatus == GroupSubStatus.NEW
        assert group.priority == PriorityLevel.LOW

    @patch("sentry.issues.escalating.issue_velocity.get_latest_threshold")
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_has_escalated_locked(
        self, mock_run_post_process_job: MagicMock, mock_threshold: MagicMock
    ) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        group.update(first_seen=timezone.now() - timedelta(hours=1), times_seen=10000)
        lock = locks.get(f"detect_escalation:{group.id}", duration=10, name="detect_escalation")
        with lock.acquire():
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        mock_threshold.assert_not_called()
        job = mock_run_post_process_job.call_args[0][0]
        assert not job["has_escalated"]
        group.refresh_from_db()
        assert group.substatus == GroupSubStatus.NEW

    @patch("sentry.issues.escalating.issue_velocity.get_latest_threshold")
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_has_escalated_already_escalated(
        self, mock_run_post_process_job: MagicMock, mock_threshold: MagicMock
    ) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        group.update(
            first_seen=timezone.now() - timedelta(hours=1),
            times_seen=10000,
            substatus=GroupSubStatus.ESCALATING,
            priority=PriorityLevel.MEDIUM,
        )
        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        mock_threshold.assert_not_called()
        job = mock_run_post_process_job.call_args[0][0]
        assert not job["has_escalated"]
        group.refresh_from_db()
        assert group.substatus == GroupSubStatus.ESCALATING
        assert group.priority == PriorityLevel.MEDIUM

    @patch("sentry.issues.escalating.issue_velocity.get_latest_threshold")
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_does_not_escalate_non_new_substatus(
        self, mock_run_post_process_job: MagicMock, mock_threshold: MagicMock
    ) -> None:
        for substatus, status in GROUP_SUBSTATUS_TO_STATUS_MAP.items():
            if substatus == GroupSubStatus.NEW:
                continue
            event = self.create_event(data={}, project_id=self.project.id)
            group = require_group(event)
            group.update(
                first_seen=timezone.now() - timedelta(hours=1),
                times_seen=10000,
                status=status,
                substatus=substatus,
            )
            group.save()

            self.call_post_process_group(
                is_new=False,  # when true, post_process sets the substatus to NEW
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
            mock_threshold.assert_not_called()
            job = mock_run_post_process_job.call_args[0][0]
            assert not job["has_escalated"]
            group.refresh_from_db()
            assert group.substatus == substatus

    @patch("sentry.issues.escalating.issue_velocity.get_latest_threshold", return_value=8)
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_no_escalation_less_than_floor(
        self, mock_run_post_process_job: MagicMock, mock_threshold: MagicMock
    ) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        group.update(first_seen=timezone.now() - timedelta(hours=1), times_seen=9)
        event.group = Group.objects.get(id=group.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        mock_threshold.assert_not_called()
        job = mock_run_post_process_job.call_args[0][0]
        assert not job["has_escalated"]
        group.refresh_from_db()
        assert group.substatus == GroupSubStatus.NEW

    @patch("sentry.issues.escalating.issue_velocity.get_latest_threshold", return_value=11)
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_has_not_escalated_less_than_an_hour(
        self, mock_run_post_process_job: MagicMock, mock_threshold: MagicMock
    ) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        # the group is less than an hour old, but we use 1 hr for the hourly event rate anyway
        group.update(first_seen=timezone.now() - timedelta(minutes=1), times_seen=10)
        event.group = Group.objects.get(id=group.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        job = mock_run_post_process_job.call_args[0][0]
        assert not job["has_escalated"]
        group.refresh_from_db()
        assert group.substatus == GroupSubStatus.NEW

    @patch("sentry.issues.escalating.issue_velocity.get_latest_threshold", return_value=0)
    @patch("sentry.tasks.post_process.run_post_process_job", side_effect=run_post_process_job)
    def test_zero_escalation_rate(
        self, mock_run_post_process_job: MagicMock, mock_threshold: MagicMock
    ) -> None:
        event = self.create_event(data={}, project_id=self.project.id)
        group = require_group(event)
        group.update(first_seen=timezone.now() - timedelta(hours=1), times_seen=10000)
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        mock_threshold.assert_called()
        job = mock_run_post_process_job.call_args[0][0]
        assert not job["has_escalated"]
        group.refresh_from_db()
        assert group.substatus == GroupSubStatus.NEW


class ProcessSimilarityTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.tasks.post_process.safe_execute")
    def test_process_similarity(self, mock_safe_execute: MagicMock) -> None:
        from sentry import similarity

        event = self.create_event(data={}, project_id=self.project.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        mock_safe_execute.assert_any_call(similarity.record, mock.ANY, mock.ANY)

    def assert_not_called_with(self, mock_function: Mock) -> None:
        """
        Helper function to check that safe_execute isn't called with similarity.record
        It can/will be called with other parameters
        """
        from sentry import similarity

        try:
            mock_function.assert_called_with(similarity.record, mock.ANY, mock.ANY)
        except AssertionError:
            return
        raise AssertionError("Expected safe_execute to not be called with similarity.record")

    @patch("sentry.tasks.post_process.safe_execute")
    def test_skip_process_similarity(self, mock_safe_execute: MagicMock) -> None:
        self.project.update_option("sentry:similarity_backfill_completed", int(time.time()))
        event = self.create_event(data={}, project_id=self.project.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        self.assert_not_called_with(mock_safe_execute)

    @patch("sentry.tasks.post_process.safe_execute")
    @override_options({"similarity.seer_grouping.all_projects": True})
    def test_skip_process_similarity_seer_all_projects(self, mock_safe_execute: MagicMock) -> None:
        event = self.create_event(data={}, project_id=self.project.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        self.assert_not_called_with(mock_safe_execute)

    @patch("sentry.tasks.post_process.safe_execute")
    @override_options({"sentry.similarity.indexing.enabled": False})
    def test_skip_process_similarity_global(self, mock_safe_execute: MagicMock) -> None:
        event = self.create_event(data={}, project_id=self.project.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        self.assert_not_called_with(mock_safe_execute)


class PipelineKillswitchTestMixin(BasePostProcessGroupMixin):
    """
    Exercises post_process.disable-pipeline-steps against process_similarity, which
    is observable through the safe_execute call it makes.
    """

    def run_pipeline(self, mock_safe_execute: MagicMock) -> bool:
        from sentry import similarity

        event = self.create_event(data={}, project_id=self.project.id)
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )
        return mock.call(similarity.record, mock.ANY, mock.ANY) in mock_safe_execute.mock_calls

    @patch("sentry.tasks.post_process.safe_execute")
    def test_step_runs_when_killswitch_is_empty(self, mock_safe_execute: MagicMock) -> None:
        assert self.run_pipeline(mock_safe_execute)

    @patch("sentry.tasks.post_process.safe_execute")
    @override_options(
        {"post_process.disable-pipeline-steps": [{"pipeline_step": "process_similarity"}]}
    )
    def test_step_is_skipped_by_name(self, mock_safe_execute: MagicMock) -> None:
        assert not self.run_pipeline(mock_safe_execute)

    @patch("sentry.tasks.post_process.safe_execute")
    @override_options(
        {"post_process.disable-pipeline-steps": [{"pipeline_step": "process_commits"}]}
    )
    def test_other_steps_are_unaffected(self, mock_safe_execute: MagicMock) -> None:
        assert self.run_pipeline(mock_safe_execute)

    @patch("sentry.tasks.post_process.safe_execute")
    def test_step_is_skipped_for_matching_project(self, mock_safe_execute: MagicMock) -> None:
        with self.options(
            {
                "post_process.disable-pipeline-steps": [
                    {"pipeline_step": "process_similarity", "project_id": self.project.id}
                ]
            }
        ):
            assert not self.run_pipeline(mock_safe_execute)

    @patch("sentry.tasks.post_process.safe_execute")
    @override_options(
        {
            "post_process.disable-pipeline-steps": [
                {"pipeline_step": "process_similarity", "project_id": 0}
            ]
        }
    )
    def test_step_runs_for_other_project(self, mock_safe_execute: MagicMock) -> None:
        assert self.run_pipeline(mock_safe_execute)

    @patch("sentry.tasks.post_process.safe_execute")
    def test_step_is_skipped_by_fully_specified_condition(
        self, mock_safe_execute: MagicMock
    ) -> None:
        # What the admin UI writes, as opposed to the partial conditions above.
        with self.options(
            {
                "post_process.disable-pipeline-steps": killswitches.validate_user_input(
                    "post_process.disable-pipeline-steps",
                    [
                        {
                            "pipeline_step": "process_similarity",
                            "project_id": self.project.id,
                            "organization_id": self.organization.id,
                            "issue_category": "error",
                        }
                    ],
                )
            }
        ):
            assert not self.run_pipeline(mock_safe_execute)


class KickOffSeerAutomationTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_kick_off_seer_automation_with_features(
        self, mock_generate_summary_and_run_automation: MagicMock
    ) -> None:
        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_generate_summary_and_run_automation.assert_called_once_with(
            require_group(event).id, trigger_path="old_seer_automation"
        )

    @override_settings(SENTRY_SELF_HOSTED=True)
    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    def test_kick_off_seer_automation_when_self_hosted(
        self, mock_generate_summary_and_run_automation: MagicMock
    ) -> None:
        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_generate_summary_and_run_automation.assert_not_called()

    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_kick_off_seer_automation_without_scanner_on(
        self, mock_generate_summary_and_run_automation: MagicMock
    ) -> None:
        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )
        self.project.update_option("sentry:seer_scanner_automation", False)

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_generate_summary_and_run_automation.assert_not_called()

    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_kick_off_seer_automation_skips_existing_fixability_score(
        self, mock_generate_summary_and_run_automation: MagicMock
    ) -> None:
        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        # Set seer_fixability_score on the group
        group = require_group(event)
        group.seer_fixability_score = 0.75
        group.save()

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_generate_summary_and_run_automation.assert_not_called()

    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_kick_off_seer_automation_skips_existing_issue(
        self, mock_generate_summary_and_run_automation: MagicMock
    ) -> None:
        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        # Group has no seer_fixability_score (None by default)
        group = require_group(event)
        assert group.seer_fixability_score is None

        self.call_post_process_group(
            is_new=False,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        mock_generate_summary_and_run_automation.assert_not_called()

    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_kick_off_seer_automation_skips_with_existing_fixability_score(
        self, mock_generate_summary_and_run_automation: MagicMock
    ) -> None:
        from sentry.seer.autofix.issue_summary import get_issue_summary_cache_key

        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        # Set seer_fixability_score on the group
        group = require_group(event)
        group.seer_fixability_score = 0.75
        group.save()

        # No cached issue summary (cache.get will return None)
        cache_key = get_issue_summary_cache_key(group.id)
        assert cache.get(cache_key) is None

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_generate_summary_and_run_automation.assert_not_called()

    @patch("sentry.seer.autofix.utils.is_seer_scanner_rate_limited")
    @patch("sentry.quotas.backend.check_seer_quota")
    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_rate_limit_only_checked_after_all_other_checks_pass(
        self,
        mock_generate_summary_and_run_automation: MagicMock,
        mock_has_budget: MagicMock,
        mock_is_rate_limited: MagicMock,
    ) -> None:
        """Test that rate limit check only happens after all other checks pass"""
        mock_has_budget.return_value = True
        mock_is_rate_limited.return_value = False

        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        # Test 1: When all checks pass, rate limit should be checked
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )
        mock_is_rate_limited.assert_called_once_with(
            event.project, require_group(event).organization
        )
        mock_generate_summary_and_run_automation.assert_called_once_with(
            require_group(event).id, trigger_path="old_seer_automation"
        )

        mock_is_rate_limited.reset_mock()
        mock_generate_summary_and_run_automation.reset_mock()

        # Test 2: When budget check fails, rate limit should NOT be checked
        mock_has_budget.return_value = False

        event2 = self.create_event(
            data={"message": "testing 2"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event2,
        )
        mock_is_rate_limited.assert_not_called()
        mock_generate_summary_and_run_automation.assert_not_called()

        mock_is_rate_limited.reset_mock()
        mock_generate_summary_and_run_automation.reset_mock()
        mock_has_budget.return_value = True  # Reset to success

        # Test 4: When project option is disabled, rate limit should NOT be checked
        self.project.update_option("sentry:seer_scanner_automation", False)

        event3 = self.create_event(
            data={"message": "testing 3"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event3,
        )
        mock_is_rate_limited.assert_not_called()
        mock_generate_summary_and_run_automation.assert_not_called()

    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_kick_off_seer_automation_skips_when_lock_held(
        self, mock_generate_summary_and_run_automation: MagicMock
    ) -> None:
        """Test that seer automation is skipped when another task is already processing the same issue"""
        from sentry.seer.autofix.issue_summary import get_issue_summary_lock_key
        from sentry.tasks.post_process import locks

        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        # Acquire the lock manually to simulate another task in progress
        lock_key, lock_name = get_issue_summary_lock_key(require_group(event).id)
        lock = locks.get(lock_key, duration=10, name=lock_name)

        with lock.acquire():
            # Call post process group while lock is held
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )

        # Verify that seer automation was NOT started due to the lock
        mock_generate_summary_and_run_automation.assert_not_called()

        # Test that it works normally when lock is not held
        event2 = self.create_event(
            data={"message": "testing 2"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event2,
        )

        # Now it should be called since no lock is held
        mock_generate_summary_and_run_automation.assert_called_once_with(
            require_group(event2).id, trigger_path="old_seer_automation"
        )

    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_kick_off_seer_automation_with_hide_ai_features_enabled(
        self, mock_generate_summary_and_run_automation: MagicMock
    ) -> None:
        """Test that seer automation is not started when organization has hideAiFeatures set to True"""
        self.project.update_option("sentry:seer_scanner_automation", True)
        self.organization.update_option("sentry:hide_ai_features", True)

        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_generate_summary_and_run_automation.assert_not_called()


class KickOffLightweightRCAClusterTestMixin(BasePostProcessGroupMixin):
    @patch("sentry.tasks.seer.lightweight_rca_cluster.trigger_lightweight_rca_cluster_task.delay")
    def test_kick_off_lightweight_rca_cluster_when_enabled(self, mock_task: MagicMock) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        with self.feature("organizations:supergroups-lightweight-rca-clustering-write"):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )

        mock_task.assert_called_once_with(require_group(event).id, event_id=event.event_id)

    @patch("sentry.tasks.seer.lightweight_rca_cluster.trigger_lightweight_rca_cluster_task.delay")
    def test_kick_off_lightweight_rca_cluster_skips_when_not_enabled(
        self, mock_task: MagicMock
    ) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_task.assert_not_called()

    @patch("sentry.tasks.seer.lightweight_rca_cluster.trigger_lightweight_rca_cluster_task.delay")
    def test_kick_off_lightweight_rca_cluster_skips_when_not_new(
        self, mock_task: MagicMock
    ) -> None:
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
        )

        with self.feature("organizations:supergroups-lightweight-rca-clustering-write"):
            self.call_post_process_group(
                is_new=False,
                is_regression=False,
                is_new_group_environment=False,
                event=event,
            )

        mock_task.assert_not_called()


@patch("sentry.seer.autofix.utils.is_seer_seat_based_tier_enabled", return_value=True)
class SeatBasedSeerAutomationTestMixin(BasePostProcessGroupMixin):
    def _seat_based_post_process(self, **group_overrides: object) -> Event:
        """Helper: create event, optionally update group fields, run post-process."""
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        if group_overrides:
            require_group(event).update(None, **group_overrides)
        self.call_post_process_group(
            is_new=True, is_regression=False, is_new_group_environment=True, event=event
        )
        return event

    @patch("sentry.tasks.seer.autofix.generate_issue_summary_only.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_seat_based_org_skips_old_issues(
        self, mock_generate_summary_only: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        self._seat_based_post_process(first_seen=timezone.now() - timedelta(minutes=10))
        mock_generate_summary_only.assert_not_called()

    @patch("sentry.tasks.seer.autofix.generate_issue_summary_only.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_seat_based_org_skips_when_fixability_exists(
        self, mock_generate_summary_only: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        self._seat_based_post_process(seer_fixability_score=0.5)
        mock_generate_summary_only.assert_not_called()


class SeerAutomationHelperFunctionsTestMixin(BasePostProcessGroupMixin):
    """Unit tests for is_issue_eligible_for_seer_automation."""

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.quotas.backend.check_seer_quota", return_value=True)
    @patch("sentry.features.has", return_value=True)
    def test_is_issue_eligible_for_seer_automation(
        self, mock_features_has: MagicMock, mock_has_budget: MagicMock
    ) -> None:
        """Test permission check with various failure conditions."""
        from sentry.constants import DataCategory
        from sentry.issues.grouptype import GroupCategory
        from sentry.seer.autofix.trigger import is_issue_eligible_for_seer_automation

        self.project.update_option("sentry:seer_scanner_automation", True)
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        group = require_group(event)

        # All conditions pass
        assert is_issue_eligible_for_seer_automation(group) is True

        # Unsupported categories (using PropertyMock to mock the property)
        with patch(
            "sentry.models.group.Group.issue_category", new_callable=PropertyMock
        ) as mock_category:
            mock_category.return_value = GroupCategory.REPLAY
            assert is_issue_eligible_for_seer_automation(group) is False

            mock_category.return_value = GroupCategory.FEEDBACK
            assert is_issue_eligible_for_seer_automation(group) is False

        # Seer unavailable on self-hosted
        with override_settings(SENTRY_SELF_HOSTED=True):
            assert is_issue_eligible_for_seer_automation(group) is False

        # Hide AI features enabled
        self.organization.update_option("sentry:hide_ai_features", True)
        assert is_issue_eligible_for_seer_automation(group) is False
        self.organization.update_option("sentry:hide_ai_features", False)

        # Scanner disabled without always_trigger
        self.project.update_option("sentry:seer_scanner_automation", False)
        with patch.object(group.issue_type, "always_trigger_seer_automation", False):
            assert is_issue_eligible_for_seer_automation(group) is False

        # Scanner disabled but always_trigger enabled
        with patch.object(group.issue_type, "always_trigger_seer_automation", True):
            assert is_issue_eligible_for_seer_automation(group) is True

        # No budget
        mock_has_budget.return_value = False
        assert is_issue_eligible_for_seer_automation(group) is False
        mock_has_budget.assert_called_with(
            org_id=group.organization.id, data_category=DataCategory.SEER_SCANNER
        )


class PostProcessGroupErrorTest(
    TestCase,
    AssignmentTestMixin,
    ProcessCommitsTestMixin,
    CorePostProcessGroupTestMixin,
    DeriveCodeMappingsProcessGroupTestMixin,
    MaliciousIssueDetectionTestMixin,
    RegressionTestMixin,
    ResourceChangeBoundsTestMixin,
    KickOffSeerAutomationTestMixin,
    KickOffLightweightRCAClusterTestMixin,
    SeatBasedSeerAutomationTestMixin,
    SeerAutomationHelperFunctionsTestMixin,
    WorkflowEngineTestMixin,
    SnoozeTestMixin,
    SnoozeTestSkipSnoozeMixin,
    SDKCrashMonitoringTestMixin,
    ProcessingErrorsEAPTestMixin,
    ReplayLinkageTestMixin,
    DetectNewEscalationTestMixin,
    UserReportEventLinkTestMixin,
    UpdateExistingAttachmentsTestMixin,
    DetectBaseUrlsForUptimeTestMixin,
    ProcessSimilarityTestMixin,
    PipelineKillswitchTestMixin,
    CheckIfFlagsSentTestMixin,
):
    @freeze_time()
    def test_latency_metrics(self) -> None:
        self._assert_latency_metrics({}, "false")

    @freeze_time()
    def test_reprocessed_latency_metrics(self) -> None:
        self._assert_latency_metrics({"original_issue_id": 123}, "true")

    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.tasks.post_process.metrics.timing")
    def _assert_latency_metrics(
        self,
        reprocessing_context: dict[str, int],
        reprocessing_tag: str,
        mock_timing: MagicMock,
        mock_run_job: MagicMock,
    ) -> None:
        event = self.create_event(
            data={
                "exception": {"values": [{"type": "ValueError", "value": "testing"}]},
                "platform": "python",
            },
            project_id=self.project.id,
        )
        now = time.time()
        event.data["received"] = now - 1200
        event.data["save_event_start"] = now - 90
        event.data["nodestore_insert"] = now - 60
        event.data["contexts"]["reprocessing"] = reprocessing_context

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_run_job.assert_called_once()
        mock_timing.assert_any_call(
            "events.since_received",
            1200,
            instance="python",
            tags={
                "step": "start_post_process",
                "reprocessing": reprocessing_tag,
                "type": "error",
            },
        )
        mock_timing.assert_any_call(
            "events.since_received",
            1200,
            instance="python",
            tags={
                "step": "end_post_process",
                "occurrence_type": "error",
                "reprocessing": reprocessing_tag,
                "type": "error",
            },
        )
        mock_timing.assert_any_call(
            "events.save_to_post_process",
            90,
            instance="python",
            tags={
                "occurrence_type": "error",
                "reprocessing": reprocessing_tag,
                "type": "error",
            },
        )

    @freeze_time()
    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.tasks.post_process.metrics.timing")
    def test_latency_metrics_without_save_event_start(
        self, mock_timing: MagicMock, mock_run_job: MagicMock
    ) -> None:
        event = self.create_event(
            data={
                "exception": {"values": [{"type": "ValueError", "value": "testing"}]},
                "platform": "python",
            },
            project_id=self.project.id,
        )
        event.data["received"] = time.time() - 1200
        assert "save_event_start" not in event.data

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            event=event,
        )

        mock_run_job.assert_called_once()
        mock_timing.assert_any_call(
            "events.since_received",
            1200,
            instance="python",
            tags={
                "step": "end_post_process",
                "occurrence_type": "error",
                "reprocessing": "false",
                "type": "error",
            },
        )
        assert all(
            call.args[0] != "events.save_to_post_process" for call in mock_timing.call_args_list
        )

    @patch("sentry.tasks.post_process.run_post_process_job")
    def test_reads_processed_event_from_nodestore_once(
        self, mock_run_post_process_job: MagicMock
    ) -> None:
        event = self.create_event(
            data={"message": "from nodestore", "tags": [["source", "nodestore"]]},
            project_id=self.project.id,
        )
        cache_key = cache_key_for_event({"event_id": event.event_id, "project": event.project_id})

        with (
            patch.object(event_processing_store, "get") as mock_processing_store_get,
            patch.object(event_processing_store, "delete_by_key") as mock_processing_store_delete,
            patch.object(
                nodestore.backend,
                "get",
                wraps=nodestore.backend.get,
            ) as mock_get_event,
        ):
            for _ in range(2):
                post_process_group(
                    is_new=True,
                    is_regression=False,
                    is_new_group_environment=True,
                    cache_key=cache_key,
                    group_id=event.group_id,
                    project_id=event.project_id,
                    event_id=event.event_id,
                )

        mock_processing_store_get.assert_not_called()
        mock_processing_store_delete.assert_not_called()
        mock_get_event.assert_called_once_with(event.data.id)
        mock_run_post_process_job.assert_called_once()
        assert mock_run_post_process_job.call_args.args[0]["event"].group_id == event.group_id
        assert ["source", "nodestore"] in mock_run_post_process_job.call_args.args[0]["event"].data[
            "tags"
        ]

    @patch("sentry.tasks.post_process.run_post_process_job")
    def test_reprocessed_event_has_independent_lock(self, mock_run_job: MagicMock) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        original_group_id = event.group_id
        self.call_post_process_group(True, False, True, event)
        self.call_post_process_group(True, False, True, event)
        mock_run_job.assert_called_once()

        event.data["contexts"]["reprocessing"] = {"original_issue_id": original_group_id}
        new_group = self.create_group(project=self.project)
        event.group = new_group
        self.call_post_process_group(True, False, True, event)
        self.call_post_process_group(True, False, True, event)

        assert mock_run_job.call_count == 2
        original_job, reprocessed_job = [call.args[0] for call in mock_run_job.call_args_list]
        assert original_job["event"].group_id == original_group_id
        assert original_job["is_reprocessed"] is False
        assert reprocessed_job["event"].group_id == new_group.id
        assert reprocessed_job["is_reprocessed"] is True

    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.utils.retries.time.sleep")
    def test_retries_missing_event(self, mock_sleep: MagicMock, mock_run_job: MagicMock) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        with patch.object(nodestore.backend, "get", side_effect=[None, dict(event.data)]) as fetch:
            self.call_post_process_group(True, False, True, event)

        assert fetch.call_count == 2
        mock_sleep.assert_called_once_with(1.0)
        mock_run_job.assert_called_once()

    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.utils.retries.time.sleep")
    def test_retries_unavailable_nodestore(
        self, mock_sleep: MagicMock, mock_run_job: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        with patch.object(
            nodestore.backend,
            "get",
            side_effect=[ServiceUnavailable("retry"), dict(event.data)],
        ) as fetch:
            self.call_post_process_group(True, False, True, event)

        assert fetch.call_count == 2
        mock_sleep.assert_called_once_with(1.0)
        mock_run_job.assert_called_once()

    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.utils.retries.time.sleep")
    def test_missing_event_fails_after_retries(
        self, mock_sleep: MagicMock, mock_run_job: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        with (
            patch.object(nodestore.backend, "get", return_value=None) as fetch,
            pytest.raises(EventLookupError),
        ):
            self.call_post_process_group(True, False, True, event)

        assert fetch.call_count == 4
        assert mock_sleep.call_args_list == [mock.call(1.0), mock.call(2.0), mock.call(4.0)]
        mock_run_job.assert_not_called()

    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.utils.retries.time.sleep")
    def test_unavailable_nodestore_fails_after_retries(
        self, mock_sleep: MagicMock, mock_run_job: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        with (
            patch.object(
                nodestore.backend,
                "get",
                side_effect=ServiceUnavailable("unavailable"),
            ) as fetch,
            pytest.raises(ServiceUnavailable),
        ):
            self.call_post_process_group(True, False, True, event)

        assert fetch.call_count == 4
        assert mock_sleep.call_args_list == [mock.call(1.0), mock.call(2.0), mock.call(4.0)]
        mock_run_job.assert_not_called()

    @patch("sentry.seer.autofix.utils.is_seer_seat_based_tier_enabled", return_value=True)
    @patch("sentry.tasks.seer.autofix.generate_issue_summary_only.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_seat_based_org_generates_summary_for_new_issues(
        self, mock_generate_summary_only: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        self.call_post_process_group(
            is_new=True, is_regression=False, is_new_group_environment=True, event=event
        )
        mock_generate_summary_only.assert_called_once_with(require_group(event).id)

    @patch("sentry.seer.autofix.utils.is_seer_seat_based_tier_enabled", return_value=False)
    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @patch("sentry.tasks.seer.autofix.generate_issue_summary_only.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_token_billed_org_generates_summary_for_new_issues(
        self,
        mock_generate_summary_only: MagicMock,
        mock_generate_summary_and_run_automation: MagicMock,
        mock_seat_based_tier: MagicMock,
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        with self.feature("organizations:token-billed-seer-enabled"):
            self.call_post_process_group(
                is_new=True, is_regression=False, is_new_group_environment=True, event=event
            )
        mock_generate_summary_only.assert_called_once_with(require_group(event).id)
        mock_generate_summary_and_run_automation.assert_not_called()

    @patch("sentry.seer.autofix.utils.is_seer_seat_based_tier_enabled", return_value=False)
    @patch("sentry.tasks.seer.autofix.generate_summary_and_run_automation.delay")
    @patch("sentry.tasks.seer.autofix.generate_issue_summary_only.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_cohort_gating_skips_token_billed_org_without_cohort(
        self,
        mock_generate_summary_only: MagicMock,
        mock_generate_summary_and_run_automation: MagicMock,
        mock_seat_based_tier: MagicMock,
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        with self.feature(
            [
                "organizations:token-billed-seer-enabled",
                "organizations:seer-agentic-triage-cohort-gating",
            ]
        ):
            self.call_post_process_group(
                is_new=True, is_regression=False, is_new_group_environment=True, event=event
            )
        mock_generate_summary_only.assert_not_called()
        mock_generate_summary_and_run_automation.assert_not_called()

    @patch("sentry.seer.autofix.utils.is_seer_seat_based_tier_enabled", return_value=False)
    @patch("sentry.tasks.seer.autofix.generate_issue_summary_only.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_cohort_gating_runs_for_token_billed_org_with_cohort(
        self, mock_generate_summary_only: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        self.organization.update_option(AGENTIC_TRIAGE_COHORT_OPTION, AgenticTriageCohort.SEAT)
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        with self.feature(
            [
                "organizations:token-billed-seer-enabled",
                "organizations:seer-agentic-triage-cohort-gating",
            ]
        ):
            self.call_post_process_group(
                is_new=True, is_regression=False, is_new_group_environment=True, event=event
            )
        mock_generate_summary_only.assert_called_once_with(require_group(event).id)

    @patch("sentry.seer.autofix.utils.is_seer_seat_based_tier_enabled", return_value=True)
    @patch("sentry.tasks.seer.autofix.generate_issue_summary_only.delay")
    @override_settings(SENTRY_SELF_HOSTED=False)
    def test_cohort_gating_runs_for_seat_based_org_without_token_billing(
        self, mock_generate_summary_only: MagicMock, mock_seat_based_tier: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        with self.feature("organizations:seer-agentic-triage-cohort-gating"):
            self.call_post_process_group(
                is_new=True, is_regression=False, is_new_group_environment=True, event=event
            )
        mock_generate_summary_only.assert_called_once_with(require_group(event).id)

    def setUp(self) -> None:
        super().setUp()

    def create_event(
        self, data: dict[str, object], project_id: int, assert_no_errors: bool = True
    ) -> Event:
        return self.store_event(data=data, project_id=project_id, assert_no_errors=assert_no_errors)

    def call_post_process_group(
        self, is_new: bool, is_regression: bool, is_new_group_environment: bool, event: Event
    ) -> None:
        event.data.save()
        post_process_group(
            is_new=is_new,
            is_regression=is_regression,
            is_new_group_environment=is_new_group_environment,
            group_id=event.group_id,
            event_id=event.event_id,
            project_id=event.project_id,
            eventstream_type=EventStreamEventType.Error.value,
        )


class PostProcessGroupPerformanceTest(
    TestCase,
    SnubaTestCase,
    CorePostProcessGroupTestMixin,
    RegressionTestMixin,
    WorkflowEngineTestMixin,
    SnoozeTestMixin,
    SnoozeTestSkipSnoozeMixin,
    PerformanceIssueTestCase,
    KickOffSeerAutomationTestMixin,
    SeatBasedSeerAutomationTestMixin,
):
    def create_event(
        self, data: dict[str, object], project_id: int, assert_no_errors: bool = True
    ) -> Event:
        fingerprint_values = data.get("fingerprint")
        assert fingerprint_values is None or isinstance(fingerprint_values, list)
        fingerprint = fingerprint_values[0] if fingerprint_values else "some_group"
        fingerprint = f"{PerformanceNPlusOneGroupType.type_id}-{fingerprint}"
        return cast(Event, self.create_performance_issue(fingerprint=fingerprint))

    def call_post_process_group(
        self, is_new: bool, is_regression: bool, is_new_group_environment: bool, event: Event
    ) -> None:
        event.data.save()
        with self.feature(PerformanceNPlusOneGroupType.build_post_process_group_feature_name()):
            post_process_group(
                is_new=is_new,
                is_regression=is_regression,
                is_new_group_environment=is_new_group_environment,
                group_id=event.group_id,
                event_id=event.event_id,
                project_id=event.project_id,
                eventstream_type=EventStreamEventType.Error.value,
            )

    @patch("sentry.tasks.post_process.handle_owner_assignment")
    @patch("sentry.tasks.post_process.handle_auto_assignment")
    @patch("sentry.tasks.post_process.process_workflow_engine")
    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    @patch("sentry.signals.transaction_processed.send_robust")
    @patch("sentry.signals.event_processed.send_robust")
    def test_full_pipeline_with_group_states(
        self,
        event_processed_signal_mock: MagicMock,
        transaction_processed_signal_mock: MagicMock,
        mock_process_workflows_event: MagicMock,
        run_post_process_job_mock: MagicMock,
        mock_process_workflow_engine: MagicMock,
        mock_handle_auto_assignment: MagicMock,
        mock_handle_owner_assignment: MagicMock,
    ) -> None:
        event = cast(GroupEvent, self.create_performance_issue())
        assert require_group(event)

        # TODO(jangjodi): Fix this ordering test; side_effects should be a function (lambda),
        # but because post-processing is async, this causes the assert to fail because it doesn't
        # wait for the side effects to happen
        call_order = [
            mock_handle_owner_assignment,
            mock_handle_auto_assignment,
            mock_process_workflow_engine,
        ]
        mock_handle_owner_assignment.side_effect = None
        mock_handle_auto_assignment.side_effect = None
        mock_process_workflow_engine.side_effect = None

        post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            cache_key="dummykey",
            group_id=event.group_id,
            occurrence_id=event.occurrence_id,
            project_id=self.project.id,
            eventstream_type=EventStreamEventType.Error.value,
        )

        assert event_processed_signal_mock.call_count == 0
        assert mock_process_workflows_event.apply_async.call_count == 0
        assert run_post_process_job_mock.call_count == 1
        assert call_order == [
            mock_handle_owner_assignment,
            mock_handle_auto_assignment,
            mock_process_workflow_engine,
        ]


class PostProcessGroupAggregateEventTest(
    TestCase,
    SnubaTestCase,
    CorePostProcessGroupTestMixin,
    SnoozeTestSkipSnoozeMixin,
    PerformanceIssueTestCase,
):
    def create_event(
        self, data: dict[str, object], project_id: int, assert_no_errors: bool = True
    ) -> Event:
        group = self.create_group(
            type=PerformanceP95EndpointRegressionGroupType.type_id,
        )

        event = self.store_event(data=data, project_id=project_id)
        event.group = group
        return cast(Event, event.for_group(group))

    def call_post_process_group(
        self, is_new: bool, is_regression: bool, is_new_group_environment: bool, event: Event
    ) -> None:
        event.data.save()
        with self.feature(
            PerformanceP95EndpointRegressionGroupType.build_post_process_group_feature_name()
        ):
            post_process_group(
                is_new=is_new,
                is_regression=is_regression,
                is_new_group_environment=is_new_group_environment,
                group_id=event.group_id,
                event_id=event.event_id,
                project_id=event.project_id,
                eventstream_type=EventStreamEventType.Error.value,
            )


class PostProcessGroupGenericTest(
    TestCase,
    SnubaTestCase,
    OccurrenceTestMixin,
    CorePostProcessGroupTestMixin,
    RegressionTestMixin,
    WorkflowEngineTestMixin,
    SnoozeTestMixin,
    KickOffSeerAutomationTestMixin,
    SeatBasedSeerAutomationTestMixin,
):
    def create_event(
        self, data: dict[str, object], project_id: int, assert_no_errors: bool = True
    ) -> Event:
        data["type"] = "generic"
        event = self.store_event(
            data=data, project_id=project_id, assert_no_errors=assert_no_errors
        )

        occurrence_data = self.build_occurrence_data(event_id=event.event_id, project_id=project_id)
        occurrence, group_info = save_issue_occurrence(occurrence_data, event)
        assert group_info is not None

        group_event = event.for_group(group_info.group)
        group_event.occurrence = occurrence
        return cast(Event, group_event)

    def call_post_process_group(
        self, is_new: bool, is_regression: bool, is_new_group_environment: bool, event: Event
    ) -> None:
        post_process_group(
            is_new=is_new,
            is_regression=is_regression,
            is_new_group_environment=is_new_group_environment,
            group_id=event.group_id,
            occurrence_id=require_occurrence(event).id,
            project_id=require_group(event).project_id,
            eventstream_type=EventStreamEventType.Generic.value,
        )

    def test_issueless(self) -> None:
        # Skip this test since there's no way to have issueless events in the issue platform
        pass

    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    def test_occurrence_deduping(self, mock_process_workflows_event: MagicMock) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)

        self.call_post_process_group(
            is_new=True,
            is_regression=True,
            is_new_group_environment=False,
            event=event,
        )
        assert mock_process_workflows_event.apply_async.call_count == 1

        # Replaying the same occurrence must not run post-processing again.
        self.call_post_process_group(
            is_new=False,
            is_regression=True,
            is_new_group_environment=False,
            event=event,
        )
        assert mock_process_workflows_event.apply_async.call_count == 1

    @patch("sentry.tasks.post_process.run_post_process_job")
    def test_occurrences_for_same_event_have_independent_locks(
        self, mock_run_job: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        occurrence_data = self.build_occurrence_data(
            event_id=event.event_id,
            project_id=event.project_id,
            fingerprint=["second-occurrence"],
        )
        stored_event = Event(project_id=event.project_id, event_id=event.event_id)
        second_occurrence, group_info = save_issue_occurrence(occurrence_data, stored_event)
        assert group_info is not None

        self.call_post_process_group(True, False, True, event)
        post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=True,
            group_id=group_info.group.id,
            occurrence_id=second_occurrence.id,
            project_id=event.project_id,
        )

        assert mock_run_job.call_count == 2
        assert (
            mock_run_job.call_args_list[0].args[0]["event"].occurrence.id
            == require_occurrence(event).id
        )
        assert mock_run_job.call_args_list[1].args[0]["event"].occurrence.id == second_occurrence.id

    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.utils.retries.time.sleep")
    def test_occurrence_fetch_retries_missing_event(
        self, mock_sleep: MagicMock, mock_run_job: MagicMock
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        retrieved = Event(
            project_id=event.project_id, event_id=event.event_id, group_id=event.group_id
        )
        with patch.object(
            eventstore.backend, "get_event_by_id", side_effect=[None, retrieved]
        ) as fetch:
            self.call_post_process_group(True, False, True, event)

        assert fetch.call_count == 2
        fetch.assert_called_with(
            event.project_id,
            event.event_id,
            group_id=event.group_id,
            skip_transaction_groupevent=True,
            occurrence_id=require_occurrence(event).id,
        )
        mock_sleep.assert_called_once_with(1.0)
        assert mock_run_job.call_args.args[0]["event"].occurrence.id == require_occurrence(event).id

    @patch("sentry.tasks.post_process.handle_owner_assignment")
    @patch("sentry.tasks.post_process.handle_auto_assignment")
    @patch("sentry.tasks.post_process.process_workflow_engine")
    @patch("sentry.tasks.post_process.run_post_process_job")
    @patch("sentry.workflow_engine.tasks.workflows.process_workflows_event")
    @patch("sentry.signals.event_processed.send_robust")
    @patch("sentry.utils.snuba.raw_query")
    def test_full_pipeline_with_group_states(
        self,
        snuba_raw_query_mock: MagicMock,
        event_processed_signal_mock: MagicMock,
        mock_process_workflows_event: MagicMock,
        run_post_process_job_mock: MagicMock,
        mock_process_workflow_engine: MagicMock,
        mock_handle_auto_assignment: MagicMock,
        mock_handle_owner_assignment: MagicMock,
    ) -> None:
        event = self.create_event(data={"message": "testing"}, project_id=self.project.id)
        call_order = [
            mock_handle_owner_assignment,
            mock_handle_auto_assignment,
            mock_process_workflow_engine,
        ]
        mock_handle_owner_assignment.side_effect = None
        mock_handle_auto_assignment.side_effect = None
        mock_process_workflow_engine.side_effect = None
        self.call_post_process_group(
            is_new=False,
            is_regression=True,
            is_new_group_environment=False,
            event=event,
        )
        assert event_processed_signal_mock.call_count == 0
        assert mock_process_workflows_event.apply_async.call_count == 0
        assert run_post_process_job_mock.call_count == 1
        assert call_order == [
            mock_handle_owner_assignment,
            mock_handle_auto_assignment,
            mock_process_workflow_engine,
        ]
        assert snuba_raw_query_mock.call_count == 0


class PostProcessGroupFeedbackTest(
    TestCase,
    SnubaTestCase,
    OccurrenceTestMixin,
    CorePostProcessGroupTestMixin,
    RegressionTestMixin,
    WorkflowEngineTestMixin,
    SnoozeTestMixin,
    UpdateExistingAttachmentsTestMixin,
):
    def test_promotes_pending_attachments(self) -> None:
        self.assert_promotes_pending_attachments(
            is_spam=False, feedback_type=FeedbackCreationSource.NEW_FEEDBACK_ENVELOPE
        )

    def test_promotes_pending_attachments_for_spam(self) -> None:
        self.assert_promotes_pending_attachments(
            is_spam=True, feedback_type=FeedbackCreationSource.NEW_FEEDBACK_ENVELOPE
        )

    def test_promotes_pending_attachments_for_legacy_feedback(self) -> None:
        self.assert_promotes_pending_attachments(
            is_spam=False, feedback_type=FeedbackCreationSource.CRASH_REPORT_EMBED_FORM
        )

    def test_promotes_pending_attachments_for_legacy_spam(self) -> None:
        self.assert_promotes_pending_attachments(
            is_spam=True, feedback_type=FeedbackCreationSource.CRASH_REPORT_EMBED_FORM
        )

    def assert_promotes_pending_attachments(
        self, *, is_spam: bool, feedback_type: FeedbackCreationSource
    ) -> None:
        self.project.update_option("sentry:feedback_user_report_notifications", False)
        event = self.create_event(
            data={"message": "testing"},
            project_id=self.project.id,
            feedback_type=feedback_type,
            is_spam=is_spam,
        )

        with patch("sentry.event_manager.save_pending_attachments") as promote:
            self.call_post_process_group(
                is_new=True, is_regression=False, is_new_group_environment=True, event=event
            )

        promote.assert_called_once_with(
            project=event.project,
            event_id=event.event_id,
            group_id=event.group_id,
            source="post_process",
        )

    def create_event(
        self,
        data: dict[str, object],
        project_id: int,
        assert_no_errors: bool = True,
        feedback_type: FeedbackCreationSource | None = FeedbackCreationSource.NEW_FEEDBACK_ENVELOPE,
        is_spam: bool = False,
    ) -> Event:
        data["type"] = "generic"

        event = self.store_event(
            data=data, project_id=project_id, assert_no_errors=assert_no_errors
        )

        evidence_data = {
            "Test": 123,
            "source": feedback_type.value if feedback_type else None,
        }
        evidence_display = [
            {"name": "hi", "value": "bye", "important": True},
            {"name": "what", "value": "where", "important": False},
        ]
        if is_spam:
            evidence_data["is_spam"] = True

        occurrence_data = self.build_occurrence_data(
            event_id=event.event_id,
            project_id=project_id,
            **{
                "id": uuid.uuid4().hex,
                "fingerprint": ["c" * 32],
                "issue_title": "User Feedback",
                "subtitle": "it was bad",
                "culprit": "api/123",
                "resource_id": "1234",
                "evidence_data": evidence_data,
                "evidence_display": evidence_display,
                "type": FeedbackGroup.type_id,
                "detection_time": datetime.now().timestamp(),
                "level": "info",
            },
        )
        occurrence, group_info = save_issue_occurrence(occurrence_data, event)
        assert group_info is not None

        group_event = event.for_group(group_info.group)
        group_event.occurrence = occurrence
        return cast(Event, group_event)

    def call_post_process_group(
        self, is_new: bool, is_regression: bool, is_new_group_environment: bool, event: Event
    ) -> None:
        with self.feature(FeedbackGroup.build_post_process_group_feature_name()):
            post_process_group(
                is_new=is_new,
                is_regression=is_regression,
                is_new_group_environment=is_new_group_environment,
                group_id=event.group_id,
                occurrence_id=require_occurrence(event).id,
                project_id=require_group(event).project_id,
                eventstream_type=EventStreamEventType.Error.value,
            )

    def run_decorated_step(
        self, killswitch_conditions: list[dict[str, str]]
    ) -> list[PostProcessJob]:
        # The step is wrapped by feedback_filter_decorator, so this only works if the
        # decorator preserves the wrapped function's name.
        calls = []

        def process_snoozes(job: PostProcessJob) -> None:
            calls.append(job)

        event = self.create_event(data={}, project_id=self.project.id)
        with (
            patch(
                "sentry.tasks.post_process.GROUP_CATEGORY_POST_PROCESS_PIPELINE",
                {GroupCategory.FEEDBACK: [feedback_filter_decorator(process_snoozes)]},
            ),
            self.options({"post_process.disable-pipeline-steps": killswitch_conditions}),
        ):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        return calls

    def test_decorated_step_is_skipped_for_matching_issue_category(self) -> None:
        conditions = [{"pipeline_step": "process_snoozes", "issue_category": "feedback"}]
        assert self.run_decorated_step(conditions) == []

    def test_decorated_step_runs_for_other_issue_category(self) -> None:
        conditions = [{"pipeline_step": "process_snoozes", "issue_category": "error"}]
        assert len(self.run_decorated_step(conditions)) == 1

    def test_not_ran_if_crash_report_option_disabled(self) -> None:
        self.project.update_option("sentry:feedback_user_report_notifications", False)
        event = self.create_event(
            data={},
            project_id=self.project.id,
            feedback_type=FeedbackCreationSource.CRASH_REPORT_EMBED_FORM,
        )
        mock_process_func = Mock()
        with patch(
            "sentry.tasks.post_process.GROUP_CATEGORY_POST_PROCESS_PIPELINE",
            {
                GroupCategory.FEEDBACK: [
                    feedback_filter_decorator(mock_process_func),
                ]
            },
        ):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        assert mock_process_func.call_count == 0

    def test_not_ran_if_spam(self) -> None:
        event = self.create_event(
            data={},
            project_id=self.project.id,
            feedback_type=FeedbackCreationSource.CRASH_REPORT_EMBED_FORM,
            is_spam=True,
        )
        mock_process_func = Mock()
        with patch(
            "sentry.tasks.post_process.GROUP_CATEGORY_POST_PROCESS_PIPELINE",
            {
                GroupCategory.FEEDBACK: [
                    feedback_filter_decorator(mock_process_func),
                ]
            },
        ):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        assert mock_process_func.call_count == 0

    def test_not_ran_if_crash_report_project_option_enabled(self) -> None:
        self.project.update_option("sentry:feedback_user_report_notifications", True)

        event = self.create_event(
            data={},
            project_id=self.project.id,
            feedback_type=FeedbackCreationSource.CRASH_REPORT_EMBED_FORM,
        )
        mock_process_func = Mock()
        with patch(
            "sentry.tasks.post_process.GROUP_CATEGORY_POST_PROCESS_PIPELINE",
            {
                GroupCategory.FEEDBACK: [
                    feedback_filter_decorator(mock_process_func),
                ]
            },
        ):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        assert mock_process_func.call_count == 1

    def test_not_ran_if_crash_report_setting_option_epoch_0(self) -> None:
        self.project.update_option("sentry:option-epoch", 1)
        event = self.create_event(
            data={},
            project_id=self.project.id,
            feedback_type=FeedbackCreationSource.CRASH_REPORT_EMBED_FORM,
        )
        mock_process_func = Mock()
        with patch(
            "sentry.tasks.post_process.GROUP_CATEGORY_POST_PROCESS_PIPELINE",
            {
                GroupCategory.FEEDBACK: [
                    feedback_filter_decorator(mock_process_func),
                ]
            },
        ):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        assert mock_process_func.call_count == 0

    def test_ran_if_default_on_new_projects(self) -> None:
        event = self.create_event(
            data={},
            project_id=self.project.id,
            feedback_type=FeedbackCreationSource.CRASH_REPORT_EMBED_FORM,
        )
        mock_process_func = Mock()
        with patch(
            "sentry.tasks.post_process.GROUP_CATEGORY_POST_PROCESS_PIPELINE",
            {
                GroupCategory.FEEDBACK: [
                    feedback_filter_decorator(mock_process_func),
                ]
            },
        ):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        assert mock_process_func.call_count == 1

    def test_ran_if_crash_feedback_envelope(self) -> None:
        event = self.create_event(
            data={},
            project_id=self.project.id,
            feedback_type=FeedbackCreationSource.NEW_FEEDBACK_ENVELOPE,
        )
        mock_process_func = Mock()
        with patch(
            "sentry.tasks.post_process.GROUP_CATEGORY_POST_PROCESS_PIPELINE",
            {
                GroupCategory.FEEDBACK: [
                    feedback_filter_decorator(mock_process_func),
                ]
            },
        ):
            self.call_post_process_group(
                is_new=True,
                is_regression=False,
                is_new_group_environment=True,
                event=event,
            )
        assert mock_process_func.call_count == 1

    def test_logs_if_source_missing(self) -> None:
        event = self.create_event(
            data={},
            project_id=self.project.id,
            feedback_type=None,
        )
        mock_process_func = Mock()
        mock_logger = Mock()
        with patch(
            "sentry.tasks.post_process.GROUP_CATEGORY_POST_PROCESS_PIPELINE",
            {
                GroupCategory.FEEDBACK: [
                    feedback_filter_decorator(mock_process_func),
                ]
            },
        ):
            with patch("sentry.tasks.post_process.logger", mock_logger):
                self.call_post_process_group(
                    is_new=True,
                    is_regression=False,
                    is_new_group_environment=True,
                    event=event,
                )

        assert mock_process_func.call_count == 0
        assert mock_logger.error.call_count == 1

    @pytest.mark.skip(
        reason="Skip this test since there's no way to have issueless events in the issue platform"
    )
    def test_issueless(self) -> None: ...

    @pytest.mark.skip(reason="escalation detection is disabled for feedback issues")
    def test_invalidates_snooze(self) -> None:
        pass

    @pytest.mark.skip(reason="escalation detection is disabled for feedback issues")
    def test_invalidates_snooze_with_buffers(self) -> None:
        pass

    @pytest.mark.skip(reason="auto resolve is disabled for feedback issues")
    def test_issue_regression(self) -> None:
        pass

    @pytest.mark.skip(reason="escalation detection is disabled for feedback issues")
    def test_forecast_in_activity(self) -> None:
        pass

    @pytest.mark.skip(reason="regression is disabled for feedback issues")
    def test_group_last_seen_buffer(self) -> None:
        pass

    @patch("sentry.sentry_apps.tasks.sentry_apps.process_resource_change_bound.delay")
    def test_feedback_sends_webhook(self, mock_delay: MagicMock) -> None:
        sentry_app = self.create_sentry_app(
            organization=self.organization, events=["issue.created"]
        )
        self.create_sentry_app_installation(organization=self.organization, slug=sentry_app.slug)

        event = self.create_event(
            data={},
            project_id=self.project.id,
            feedback_type=FeedbackCreationSource.NEW_FEEDBACK_ENVELOPE,
        )

        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        mock_delay.assert_called_once_with(
            action="created", sender="Group", instance_id=str(require_group(event).id)
        )


class ProcessDataForwardingTest(BasePostProcessGroupMixin, SnubaTestCase):
    DEFAULT_FORWARDER_CONFIGS = {
        DataForwarderProviderSlug.SQS: {
            "queue_url": "https://sqs.us-east-1.amazonaws.com/123456789/test-queue",
            "region": "us-east-1",
            "access_key": "test-key",
            "secret_key": "test-secret",
        },
        DataForwarderProviderSlug.SPLUNK: {
            "instance_url": "https://splunk.example.com",
            "token": "test-token",
            "index": "main",
        },
        DataForwarderProviderSlug.SEGMENT: {
            "write_key": "test-write-key",
        },
    }

    def create_event(
        self, data: dict[str, object], project_id: int, assert_no_errors: bool = True
    ) -> Event:
        return self.store_event(data=data, project_id=project_id, assert_no_errors=assert_no_errors)

    def call_post_process_group(
        self, is_new: bool, is_regression: bool, is_new_group_environment: bool, event: Event
    ) -> None:
        event.data.save()
        post_process_group(
            is_new=is_new,
            is_regression=is_regression,
            is_new_group_environment=is_new_group_environment,
            group_id=event.group_id,
            event_id=event.event_id,
            project_id=event.project_id,
        )

    def setup_forwarder(
        self,
        provider: DataForwarderProviderSlug,
        is_enabled: bool = True,
        **config_overrides: str,
    ) -> tuple[DataForwarder, DataForwarderProject]:
        config = self.DEFAULT_FORWARDER_CONFIGS[provider].copy()
        config.update(config_overrides)

        data_forwarder = self.create_data_forwarder(
            organization=self.project.organization,
            provider=provider.value,  # Convert enum to string value
            config=config,
            is_enabled=is_enabled,
        )

        data_forwarder_project = self.create_data_forwarder_project(
            data_forwarder=data_forwarder,
            project=self.project,
            is_enabled=True,
        )

        return data_forwarder, data_forwarder_project

    def test_process_data_forwarding_no_forwarders(self) -> None:
        event = self.create_event(
            data={"message": "test message", "level": "error"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

    @patch("data_forwarding.amazon_sqs.forwarder.AmazonSQSForwarder.forward_event")
    def test_process_data_forwarding_sqs_enabled(self, mock_forward: MagicMock) -> None:
        mock_forward.return_value = True
        _, data_forwarder_project = self.setup_forwarder(DataForwarderProviderSlug.SQS)
        event = self.create_event(
            data={"message": "test message", "level": "error"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assert mock_forward.call_count == 1
        call_args = mock_forward.call_args
        assert call_args[0][1] == data_forwarder_project

    @patch("data_forwarding.amazon_sqs.forwarder.AmazonSQSForwarder.forward_event")
    def test_process_data_forwarding_sqs_with_s3_bucket(self, mock_forward: MagicMock) -> None:
        """Test SQS forwarder with S3 bucket configured for large payloads."""
        mock_forward.return_value = True

        _, data_forwarder_project = self.setup_forwarder(
            DataForwarderProviderSlug.SQS, s3_bucket="my-sentry-events-bucket"
        )
        event = self.create_event(
            data={"message": "test message", "level": "error"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        # Verify the forwarder was called
        assert mock_forward.call_count == 1
        call_args = mock_forward.call_args
        assert call_args[0][1] == data_forwarder_project

        # Verify the config includes S3 bucket
        assert call_args[0][1].get_config()["s3_bucket"] == "my-sentry-events-bucket"

    @patch("data_forwarding.splunk.forwarder.SplunkForwarder.forward_event")
    def test_process_data_forwarding_splunk_enabled(self, mock_forward: MagicMock) -> None:
        mock_forward.return_value = True
        self.setup_forwarder(DataForwarderProviderSlug.SPLUNK)
        event = self.create_event(
            data={"message": "test message", "level": "error"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assert mock_forward.call_count == 1

    @patch("data_forwarding.segment.forwarder.SegmentForwarder.forward_event")
    def test_process_data_forwarding_segment_enabled(self, mock_forward: MagicMock) -> None:
        mock_forward.return_value = True
        self.setup_forwarder(DataForwarderProviderSlug.SEGMENT)
        event = self.create_event(
            data={"message": "test message", "level": "error"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assert mock_forward.call_count == 1

    @patch("data_forwarding.amazon_sqs.forwarder.AmazonSQSForwarder.forward_event")
    def test_process_data_forwarding_disabled_forwarder(self, mock_forward: MagicMock) -> None:
        self.setup_forwarder(DataForwarderProviderSlug.SQS, is_enabled=False)
        event = self.create_event(
            data={"message": "test message", "level": "error"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assert mock_forward.call_count == 0

    @patch("data_forwarding.amazon_sqs.forwarder.AmazonSQSForwarder.forward_event")
    @patch("data_forwarding.splunk.forwarder.SplunkForwarder.forward_event")
    def test_process_data_forwarding_multiple_forwarders(
        self, mock_splunk_forward: MagicMock, mock_sqs_forward: MagicMock
    ) -> None:
        mock_sqs_forward.return_value = True
        mock_splunk_forward.return_value = True

        self.setup_forwarder(DataForwarderProviderSlug.SQS)
        self.setup_forwarder(DataForwarderProviderSlug.SPLUNK)
        event = self.create_event(
            data={"message": "test message", "level": "error"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        assert mock_sqs_forward.call_count == 1
        assert mock_splunk_forward.call_count == 1

    @patch("data_forwarding.amazon_sqs.forwarder.AmazonSQSForwarder.forward_event")
    @patch("data_forwarding.splunk.forwarder.SplunkForwarder.forward_event")
    def test_process_data_forwarding_one_forwarder_fails(
        self, mock_splunk_forward: MagicMock, mock_sqs_forward: MagicMock
    ) -> None:
        """Test that when one forwarder fails, other forwarders still execute."""
        mock_sqs_forward.side_effect = Exception("SQS connection failed")
        mock_splunk_forward.return_value = True

        self.setup_forwarder(DataForwarderProviderSlug.SQS)
        self.setup_forwarder(DataForwarderProviderSlug.SPLUNK)
        event = self.create_event(
            data={"message": "test message", "level": "error"},
            project_id=self.project.id,
        )
        self.call_post_process_group(
            is_new=True,
            is_regression=False,
            is_new_group_environment=False,
            event=event,
        )

        # Both forwarders should be called despite SQS failure
        assert mock_sqs_forward.call_count == 1
        assert mock_splunk_forward.call_count == 1
