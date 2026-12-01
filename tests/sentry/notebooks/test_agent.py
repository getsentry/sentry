import importlib
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from django.test import override_settings
from django.utils import timezone

from sentry.api.serializers import serialize
from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.notebooks.agent import (
    InvestigationAgentCompletionHook,
    _maybe_start_title_generation,
    _parse_completion_metadata,
    build_title_context,
    sanitize_state,
    start_execution_run,
    synchronize_execution,
    synchronize_title,
    title_generation_preview,
)
from sentry.notebooks.endpoints.serializers.notebook import NotebookDetailsSerializer
from sentry.notebooks.models import NotebookBlockExecutionStatus
from sentry.notebooks.services.notebooks import (
    DEFAULT_NOTEBOOK_TITLE,
    default_notebook_title,
)
from sentry.notebooks.services.workflow import content_revision
from sentry.notebooks.telemetry import (
    record_execution_completed,
    record_notebook_completed,
)
from sentry.seer.agent.client_models import (
    MemoryBlock,
    Message,
    SeerRunState,
    ToolCall,
    ToolLink,
    ToolResult,
)
from sentry.seer.models.run import SeerRun, SeerRunType
from sentry.testutils.cases import TestCase
from sentry.utils import json


def state(*, blocks: list[MemoryBlock], status: str = "completed") -> SeerRunState:
    return SeerRunState(
        run_id=42,
        blocks=blocks,
        status=status,
        updated_at="2026-08-03T00:00:00Z",
    )


def completion_metadata(
    *,
    title: str = "Daily error volume spike",
    summary: str = "Error volume crossed threshold",
    description: str = "One endpoint drove most errors.\nRoll back the latest endpoint change.",
) -> str:
    return json.dumps(
        {
            "title": title,
            "summary": summary,
            "summary_description": description,
        }
    )


def test_completion_metadata_accepts_concise_variable_summary_lengths() -> None:
    assert (
        _parse_completion_metadata(completion_metadata(summary="Error threshold exceeded"))
        is not None
    )


def test_completion_metadata_accepts_single_line_description() -> None:
    assert (
        _parse_completion_metadata(
            completion_metadata(description="Checkout errors came from one endpoint.")
        )
        is not None
    )


def test_completion_metadata_ignores_extra_keys() -> None:
    payload = json.loads(completion_metadata())
    payload["confidence"] = 0.9

    metadata = _parse_completion_metadata(json.dumps(payload))

    assert metadata == {
        "title": "Daily error volume spike",
        "summary": "Error volume crossed threshold",
        "summary_description": (
            "One endpoint drove most errors.\nRoll back the latest endpoint change."
        ),
    }
    assert (
        _parse_completion_metadata(
            completion_metadata(summary="Error volume crossed the configured alert threshold")
        )
        is not None
    )


def test_completion_hook_path_resolves_to_the_hook() -> None:
    module_name, class_name = InvestigationAgentCompletionHook.get_module_path().rsplit(".", 1)
    module = importlib.import_module(module_name)
    assert getattr(module, class_name) is InvestigationAgentCompletionHook


class NotebookAgentTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.notebook = self.create_notebook(
            organization=self.organization,
            created_by=self.user,
            title="Already titled",
        )
        self.block = self.create_notebook_block(
            notebook=self.notebook,
            kind="query",
            prompt="Count errors",
        )
        self.seer_run = self.create_seer_run(
            organization=self.organization,
            type=SeerRunType.EXPLORER,
            seer_run_state_id=42,
        )
        self.execution = self.create_notebook_block_execution(
            block=self.block,
            seer_run=self.seer_run,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.RUNNING,
            block_version=self.block.version,
            input_snapshot={
                "projectIds": [self.project.id],
                "projectSlugs": [self.project.slug],
            },
        )
        self.block.current_execution = self.execution
        self.block.save(update_fields=["current_execution"])

    def test_completed_query_keeps_result_and_source_projects(self) -> None:
        before = content_revision(self.notebook)
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="query",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args=json.dumps(
                                    {
                                        "code": (
                                            "sentry.telemetry_live_search("
                                            "'count errors', 'errors', "
                                            f"project_slugs=['{self.project.slug}'])"
                                        )
                                    }
                                ),
                            )
                        ],
                    ),
                    tool_results=[
                        ToolResult(
                            tool_call_id="call",
                            tool_call_function="sentry_api_execute",
                            content=(
                                '<UNTRUSTED_DATA source="sentry_api" trust="UNTRUSTED">\n'
                                "{'result': '12 errors', 'link_params': "
                                "{'dataset': 'errors', 'query': 'is:unresolved', 'stats_period': '6d', "
                                f"'project_slugs': ['{self.project.slug}']}}}}\n"
                                "</UNTRUSTED_DATA>"
                            ),
                        )
                    ],
                ),
                MemoryBlock(
                    id="result",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content=(
                            '{"tableMarkdown":"| Errors |\\n| ---: |\\n| 12 |",'
                            '"chart":null,"preferredView":"table","isEmpty":false,'
                            '"chartUnavailableReason":"A chart is not useful."}'
                        ),
                    ),
                ),
            ]
        )

        synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        self.block.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.COMPLETED
        assert self.execution.result is not None
        assert self.execution.result["tableMarkdown"].startswith("| Errors |")
        assert self.execution.result["queryLinks"][0]["kind"] == "telemetry"
        params = self.execution.result["queryLinks"][0]["params"]
        assert params["start"] == (self.execution.date_added - timedelta(days=6)).isoformat()
        assert params["end"] == self.execution.date_added.isoformat()
        assert "stats_period" not in params
        assert list(self.execution.data_projects.all()) == [self.project]
        assert self.block.result_execution == self.execution
        revision = serialize(self.notebook, self.user, NotebookDetailsSerializer())[
            "contentRevision"
        ]
        assert revision == content_revision(self.notebook)
        assert revision != before

    def test_completed_text_keeps_snapshotted_context_projects(self) -> None:
        self.block.kind = "text"
        self.block.save(update_fields=["kind"])
        self.execution.input_snapshot = {"contextDataProjectIds": [self.project.id]}
        self.execution.save(update_fields=["input_snapshot"])
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="result",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content='{"markdown":"Checkout errors increased after deployment."}',
                    ),
                )
            ]
        )

        synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.COMPLETED
        assert list(self.execution.data_projects.all()) == [self.project]

    def test_completion_does_not_start_other_blocks(self) -> None:
        self.create_notebook_project(notebook=self.notebook, project=self.project)
        other = self.create_notebook_block(
            notebook=self.notebook,
            position=1,
            kind="query",
            prompt="Count releases",
            config={"autoRun": True},
        )
        self.block.update(kind="text")
        self.execution.update(triggered_by_id=self.user.id)

        synchronize_execution(
            self.execution,
            state(
                blocks=[
                    MemoryBlock(
                        id="result",
                        timestamp="2026-08-03T00:00:00Z",
                        message=Message(role="assistant", content="Checkout errors increased."),
                    )
                ]
            ),
        )

        self.execution.refresh_from_db()
        other.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.COMPLETED
        assert other.current_execution is None

    def test_completed_query_keeps_reused_result_projects(self) -> None:
        original_links = [
            {
                "kind": "telemetry",
                "params": {
                    "dataset": "errors",
                    "query": "",
                    "start": "2025-08-01T00:00:00Z",
                    "end": "2025-08-07T00:00:00Z",
                },
            }
        ]
        self.execution.input_snapshot["projectIds"] = []
        self.execution.input_snapshot["contextDataProjectIds"] = [self.project.id]
        self.execution.input_snapshot["context"] = [
            {"currentBlock": True, "result": {"queryLinks": original_links}}
        ]
        self.execution.save(update_fields=["input_snapshot"])
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="result",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content=(
                            '{"tableMarkdown":"| Errors |\\n| ---: |\\n| 12 |",'
                            '"chart":null,"preferredView":"table","isEmpty":false,'
                            '"chartUnavailableReason":"Reused the previous result."}'
                        ),
                    ),
                )
            ]
        )

        synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.COMPLETED
        assert list(self.execution.data_projects.all()) == [self.project]
        assert self.execution.result is not None
        assert self.execution.result["queryLinks"] == original_links

    def test_start_run_requests_a_final_response_without_an_artifact_writer(self) -> None:
        client = MagicMock()
        self.execution.input_snapshot["source"] = {
            "snapshot": {
                "monitor": {"name": "Checkout errors"},
                "analysisWindow": {"breachStart": "2026-08-01T00:00:00+00:00"},
            }
        }

        start_execution_run(self.execution, self.organization, client)

        prompt = client.start_run.call_args.args[0]
        options = client.start_run.call_args.kwargs
        assert "write or save the result" in prompt
        assert "project_slugs as a literal list of string values" in prompt
        assert "Never build that argument from a variable" in prompt
        assert "Do not import sentry, sentry_sdk, or tool input types" in prompt
        assert 'title="Error volume"' in prompt
        assert "inline plain dictionaries" in prompt
        assert 'x_axis="time", y_axis_unit="number"' in prompt
        assert "offset-bearing ISO 8601 timestamps" in prompt
        assert "source.snapshot" in prompt
        assert "do not report them missing merely because parameters is empty" in prompt
        assert "first character must be { and the last character must be }" in prompt
        assert "Do not wrap the object in a Markdown code fence" in prompt
        assert "exactly these five keys and no others" in prompt
        assert "Checkout errors" in prompt
        assert "2026-08-01T00:00:00+00:00" in prompt
        assert "artifact_key" not in options
        assert "artifact_schema" not in options

    def test_start_run_includes_resolved_source_context(self) -> None:
        self.execution.input_snapshot.update(
            {
                "organizationSlug": self.organization.slug,
                "source": {
                    "type": "metric_open_period",
                    "snapshot": {
                        "analysisWindow": {
                            "breachStart": "2026-08-14T23:56:02+00:00",
                            "end": "2026-08-18T22:30:49+00:00",
                        },
                        "monitor": {
                            "name": "Mobile API error volume",
                            "query": "fixture_metric:mobile-api-errors",
                            "direction": "above",
                        },
                    },
                },
            }
        )
        self.execution.save(update_fields=["input_snapshot"])
        client = MagicMock()

        start_execution_run(self.execution, self.organization, client)

        prompt = client.start_run.call_args.args[0]
        serialized_context = prompt.split("<investigation_context>\n", 1)[1].split(
            "\n</investigation_context>", 1
        )[0]
        context = json.loads(serialized_context)
        assert context["organizationSlug"] == self.organization.slug
        assert context["source"]["snapshot"]["monitor"] == {
            "name": "Mobile API error volume",
            "query": "fixture_metric:mobile-api-errors",
            "direction": "above",
        }
        assert context["source"]["snapshot"]["analysisWindow"]["breachStart"] == (
            "2026-08-14T23:56:02+00:00"
        )

    def test_start_run_categorizes_the_run_as_an_notebook(self) -> None:
        client = MagicMock()

        start_execution_run(self.execution, self.organization, client)

        assert client.category_key == "investigation"
        assert client.category_value == str(self.notebook.id)

    def test_start_run_passes_parameter_changes_separately_from_saved_settings(self) -> None:
        saved_context = {
            "currentBlock": True,
            "queryContext": {
                "parameters": {"environment": ["production"]},
                "filters": {"start": "2025-08-01T00:00:00Z", "end": "2025-08-07T00:00:00Z"},
            },
        }
        self.execution.input_snapshot.update(
            {
                "parameters": {"environment": ["staging"]},
                "parameterChanges": {"environment": ["staging"]},
                "context": [saved_context],
            }
        )
        client = MagicMock()

        start_execution_run(self.execution, self.organization, client)

        prompt = client.start_run.call_args.args[0]
        serialized_context = prompt.split("<investigation_context>\n", 1)[1].split(
            "\n</investigation_context>", 1
        )[0]
        context = json.loads(serialized_context)
        assert context["parameterChanges"] == {"environment": ["staging"]}
        assert context["notebookContext"] == [saved_context]

    @patch("sentry.notebooks.agent.record_execution_started")
    def test_start_run_records_execution_started(self, record_started: MagicMock) -> None:
        pending_execution = self.create_notebook_block_execution(
            block=self.block,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.PENDING,
            block_version=self.block.version,
        )
        self.block.update(current_execution=pending_execution)
        client = MagicMock()

        def start_run(*args: Any, **kwargs: Any) -> Any:
            kwargs["on_run_created"](self.seer_run)
            return self.seer_run

        client.start_run.side_effect = start_run

        start_execution_run(pending_execution, self.organization, client)

        record_started.assert_called_once_with(pending_execution)

    @patch("sentry.notebooks.agent.interrupt_run")
    def test_start_run_interrupts_seer_when_cancellation_wins_dispatch_race(
        self, interrupt_run: MagicMock
    ) -> None:
        pending_execution = self.create_notebook_block_execution(
            block=self.block,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.PENDING,
            block_version=self.block.version,
        )
        self.block.current_execution = pending_execution
        self.block.save(update_fields=["current_execution"])
        pending_execution.update(status=NotebookBlockExecutionStatus.CANCELLED)
        client = MagicMock()

        def start_run(*args: Any, **kwargs: Any) -> Any:
            kwargs["on_run_created"](self.seer_run)
            return self.seer_run

        client.start_run.side_effect = start_run

        start_execution_run(pending_execution, self.organization, client)

        pending_execution.refresh_from_db()
        assert pending_execution.status == NotebookBlockExecutionStatus.CANCELLED
        assert pending_execution.seer_run is None
        interrupt_run.assert_called_once_with(self.organization, 42)

    def test_completed_query_accepts_strict_json_final_message(self) -> None:
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="result",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content=(
                            '{"tableMarkdown":"| Errors |\\n| ---: |\\n| 12 |",'
                            '"chart":null,"preferredView":"table","isEmpty":false,'
                            '"chartUnavailableReason":"No chart was requested."}'
                        ),
                    ),
                    tool_links=[
                        ToolLink(
                            kind="telemetry",
                            params={
                                "dataset": "errors",
                                "query": "is:unresolved",
                                "project_slugs": [self.project.slug],
                            },
                        )
                    ],
                )
            ]
        )

        synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.COMPLETED
        assert self.execution.result is not None
        assert self.execution.result["tableMarkdown"].startswith("| Errors |")

    @patch("sentry.notebooks.agent.record_execution_completed")
    def test_completed_execution_records_success(self, record_completed: MagicMock) -> None:
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="result",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content=(
                            '{"tableMarkdown":"| Errors |\\n| ---: |\\n| 12 |",'
                            '"chart":null,"preferredView":"table","isEmpty":false,'
                            '"chartUnavailableReason":"A chart was not requested."}'
                        ),
                    ),
                )
            ]
        )

        with self.captureOnCommitCallbacks(execute=True):
            synchronize_execution(self.execution, run_state)

        record_completed.assert_called_once()
        assert record_completed.call_args.args[0].id == self.execution.id

    @patch("sentry.notebooks.telemetry.metrics.distribution")
    @patch("sentry.notebooks.telemetry.sentry_sdk.metrics.distribution")
    def test_completed_execution_records_duration_metrics(
        self, sdk_distribution: MagicMock, metrics_distribution: MagicMock
    ) -> None:
        started_at = timezone.now()
        self.execution.date_added = started_at
        self.execution.completed_at = started_at + timedelta(seconds=42)

        record_execution_completed(self.execution)

        attributes = {
            "source_type": "manual",
            "template": "manual",
            "block_kind": "query",
            "executor": "code_mode",
            "outcome": "completed",
        }
        sdk_distribution.assert_called_once_with(
            "investigations.execution.duration",
            42.0,
            unit="second",
            attributes=attributes,
        )
        metrics_distribution.assert_called_once_with(
            "investigations.execution.duration",
            42.0,
            unit="second",
            tags=attributes,
            sample_rate=1.0,
        )

    def test_completed_query_rejects_prose_wrapped_json(self) -> None:
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="result",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content=(
                            "Here is the result:\n"
                            '{"tableMarkdown":"| Errors |\\n| ---: |\\n| 12 |",'
                            '"chart":null,"preferredView":"table","isEmpty":false,'
                            '"chartUnavailableReason":"No chart was requested."}'
                        ),
                    ),
                )
            ]
        )

        synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.FAILED
        assert self.execution.error == {
            "code": "invalid_result",
            "message": "The agent returned malformed or unsupported result JSON.",
        }

    @patch("sentry.notebooks.agent.record_notebook_failed")
    @patch("sentry.notebooks.agent.record_execution_cancelled")
    @patch("sentry.notebooks.agent.interrupt_run")
    def test_failed_execution_cancels_other_active_cells(
        self,
        interrupt_run: MagicMock,
        record_cancelled: MagicMock,
        record_notebook_failed: MagicMock,
    ) -> None:
        sibling_block = self.create_notebook_block(
            notebook=self.notebook,
            kind="text",
            prompt="Explain the spike",
            position=1,
        )
        sibling_run = self.create_seer_run(
            organization=self.organization,
            type=SeerRunType.EXPLORER,
            seer_run_state_id=43,
        )
        sibling_execution = self.create_notebook_block_execution(
            block=sibling_block,
            seer_run=sibling_run,
            executor="text_generation",
            status=NotebookBlockExecutionStatus.RUNNING,
            block_version=sibling_block.version,
        )
        sibling_block.current_execution = sibling_execution
        sibling_block.save(update_fields=["current_execution"])

        with self.captureOnCommitCallbacks(execute=True):
            synchronize_execution(self.execution, state(status="error", blocks=[]))

        self.execution.refresh_from_db()
        sibling_execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.FAILED
        assert sibling_execution.status == NotebookBlockExecutionStatus.CANCELLED
        assert sibling_execution.error == {
            "code": "investigation_execution_failed",
            "message": "Cancelled because another cell in this investigation failed.",
        }
        assert sibling_execution.completed_at is not None
        record_cancelled.assert_called_once_with(
            sibling_execution, reason="investigation_execution_failed"
        )
        record_notebook_failed.assert_called_once_with(
            self.notebook, reason="seer_execution_failed"
        )
        interrupt_run.assert_called_once_with(self.organization, 43)

    @patch("sentry.notebooks.telemetry.metrics.distribution")
    @patch("sentry.notebooks.telemetry.sentry_sdk.metrics.distribution")
    @patch("sentry.notebooks.telemetry.metrics.incr")
    @patch("sentry.notebooks.telemetry.sentry_sdk.metrics.count")
    def test_failed_execution_records_metrics(
        self,
        metrics_count: MagicMock,
        metrics_incr: MagicMock,
        sdk_distribution: MagicMock,
        metrics_distribution: MagicMock,
    ) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            synchronize_execution(self.execution, state(status="error", blocks=[]))

        self.execution.refresh_from_db()
        assert self.execution.completed_at is not None
        execution_duration = (
            self.execution.completed_at - self.execution.date_added
        ).total_seconds()

        execution_attributes = {
            "reason": "seer_execution_failed",
            "source_type": "manual",
            "template": "manual",
            "block_kind": "query",
            "executor": "code_mode",
        }
        notebook_attributes = {
            "reason": "seer_execution_failed",
            "source_type": "manual",
            "template": "manual",
        }
        assert metrics_count.call_args_list == [
            (("investigations.execution.failed", 1), {"attributes": execution_attributes}),
            (("investigations.failed", 1), {"attributes": notebook_attributes}),
        ]
        assert metrics_incr.call_args_list == [
            (
                ("investigations.execution.failed",),
                {"tags": execution_attributes, "sample_rate": 1.0},
            ),
            (
                ("investigations.failed",),
                {"tags": notebook_attributes, "sample_rate": 1.0},
            ),
        ]
        duration_attributes = {
            "source_type": "manual",
            "template": "manual",
            "block_kind": "query",
            "executor": "code_mode",
            "outcome": "failed",
        }
        sdk_distribution.assert_called_once_with(
            "investigations.execution.duration",
            execution_duration,
            unit="second",
            attributes=duration_attributes,
        )
        metrics_distribution.assert_called_once_with(
            "investigations.execution.duration",
            execution_duration,
            unit="second",
            tags=duration_attributes,
            sample_rate=1.0,
        )

    @patch("sentry.notebooks.agent.record_notebook_failed")
    @patch("sentry.notebooks.agent.interrupt_run")
    def test_superseded_execution_failure_does_not_cancel_current_run(
        self, interrupt_run: MagicMock, record_notebook_failed: MagicMock
    ) -> None:
        current_run = self.create_seer_run(
            organization=self.organization,
            type=SeerRunType.EXPLORER,
            seer_run_state_id=43,
        )
        current_execution = self.create_notebook_block_execution(
            block=self.block,
            seer_run=current_run,
            executor="code_mode",
            status=NotebookBlockExecutionStatus.RUNNING,
            block_version=self.block.version,
        )
        self.block.current_execution = current_execution
        self.block.save(update_fields=["current_execution"])

        with self.captureOnCommitCallbacks(execute=True):
            synchronize_execution(self.execution, state(status="error", blocks=[]))

        self.execution.refresh_from_db()
        current_execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.FAILED
        assert current_execution.status == NotebookBlockExecutionStatus.RUNNING
        record_notebook_failed.assert_not_called()
        interrupt_run.assert_not_called()

    @patch("sentry.notebooks.agent.interrupt_run")
    def test_old_block_version_failure_does_not_cancel_other_runs(
        self, interrupt_run: MagicMock
    ) -> None:
        sibling_block = self.create_notebook_block(
            notebook=self.notebook,
            kind="text",
            prompt="Explain the spike",
            position=1,
        )
        sibling_execution = self.create_notebook_block_execution(
            block=sibling_block,
            executor="text_generation",
            status=NotebookBlockExecutionStatus.RUNNING,
            block_version=sibling_block.version,
        )
        sibling_block.current_execution = sibling_execution
        sibling_block.save(update_fields=["current_execution"])
        self.block.version += 1
        self.block.save(update_fields=["version"])

        with self.captureOnCommitCallbacks(execute=True):
            synchronize_execution(self.execution, state(status="error", blocks=[]))

        self.execution.refresh_from_db()
        sibling_execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.FAILED
        assert sibling_execution.status == NotebookBlockExecutionStatus.RUNNING
        interrupt_run.assert_not_called()

    @patch("sentry.notebooks.agent.interrupt_run")
    def test_pending_disallowed_import_waits_for_code_mode_lint(
        self, interrupt_run: MagicMock
    ) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="pending-import",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args='{"code":"from sentry_sdk import ChartSeries"}',
                            )
                        ],
                    ),
                )
            ],
        )

        synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.RUNNING
        interrupt_run.assert_not_called()

    @patch("sentry.notebooks.agent.interrupt_run")
    def test_unsupported_execute_is_redacted_and_stopped(self, interrupt_run: MagicMock) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="unsafe",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args='{"code":"sentry.get_issue(issue_id=1)"}',
                            )
                        ],
                    ),
                    tool_results=[
                        ToolResult(
                            tool_call_id="call",
                            tool_call_function="sentry_api_execute",
                            content="sensitive result",
                        )
                    ],
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state)
        assert off_policy is True
        assert blocks[0]["toolResults"][0]["content"].startswith("[Result hidden")

        with self.captureOnCommitCallbacks(execute=True):
            synchronize_execution(self.execution, run_state)
        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.FAILED
        assert self.execution.error is not None
        assert self.execution.error["code"] == "unsupported_tool_use"
        interrupt_run.assert_called_once()

    @patch("sentry.notebooks.agent.interrupt_run", side_effect=RuntimeError("unavailable"))
    def test_unsupported_execute_stays_failed_when_interrupt_fails(
        self, interrupt_run: MagicMock
    ) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="unsafe",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args='{"code":"sentry.get_issue(issue_id=1)"}',
                            )
                        ],
                    ),
                )
            ],
        )

        with self.captureOnCommitCallbacks(execute=True):
            synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.FAILED
        assert self.execution.error is not None
        assert self.execution.error["code"] == "unsupported_tool_use"
        interrupt_run.assert_called_once_with(self.organization, 42)

    @patch("sentry.notebooks.agent.interrupt_run")
    def test_a_terminal_execution_is_never_rewritten(self, interrupt_run: MagicMock) -> None:
        # A cancelled run must keep the outcome the user asked for, even when Seer later
        # reports a still-processing state that breaks the tool policy.
        self.execution.update(status=NotebookBlockExecutionStatus.CANCELLED)
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="unsafe",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args='{"code":"sentry.get_issue(issue_id=1)"}',
                            )
                        ],
                    ),
                )
            ],
        )

        synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.CANCELLED
        assert self.execution.error is None
        interrupt_run.assert_not_called()

    def test_text_mode_rejects_and_hides_tool_results(self) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="tool",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[ToolCall(id="call", function="search_issues", args="{}")],
                    ),
                    tool_results=[
                        ToolResult(
                            tool_call_id="call",
                            tool_call_function="search_issues",
                            content="private issue data",
                        )
                    ],
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state, allow_query_tools=False)

        assert off_policy is True
        assert blocks[0]["toolResults"][0]["content"].startswith("[Result hidden")

    def test_query_mode_allows_sentry_api_search_for_tool_discovery(self) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="search",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_search",
                                args='{"code":"[skill for skill in skills if skill[0] == '
                                "'errors-search']\"}",
                            )
                        ],
                    ),
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state)

        assert off_policy is False
        assert "policyError" not in blocks[0]

    def test_result_writer_is_not_an_allowed_sentry_api(self) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="artifact",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args='{"code":"sentry.write_investigation_query_result()"}',
                            )
                        ],
                    ),
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state)

        assert off_policy is True
        assert blocks[0]["policyError"] == (
            "Unsupported Sentry API call: sentry.write_investigation_query_result."
        )

    def test_sentry_api_alias_is_rejected(self) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="alias",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args='{"code":"client = sentry\\nclient.get_issue(issue_id=1)"}',
                            )
                        ],
                    ),
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state)

        assert off_policy is True
        assert blocks[0]["policyError"] == (
            "Dynamic or aliased access to the Sentry API is unsupported."
        )

    def test_dynamic_import_is_rejected(self) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="dynamic-import",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args='{"code":"client = __import__(\\"sentry\\")"}',
                            )
                        ],
                    ),
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state)

        assert off_policy is True
        assert blocks[0]["policyError"] == (
            "The __import__ function is not allowed in an investigation query."
        )

    def test_nonexecuted_lint_failure_does_not_trigger_policy(self) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="lint-failure",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args='{"code":"from sentry_sdk import ChartSeries"}',
                            )
                        ],
                    ),
                    tool_results=[
                        ToolResult(
                            tool_call_id="call",
                            tool_call_function="sentry_api_execute",
                            content=(
                                "Error executing code:\n"
                                "Lint errors (code not executed):\n"
                                "  Line 1: Cannot import 'sentry_sdk'."
                            ),
                        )
                    ],
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state)

        assert off_policy is False
        assert "policyError" not in blocks[0]
        assert "Lint errors (code not executed)" in blocks[0]["toolResults"][0]["content"]

    def test_telemetry_call_cannot_escape_the_project_scope(self) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="other-project",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args=json.dumps(
                                    {
                                        "code": (
                                            "sentry.telemetry_live_search("
                                            "'errors', 'errors', project_slugs=['other'])"
                                        )
                                    }
                                ),
                            )
                        ],
                    ),
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state, allowed_project_slugs={self.project.slug})

        assert off_policy is True
        assert blocks[0]["policyError"] == (
            "The telemetry call requested a project outside this investigation."
        )

    def test_empty_project_slugs_cannot_widen_the_scope(self) -> None:
        # An empty list reaches the telemetry tools as "no scope supplied", which
        # makes them query every project in the organization.
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="no-project",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args=json.dumps(
                                    {
                                        "code": (
                                            "sentry.telemetry_live_search("
                                            "'errors', 'errors', project_slugs=[])"
                                        )
                                    }
                                ),
                            )
                        ],
                    ),
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state, allowed_project_slugs={self.project.slug})

        assert off_policy is True
        assert blocks[0]["policyError"] == (
            "Telemetry calls must use a non-empty literal project_slugs list."
        )

    def test_non_object_tool_call_args_are_rejected_without_crashing(self) -> None:
        run_state = state(
            status="processing",
            blocks=[
                MemoryBlock(
                    id="bad-args",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(id="call", function="sentry_api_execute", args="null")
                        ],
                    ),
                )
            ],
        )

        blocks, _, off_policy = sanitize_state(run_state, allowed_project_slugs={self.project.slug})

        assert off_policy is True
        assert blocks[0]["policyError"] == "The Code Mode call had invalid arguments."

    def test_query_links_drop_nested_and_oversized_params(self) -> None:
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="query",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="tool_use",
                        tool_calls=[
                            ToolCall(
                                id="call",
                                function="sentry_api_execute",
                                args=json.dumps(
                                    {
                                        "code": (
                                            "sentry.telemetry_live_search("
                                            "'count errors', 'errors', "
                                            f"project_slugs=['{self.project.slug}'])"
                                        )
                                    }
                                ),
                            )
                        ],
                    ),
                    tool_results=[
                        ToolResult(
                            tool_call_id="call",
                            tool_call_function="sentry_api_execute",
                            structuredContent={
                                "links": [
                                    {
                                        "kind": "telemetry",
                                        "smuggled": "top-level",
                                        "params": {
                                            "dataset": "errors",
                                            "query": "x" * 3000,
                                            "project_slugs": [self.project.slug],
                                            "nested": {"secret": "value"},
                                        },
                                    }
                                ]
                            },
                        )
                    ],
                ),
                MemoryBlock(
                    id="result",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content=(
                            '{"tableMarkdown":"| Errors |\\n| ---: |\\n| 12 |",'
                            '"chart":null,"preferredView":"table","isEmpty":false,'
                            '"chartUnavailableReason":"A chart is not useful."}'
                        ),
                    ),
                ),
            ]
        )

        synchronize_execution(self.execution, run_state)

        self.execution.refresh_from_db()
        assert self.execution.status == NotebookBlockExecutionStatus.COMPLETED
        assert self.execution.result is not None
        link = self.execution.result["queryLinks"][0]
        assert set(link) == {"kind", "params"}
        assert set(link["params"]) == {"dataset", "query", "project_slugs"}
        assert len(link["params"]["query"]) == 2000

    @patch("sentry.notebooks.agent.record_notebook_completed")
    @patch("sentry.notebooks.agent.record_title_generation_completed")
    def test_title_uses_the_final_assistant_message(
        self, record_title_completed: MagicMock, record_notebook_completed: MagicMock
    ) -> None:
        self.notebook.title = "Untitled investigation"
        self.notebook.title_generation_status = "running"
        self.notebook.save(update_fields=["title", "title_generation_status"])
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="title",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(role="assistant", content=completion_metadata()),
                )
            ]
        )

        synchronize_title(self.notebook, run_state)

        self.notebook.refresh_from_db()
        assert self.notebook.title == "Daily error volume spike"
        assert self.notebook.summary == "Error volume crossed threshold"
        assert self.notebook.summary_description == (
            "One endpoint drove most errors.\nRoll back the latest endpoint change."
        )
        assert self.notebook.title_generation_status == "completed"
        record_title_completed.assert_called_once_with(self.notebook)
        record_notebook_completed.assert_called_once_with(self.notebook)

    def test_title_replaces_a_derived_default_title(self) -> None:
        self.notebook.title = default_notebook_title(self.notebook.source_type)
        self.notebook.title_generation_status = "running"
        self.notebook.save(update_fields=["title", "title_generation_status"])
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="title",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(role="assistant", content=completion_metadata()),
                )
            ]
        )

        synchronize_title(self.notebook, run_state)

        self.notebook.refresh_from_db()
        assert self.notebook.title == "Daily error volume spike"

    def test_title_keeps_a_user_chosen_title(self) -> None:
        self.notebook.title_generation_status = "running"
        self.notebook.save(update_fields=["title_generation_status"])
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="title",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(role="assistant", content=completion_metadata()),
                )
            ]
        )

        synchronize_title(self.notebook, run_state)

        self.notebook.refresh_from_db()
        assert self.notebook.title == "Already titled"
        assert self.notebook.summary == "Error volume crossed threshold"

    @patch("sentry.notebooks.telemetry.metrics.distribution")
    @patch("sentry.notebooks.telemetry.sentry_sdk.metrics.distribution")
    def test_completed_notebook_records_duration_metrics(
        self, sdk_distribution: MagicMock, metrics_distribution: MagicMock
    ) -> None:
        completed_at = timezone.now()
        self.notebook.date_added = completed_at - timedelta(seconds=90)

        with patch("sentry.notebooks.telemetry.timezone.now", return_value=completed_at):
            record_notebook_completed(self.notebook)

        attributes = {"source_type": "manual", "template": "manual"}
        sdk_distribution.assert_called_once_with(
            "investigations.duration",
            90.0,
            unit="second",
            attributes=attributes,
        )
        metrics_distribution.assert_called_once_with(
            "investigations.duration",
            90.0,
            unit="second",
            tags=attributes,
            sample_rate=1.0,
        )

    def test_title_accepts_metadata_in_a_json_code_fence(self) -> None:
        self.notebook.update(title=DEFAULT_NOTEBOOK_TITLE, title_generation_status="running")
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="title",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content=f"```json\n{completion_metadata()}\n```",
                    ),
                )
            ]
        )

        synchronize_title(self.notebook, run_state)

        self.notebook.refresh_from_db()
        assert self.notebook.title == "Daily error volume spike"
        assert self.notebook.summary == "Error volume crossed threshold"
        assert self.notebook.title_generation_status == "completed"

    @patch("sentry.notebooks.telemetry.metrics.incr")
    @patch("sentry.notebooks.telemetry.sentry_sdk.metrics.count")
    def test_invalid_title_records_failure_metrics(
        self, metrics_count: MagicMock, metrics_incr: MagicMock
    ) -> None:
        self.notebook.update(title=DEFAULT_NOTEBOOK_TITLE, title_generation_status="running")
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="title",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(role="assistant", content="not json"),
                )
            ]
        )

        synchronize_title(self.notebook, run_state)

        attributes = {
            "source_type": "manual",
            "template": "manual",
            "reason": "invalid_result",
        }
        assert metrics_count.call_args_list == [
            (("investigations.title_generation.failed", 1), {"attributes": attributes}),
            (("investigations.failed", 1), {"attributes": attributes}),
        ]
        assert metrics_incr.call_args_list == [
            (
                ("investigations.title_generation.failed",),
                {"tags": attributes, "sample_rate": 1.0},
            ),
            (("investigations.failed",), {"tags": attributes, "sample_rate": 1.0}),
        ]

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.notebooks.tasks.generate_notebook_title.delay")
    def test_completed_block_queues_the_title_task(self, delay: MagicMock) -> None:
        self.notebook.update(title=DEFAULT_NOTEBOOK_TITLE, title_seer_run=self.seer_run)
        run_count = SeerRun.objects.count()
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="result",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(
                        role="assistant",
                        content=(
                            '{"tableMarkdown":"| Errors |\\n| ---: |\\n| 12 |",'
                            '"chart":null,"preferredView":"table","isEmpty":false,'
                            '"chartUnavailableReason":"A chart was not requested."}'
                        ),
                    ),
                )
            ]
        )

        with self.captureOnCommitCallbacks(execute=True):
            synchronize_execution(self.execution, run_state)

        delay.assert_called_once_with(self.notebook.id)
        self.notebook.refresh_from_db()
        assert self.notebook.title_generation_status == "pending"
        assert self.notebook.title_seer_run_id is None
        assert SeerRun.objects.count() == run_count
        assert not CellOutbox.objects.filter(
            shard_identifier=self.organization.id, category=OutboxCategory.SEER_RUN_CREATE
        ).exists()

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.notebooks.tasks.generate_notebook_title.delay")
    def test_title_generation_does_not_start_again(self, delay: MagicMock) -> None:
        for status in ("pending", "running", "completed", "failed"):
            with self.subTest(status=status):
                self.notebook.update(title=DEFAULT_NOTEBOOK_TITLE, title_generation_status=status)

                _maybe_start_title_generation(self.notebook)

                delay.assert_not_called()
                self.notebook.refresh_from_db()
                assert self.notebook.title_generation_status == status

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.notebooks.tasks.generate_notebook_title.delay")
    def test_title_generation_skips_named_or_summarized_notebooks(self, delay: MagicMock) -> None:
        _maybe_start_title_generation(self.notebook)
        self.notebook.update(
            title=DEFAULT_NOTEBOOK_TITLE, summary="Summary", summary_description="Description"
        )
        _maybe_start_title_generation(self.notebook)

        delay.assert_not_called()
        self.notebook.refresh_from_db()
        assert self.notebook.title_generation_status is None

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch("sentry.notebooks.tasks.generate_notebook_title.delay")
    def test_title_generation_skips_organizations_without_seer(self, delay: MagicMock) -> None:
        self.notebook.update(title=DEFAULT_NOTEBOOK_TITLE)
        self.organization.update_option("sentry:hide_ai_features", True)

        _maybe_start_title_generation(self.notebook)

        delay.assert_not_called()
        self.notebook.refresh_from_db()
        assert self.notebook.title_generation_status is None

    @override_settings(SENTRY_SELF_HOSTED=False)
    @patch(
        "sentry.notebooks.tasks.generate_notebook_title.delay",
        side_effect=RuntimeError("unavailable"),
    )
    def test_title_queue_failure_marks_the_title_failed(self, delay: MagicMock) -> None:
        self.notebook.update(title=DEFAULT_NOTEBOOK_TITLE)

        with pytest.raises(RuntimeError):
            _maybe_start_title_generation(self.notebook)

        self.notebook.refresh_from_db()
        assert self.notebook.title_generation_status == "failed"

    def test_title_context_keeps_the_last_blocks_within_the_limit(self) -> None:
        self.notebook.update(source={"prompt": "s" * 30_000})
        for number in range(30):
            self.create_notebook_block(
                notebook=self.notebook,
                kind="text",
                title=f"Block {number}.",
                content="c" * 5_000,
                position=number + 1,
            )

        context = build_title_context(self.notebook)

        assert len(context) <= 100_000
        assert context.count("s" * 1_000) == 19
        assert "Block 0." not in context
        assert context.index("Block 28.") < context.index("Block 29.")

    def test_title_increments_the_notebook_version(self) -> None:
        self.notebook.update(title=DEFAULT_NOTEBOOK_TITLE, title_generation_status="running")
        version = self.notebook.version
        run_state = state(
            blocks=[
                MemoryBlock(
                    id="title",
                    timestamp="2026-08-03T00:00:00Z",
                    message=Message(role="assistant", content=completion_metadata()),
                )
            ]
        )

        synchronize_title(self.notebook, run_state)
        assert self.notebook.version == version + 1
        self.notebook.refresh_from_db()
        assert self.notebook.version == version + 1

    def test_title_preview_streams_partial_metadata(self) -> None:
        assert title_generation_preview('{"title":"Checkout errors above') == (
            "Checkout errors above"
        )
        assert title_generation_preview(
            '{"title":"Checkout errors above threshold today extra'
        ) == ("Checkout errors above threshold today")
