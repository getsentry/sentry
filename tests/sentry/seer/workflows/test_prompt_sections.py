from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from urllib3.exceptions import ReadTimeoutError

from sentry.seer.models.seer_api_models import SeerApiError
from sentry.seer.models.workflow import SeerWorkflowConfigExtras, SeerWorkflowStrategy
from sentry.seer.workflows.prompt import MAX_PROMPT_LENGTH
from sentry.seer.workflows.prompt_sections import prompt_with_sections
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.viewer_context import ActorType, get_viewer_context

PROMPT = "Find noisy checkout issues."
SECTIONS = ["Summary: one or two sentences", "Noisy issues: table of issue and events"]
SERVICE_ACCOUNT_ID = 7


@patch("sentry.seer.workflows.prompt_sections.run_oneshot")
class PromptWithSectionsTest(TestCase):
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

    def add_sections(self, prompt: str = PROMPT, *, saved_prompt: str = PROMPT) -> str:
        return prompt_with_sections(
            prompt,
            organization_id=self.organization.id,
            config_id=self.config.id,
            saved_prompt=saved_prompt,
            service_account_id=SERVICE_ACCOUNT_ID,
        )

    def stored_sections(self) -> list[str] | None:
        self.config.refresh_from_db()
        stored = SeerWorkflowConfigExtras.parse_obj(self.config.extras).prompt_sections
        return stored.sections if stored else None

    def test_first_run_generates_the_sections_and_later_runs_reuse_them(
        self, oneshot: MagicMock
    ) -> None:
        def generate(*args: Any, **kwargs: Any) -> dict[str, Any]:
            context = get_viewer_context()
            assert context is not None
            assert context.actor.type == ActorType.SERVICE_ACCOUNT
            assert context.actor.actor_id == SERVICE_ACCOUNT_ID
            return {"sections": SECTIONS}

        oneshot.side_effect = generate
        self.config.refresh_from_db()
        version, date_updated = self.config.version, self.config.date_updated

        first = self.add_sections()

        assert first.startswith(f"{PROMPT}\n\n")
        assert f"1. {SECTIONS[0]}\n2. {SECTIONS[1]}\n" in first
        assert self.add_sections() == first
        oneshot.assert_called_once()
        assert self.stored_sections() == SECTIONS
        assert (self.config.version, self.config.date_updated) == (version, date_updated)

    def test_changed_prompt_gets_new_sections(self, oneshot: MagicMock) -> None:
        oneshot.return_value = {"sections": SECTIONS}
        self.add_sections()
        self.save_prompt("List slow queries.")
        oneshot.return_value = {"sections": ["Slow queries: table"]}

        result = self.add_sections("List slow queries.", saved_prompt="List slow queries.")

        assert "1. Slow queries: table" in result
        assert self.stored_sections() == ["Slow queries: table"]

    def test_first_saved_sections_win(self, oneshot: MagicMock) -> None:
        def generate_while_another_run_saves(*args: Any, **kwargs: Any) -> dict[str, Any]:
            oneshot.side_effect = None
            oneshot.return_value = {"sections": SECTIONS}
            self.add_sections()
            return {"sections": ["Too late: ignored"]}

        oneshot.side_effect = generate_while_another_run_saves

        assert f"1. {SECTIONS[0]}" in self.add_sections()
        assert self.stored_sections() == SECTIONS

    def test_run_of_an_old_prompt_keeps_the_new_prompts_sections(self, oneshot: MagicMock) -> None:
        oneshot.return_value = {"sections": SECTIONS}
        self.add_sections()
        oneshot.return_value = {"sections": ["Old: section"]}

        assert "1. Old: section" in self.add_sections("Old prompt.", saved_prompt="Old prompt.")
        assert self.stored_sections() == SECTIONS

    def test_other_config_changes_keep_the_sections(self, oneshot: MagicMock) -> None:
        oneshot.return_value = {"sections": SECTIONS}
        self.add_sections()

        with self.workflow.update_config() as update:
            update.set_trigger_settings(
                {"cron_schedules": [{"crontab": "0 10 * * *", "timezone": "UTC"}]}
            )

        assert self.stored_sections() == SECTIONS

    def test_sections_that_do_not_fit_are_left_off(self, oneshot: MagicMock) -> None:
        oneshot.return_value = {"sections": SECTIONS}
        added = len(self.add_sections()) - len(PROMPT)
        longest = "a" * (MAX_PROMPT_LENGTH - added)

        assert len(self.add_sections(longest)) == MAX_PROMPT_LENGTH
        assert self.add_sections(longest + "a") == longest + "a"

    def test_failed_generation_runs_the_prompt_as_is_and_tries_again(
        self, oneshot: MagicMock
    ) -> None:
        for failure in (
            SeerApiError("Unknown oneshot_id", 400),
            ReadTimeoutError(MagicMock(), "/", "timed out"),
        ):
            oneshot.side_effect = failure
            assert self.add_sections() == PROMPT
        assert self.stored_sections() is None

        oneshot.side_effect = None
        oneshot.return_value = {"sections": SECTIONS}
        assert self.add_sections() != PROMPT

    def test_unusable_sections_are_not_saved(self, oneshot: MagicMock) -> None:
        for sections in (None, [], [" "], ["a" * 201], ["Section"] * 7):
            oneshot.return_value = {"sections": sections}
            assert self.add_sections() == PROMPT
        assert self.stored_sections() is None
