from unittest.mock import MagicMock, patch

from django.test import override_settings

from sentry.notebooks.models import NotebookBlockExecutionStatus
from sentry.notebooks.tasks import dispatch_notebook_execution
from sentry.testutils.cases import TestCase


class DispatchNotebookExecutionTest(TestCase):
    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.seer.agent.client_utils.agent_connection_pool.urlopen")
    def test_queued_dispatch_fails_without_calling_seer(self, urlopen: MagicMock) -> None:
        notebook = self.create_notebook(organization=self.organization, created_by=self.user)
        block = self.create_notebook_block(notebook=notebook, kind="text", prompt="Explain")
        execution = self.create_notebook_block_execution(
            block=block,
            executor="text_generation",
            status=NotebookBlockExecutionStatus.PENDING,
            block_version=block.version,
            triggered_by_id=self.user.id,
        )

        dispatch_notebook_execution(execution.id)

        execution.refresh_from_db()
        assert execution.status == NotebookBlockExecutionStatus.FAILED
        urlopen.assert_not_called()
