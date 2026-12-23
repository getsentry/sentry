from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.card import get_status
from sentry.notebooks.models.notebook import NotebookStatus
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test


@cell_silo_test
class GetStatusTest(TestCase):
    def setUp(self) -> None:
        self.notebook = self.create_notebook(
            organization=self.organization, title="Checkout latency spike"
        )

    def start_run(self, status: str = "running") -> WorkflowRun:
        run = self.create_workflow_run(
            organization=self.organization, user=self.user, status=status
        )
        self.create_notebook_workflow_run(self.notebook, run)
        return run

    def test_status_follows_the_latest_run(self) -> None:
        assert get_status(notebook=self.notebook, run=None) == "Draft"

        run = self.start_run()
        for status, expected in [
            ("pending", "Investigating"),
            ("running", "Investigating"),
            ("awaiting_input", "Needs Input"),
            ("succeeded", "Complete"),
            ("failed", "Failed"),
            ("cancelled", "Cancelled"),
        ]:
            run.update(checkpoint={**run.checkpoint, "status": status})
            assert get_status(notebook=self.notebook, run=run) == expected

        self.notebook.update(status=NotebookStatus.ARCHIVED)
        assert get_status(notebook=self.notebook, run=run) == "Archived"
