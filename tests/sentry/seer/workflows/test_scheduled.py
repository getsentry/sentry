from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, call, patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import meteorjson as orjson
import pytest
from django.db import router, transaction
from django.test import override_settings
from rest_framework.response import Response
from urllib3.response import HTTPResponse

from sentry.api.client import client
from sentry.cadence.api import (
    ScheduledTriggerType,
    TriggerFiring,
    TriggerTarget,
    cron,
    get_schedules,
)
from sentry.cadence.registry import trigger_type_registry
from sentry.cadence.tasks import cadence_tick
from sentry.models.group import Group, GroupStatus
from sentry.notebooks.models import Notebook, NotebookSourceType
from sentry.notifications.models.notificationthread import (
    NotificationThread,
    NotificationThreadObjectType,
)
from sentry.notifications.platform.tracking import TRACKING_KILLSWITCH_OPTION_KEY
from sentry.notifications.platform.types import NotificationSource
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowExecutionStatus,
    SeerWorkflowRun,
    SeerWorkflowRunExecution,
    SeerWorkflowRunSource,
    SeerWorkflowRunStatus,
    SeerWorkflowStrategy,
)
from sentry.seer.workflows.base import ACTION_WORKFLOW_ID
from sentry.seer.workflows.prompt_sections import PROMPT_SECTIONS_FEATURE
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer.workflows.scheduled import (
    SCHEDULED_EXECUTION_FEATURE,
    SeerWorkflowTriggerHandler,
    record_scheduled_automation_run,
    schedule_for,
    start_automation_prompt,
    sync_schedule,
    top_issue_by_volume,
    trigger_key_for,
)
from sentry.seer.workflows.slack import RetrySlackAnnouncement, announce_workflow_run
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.seer_workflow_outputs.models import SeerWorkflowOutputLink
from sentry.shared_integrations.exceptions import IntegrationConfigurationError
from sentry.testutils.cases import SnubaTestCase, TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import before_now, freeze_time
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.outbox import outbox_runner
from sentry.viewer_context import Actor, ActorType, ViewerContext, get_viewer_context
from sentry.workflow_engine.generated_schema_types import SeerInvestigationActionData
from sentry.workflow_engine.models import Action, Workflow

SCHEDULED_FOR = datetime(2024, 3, 10, 10, 0, tzinfo=UTC)

# A scheduled investigation's extras that run it daily at 10:00 UTC.
DAILY = {"trigger_settings": {"cron_schedules": [{"crontab": "0 10 * * *", "timezone": "UTC"}]}}


def enable(config: SeerWorkflowConfig) -> None:
    with SeerWorkflow(
        config_id=config.id, organization_id=config.organization_id
    ).update_config() as update:
        update.set_enabled(True)


def test_trigger_key_is_the_scheduled_minute_in_utc() -> None:
    assert trigger_key_for(SCHEDULED_FOR) == "cron:2024-03-10T10:00"
    assert (
        trigger_key_for(SCHEDULED_FOR.astimezone(ZoneInfo("America/New_York")))
        == "cron:2024-03-10T10:00"
    )


class SeerWorkflowTriggerHandlerTest(TestCase):
    def test_is_registered(self) -> None:
        assert isinstance(
            trigger_type_registry.get(ScheduledTriggerType.SEER_WORKFLOW),
            SeerWorkflowTriggerHandler,
        )

    def test_find_missing_reports_deleted_configs(self) -> None:
        config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION
        )
        existing = TriggerTarget(organization_id=self.organization.id, target_id=config.id)
        deleted = TriggerTarget(organization_id=self.organization.id, target_id=config.id + 1)

        assert SeerWorkflowTriggerHandler().find_missing([existing, deleted]) == [deleted]

    @patch("sentry.seer.workflows.scheduled.record_scheduled_automation_run.apply_async")
    def test_enqueues_a_task_per_firing(self, mock_apply_async: MagicMock) -> None:
        firings = [
            TriggerFiring(
                organization_id=self.organization.id,
                trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
                target_id=config_id,
                scheduled_for=SCHEDULED_FOR,
                next_scheduled_for=SCHEDULED_FOR + timedelta(days=1),
            )
            for config_id in (11, 12)
        ]

        SeerWorkflowTriggerHandler().dispatch(firings)

        assert mock_apply_async.call_args_list == [
            call(
                kwargs={
                    "organization_id": self.organization.id,
                    "config_id": config_id,
                    "scheduled_for": SCHEDULED_FOR.isoformat(),
                },
                headers={"sentry-propagate-traces": False},
            )
            for config_id in (11, 12)
        ]


TOP_ISSUE = {
    "group_id": 1,
    "short_id": "PROJECT-1",
    "title": "ZeroDivisionError: division by zero",
    "culprit": "app.views.checkout",
    "project_id": 2,
}


@with_feature(["organizations:seer-automations", SCHEDULED_EXECUTION_FEATURE])
class RecordScheduledAutomationRunTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION, extras=DAILY
        )
        enable(self.config)

    def run_task(self, config_id: int | None = None) -> None:
        record_scheduled_automation_run(
            organization_id=self.organization.id,
            config_id=config_id or self.config.id,
            scheduled_for=SCHEDULED_FOR.isoformat(),
        )

    def runs(self) -> list[SeerWorkflowRun]:
        return list(SeerWorkflowRun.objects.filter(workflow_config_id=self.config.id))

    def is_scheduled(self, config_id: int | None = None) -> bool:
        config_id = config_id or self.config.id
        return config_id in get_schedules(
            organization_id=self.organization.id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_ids=[config_id],
        )

    @patch("sentry.seer.workflows.scheduled.client.post")
    @patch("sentry.seer.workflows.scheduled.top_issue_by_volume", return_value=TOP_ISSUE)
    def test_cron_run_starts_agentic_triage(self, top_issue: MagicMock, post: MagicMock) -> None:
        Factories.create_seer_workflow_config_project(self.config, self.project)
        self.set_action({"skill": "agentic_triage"})
        self.create_project(organization=self.organization)  # Outside the automation's scope.
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization, project_ids=[self.project.id]
            )
        self.config.update(service_account_id=account.id)
        notebook = self.create_notebook(organization=self.organization)
        viewer_contexts: list[ViewerContext | None] = []

        def start(**kwargs: Any) -> MagicMock:
            # Seer requests are signed with the viewer context, which a cron run lacks.
            viewer_contexts.append(get_viewer_context())
            response = MagicMock()
            response.data = {"id": str(uuid4()), "notebook": True, "notebookId": str(notebook.id)}
            return response

        post.side_effect = start
        assert get_viewer_context() is None

        with self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        assert viewer_contexts == [
            ViewerContext(
                organization_id=self.organization.id,
                actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=account.id),
            )
        ]
        (run,) = self.runs()
        assert run.source == SeerWorkflowRunSource.CRON
        assert run.trigger_key == trigger_key_for(SCHEDULED_FOR)
        # The run stays running until the workflow's terminal checkpoint completes it.
        assert run.status == SeerWorkflowRunStatus.RUNNING
        (execution,) = SeerWorkflowRunExecution.objects.filter(run=run)
        assert execution.status == SeerWorkflowExecutionStatus.RUNNING
        # The finished workflow run finds the execution through its notebook.
        assert SeerWorkflowOutputLink.objects.filter(
            execution=execution, notebook=notebook
        ).exists()
        post.assert_called_once()
        kwargs = post.call_args.kwargs
        assert kwargs["path"] == (
            f"/organizations/{self.organization.id}/investigation-workflows/runs/"
        )
        assert kwargs["data"]["workflow"] == "agentic_triage"
        assert kwargs["data"]["input"] == TOP_ISSUE
        # Only the automation's selected projects are searched.
        top_issue.assert_called_once_with(self.organization.id, [self.project])
        assert kwargs["user"].service_account_id == account.id
        assert kwargs["auth"].entity_id == account.id
        assert self.is_scheduled()

    @with_feature("organizations:investigations")
    @override_settings(SEER_API_SHARED_SECRET="scheduled-autofix-test-key")
    @patch("sentry.seer.workflows.scheduled.top_issue_by_volume", return_value=TOP_ISSUE)
    def test_cron_run_sends_a_signed_start_request_to_seer(self, _: MagicMock) -> None:
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization, project_ids=[self.project.id]
            )
        self.config.update(service_account_id=account.id)
        notebook = self.create_notebook(organization=self.organization)
        # The run Seer's storage request would have created, with the notebook it opened.
        workflow_run = Factories.create_workflow_run(self.organization, self.user)
        workflow_run.update(checkpoint={**workflow_run.checkpoint, "notebook_id": notebook.id})

        with patch(
            "sentry.investigations.services.workflow_client.seer_autofix_default_connection_pool"
        ) as pool:
            pool.scheme, pool.host, pool.port = "http", "localhost", 9091
            pool.urlopen.return_value = HTTPResponse(
                body=orjson.dumps({"id": str(workflow_run.uuid), "notebook": True}), status=200
            )
            with self.captureOnCommitCallbacks(execute=True):
                self.run_task()

        pool.urlopen.assert_called_once()
        assert orjson.loads(pool.urlopen.call_args.kwargs["body"])["input"] == TOP_ISSUE
        (run,) = self.runs()
        assert run.status == SeerWorkflowRunStatus.RUNNING
        (execution,) = SeerWorkflowRunExecution.objects.filter(run=run)
        assert execution.status == SeerWorkflowExecutionStatus.RUNNING
        assert SeerWorkflowOutputLink.objects.filter(
            execution=execution, notebook=notebook
        ).exists()

    @with_feature("organizations:investigations")
    @override_settings(SEER_API_SHARED_SECRET="scheduled-prompt-test-key")
    @patch("sentry.seer.workflows.scheduled.top_issue_by_volume")
    def test_cron_run_sends_the_original_prompt_to_seer_once(self, top_issue: MagicMock) -> None:
        Factories.create_seer_workflow_config_project(self.config, self.project)
        prompt = "Summarize this week's production errors."
        self.set_action({"prompt": prompt})
        self.set_prompt_service_account(project_ids=(self.project.id,))

        def start(*args: Any, **kwargs: Any) -> HTTPResponse:
            notebook_id = orjson.loads(kwargs["body"])["input"]["notebookId"]
            assert SeerWorkflowOutputLink.objects.filter(notebook_id=notebook_id).exists()
            return HTTPResponse(
                body=orjson.dumps({"id": str(uuid4()), "notebook": True}), status=200
            )

        with patch(
            "sentry.investigations.services.workflow_client.seer_autofix_default_connection_pool"
        ) as pool:
            pool.scheme, pool.host, pool.port = "http", "localhost", 9091
            pool.urlopen.side_effect = start
            with self.tasks(), self.captureOnCommitCallbacks(execute=True):
                self.run_task()
                self.set_action({"prompt": "Check the latest release."})
                self.run_task()

        top_issue.assert_not_called()
        pool.urlopen.assert_called_once()
        payload = orjson.loads(pool.urlopen.call_args.kwargs["body"])
        assert payload["workflow"] == "automation_prompt"
        (run,) = self.runs()
        assert run.status == SeerWorkflowRunStatus.RUNNING
        notebook = run.executions.get().output_links.get().notebook
        assert notebook is not None
        assert payload["input"] == {
            "prompt": prompt,
            "notebookId": str(notebook.id),
            "projectIds": [self.project.id],
        }
        assert notebook.source_type == NotebookSourceType.AUTOMATION
        assert notebook.created_by_service_account_id == self.config.service_account_id
        assert list(notebook.projects.all()) == [self.project]

    def failed_execution(self) -> SeerWorkflowRunExecution:
        (run,) = self.runs()
        assert run.status == SeerWorkflowRunStatus.FAILED
        (execution,) = SeerWorkflowRunExecution.objects.filter(run=run)
        assert execution.status == SeerWorkflowExecutionStatus.FAILED
        return execution

    @with_feature("organizations:investigations")
    @patch("sentry.seer.workflows.prompt.start_workflow_run")
    def test_prompt_requires_access_to_all_selected_projects(self, start: MagicMock) -> None:
        Factories.create_seer_workflow_config_project(self.config, self.project)
        self.set_action({"prompt": "Summarize recent errors."})
        self.set_prompt_service_account(project_ids=())

        with self.tasks(), self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        assert self.failed_execution().extras["error"]["code"] == "service_account_access_denied"
        assert not SeerWorkflowOutputLink.objects.exists()
        start.assert_not_called()

    @with_feature("organizations:investigations")
    @patch("sentry.seer.workflows.prompt.start_workflow_run")
    def test_empty_project_selection_cannot_become_org_wide(self, start: MagicMock) -> None:
        self.set_action({"prompt": "Summarize recent errors."})
        self.set_prompt_service_account(all_projects=True)
        self.config.update(filters={"all_projects": False})

        with self.tasks(), self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        assert self.failed_execution().extras["error"]["code"] == "no_projects"
        assert not SeerWorkflowOutputLink.objects.exists()
        start.assert_not_called()

    @with_feature("organizations:investigations")
    @patch("sentry.seer.workflows.prompt.start_workflow_run")
    def test_prompt_rejected_by_seer_fails_the_run(self, start: MagicMock) -> None:
        Factories.create_seer_workflow_config_project(self.config, self.project)
        self.set_action({"prompt": "Summarize recent errors."})
        self.set_prompt_service_account(project_ids=(self.project.id,))
        start.return_value = Response({"detail": "Conflicting workflow request."}, status=409)

        with self.tasks(), self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        assert self.failed_execution().extras["error"]["code"] == "dispatch_failed"

    @with_feature("organizations:investigations")
    @patch("sentry.seer.workflows.prompt.start_workflow_run")
    def test_prompt_start_retries_into_the_same_notebook(self, start: MagicMock) -> None:
        Factories.create_seer_workflow_config_project(self.config, self.project)
        self.set_action({"prompt": "Summarize recent errors."})
        self.set_prompt_service_account(project_ids=(self.project.id,))
        with (
            patch.object(start_automation_prompt, "delay") as enqueue,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.run_task()
        task_kwargs = enqueue.call_args.kwargs

        start.return_value = Response({"detail": "Could not reach Seer."}, status=502)
        with pytest.raises(SeerApiError):
            start_automation_prompt(**task_kwargs)
        start.return_value = Response({"id": str(uuid4()), "notebook": True})
        start_automation_prompt(**task_kwargs)

        (run,) = self.runs()
        assert run.status == SeerWorkflowRunStatus.RUNNING
        notebook = Notebook.objects.get(source_type=NotebookSourceType.AUTOMATION)
        assert run.executions.get().output_links.get().notebook == notebook
        first, second = (attempt.args[0] for attempt in start.call_args_list)
        assert first == second

    @with_feature(["organizations:investigations", PROMPT_SECTIONS_FEATURE])
    @patch("sentry.seer.workflows.prompt_sections.run_oneshot")
    @patch("sentry.seer.workflows.prompt.start_workflow_run")
    def test_prompt_start_retry_reuses_the_same_formatted_prompt(
        self, start: MagicMock, oneshot: MagicMock
    ) -> None:
        Factories.create_seer_workflow_config_project(self.config, self.project)
        prompt = "List noisy issues."
        self.set_action({"prompt": prompt})
        self.set_prompt_service_account(project_ids=(self.project.id,))
        columns = [
            {"name": "issue", "type": "string", "description": "Issue title."},
            {"name": "count", "type": "integer", "description": "Event count."},
        ]
        schema = {
            "reportSections": ["Noisy issues"],
            "outputSchema": {
                "fields": [
                    {
                        "name": "issues",
                        "type": "records",
                        "description": "Issues by event count.",
                        "columns": columns,
                    }
                ]
            },
        }
        oneshot.return_value = schema
        with (
            patch.object(start_automation_prompt, "delay") as enqueue,
            self.tasks(),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.run_task()
        task_kwargs = enqueue.call_args.kwargs

        start.return_value = Response({"detail": "Could not reach Seer."}, status=502)
        with pytest.raises(SeerApiError):
            start_automation_prompt(**task_kwargs)
        self.set_action({"prompt": "A different prompt."})
        start.return_value = Response({"id": str(uuid4()), "notebook": True})
        start_automation_prompt(**task_kwargs)

        first, second = (attempt.args[0] for attempt in start.call_args_list)
        assert first == second
        assert first["workflow"] == "automation_prompt"
        assert set(first["input"]) == {"prompt", "notebookId", "projectIds"}
        formatted = first["input"]["prompt"]
        assert formatted.startswith(f"{prompt}\n\n")
        (section,) = orjson.loads(
            formatted.split("<output_sections>")[1].split("</output_sections>")[0]
        )
        assert section["title"] == "Noisy issues"
        assert section["columns"] == columns
        oneshot.assert_called_once()

    @with_feature(["organizations:investigations", PROMPT_SECTIONS_FEATURE])
    @patch("sentry.seer.workflows.prompt_sections.run_oneshot")
    @patch("sentry.seer.workflows.prompt.start_workflow_run")
    def test_prompt_start_retry_sends_the_same_prompt_without_a_schema(
        self, start: MagicMock, oneshot: MagicMock
    ) -> None:
        Factories.create_seer_workflow_config_project(self.config, self.project)
        self.set_action({"prompt": "Summarize recent errors."})
        self.set_prompt_service_account(project_ids=(self.project.id,))
        oneshot.side_effect = SeerApiError("Unknown oneshot_id", 400)
        with (
            patch.object(start_automation_prompt, "delay") as enqueue,
            self.tasks(),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.run_task()
        task_kwargs = enqueue.call_args.kwargs

        oneshot.side_effect = None
        oneshot.return_value = {
            "reportSections": ["Errors"],
            "outputSchema": {
                "fields": [{"name": "errors", "type": "strings", "description": "Recent errors."}]
            },
        }
        start.return_value = Response({"detail": "Could not reach Seer."}, status=502)
        with pytest.raises(SeerApiError):
            start_automation_prompt(**task_kwargs)
        start.return_value = Response({"id": str(uuid4()), "notebook": True})
        start_automation_prompt(**task_kwargs)

        first, second = (attempt.args[0] for attempt in start.call_args_list)
        assert first == second
        assert first["input"]["prompt"] == "Summarize recent errors."
        assert first["workflow"] == "automation_prompt"
        assert set(first["input"]) == {"prompt", "notebookId", "projectIds"}
        oneshot.assert_called_once()

    @patch("sentry.seer.workflows.scheduled.top_issue_by_volume")
    def test_unknown_skill_does_not_run_autofix(self, top_issue: MagicMock) -> None:
        Action.objects.filter(
            type=Action.Type.SEER_INVESTIGATION,
            **{ACTION_WORKFLOW_ID: self.config.backing_workflow_id},
        ).update(data={"skill": "future_skill"})

        with self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        assert self.failed_execution().extras["error"]["code"] == "dispatch_failed"
        top_issue.assert_not_called()

    def set_prompt_service_account(
        self, *, project_ids: tuple[int, ...] = (), all_projects: bool = False
    ) -> None:
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization,
                scope_list=["org:read", "seer:write"],
                project_ids=project_ids,
                all_projects=all_projects,
            )
        self.config.update(service_account_id=account.id)

    def set_action(self, settings: SeerInvestigationActionData) -> None:
        workflow = SeerWorkflow(config_id=self.config.id, organization_id=self.organization.id)
        with workflow.update_config() as update:
            update.set_action_settings(settings)

    @patch("sentry.seer.workflows.scheduled.client.post")
    def test_agentic_triage_does_not_start_without_service_account(self, post: MagicMock) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        execution = self.failed_execution()
        assert execution.extras["error"]["code"] == "service_account_unavailable"
        post.assert_not_called()

    @patch("sentry.seer.workflows.scheduled.client.post")
    @patch("sentry.seer.workflows.scheduled.top_issue_by_volume", return_value=TOP_ISSUE)
    def test_agentic_triage_failed_start(self, _: MagicMock, post: MagicMock) -> None:
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization, project_ids=[self.project.id]
            )
        self.config.update(service_account_id=account.id)
        post.side_effect = client.ApiError(409, {"detail": "Conflicting workflow request."})

        with self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        execution = self.failed_execution()
        assert execution.extras["error"]["code"] == "dispatch_failed"
        assert not SeerWorkflowOutputLink.objects.filter(execution=execution).exists()

    @patch("sentry.seer.workflows.scheduled.client.post")
    @patch("sentry.seer.workflows.scheduled.top_issue_by_volume", return_value=TOP_ISSUE)
    def test_agentic_triage_fails_without_notebook_id(self, _: MagicMock, post: MagicMock) -> None:
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization, project_ids=[self.project.id]
            )
        self.config.update(service_account_id=account.id)
        post.return_value.data = {"id": str(uuid4()), "notebook": False, "notebookId": None}

        with self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        execution = self.failed_execution()
        assert execution.extras["error"]["code"] == "output_unavailable"
        assert not SeerWorkflowOutputLink.objects.filter(execution=execution).exists()

    @patch("sentry.seer.workflows.scheduled.client.post")
    @patch("sentry.seer.workflows.scheduled.top_issue_by_volume", return_value=None)
    def test_agentic_triage_does_not_start_without_an_issue(
        self, _: MagicMock, post: MagicMock
    ) -> None:
        with outbox_runner():
            account = self.create_service_account(
                organization=self.organization, project_ids=[self.project.id]
            )
        self.config.update(service_account_id=account.id)

        with self.captureOnCommitCallbacks(execute=True):
            self.run_task()

        execution = self.failed_execution()
        assert execution.extras["error"]["code"] == "no_issue"
        post.assert_not_called()

    def configure_slack(self, integration_id: int) -> None:
        destination = {
            "integration_id": integration_id,
            "channel_id": "C123",
            "channel_name": "ops",
        }
        self.config.update(extras=self.config.extras | {"slack_destination": destination})

    @override_options(
        {TRACKING_KILLSWITCH_OPTION_KEY: [NotificationSource.SEER_AUTOMATION_RUN_STARTED]}
    )
    @patch("sentry.integrations.slack.integration.SlackIntegration.send_notification")
    def test_completed_run_announces_once_in_original_channel(self, send: MagicMock) -> None:
        integration = self.create_integration(
            self.organization, provider="slack", external_id="T123"
        )
        self.configure_slack(integration.id)
        with (
            patch.object(announce_workflow_run, "delay") as enqueue,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.run_task()
        (run,) = self.runs()
        enqueue.assert_called_once_with(organization_id=self.organization.id, run_id=run.id)
        self.config.update(extras=DAILY)

        send.side_effect = [
            IntegrationConfigurationError(message="ratelimited", error_code=429),
            {"ts": "10.1", "channel": "C123"},
        ]
        with pytest.raises(RetrySlackAnnouncement):
            announce_workflow_run(organization_id=self.organization.id, run_id=run.id)
        announce_workflow_run(organization_id=self.organization.id, run_id=run.id)
        announce_workflow_run(organization_id=self.organization.id, run_id=run.id)
        assert send.call_count == 2
        target, message = send.call_args.args
        assert target.resource_id == "C123"
        (section,) = message["blocks"]
        assert section.text.text.endswith("* started a run")
        assert section.accessory.text.text == "View runs"
        assert section.accessory.url.endswith(f"/seer/automations/{self.config.id}/runs/")

    @override_options(
        {TRACKING_KILLSWITCH_OPTION_KEY: [NotificationSource.SEER_AUTOMATION_RUN_STARTED]}
    )
    @patch("sentry.seer.entrypoints.operator.process_investigation_updates.delay")
    @patch("sentry.integrations.slack.integration.SlackIntegration.update_message")
    @patch(
        "sentry.integrations.slack.integration.SlackIntegration.send_notification",
        return_value={"ts": "10.1", "channel": "C123"},
    )
    def test_run_message_links_its_investigation_once_linked(
        self, send: MagicMock, update: MagicMock, _: MagicMock
    ) -> None:
        integration = self.create_integration(
            self.organization, provider="slack", external_id="T123"
        )
        self.configure_slack(integration.id)
        self.run_task()
        (run,) = self.runs()
        announce_workflow_run(organization_id=self.organization.id, run_id=run.id)
        send.assert_called_once()

        execution = Factories.create_seer_workflow_run_execution(run)
        notebook = self.create_notebook(organization=self.organization)
        with (
            patch.object(announce_workflow_run, "delay") as enqueue,
            self.captureOnCommitCallbacks(execute=True),
        ):
            SeerWorkflowRunLifecycle(
                run_id=run.id, organization_id=self.organization.id
            ).link_output(execution_id=execution.id, notebook_id=notebook.id)
        enqueue.assert_called_once_with(organization_id=self.organization.id, run_id=run.id)
        announce_workflow_run(organization_id=self.organization.id, run_id=run.id)
        announce_workflow_run(organization_id=self.organization.id, run_id=run.id)

        send.assert_called_once()
        update.assert_called_once()
        assert update.call_args.kwargs["channel_id"] == "C123"
        assert update.call_args.kwargs["message_ts"] == "10.1"
        (section,) = update.call_args.kwargs["renderable"]["blocks"]
        assert section.accessory.text.text == "View investigation"
        assert section.accessory.url == notebook.get_absolute_url()

    @patch("sentry.integrations.slack.integration.SlackIntegration.send_notification")
    def test_run_skips_foreign_workspace(self, send: MagicMock) -> None:
        foreign = self.create_integration(
            self.create_organization(), provider="slack", external_id="T456"
        )
        self.configure_slack(foreign.id)
        self.run_task()
        (run,) = self.runs()
        announce_workflow_run(organization_id=self.organization.id, run_id=run.id)
        send.assert_not_called()

    def test_run_skips_workspace_without_token(self) -> None:
        integration = self.create_integration(
            self.organization, provider="slack", external_id="T123", metadata={}
        )
        self.configure_slack(integration.id)
        self.run_task()
        (run,) = self.runs()

        announce_workflow_run(organization_id=self.organization.id, run_id=run.id)

        assert not NotificationThread.objects.filter(
            object_type=NotificationThreadObjectType.SEER_WORKFLOW_RUN, object_id=run.id
        ).exists()

    def test_start_rollback_does_not_announce(self) -> None:
        self.configure_slack(123)
        with (
            patch.object(announce_workflow_run, "delay") as enqueue,
            self.captureOnCommitCallbacks(execute=True),
        ):
            db = router.db_for_write(SeerWorkflowRun)
            with transaction.atomic(using=db):
                self.run_task()
                transaction.set_rollback(True, using=db)
        enqueue.assert_not_called()

    def test_repeated_firing_records_one_run(self) -> None:
        self.run_task()
        self.run_task()

        assert len(self.runs()) == 1

    def test_execution_disabled_keeps_schedule_without_admitting_a_run(self) -> None:
        with self.feature({SCHEDULED_EXECUTION_FEATURE: False}):
            self.run_task()

        assert self.runs() == []
        assert self.is_scheduled()

    def test_feature_disabled_keeps_the_schedule(self) -> None:
        with self.feature({"organizations:seer-automations": False}):
            self.run_task()

        assert self.runs() == []
        assert self.is_scheduled()

    def test_disabled_config_clears_its_stale_schedule(self) -> None:
        # Disabled without going through update_config, so the schedule was left behind.
        assert self.config.backing_workflow is not None
        Workflow.objects.filter(id=self.config.backing_workflow_id).update(enabled=False)

        self.run_task()

        assert self.runs() == []
        assert not self.is_scheduled()

    def test_deleted_config_clears_its_stale_schedule(self) -> None:
        config_id = self.config.id
        self.config.delete()

        self.run_task(config_id)

        assert not self.is_scheduled(config_id)

    def test_config_from_another_organization_is_ignored(self) -> None:
        other = Factories.create_seer_workflow_config(
            self.create_organization(),
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            extras=DAILY,
        )
        enable(other)

        self.run_task(other.id)

        assert not SeerWorkflowRun.objects.filter(workflow_config_id=other.id).exists()
        assert get_schedules(
            organization_id=other.organization_id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_ids=[other.id],
        )


@with_feature("organizations:seer-automations")
class ScheduledAutomationEndToEndTest(TestCase):
    @patch("sentry.seer.workflows.scheduled.logger.info")
    def test_cadence_tick_reaches_disabled_execution_without_creating_history(
        self, mock_log: MagicMock
    ) -> None:
        with freeze_time(SCHEDULED_FOR - timedelta(hours=1)):
            config = Factories.create_seer_workflow_config(
                self.organization,
                strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
                extras=DAILY,
            )
            enable(config)
        (scheduled,) = get_schedules(
            organization_id=self.organization.id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_ids=[config.id],
        ).values()
        assert scheduled.next_scheduled_for == SCHEDULED_FOR
        assert scheduled.next_fire_at is not None

        with (
            freeze_time(scheduled.next_fire_at),
            override_options({"cadence.tick.enabled": True}),
            self.tasks(),
        ):
            cadence_tick()

        assert not SeerWorkflowRun.objects.filter(workflow_config_id=config.id).exists()
        assert not SeerWorkflowRunExecution.objects.filter(
            run__workflow_config_id=config.id
        ).exists()
        mock_log.assert_called_once_with(
            "seer.workflow.scheduled_run",
            extra={
                "organization_id": self.organization.id,
                "config_id": config.id,
                "scheduled_for": SCHEDULED_FOR.isoformat(),
                "outcome": "ignored",
                "reason": "execution_disabled",
                "run_id": None,
            },
        )
        (info,) = get_schedules(
            organization_id=self.organization.id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_ids=[config.id],
        ).values()
        assert info.next_scheduled_for == SCHEDULED_FOR + timedelta(days=1)


class ScheduleForTest(TestCase):
    def test_config_without_cron_schedules_is_unscheduled(self) -> None:
        config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION, enabled=True
        )
        assert schedule_for(config) is None

    def test_config_runs_on_its_cron_schedule(self) -> None:
        config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            enabled=True,
            extras={"trigger_settings": {"cron_schedules": [{"crontab": "0 9 * * 1"}]}},
        )
        assert schedule_for(config) == cron("0 9 * * 1")

    def test_config_cron_is_evaluated_in_its_timezone(self) -> None:
        config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            enabled=True,
            extras={
                "trigger_settings": {
                    "cron_schedules": [{"crontab": "0 9 * * 1", "timezone": "America/New_York"}]
                }
            },
        )
        assert schedule_for(config) == cron("0 9 * * 1", "America/New_York")

    def test_only_the_first_cron_schedule_is_used(self) -> None:
        config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            enabled=True,
            extras={
                "trigger_settings": {
                    "cron_schedules": [
                        {"crontab": "0 9 * * 1", "timezone": "America/New_York"},
                        {"crontab": "0 18 * * 5", "timezone": "Asia/Tokyo"},
                    ]
                }
            },
        )
        assert schedule_for(config) == cron("0 9 * * 1", "America/New_York")

    def test_disabled_config_is_unscheduled(self) -> None:
        config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION, enabled=False
        )
        assert schedule_for(config) is None


class SyncScheduleTest(TestCase):
    def next_run(self, config: SeerWorkflowConfig) -> datetime | None:
        info = get_schedules(
            organization_id=config.organization_id,
            trigger_type=ScheduledTriggerType.SEER_WORKFLOW,
            target_ids=[config.id],
        ).get(config.id)
        return info.next_scheduled_for if info else None

    @freeze_time("2024-03-09 12:00:00")
    def test_sets_and_clears(self) -> None:
        config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            enabled=True,
            extras=DAILY,
        )

        sync_schedule(config)
        assert self.next_run(config) == datetime(2024, 3, 10, 10, 0, tzinfo=UTC)

        assert config.backing_workflow is not None
        config.backing_workflow.enabled = False
        sync_schedule(config)
        assert self.next_run(config) is None


class TopIssueByVolumeTest(TestCase, SnubaTestCase):
    def setUp(self) -> None:
        super().setUp()

    def top_issue(self) -> dict[str, Any] | None:
        return top_issue_by_volume(self.organization.id, [self.project])

    def store_events(self, fingerprint: str, count: int, **kwargs: Any) -> Group:
        for _ in range(count):
            event = self.store_event(
                data={
                    "fingerprint": [fingerprint],
                    "timestamp": kwargs.get("timestamp", before_now(minutes=5)).isoformat(),
                    "message": fingerprint,
                    "culprit": "app.views.checkout",
                },
                project_id=kwargs.get("project_id", self.project.id),
            )
        assert event.group is not None
        return event.group

    def test_returns_the_issue_with_the_most_events(self) -> None:
        self.store_events("quiet", 1)
        loud = self.store_events("loud", 3)

        assert self.top_issue() == {
            "group_id": loud.id,
            "short_id": loud.qualified_short_id,
            "title": loud.title,
            "culprit": "app.views.checkout",
            "project_id": self.project.id,
        }

    def test_counts_only_events_in_the_last_6_hours(self) -> None:
        recent = self.store_events("recent", 2)
        self.store_events("old", 5, timestamp=before_now(hours=7))

        issue = self.top_issue()

        assert issue is not None and issue["group_id"] == recent.id

    def test_ignores_projects_outside_the_given_projects(self) -> None:
        in_scope = self.store_events("in-scope", 1)
        other = self.create_project(organization=self.organization)
        self.store_events("out-of-scope", 5, project_id=other.id)

        issue = self.top_issue()

        assert issue is not None and issue["group_id"] == in_scope.id

    def test_returns_none_when_the_only_issue_is_in_another_project(self) -> None:
        other = self.create_project(organization=self.organization)
        self.store_events("out-of-scope", 5, project_id=other.id)

        assert self.top_issue() is None

    def test_returns_none_without_projects(self) -> None:
        self.store_events("unscoped", 1)

        assert top_issue_by_volume(self.organization.id, []) is None

    def test_ignores_resolved_issues(self) -> None:
        unresolved = self.store_events("unresolved", 1)
        resolved = self.store_events("resolved", 5)
        resolved.update(status=GroupStatus.RESOLVED, substatus=None)

        issue = self.top_issue()

        assert issue is not None and issue["group_id"] == unresolved.id

    def test_returns_none_without_recent_issues(self) -> None:
        assert self.top_issue() is None
