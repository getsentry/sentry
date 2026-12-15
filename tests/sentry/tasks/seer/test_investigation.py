from __future__ import annotations

from uuid import uuid4

from sentry.investigations.models import (
    InvestigationOrchestrationCommandStatus,
    InvestigationOrchestrationStatus,
)
from sentry.tasks.seer.investigation import (
    dispatch_investigation_orchestration_commands,
    dispatch_investigation_orchestration_create,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class OldEngineDispatchTest(TestCase):
    def test_create_fails_the_run(self) -> None:
        _, run = self.create_legacy_investigation(self.organization, self.user)

        dispatch_investigation_orchestration_create(run.id)

        run.refresh_from_db()
        assert run.status == InvestigationOrchestrationStatus.FAILED
        assert run.projection["status"] == InvestigationOrchestrationStatus.FAILED
        assert run.error is not None
        assert run.error["retryable"] is False

    def test_commands_fail_the_queued_commands(self) -> None:
        _, run = self.create_legacy_investigation(self.organization, self.user)
        queued = [
            self.create_investigation_orchestration_command(
                orchestration_run=run,
                request_id=uuid4(),
                expected_workflow_version=1,
                type="provide_input",
                status=status,
            )
            for status in (
                InvestigationOrchestrationCommandStatus.ACCEPTED,
                InvestigationOrchestrationCommandStatus.DISPATCHED,
            )
        ]
        acknowledged = self.create_investigation_orchestration_command(
            orchestration_run=run,
            request_id=uuid4(),
            expected_workflow_version=1,
            type="provide_input",
            status=InvestigationOrchestrationCommandStatus.ACKNOWLEDGED,
        )

        dispatch_investigation_orchestration_commands(run.id)

        for command in queued:
            command.refresh_from_db()
            assert command.status == InvestigationOrchestrationCommandStatus.FAILED
            assert command.error is not None
            assert command.error["retryable"] is False
        acknowledged.refresh_from_db()
        assert acknowledged.status == InvestigationOrchestrationCommandStatus.ACKNOWLEDGED
