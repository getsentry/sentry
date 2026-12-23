from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from urllib3.exceptions import ReadTimeoutError

from sentry.seer.models.seer_api_models import SeerApiError
from sentry.seer.models.workflow import SeerWorkflowConfigExtras, SeerWorkflowStrategy
from sentry.seer.workflows.prompt_sections import get_report_schema
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.utils.hashlib import sha256_text
from sentry.viewer_context import ActorType, get_viewer_context

PROMPT = "Find noisy checkout issues."
SUMMARY = {"key": "summary", "title": "Summary", "type": "text", "description": "One sentence"}
TABLE = {
    "key": "noisy_issues",
    "title": "Noisy issues",
    "type": "table",
    "description": "One row per noisy issue",
    "columns": ["Issue", "Events"],
}
REPORT = {"sections": [SUMMARY, TABLE]}
OTHER_REPORT = {
    "sections": [
        {"key": "volume", "title": "Volume", "type": "chart", "description": "Daily totals"}
    ]
}
SERVICE_ACCOUNT_ID = 7


@patch("sentry.seer.workflows.prompt_sections.run_oneshot")
class AutomationReportSchemaTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.config = Factories.create_seer_workflow_config(
            self.organization, strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION
        )
        self.workflow = SeerWorkflow(config_id=self.config.id, organization_id=self.organization.id)
        self.save_prompt(PROMPT)

    def save_prompt(self, prompt: str) -> None:
        with self.workflow.update_config() as update:
            update.set_action_settings({"prompt": prompt})

    def get_schema(self, saved_prompt: str = PROMPT) -> dict[str, object] | None:
        return get_report_schema(
            organization_id=self.organization.id,
            config_id=self.config.id,
            saved_prompt=saved_prompt,
            service_account_id=SERVICE_ACCOUNT_ID,
        )

    def stored_schema(self) -> dict[str, object] | None:
        self.config.refresh_from_db()
        stored = SeerWorkflowConfigExtras.parse_obj(self.config.extras).automation_report
        return stored.report_schema.dict(exclude_none=True) if stored else None

    def test_first_run_generates_the_schema_and_later_runs_reuse_it(
        self, oneshot: MagicMock
    ) -> None:
        def generate(*args: Any, **kwargs: Any) -> dict[str, Any]:
            context = get_viewer_context()
            assert context is not None
            assert context.actor.type == ActorType.SERVICE_ACCOUNT
            assert context.actor.actor_id == SERVICE_ACCOUNT_ID
            return {
                "sections": [
                    {**SUMMARY, "key": " summary ", "columns": None},
                    {**TABLE, "columns": [" Issue ", "Events"]},
                ]
            }

        oneshot.side_effect = generate
        self.config.refresh_from_db()
        version, date_updated = self.config.version, self.config.date_updated

        assert self.get_schema() == REPORT
        assert self.get_schema() == REPORT
        oneshot.assert_called_once_with(
            "automation_prompt_sections", {"prompt": PROMPT}, self.organization, timeout=35
        )
        assert self.stored_schema() == REPORT
        assert (self.config.version, self.config.date_updated) == (version, date_updated)

    def test_changed_prompt_gets_a_new_schema(self, oneshot: MagicMock) -> None:
        oneshot.return_value = REPORT
        self.get_schema()
        self.save_prompt("Show daily totals.")
        oneshot.return_value = OTHER_REPORT

        assert self.get_schema("Show daily totals.") == OTHER_REPORT
        assert self.stored_schema() == OTHER_REPORT

    def test_first_saved_schema_wins(self, oneshot: MagicMock) -> None:
        def generate_while_another_run_saves(*args: Any, **kwargs: Any) -> dict[str, Any]:
            oneshot.side_effect = None
            oneshot.return_value = REPORT
            self.get_schema()
            return OTHER_REPORT

        oneshot.side_effect = generate_while_another_run_saves

        assert self.get_schema() == REPORT
        assert self.stored_schema() == REPORT

    def test_old_run_cannot_replace_the_current_prompts_schema(self, oneshot: MagicMock) -> None:
        oneshot.return_value = REPORT
        self.get_schema()
        oneshot.return_value = OTHER_REPORT

        assert self.get_schema("Old prompt.") == OTHER_REPORT
        assert self.stored_schema() == REPORT

    def test_other_config_changes_keep_the_schema(self, oneshot: MagicMock) -> None:
        oneshot.return_value = REPORT
        self.get_schema()

        with self.workflow.update_config() as update:
            update.set_trigger_settings(
                {"cron_schedules": [{"crontab": "0 10 * * *", "timezone": "UTC"}]}
            )

        assert self.stored_schema() == REPORT

    def test_stale_cache_is_ignored_and_regenerated(self, oneshot: MagicMock) -> None:
        prompt_hash = sha256_text(PROMPT).hexdigest()
        self.config.update(
            extras={
                "prompt_sections": {"prompt_hash": prompt_hash, "sections": ["Summary: text"]},
                "automation_report": {"prompt_hash": prompt_hash, "report_schema": {}},
                "updated_by": "bot",
            }
        )
        oneshot.return_value = REPORT

        assert self.get_schema() == REPORT
        assert self.stored_schema() == REPORT
        assert self.config.extras["updated_by"] == "bot"

    def test_failed_generation_skips_the_schema_and_tries_again(self, oneshot: MagicMock) -> None:
        for failure in (
            SeerApiError("Unknown oneshot_id", 400),
            ReadTimeoutError(MagicMock(), "/", "timed out"),
        ):
            oneshot.side_effect = failure
            assert self.get_schema() is None
        assert self.stored_schema() is None

        oneshot.side_effect = None
        oneshot.return_value = REPORT
        assert self.get_schema() == REPORT

    def test_unusable_schemas_are_not_saved(self, oneshot: MagicMock) -> None:
        for sections in (
            None,
            [],
            ["Summary: one sentence"],
            [SUMMARY, {**SUMMARY, "key": " summary "}],
            [{**SUMMARY, "key": f"item_{i}"} for i in range(7)],
            [{**SUMMARY, "key": "01"}],
            [{**SUMMARY, "type": "unknown"}],
            [{**SUMMARY, "title": "Line\nbreak"}],
            [{**SUMMARY, "description": " "}],
            [{**SUMMARY, "description": "a" * 201}],
            [{**SUMMARY, "columns": ["A"]}],
            [{**SUMMARY, "type": "table"}],
            [{**TABLE, "columns": []}],
            [{**TABLE, "columns": ["Issue", " Issue "]}],
            [{**TABLE, "columns": ["Issue\rName"]}],
            [{**TABLE, "columns": [1]}],
        ):
            oneshot.return_value = {"sections": sections}
            assert self.get_schema() is None
        assert self.stored_schema() is None
