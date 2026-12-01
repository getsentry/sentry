from contextlib import AbstractContextManager, nullcontext
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.notebooks.models import NotebookBlockExecutionStatus, NotebookStatus
from sentry.notebooks.tasks import (
    InvalidTitleMetadata,
    dispatch_notebook_execution,
    generate_notebook_title,
)
from sentry.seer.models.run import SeerRun, SeerRunType
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.testutils.cases import TestCase
from sentry.utils import json
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    decode_viewer_context,
    viewer_context_scope,
)

METADATA = {
    "title": "Checkout errors",
    "summary": "Checkout errors crossed the threshold",
    "summary_description": "One endpoint drove most errors.",
}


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


@override_settings(SENTRY_SELF_HOSTED=False, SEER_API_SHARED_SECRET="a" * 32)
class GenerateNotebookTitleTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.notebook = self.create_notebook(
            organization=self.organization, created_by=self.user, title="Untitled investigation"
        )
        self.notebook.update(title_generation_status="pending")

    def assert_title_status(self, status: str) -> None:
        self.notebook.refresh_from_db()
        assert self.notebook.title_generation_status == status

    @patch("sentry.notebooks.agent.record_notebook_completed")
    @patch("sentry.notebooks.agent.record_title_generation_completed")
    @patch("sentry.seer.signed_seer_api.seer_autofix_default_connection_pool.urlopen")
    def test_request_is_signed_for_the_system(
        self, urlopen: MagicMock, record_title: MagicMock, record_notebook: MagicMock
    ) -> None:
        urlopen.return_value = MagicMock(status=200, data=json.dumps({"result": METADATA}).encode())
        callers = [
            Actor(type=ActorType.USER, actor_id=self.user.id),
            Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=1),
            Actor(type=ActorType.AGENT, actor_id=1, delegated_user_id=self.user.id),
        ]
        scopes: list[AbstractContextManager[None]] = [
            nullcontext(),
            *(
                viewer_context_scope(
                    ViewerContext(actor=caller, organization_id=self.organization.id)
                )
                for caller in callers
            ),
        ]
        for number, scope in enumerate(scopes, start=1):
            with self.subTest(caller=number):
                self.notebook.update(
                    title="Untitled investigation", title_generation_status="pending"
                )

                with scope:
                    generate_notebook_title(self.notebook.id)

                request = urlopen.call_args.kwargs
                viewer = decode_viewer_context(request["headers"]["X-Viewer-Context"])
                assert viewer.actor == Actor(type=ActorType.SYSTEM)
                assert viewer.organization_id == self.organization.id
                body = json.loads(request["body"])
                assert set(body) == {"oneshot_id", "payload"}
                assert body["oneshot_id"] == "notebook_metadata"
                assert set(body["payload"]) == {"context"}
                self.assert_title_status("completed")
                assert self.notebook.title == "Checkout errors"
                assert record_title.call_count == record_notebook.call_count == number
        assert not SeerRun.objects.exists()
        assert not CellOutbox.objects.filter(
            shard_identifier=self.organization.id, category=OutboxCategory.SEER_RUN_CREATE
        ).exists()

    def test_renamed_notebook_keeps_its_title(self) -> None:
        def rename(*args: Any, **kwargs: Any) -> dict[str, str]:
            type(self.notebook).objects.filter(id=self.notebook.id).update(title="My title")
            return METADATA

        with patch("sentry.notebooks.tasks.run_oneshot", side_effect=rename):
            generate_notebook_title(self.notebook.id)

        self.assert_title_status("completed")
        assert self.notebook.title == "My title"
        assert self.notebook.summary == METADATA["summary"]

    def test_notebook_archived_during_the_request_fails(self) -> None:
        def archive(*args: Any, **kwargs: Any) -> dict[str, str]:
            type(self.notebook).objects.filter(id=self.notebook.id).update(
                status=NotebookStatus.ARCHIVED
            )
            return METADATA

        with patch("sentry.notebooks.tasks.run_oneshot", side_effect=archive):
            generate_notebook_title(self.notebook.id)

        self.assert_title_status("failed")
        assert self.notebook.summary is None

    @patch("sentry.notebooks.tasks.run_oneshot")
    def test_unavailable_notebook_fails_without_calling_seer(self, run_oneshot: MagicMock) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)
        generate_notebook_title(self.notebook.id)
        self.assert_title_status("failed")

        self.organization.update_option("sentry:hide_ai_features", False)
        self.notebook.update(title_generation_status="pending", status=NotebookStatus.ARCHIVED)
        generate_notebook_title(self.notebook.id)
        self.assert_title_status("failed")
        run_oneshot.assert_not_called()

    @patch("sentry.notebooks.tasks.run_oneshot")
    def test_settled_or_linked_title_is_ignored(self, run_oneshot: MagicMock) -> None:
        self.notebook.update(title_generation_status="completed")
        generate_notebook_title(self.notebook.id)

        self.notebook.update(
            title_generation_status="pending",
            title_seer_run=self.create_seer_run(
                organization=self.organization, type=SeerRunType.EXPLORER
            ),
        )
        generate_notebook_title(self.notebook.id)

        run_oneshot.assert_not_called()
        self.assert_title_status("pending")

    @patch("sentry.notebooks.agent.record_title_generation_failed")
    def test_last_attempt_saves_the_failure(self, record_failed: MagicMock) -> None:
        too_long = {**METADATA, "title": "one two three four five six"}
        cases: list[tuple[Any, type[BaseException], str]] = [
            (SeerApiError("unknown one-shot", 400), SeerApiError, "seer_execution_failed"),
            (SeerApiError("unavailable", 503), SeerApiError, "seer_execution_failed"),
            (ProcessingDeadlineExceeded(), ProcessingDeadlineExceeded, "seer_execution_failed"),
            ({}, InvalidTitleMetadata, "invalid_result"),
            (too_long, InvalidTitleMetadata, "invalid_result"),
        ]
        for outcome, error, reason in cases:
            with self.subTest(error=error, reason=reason):
                self.notebook.update(title_generation_status="pending")
                with (
                    patch("sentry.notebooks.tasks.run_oneshot", side_effect=[outcome]),
                    patch(
                        "sentry.notebooks.tasks.current_task",
                        return_value=MagicMock(retries_remaining=False),
                    ),
                    pytest.raises(error),
                ):
                    generate_notebook_title(self.notebook.id)
                self.assert_title_status("failed")
                assert record_failed.call_args.kwargs["reason"] == reason

    def test_earlier_attempts_stay_pending(self) -> None:
        for error in (SeerApiError("unavailable", 503), ProcessingDeadlineExceeded()):
            with (
                self.subTest(error=error),
                patch("sentry.notebooks.tasks.run_oneshot", side_effect=error),
                patch(
                    "sentry.notebooks.tasks.current_task",
                    return_value=MagicMock(retries_remaining=True),
                ),
                pytest.raises(type(error)),
            ):
                generate_notebook_title(self.notebook.id)
            self.assert_title_status("pending")

    @patch("sentry.notebooks.tasks.has_seer_access", side_effect=RuntimeError("unavailable"))
    def test_access_check_error_without_task_context_fails(
        self, has_seer_access: MagicMock
    ) -> None:
        with pytest.raises(RuntimeError):
            generate_notebook_title(self.notebook.id)
        self.assert_title_status("failed")
