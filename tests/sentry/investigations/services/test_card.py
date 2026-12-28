from datetime import timedelta

from django.utils import timezone

from sentry.investigations.models import WorkflowRun
from sentry.investigations.services.card import (
    InvestigationCardFields,
    get_investigation_card_fields,
    get_status,
)
from sentry.notebooks.models.notebook import NotebookStatus
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test
from tests.sentry.integrations.slack.work_objects.test_investigations import tag_participants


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


@cell_silo_test
class InvestigationCardFieldsTest(TestCase):
    def setUp(self) -> None:
        self.notebook = self.create_notebook(
            organization=self.organization,
            title="Checkout latency spike",
            summary="A deploy slowed checkout.",
        )

    def test_draft(self) -> None:
        self.notebook.update(summary="")

        assert get_investigation_card_fields(self.notebook) == InvestigationCardFields(
            title="Checkout latency spike",
            summary=None,
            status="Draft",
            participants=[],
            chart_url=None,
            chart_alt_text="Breached metric",
            last_modified=self.notebook.date_updated,
            next_step=None,
        )

    def test_latest_run(self) -> None:
        run = self.create_workflow_run(
            organization=self.organization, user=self.user, status="succeeded"
        )
        binding = self.create_notebook_workflow_run(self.notebook, run)
        tag_participants(self, run, [{"name": "Helly R.", "email": "helly@example.com"}])
        run.update(date_updated=timezone.now() + timedelta(minutes=5))
        self.create_notebook_action_request(
            self.notebook, workflow_run=binding, key="current", primary=True, title="Roll back"
        )

        card = get_investigation_card_fields(self.notebook)

        assert card.summary == "A deploy slowed checkout."
        assert card.status == "Complete"
        assert card.participants == [{"name": "Helly R.", "email": "helly@example.com"}]
        assert card.last_modified == run.date_updated
        # The next step costs a query, so only callers that show it get it.
        assert card.next_step is None
        assert (
            get_investigation_card_fields(self.notebook, include_next_step=True).next_step
            == "Roll back"
        )
