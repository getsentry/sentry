from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone
from pydantic import BaseModel

from sentry.models.organization import Organization
from sentry.seer.models.workflow import (
    SeerWorkflowExecutionExtras,
    SeerWorkflowExecutionStatus,
    SeerWorkflowRun,
    SeerWorkflowRunExecution,
    SeerWorkflowRunSource,
    SeerWorkflowRunStatus,
    SeerWorkflowStrategy,
    WorkflowRunError,
)
from sentry.seer.workflows.base import lock_config
from sentry.seer.workflows.definitions import get_definition
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer.workflows.tasks import expire_automation_executions
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import freeze_time


class RunInputs(BaseModel):
    issue_limit: int


TIMED_OUT = WorkflowRunError(code="timed_out", message="The automation did not finish in time.")


class ExpireAutomationExecutionsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.now = timezone.now().replace(microsecond=0)

    def create_execution(
        self,
        *,
        run_age: timedelta,
        execution_age: timedelta | None = None,
        organization: Organization | None = None,
    ) -> tuple[SeerWorkflowRunLifecycle, SeerWorkflowRunExecution]:
        """A running run whose single execution is queued; ages are relative to self.now."""
        organization = organization or self.organization
        config = Factories.create_seer_workflow_config(
            organization,
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            filters={"all_projects": True},
        )
        with freeze_time(self.now - run_age):
            with lock_config(organization.id, config.id) as locked:
                lifecycle = (
                    get_definition(locked.strategy)
                    .admit_run(
                        locked,
                        trigger_key="manual:test",
                        source=SeerWorkflowRunSource.MANUAL,
                        inputs=RunInputs(issue_limit=10),
                    )
                    .lifecycle
                )
            lifecycle.start()
        with freeze_time(self.now - (execution_age or run_age)):
            [execution] = lifecycle.create_executions([SeerWorkflowExecutionExtras()])
        return lifecycle, execution

    def create_running_execution(
        self,
        *,
        run_age: timedelta,
        execution_age: timedelta | None = None,
        organization: Organization | None = None,
    ) -> SeerWorkflowRunExecution:
        lifecycle, execution = self.create_execution(
            run_age=run_age, execution_age=execution_age, organization=organization
        )
        return lifecycle.start_execution(execution.id)

    def expire(self) -> None:
        with freeze_time(self.now):
            expire_automation_executions()

    def test_fails_stuck_executions_and_their_runs(self) -> None:
        other_organization = self.create_organization()
        first = self.create_running_execution(run_age=timedelta(hours=3))
        second = self.create_running_execution(
            run_age=timedelta(hours=2), organization=other_organization
        )

        self.expire()

        for execution in (first, second):
            execution.refresh_from_db()
            assert execution.status == SeerWorkflowExecutionStatus.FAILED
            assert execution.extras["error"] == TIMED_OUT.dict()
            assert execution.date_completed == self.now
            run = SeerWorkflowRun.objects.get(id=execution.run_id)
            assert run.status == SeerWorkflowRunStatus.FAILED
            assert run.date_completed == self.now
        assert first.run.organization_id == self.organization.id
        assert second.run.organization_id == other_organization.id

    def test_skips_executions_outside_the_window(self) -> None:
        under_deadline = self.create_running_execution(run_age=timedelta(minutes=89, seconds=59))
        run_too_old = self.create_running_execution(
            run_age=timedelta(hours=24, seconds=1), execution_age=timedelta(hours=2)
        )
        run_at_lookback = self.create_running_execution(
            run_age=timedelta(hours=23, minutes=59), execution_age=timedelta(minutes=90, seconds=1)
        )

        self.expire()

        for execution in (under_deadline, run_too_old):
            execution.refresh_from_db()
            assert execution.status == SeerWorkflowExecutionStatus.RUNNING
        run_at_lookback.refresh_from_db()
        assert run_at_lookback.status == SeerWorkflowExecutionStatus.FAILED

    def test_skips_executions_that_are_not_running(self) -> None:
        queued_lifecycle, queued = self.create_execution(run_age=timedelta(hours=3))
        complete_lifecycle, complete = self.create_execution(run_age=timedelta(hours=3))
        complete_lifecycle.start_execution(complete.id)
        complete_lifecycle.complete_execution(complete.id)
        failed_lifecycle, failed = self.create_execution(run_age=timedelta(hours=3))
        failed_lifecycle.start_execution(failed.id)
        other_error = WorkflowRunError(code="seer_error", message="Seer failed.")
        failed_lifecycle.complete_execution(failed.id, error=other_error)

        self.expire()

        queued.refresh_from_db()
        complete.refresh_from_db()
        failed.refresh_from_db()
        assert queued.status == SeerWorkflowExecutionStatus.QUEUED
        assert complete.status == SeerWorkflowExecutionStatus.COMPLETE
        assert complete.extras.get("error") is None
        assert failed.status == SeerWorkflowExecutionStatus.FAILED
        assert failed.extras["error"] == other_error.dict()

    def test_execution_finished_concurrently(self) -> None:
        first = self.create_running_execution(run_age=timedelta(hours=3))
        second = self.create_running_execution(run_age=timedelta(hours=2))
        real = SeerWorkflowRunLifecycle.complete_execution

        def racing(
            lifecycle: SeerWorkflowRunLifecycle,
            execution_id: int,
            *,
            error: WorkflowRunError | None = None,
        ) -> SeerWorkflowRunExecution:
            if execution_id == first.id:
                real(lifecycle, execution_id)
            return real(lifecycle, execution_id, error=error)

        with (
            patch.object(
                SeerWorkflowRunLifecycle, "complete_execution", autospec=True, side_effect=racing
            ),
            patch("sentry.seer.workflows.tasks.logger") as logger,
        ):
            self.expire()

        first.refresh_from_db()
        second.refresh_from_db()
        assert first.status == SeerWorkflowExecutionStatus.COMPLETE
        assert second.status == SeerWorkflowExecutionStatus.FAILED
        logger.info.assert_called_once_with(
            "seer.workflow.execution_completion_conflict", extra={"execution_id": first.id}
        )

    def test_batch_takes_oldest_runs_first(self) -> None:
        oldest = self.create_running_execution(run_age=timedelta(hours=4))
        newest = self.create_running_execution(run_age=timedelta(hours=2))
        middle = self.create_running_execution(run_age=timedelta(hours=3))

        with patch("sentry.seer.workflows.tasks.EXPIRY_BATCH_SIZE", 2):
            self.expire()

        oldest.refresh_from_db()
        middle.refresh_from_db()
        newest.refresh_from_db()
        assert oldest.status == SeerWorkflowExecutionStatus.FAILED
        assert middle.status == SeerWorkflowExecutionStatus.FAILED
        assert newest.status == SeerWorkflowExecutionStatus.RUNNING
