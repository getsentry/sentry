"""
The notebook sections an automation asks for on every run.

Seer picks a notebook's layout each time it runs a prompt, so two runs of one automation can
look different. Repeating the same section list in the prompt steers them toward one layout.
"""

from __future__ import annotations

import logging

from django.db import OperationalError
from pydantic import BaseModel, Field, ValidationError, validator
from urllib3.exceptions import HTTPError

from sentry.models.organization import Organization
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.seer.models.workflow import (
    AutomationPromptSections,
    SeerWorkflowConfig,
    SeerWorkflowConfigExtras,
)
from sentry.seer.oneshot import run_oneshot
from sentry.seer.workflows.base import ACTION_WORKFLOW_ID, lock_config
from sentry.seer.workflows.prompt import MAX_PROMPT_LENGTH
from sentry.utils import metrics
from sentry.utils.hashlib import sha256_text
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope
from sentry.workflow_engine.models import Action

logger = logging.getLogger(__name__)

PROMPT_SECTIONS_FEATURE = "organizations:seer-automation-prompt-sections"
PROMPT_SECTIONS_ONESHOT = "automation_prompt_sections"
# Seer gives each model attempt 15 seconds, so this leaves time for a fallback after a timeout.
SEER_TIMEOUT_SECONDS = 35
MAX_SECTION_LENGTH = 200


class _GeneratedSections(BaseModel):
    """The one-shot's result. Each section reads like "Summary: one or two sentences"."""

    sections: list[str] = Field(min_items=1, max_items=6)

    @validator("sections", each_item=True)
    def section_is_one_short_line(cls, section: str) -> str:
        section = " ".join(section.split())
        if not 0 < len(section) <= MAX_SECTION_LENGTH:
            raise ValueError(f"Sections must have 1 to {MAX_SECTION_LENGTH} characters")
        return section


def prompt_with_sections(
    prompt: str, *, organization_id: int, config_id: int, saved_prompt: str, service_account_id: int
) -> str:
    """Add the automation's section list to `prompt`, generating the list if it has none.

    The list comes from `saved_prompt`, which unlike `prompt` never names the issue that
    triggered one run. Returns `prompt` unchanged if there is no list or it doesn't fit.
    """
    try:
        sections = _get_or_generate_sections(
            organization_id, config_id, saved_prompt, service_account_id
        )
    except (
        SeerApiError,
        HTTPError,
        ValidationError,
        OperationalError,
        SeerWorkflowConfig.DoesNotExist,
    ):
        # The sections are optional, so the run goes on without them and the next one tries again.
        logger.warning(
            "seer.workflow.prompt_sections.failed",
            extra={"organization_id": organization_id, "config_id": config_id},
            exc_info=True,
        )
        metrics.incr("seer.workflow.prompt_sections", tags={"outcome": "failed"})
        return prompt

    result = f"{prompt}\n\n{_format_sections(sections)}"
    if len(result) > MAX_PROMPT_LENGTH:
        metrics.incr("seer.workflow.prompt_sections", tags={"outcome": "too_long"})
        return prompt
    metrics.incr("seer.workflow.prompt_sections", tags={"outcome": "added"})
    return result


def _format_sections(sections: list[str]) -> str:
    numbered = "\n".join(f"{number}. {section}" for number, section in enumerate(sections, 1))
    return (
        "<sections>\n"
        "Use these sections, in this order, in both the result and the notebook:\n"
        f"{numbered}\n"
        'If a section has nothing to report, write "None found".\n'
        "</sections>"
    )


def _get_or_generate_sections(
    organization_id: int, config_id: int, saved_prompt: str, service_account_id: int
) -> list[str]:
    prompt_hash = sha256_text(saved_prompt).hexdigest()
    config = SeerWorkflowConfig.objects.get(id=config_id, organization_id=organization_id)
    stored = SeerWorkflowConfigExtras.parse_obj(config.extras).prompt_sections
    if stored is not None and stored.prompt_hash == prompt_hash:
        return stored.sections

    with viewer_context_scope(
        ViewerContext(
            organization_id=organization_id,
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=service_account_id),
        )
    ):
        result = run_oneshot(
            PROMPT_SECTIONS_ONESHOT,
            {"prompt": saved_prompt},
            Organization.objects.get_from_cache(id=organization_id),
            timeout=SEER_TIMEOUT_SECONDS,
        )
    generated = _GeneratedSections.parse_obj(result).sections

    with lock_config(organization_id, config_id) as locked:
        extras = SeerWorkflowConfigExtras.parse_obj(locked.extras)
        stored = extras.prompt_sections
        # Another run of this prompt saved its list first. Use that one, so they all match.
        if stored is not None and stored.prompt_hash == prompt_hash:
            return stored.sections
        action_data = Action.objects.values_list("data", flat=True).get_or_none(
            type=Action.Type.SEER_INVESTIGATION,
            **{ACTION_WORKFLOW_ID: locked.backing_workflow_id},
        )
        # Don't replace the list of a prompt that was edited after this run started.
        if (action_data or {}).get("prompt") == saved_prompt:
            extras.prompt_sections = AutomationPromptSections(
                prompt_hash=prompt_hash, sections=generated
            )
            # Not a user's edit, so it leaves the config's version and update time alone.
            SeerWorkflowConfig.objects.filter(id=locked.id).update(
                extras=extras.dict(exclude_none=True)
            )
    return generated
