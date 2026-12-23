"""Reuse one structured report schema across runs of a saved automation prompt."""

from __future__ import annotations

import logging

from django.db import OperationalError
from pydantic import ValidationError
from urllib3.exceptions import HTTPError

from sentry.models.organization import Organization
from sentry.seer.models.seer_api_models import SeerApiError
from sentry.seer.models.workflow import (
    AutomationReportSchema,
    CachedAutomationReport,
    SeerWorkflowConfig,
    SeerWorkflowConfigExtras,
)
from sentry.seer.oneshot import run_oneshot
from sentry.seer.workflows.base import ACTION_WORKFLOW_ID, lock_config
from sentry.utils import metrics
from sentry.utils.hashlib import sha256_text
from sentry.viewer_context import Actor, ActorType, ViewerContext, viewer_context_scope
from sentry.workflow_engine.models import Action

logger = logging.getLogger(__name__)

PROMPT_SECTIONS_FEATURE = "organizations:seer-automation-prompt-sections"
PROMPT_SECTIONS_ONESHOT = "automation_prompt_sections"
# Seer caps generation at 32 seconds, including retries and model fallback.
SEER_TIMEOUT_SECONDS = 35


def get_report_schema(
    *, organization_id: int, config_id: int, saved_prompt: str, service_account_id: int
) -> dict[str, object] | None:
    """Resolve the schema from the saved prompt, excluding any per-run trigger details."""
    try:
        schema = _get_or_generate_schema(
            organization_id, config_id, saved_prompt, service_account_id
        )
    except (
        SeerApiError,
        HTTPError,
        ValidationError,
        OperationalError,
        SeerWorkflowConfig.DoesNotExist,
    ):
        # The schema is optional. A later run can try again.
        logger.warning(
            "seer.workflow.prompt_sections.failed",
            extra={"organization_id": organization_id, "config_id": config_id},
            exc_info=True,
        )
        metrics.incr("seer.workflow.prompt_sections", tags={"outcome": "failed"})
        return None

    metrics.incr("seer.workflow.prompt_sections", tags={"outcome": "added"})
    return schema.dict(exclude_none=True)


def _get_or_generate_schema(
    organization_id: int, config_id: int, saved_prompt: str, service_account_id: int
) -> AutomationReportSchema:
    prompt_hash = sha256_text(saved_prompt).hexdigest()
    config = SeerWorkflowConfig.objects.get(id=config_id, organization_id=organization_id)
    stored = SeerWorkflowConfigExtras.parse_obj(config.extras).automation_report
    if stored is not None and stored.prompt_hash == prompt_hash:
        return stored.report_schema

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
    generated = AutomationReportSchema.parse_obj(result)

    with lock_config(organization_id, config_id) as locked:
        stored = SeerWorkflowConfigExtras.parse_obj(locked.extras).automation_report
        # Another run of this prompt saved its schema first. Use that one, so they all match.
        if stored is not None and stored.prompt_hash == prompt_hash:
            return stored.report_schema
        if locked.backing_workflow_id is None:
            return generated
        action_data = Action.objects.values_list("data", flat=True).get_or_none(
            type=Action.Type.SEER_INVESTIGATION,
            **{ACTION_WORKFLOW_ID: locked.backing_workflow_id},
        )
        # Don't replace the schema of a prompt that was edited after this run started.
        if (action_data or {}).get("prompt") == saved_prompt:
            cached = CachedAutomationReport(prompt_hash=prompt_hash, report_schema=generated)
            # Keep the user's config version, edit timestamp and unrelated extras intact.
            SeerWorkflowConfig.objects.filter(id=locked.id, organization_id=organization_id).update(
                extras={**locked.extras, "automation_report": cached.dict(exclude_none=True)}
            )
    return generated
