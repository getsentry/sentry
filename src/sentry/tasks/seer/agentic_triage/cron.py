from __future__ import annotations

import dataclasses
import functools
import logging
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, TypedDict

import sentry_sdk
from cronsim import CronSim
from django.conf import settings
from django.db import router, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import ngettext
from taskbroker_client.scheduler.config import crontab

from sentry import features, options, quotas
from sentry.constants import (
    ENABLE_SEER_CODING_DEFAULT,
    HIDE_AI_FEATURES_DEFAULT,
    SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT,
    DataCategory,
    ObjectStatus,
)
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.organization import Organization, OrganizationStatus
from sentry.models.project import Project
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.agentic_triage.models import AgenticTriagePayload, TriageCandidate, TriageTweaks
from sentry.seer.autofix.constants import (
    AutofixAutomationTuningSettings,
)
from sentry.seer.autofix.open_prs import get_open_prs
from sentry.seer.autofix.utils import (
    AGENTIC_TRIAGE_COHORT_OPTION,
    AgenticTriageCohort,
    AutofixStoppingPoint,
    bulk_read_preferences_from_sentry_db,
    get_agentic_triage_cohort,
    is_free_cohort_org,
    is_seer_autotriggered_autofix_rate_limited,
    is_seer_seat_or_token_billed_enabled,
)
from sentry.seer.models import SeerPermissionError
from sentry.seer.models.agentic_triage import SeerAgenticTriageRunErrorType
from sentry.seer.models.project_repository import SeerProjectRepository
from sentry.seer.models.run import SeerRun
from sentry.seer.models.workflow import (
    SeerWorkflowConfig,
    SeerWorkflowRun,
    SeerWorkflowRunExecution,
    SeerWorkflowStrategy,
)
from sentry.seer.workflows.schemas import WorkflowRunSource
from sentry.tasks.base import instrumented_task
from sentry.tasks.seer.agentic_triage.simple_triage import (
    fixability_score_strategy,
    fixability_score_strategy_per_project,
    priority_label,
)
from sentry.tasks.seer.agentic_triage.tweaks import (
    DEFAULT_EXTRA_TRIAGE_INSTRUCTIONS,
    DEFAULT_INTELLIGENCE_LEVEL,
    DEFAULT_REASONING_EFFORT,
    AgenticTriageTweaks,
    IntelligenceLevel,
    ReasoningEffort,
    default_max_candidates,
    get_agentic_triage_org_tweaks,
    get_agentic_triage_tweaks,
)
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils.cache import cache
from sentry.utils.hashlib import md5_text
from sentry.utils.iterators import chunked
from sentry.utils.query import RangeQuerySetWrapper
from sentry.utils.settings import is_self_hosted

logger = logging.getLogger("sentry.tasks.seer.agentic_triage")

AGENTIC_TRIAGE_SPREAD_DURATION = timedelta(hours=1)

BATCH_FEATURE_NAMES = [
    "organizations:seer-night-shift",
]
PER_ORG_FEATURE_NAMES = [
    # INTERNAL handlers aren't routed through batch_has_for_organizations,
    # so this gets checked per-org on the survivors of the batch loop.
    "organizations:seat-based-seer-enabled",
]

# Token billing makes the Seer quota check pass for every pay-as-you-go org, so
# scheduled runs stay with the orgs that already had them before the switch.
TOKEN_BILLING_CUTOFF = datetime(2026, 12, 8, tzinfo=UTC)
TOKEN_BILLING_PRIOR_RUN_WINDOW = timedelta(days=30)

COHORT_GATING_FEATURE = "organizations:seer-agentic-triage-cohort-gating"


class SeerAgenticTriageRunOptions(TypedDict):
    """Fully-resolved options for an agentic triage run. Persisted directly onto
    SeerWorkflowRun.extras["options"]. Construct via build_run_options."""

    source: WorkflowRunSource
    max_candidates: int
    dry_run: bool
    single_run: bool
    intelligence_level: IntelligenceLevel
    reasoning_effort: ReasoningEffort
    extra_triage_instructions: str


class SeerAgenticTriageRunOptionsPartial(TypedDict, total=False):
    """Caller-facing options dict — every field is optional. Missing fields
    are filled in by build_run_options with shared defaults."""

    source: WorkflowRunSource
    max_candidates: int
    dry_run: bool
    single_run: bool
    intelligence_level: IntelligenceLevel
    reasoning_effort: ReasoningEffort
    extra_triage_instructions: str


@dataclasses.dataclass(frozen=True)
class AgenticTriageShardPlan:
    payload: dict[str, Any]
    title: str

    def to_extras(self) -> dict[str, object]:
        return {"payload": self.payload, "title": self.title}

    @classmethod
    def from_extras(cls, extras: Mapping[str, object]) -> AgenticTriageShardPlan | None:
        payload = extras.get("payload")
        title = extras.get("title")
        if not isinstance(payload, dict) or not isinstance(title, str):
            return None
        return cls(payload=payload, title=title)


class ShardDispatchStatus(StrEnum):
    COMPLETE = "complete"
    NO_SEER_ACCESS = "no_seer_access"
    INVALID_SHARD_PLAN = "invalid_shard_plan"
    PARTIAL_FAILURE = "partial_failure"


@instrumented_task(
    name="sentry.tasks.seer.night_shift.schedule_night_shift",
    alias="sentry.tasks.seer.agentic_triage.schedule_agentic_triage",
    namespace=seer_tasks,
    processing_deadline_duration=30 * 60,
)
def schedule_agentic_triage(
    *,
    run_options: SeerAgenticTriageRunOptionsPartial | None = None,
    **kwargs: Any,
) -> None:
    """
    Nightly scheduler: collects org ids that have a Seer-connected repo, then
    dispatches per-org worker tasks in batches with jitter. Feature flags
    still gate the dispatch — SeerProjectRepository rows can outlive a paid
    Seer subscription.

    The real cron caller passes nothing (defaults). Manual admin triggers
    forward `run_options` so every per-org task inherits the same overrides
    (source="manual", dry_run, max_candidates, etc.).
    """
    if not options.get("seer.night_shift.enable"):
        return

    schedule_id: str | None = None
    if run_options is None:
        schedule_id = _current_schedule_id(datetime.now(tz=UTC), _agentic_triage_cron_expr())

    logger.info("night_shift.schedule_start", extra={"schedule_id": schedule_id})
    start_time = time.monotonic()

    seer_org_ids: set[int] = set()
    for spr in RangeQuerySetWrapper[SeerProjectRepository](
        SeerProjectRepository.objects.filter(
            project_repository__project__status=ObjectStatus.ACTIVE
        ).select_related("project_repository__project"),
        step=1000,
    ):
        seer_org_ids.add(spr.project_repository.project.organization_id)

    # Free cohort orgs may not have SeerProjectRepository rows — include them
    # so they reach the eligibility checks in _get_eligible_orgs_from_batch.
    try:
        free_cohort_org_ids = set(
            OrganizationOption.objects.filter(
                Q(key="agentic-triage-free-cohort", value=True)
                | Q(key=AGENTIC_TRIAGE_COHORT_OPTION, value=AgenticTriageCohort.FREE.value)
            ).values_list("organization_id", flat=True)
        )
        seer_org_ids |= free_cohort_org_ids
        if free_cohort_org_ids:
            logger.info(
                "night_shift.free_cohort_org_ids",
                extra={
                    "num_free_cohort_org_ids": len(free_cohort_org_ids),
                    "sample_org_ids": sorted(free_cohort_org_ids)[:10],
                },
            )
    except Exception:
        logger.exception("night_shift.free_cohort_org_ids_failed")

    logger.info(
        "night_shift.schedule_org_ids_collected",
        extra={
            "num_seer_org_ids": len(seer_org_ids),
            "elapsed_seconds": time.monotonic() - start_time,
        },
    )

    spread_seconds = int(AGENTIC_TRIAGE_SPREAD_DURATION.total_seconds())
    batch_index = 0
    task_kwargs: dict[str, Any] = {}
    if run_options is not None:
        task_kwargs["options"] = dict(run_options)
    if schedule_id is not None:
        task_kwargs["schedule_id"] = schedule_id

    for chunk_index, org_id_chunk in enumerate(chunked(seer_org_ids, 100)):
        org_batch = list(
            Organization.objects.filter(
                id__in=list(org_id_chunk),
                status=OrganizationStatus.ACTIVE,
            )
        )
        eligible = _get_eligible_orgs_from_batch(org_batch)
        for org in eligible:
            delay = int(md5_text(str(org.id)).hexdigest(), 16) % spread_seconds
            run_agentic_triage_for_org.apply_async(
                args=[org.id],
                kwargs=task_kwargs,
                countdown=delay,
                headers={"sentry-propagate-traces": False},
            )
            batch_index += 1

        if chunk_index % 10 == 0:
            logger.info(
                "night_shift.schedule_chunk_processed",
                extra={
                    "chunk_index": chunk_index,
                    "orgs_dispatched_so_far": batch_index,
                    "elapsed_seconds": time.monotonic() - start_time,
                },
            )

    sentry_sdk.metrics.count("night_shift.orgs_dispatched", batch_index)

    logger.info(
        "night_shift.schedule_complete",
        extra={
            "orgs_dispatched": batch_index,
            "elapsed_seconds": time.monotonic() - start_time,
            "schedule_id": schedule_id,
        },
    )


def _prepare_scheduled_run(
    organization: Organization,
    schedule_id: str,
    *,
    workflow_config: SeerWorkflowConfig,
    extras: dict[str, object],
) -> tuple[SeerWorkflowRun, bool]:
    """Return the scheduled run and whether it should execute.

    Existing incomplete runs are resumed. The execution flag is false only
    when an existing run for this schedule_id is complete.
    """
    run, created = SeerWorkflowRun.objects.get_or_create(
        organization=organization,
        workflow_config=workflow_config,
        trigger_key=schedule_id,
        defaults={"extras": extras},
    )
    if created:
        return run, True

    log_extra = {
        "organization_id": organization.id,
        "schedule_id": schedule_id,
        "night_shift_run_id": run.id,
    }
    if run.date_completed is not None:
        logger.info("night_shift.duplicate_run_skipped", extra=log_extra)
        sentry_sdk.metrics.count("night_shift.duplicate_run_skipped", 1)
        return run, False

    logger.info("night_shift.incomplete_run_resumed", extra=log_extra)
    sentry_sdk.metrics.count("night_shift.incomplete_run_resumed", 1)
    return run, True


def _dispatch_agentic_triage_run(
    run: SeerWorkflowRun,
    *,
    resolved_options: SeerAgenticTriageRunOptions,
    execute_in_task: bool,
) -> None:
    task_kwargs: dict[str, Any] = {"options": dict(resolved_options)}

    if execute_in_task:
        run_agentic_triage_execution.apply_async(args=[run.id], kwargs=task_kwargs)
    else:
        run_agentic_triage_execution(run.id, **task_kwargs)


@instrumented_task(
    name="sentry.tasks.seer.night_shift.run_night_shift_for_org",
    alias="sentry.tasks.seer.agentic_triage.run_agentic_triage_for_org",
    namespace=seer_tasks,
    processing_deadline_duration=5 * 60,
)
def run_agentic_triage_for_org(
    organization_id: int,
    *,
    options: SeerAgenticTriageRunOptionsPartial | None = None,
    execute_in_task: bool = False,
    schedule_id: str | None = None,
    **kwargs: Any,
) -> int | None:
    """Run agentic triage for one organization. `options` is a partial dict —
    any missing fields are filled in by build_run_options. Cron dispatches
    with no options (all defaults); the admin trigger passes
    `{"source": "manual", ...}`.

    When execute_in_task is True, the heavy execution phase (eligibility,
    triage, autofix) is dispatched to a separate task so the caller doesn't
    block on it. The run record, if created, is created synchronously."""
    organization = Organization.objects.get_or_none(
        id=organization_id, status=OrganizationStatus.ACTIVE
    )
    if organization is None:
        return None

    if not _is_agentic_triage_enabled(organization):
        logger.info("night_shift.disabled", extra={"organization_id": organization.id})
        return None

    sentry_sdk.set_tags(
        {"organization_id": organization.id, "organization_slug": organization.slug}
    )

    @functools.cache
    def has_autofix_quota() -> bool:
        return quotas.backend.check_seer_quota(
            org_id=organization.id,
            data_category=DataCategory.SEER_AUTOFIX,
        )

    is_scheduled = schedule_id is not None
    cohort_gating = features.has(COHORT_GATING_FEATURE, organization)
    cohort = get_agentic_triage_cohort(organization) if cohort_gating or is_scheduled else None
    scheduled_token_billed = is_scheduled and features.has(
        "organizations:token-billed-seer-enabled", organization
    )
    scheduled_run_allowed = _scheduled_run_allowed(
        organization,
        token_billed=scheduled_token_billed,
        cohort_gating=cohort_gating,
        cohort=cohort,
    )

    if cohort_gating:
        # The quota check passes for every token-billed org.
        passes_quota_check = cohort is not None or has_autofix_quota()
    else:
        # Free-cohort orgs receive Agentic triage without a subscription.
        passes_quota_check = is_free_cohort_org(organization) or has_autofix_quota()
        if is_scheduled:
            _record_cohort_gating_shadow(
                organization,
                cohort=cohort,
                admitted=passes_quota_check and scheduled_run_allowed,
                admitted_by_cohort=cohort is not None
                or (not scheduled_token_billed and has_autofix_quota()),
            )

    if not passes_quota_check and is_scheduled:
        existing_run = SeerWorkflowRun.objects.filter(
            organization=organization,
            workflow_config__strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE,
            trigger_key=schedule_id,
        ).first()  # noqa: S035
        # Without quota, only completed runs or runs with persisted executions can continue.
        if existing_run is None or (
            existing_run.date_completed is None and not existing_run.executions.exists()
        ):
            logger.info("night_shift.no_seer_quota", extra={"organization_id": organization.id})
            return None

    if not scheduled_run_allowed:
        logger.info(
            "night_shift.token_billed_without_cohort"
            if cohort_gating
            else "night_shift.token_billed_without_prior_runs",
            extra={"organization_id": organization.id},
        )
        return None

    resolved_options = build_run_options(
        organization_id=organization.id,
        manual_overrides=options,
    )
    workflow_config = SeerWorkflowConfig.get_or_create_for_strategy(
        organization_id=organization.id,
        strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE,
    )

    extras: dict[str, object] = {"options": dict(resolved_options)}

    # Unscheduled attempts keep a run row so a quota failure is visible to the caller.
    if schedule_id is None:
        run = SeerWorkflowRun.objects.create(
            organization=organization,
            workflow_config=workflow_config,
            extras=extras,
        )
        if not passes_quota_check:
            logger.info("night_shift.no_seer_quota", extra={"organization_id": organization.id})
            _record_run_error(
                run,
                SeerAgenticTriageRunErrorType.NO_QUOTA,
                "No Seer quota available",
            )
            return run.id
    else:
        run, should_execute = _prepare_scheduled_run(
            organization,
            schedule_id,
            workflow_config=workflow_config,
            extras=extras,
        )
        if not should_execute:
            return run.id

    _dispatch_agentic_triage_run(
        run,
        resolved_options=resolved_options,
        execute_in_task=execute_in_task,
    )
    return run.id


def _had_scheduled_run_before_token_billing(organization: Organization) -> bool:
    return SeerWorkflowRun.objects.filter(
        organization=organization,
        workflow_config__strategy=SeerWorkflowStrategy.AGENTIC_TRIAGE,
        trigger_key__isnull=False,
        date_added__gte=TOKEN_BILLING_CUTOFF - TOKEN_BILLING_PRIOR_RUN_WINDOW,
        date_added__lt=TOKEN_BILLING_CUTOFF,
    ).exists()


def _record_cohort_gating_shadow(
    organization: Organization,
    *,
    cohort: AgenticTriageCohort | None,
    admitted: bool,
    admitted_by_cohort: bool,
) -> None:
    sentry_sdk.metrics.count(
        "night_shift.cohort_gating.shadow",
        1,
        attributes={
            "admitted": admitted,
            "admitted_by_cohort": admitted_by_cohort,
            "cohort": cohort.value if cohort is not None else "none",
        },
    )
    if admitted != admitted_by_cohort:
        logger.info(
            "night_shift.cohort_gating.shadow_mismatch",
            extra={
                "organization_id": organization.id,
                "admitted": admitted,
                "admitted_by_cohort": admitted_by_cohort,
            },
        )


def _is_agentic_triage_enabled(organization: Organization) -> bool:
    return options.get("seer.night_shift.enable") and features.has(
        "organizations:seer-night-shift", organization
    )


@instrumented_task(
    name="sentry.tasks.seer.night_shift.run_night_shift_execution",
    alias="sentry.tasks.seer.agentic_triage.run_agentic_triage_execution",
    namespace=seer_tasks,
    processing_deadline_duration=5 * 60,
)
def run_agentic_triage_execution(
    run_id: int,
    *,
    options: SeerAgenticTriageRunOptionsPartial | None = None,
    **kwargs: Any,
) -> None:
    """Heavy phase of an agentic triage run: eligibility, triage, and optional
    autofix dispatch. Single code path used by both sync invocation (from
    run_agentic_triage_for_org) and async dispatch (apply_async)."""
    run = SeerWorkflowRun.objects.select_related("organization").filter(id=run_id).get_or_none()
    if run is None:
        logger.info("night_shift.missing_run", extra={"night_shift_run_id": run_id})
        return None

    organization = run.organization
    stored_options = (run.extras or {}).get("options")
    resolved_options = _run_option_defaults(
        stored_options if isinstance(stored_options, Mapping) else options or {}
    )

    log_extra: dict[str, object] = {
        "organization_id": organization.id,
        "organization_slug": organization.slug,
        "night_shift_run_id": run.id,
    }
    sentry_sdk.set_tags(
        {"organization_id": organization.id, "organization_slug": organization.slug}
    )

    if run.date_completed is not None:
        logger.info("night_shift.execute_already_complete", extra=log_extra)
        return None

    start_time = time.monotonic()
    logger.info("night_shift.execute.start", extra=log_extra)

    if run.executions.exists():
        dispatch_status = _dispatch_pending_shards(run, organization, log_extra, start_time)
        if dispatch_status is not ShardDispatchStatus.COMPLETE:
            logger.info(
                "night_shift.shard_dispatch_incomplete",
                extra={**log_extra, "reason": dispatch_status.value},
            )
            return None
        _complete_run(run)
        return None

    try:
        eligible = _get_eligible_projects(organization, resolved_options["source"])
    except Exception:
        _fail_run(
            run,
            error_type=SeerAgenticTriageRunErrorType.ELIGIBLE_PROJECTS_FAILED,
            message="Failed to get eligible projects",
            event="night_shift.failed_to_get_eligible_projects",
            extra=log_extra,
        )
        return None

    sentry_sdk.metrics.distribution("night_shift.eligible_projects", len(eligible))
    # Stamped so zero-shard runs are distinguishable: no eligible projects vs. no candidates.
    _update_run_extras(run, {"num_eligible_projects": len(eligible)})

    if not eligible:
        logger.info("night_shift.no_eligible_projects", extra=log_extra)
        _complete_run(run)
        return None

    shard_plans, num_candidates = _build_shard_plans(organization, eligible, resolved_options)
    _update_run_extras(run, {"num_candidates": num_candidates})
    if not shard_plans:
        logger.info("night_shift.no_candidates", extra=log_extra)
        _complete_run(run)
        return None

    _maybe_create_shard_plan(run, shard_plans)
    dispatch_status = _dispatch_pending_shards(run, organization, log_extra, start_time)
    if dispatch_status is not ShardDispatchStatus.COMPLETE:
        logger.info(
            "night_shift.shard_dispatch_incomplete",
            extra={**log_extra, "reason": dispatch_status.value},
        )
        return None
    _complete_run(run)


def _agentic_triage_cron_expr() -> str:
    schedule = settings.TASKWORKER_SCHEDULES["seer-night-shift"]["schedule"]
    if not isinstance(schedule, crontab):
        raise TypeError(
            "The seer-night-shift schedule must use taskbroker_client.scheduler.config.crontab"
        )
    return str(schedule)


def _current_schedule_id(now: datetime, cron_expr: str) -> str:
    """Return the most recent scheduled fire time at or before ``now``."""
    base = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return next(CronSim(cron_expr, base, reverse=True)).strftime("%Y-%m-%dT%H:%M")


def _run_option_defaults(data: Mapping[str, Any]) -> SeerAgenticTriageRunOptions:
    """Fill in defaults for any missing fields. Accepts any mapping so it can
    normalize both partial caller input and loosely-typed dicts read back from
    run.extras (which may predate later schema additions)."""
    max_candidates = data.get("max_candidates")
    return SeerAgenticTriageRunOptions(
        source=data.get("source", "cron"),
        max_candidates=default_max_candidates() if max_candidates is None else max_candidates,
        dry_run=data.get("dry_run", False),
        single_run=data.get("single_run", False),
        intelligence_level=data.get("intelligence_level", DEFAULT_INTELLIGENCE_LEVEL),
        reasoning_effort=data.get("reasoning_effort", DEFAULT_REASONING_EFFORT),
        extra_triage_instructions=data.get(
            "extra_triage_instructions", DEFAULT_EXTRA_TRIAGE_INSTRUCTIONS
        ),
    )


# Run-option fields that an AgenticTriageTweaks layer can override. `enabled` is
# intentionally excluded — it gates eligibility, it is not a run option.
_TWEAK_RUN_OPTION_FIELDS = (
    "max_candidates",
    "intelligence_level",
    "reasoning_effort",
    "extra_triage_instructions",
)


def _tweaks_to_partial(tweaks: AgenticTriageTweaks) -> dict[str, Any]:
    """Project an org's AgenticTriageTweaks onto a run-options
    partial, contributing only the fields that were *explicitly* set on it.

    AgenticTriageTweaks fills every unset field with a default, so reading
    attributes directly would emit all fields and clobber lower-precedence
    layers. `exclude_unset` keeps only the fields the payload actually
    specified, so defaults (and lower layers) show through."""
    set_fields = tweaks.dict(exclude_unset=True)
    return {field: set_fields[field] for field in _TWEAK_RUN_OPTION_FIELDS if field in set_fields}


def build_run_options(
    *,
    organization_id: int,
    manual_overrides: Mapping[str, Any] | None = None,
) -> SeerAgenticTriageRunOptions:
    """Resolve a fully-populated set of run options, layering by precedence
    (highest wins):

        manual overrides (`manual_overrides`)
        > per-org overrides (the `seer.night_shift.org_tweaks` option, keyed by
          `organization_id`)
        > global defaults

    Cron runs pass only `organization_id`; the admin trigger also passes
    manual overrides with at least `source="manual"`. Unknown keys are
    ignored."""
    layered: dict[str, Any] = {}
    org_tweaks = get_agentic_triage_org_tweaks(organization_id)
    if org_tweaks is not None:
        layered.update(_tweaks_to_partial(org_tweaks))
    layered.update(manual_overrides or {})
    return _run_option_defaults(layered)


def _get_eligible_orgs_from_batch(
    orgs: Sequence[Organization],
) -> list[Organization]:
    """
    Check feature flags for a batch of orgs.
    Returns orgs that have all required feature flags enabled.
    """
    if is_self_hosted():
        return []

    # enable_seer_coding off => agentic triage can't open a PR for the org.
    enable_coding = OrganizationOption.objects.get_value_bulk(
        orgs, "sentry:enable_seer_coding", ENABLE_SEER_CODING_DEFAULT
    )
    hide_ai = OrganizationOption.objects.get_value_bulk(
        orgs, "sentry:hide_ai_features", HIDE_AI_FEATURES_DEFAULT
    )
    eligible = [org for org in orgs if enable_coding[org] and not hide_ai[org]]

    for feature_name in BATCH_FEATURE_NAMES:
        batch_result = features.batch_has_for_organizations(feature_name, eligible)
        if batch_result is None:
            raise RuntimeError(f"batch_has_for_organizations returned None for {feature_name}")

        eligible = [org for org in eligible if batch_result.get(f"organization:{org.id}", False)]

        if not eligible:
            return []

    gating_result = features.batch_has_for_organizations(COHORT_GATING_FEATURE, eligible) or {}
    cohort_gated = {
        org.id for org in eligible if gating_result.get(f"organization:{org.id}", False)
    }
    legacy_orgs_enabled = options.get("seer.night_shift.enable_for_legacy_orgs")
    if legacy_orgs_enabled and not cohort_gated:
        return eligible

    paid_eligible: list[Organization] = []
    free_cohort_eligible: list[Organization] = []
    for org in eligible:
        if org.id in cohort_gated:
            if _is_eligible_with_cohort_gating(org, legacy_orgs_enabled=legacy_orgs_enabled):
                paid_eligible.append(org)
            continue
        if legacy_orgs_enabled:
            paid_eligible.append(org)
            continue
        has_seat_based_seer = all(features.has(f, org) for f in PER_ORG_FEATURE_NAMES)
        if has_seat_based_seer or features.has("organizations:token-billed-seer-enabled", org):
            paid_eligible.append(org)
        elif is_free_cohort_org(org):
            free_cohort_eligible.append(org)

    return paid_eligible + free_cohort_eligible


def _is_eligible_with_cohort_gating(
    organization: Organization, *, legacy_orgs_enabled: bool
) -> bool:
    if get_agentic_triage_cohort(organization) is not None:
        return True
    if features.has("organizations:token-billed-seer-enabled", organization):
        return False
    return legacy_orgs_enabled or all(features.has(f, organization) for f in PER_ORG_FEATURE_NAMES)


def is_agentic_triage_scheduled_for_org(organization: Organization) -> bool:
    """Whether the agentic triage cron starts scheduled runs for the org.

    Mirrors the gates of `schedule_agentic_triage` and `run_agentic_triage_for_org`
    for scheduled runs, except the Seer-connected repository and Seer quota checks.
    Post-process calls this for every new issue, so the result is cached.
    """
    cache_key = f"seer:agentic-triage-scheduled:{organization.id}"
    cached = cache.get(cache_key)
    if cached is not None:
        return bool(cached)

    scheduled = False
    if _is_agentic_triage_enabled(organization) and _get_eligible_orgs_from_batch([organization]):
        cohort_gating = features.has(COHORT_GATING_FEATURE, organization)
        scheduled = _scheduled_run_allowed(
            organization,
            token_billed=features.has("organizations:token-billed-seer-enabled", organization),
            cohort_gating=cohort_gating,
            cohort=get_agentic_triage_cohort(organization) if cohort_gating else None,
        )
    cache.set(cache_key, scheduled, timeout=60 * 60)
    return scheduled


def _scheduled_run_allowed(
    organization: Organization,
    *,
    token_billed: bool,
    cohort_gating: bool,
    cohort: AgenticTriageCohort | None,
) -> bool:
    if not token_billed:
        return True
    # After the move to token billing, only orgs that had agentic triage before keep
    # scheduled runs: a pre-migration cohort, or a scheduled run before the cutoff.
    if cohort_gating:
        return cohort is not None
    return _had_scheduled_run_before_token_billing(organization)


def _update_run_extras(
    run: SeerWorkflowRun, updates: Mapping[str, object]
) -> dict[str, object] | None:
    using = router.db_for_write(SeerWorkflowRun)
    with transaction.atomic(using=using):
        locked_run = SeerWorkflowRun.objects.select_for_update().get(id=run.id)
        if locked_run.date_completed is not None:
            return None

        extras = {**(locked_run.extras or {}), **updates}
        locked_run.update(extras=extras)
        run.extras = extras
        return extras


def _complete_run(run: SeerWorkflowRun) -> None:
    using = router.db_for_write(SeerWorkflowRun)
    with transaction.atomic(using=using):
        locked_run = SeerWorkflowRun.objects.select_for_update().get(id=run.id)
        if locked_run.date_completed is not None:
            return

        extras = dict(locked_run.extras or {})
        extras.pop("error_message", None)
        extras.pop("error_type", None)
        locked_run.update(extras=extras, date_completed=timezone.now())


def _record_run_error(
    run: SeerWorkflowRun, error_type: SeerAgenticTriageRunErrorType, message: str
) -> None:
    _update_run_extras(run, {"error_type": error_type.value, "error_message": message})


def _fail_run(
    run: SeerWorkflowRun,
    *,
    error_type: SeerAgenticTriageRunErrorType,
    message: str,
    event: str,
    extra: dict[str, object],
) -> None:
    """Log an exception and record an error message on the run."""
    logger.exception(event, extra=extra)
    _record_run_error(run, error_type, message)


@dataclasses.dataclass(frozen=True)
class EligibleProject:
    project: Project
    tweaks: AgenticTriageTweaks
    stopping_point: AutofixStoppingPoint
    connected_repos: list[str]
    # None for seat-based and token-billed orgs, regardless of the project's own setting.
    automation_tuning: AutofixAutomationTuningSettings | None


def _get_eligible_projects(
    organization: Organization,
    source: WorkflowRunSource,
) -> list[EligibleProject]:
    """Return active projects that have automation enabled and connected repos,
    each paired with its parsed agentic triage tweaks.

    Manual triggers bypass the tweaks.enabled gate — the user explicitly asked
    for this run. Scheduler runs respect it, and are additionally restricted to
    the org's allowed_project_slugs when that override is set."""
    project_qs = Project.objects.filter(organization=organization, status=ObjectStatus.ACTIVE)
    if source == "cron":
        org_tweaks = get_agentic_triage_org_tweaks(organization.id)
        if org_tweaks is not None and org_tweaks.allowed_project_slugs is not None:
            project_qs = project_qs.filter(slug__in=org_tweaks.allowed_project_slugs)
    project_map = {p.id: p for p in project_qs}
    if not project_map:
        return []

    preferences = bulk_read_preferences_from_sentry_db(
        organization.id, list(project_map), limit_repos=True
    )

    is_legacy_org = not is_seer_seat_or_token_billed_enabled(organization)

    eligible: list[EligibleProject] = []
    for pid, project in project_map.items():
        pref = preferences.get(pid)
        if pref is None:
            continue
        tweaks = get_agentic_triage_tweaks(project)
        stopping_point = AutofixStoppingPoint(
            pref.automated_run_stopping_point or SEER_AUTOMATED_RUN_STOPPING_POINT_DEFAULT
        )

        reasons: list[str] = []
        if not pref.repositories:
            reasons.append("no_connected_repos")
        if pref.autofix_automation_tuning == AutofixAutomationTuningSettings.OFF:
            reasons.append("automation_tuning_off")
        if source == "cron" and not tweaks.enabled:
            reasons.append("tweaks_disabled")
        if is_legacy_org and is_seer_autotriggered_autofix_rate_limited(project):
            reasons.append("autofix_rate_limited")
        if stopping_point != AutofixStoppingPoint.OPEN_PR or not get_open_prs(project.get_option):
            # Agentic triage's only output is a PR, so a project that stops
            # short of open_pr can never produce a usable result.
            reasons.append("not_pr_producing")

        if reasons:
            logger.info(
                "night_shift.project_filtered",
                extra={
                    "organization_id": organization.id,
                    "project_id": pid,
                    "reasons": reasons,
                    "automation_tuning": pref.autofix_automation_tuning.value,
                    "tweaks_enabled": tweaks.enabled,
                    "stopping_point": stopping_point.value,
                },
            )
            continue

        eligible.append(
            EligibleProject(
                project=project,
                tweaks=tweaks,
                stopping_point=stopping_point,
                connected_repos=[f"{repo.owner}/{repo.name}" for repo in pref.repositories],
                automation_tuning=pref.autofix_automation_tuning if is_legacy_org else None,
            )
        )

    return eligible


def _should_use_per_project_quotas(source: WorkflowRunSource, organization_id: int) -> bool:
    """When allowed_project_slugs (org_tweaks) is set, give each project its
    own quota. Manual runs bypass allowed_project_slugs, so never per-project."""
    if source != "cron":
        return False
    org_tweaks = get_agentic_triage_org_tweaks(organization_id)
    return org_tweaks is not None and org_tweaks.allowed_project_slugs is not None


def _build_shard_plans(
    organization: Organization,
    eligible: Sequence[EligibleProject],
    resolved_options: SeerAgenticTriageRunOptions,
) -> tuple[list[AgenticTriageShardPlan], int]:
    eligible_projects = [ep.project for ep in eligible]
    repos_by_project = {ep.project.id: ep.connected_repos for ep in eligible}
    tuning_by_project = {
        ep.project.id: ep.automation_tuning.value
        for ep in eligible
        if ep.automation_tuning is not None
    }
    per_project_quotas = _should_use_per_project_quotas(resolved_options["source"], organization.id)
    score_strategy = (
        fixability_score_strategy_per_project if per_project_quotas else fixability_score_strategy
    )
    scored = score_strategy(eligible_projects, resolved_options["max_candidates"])

    shard_size = max(1, options.get("seer.night_shift.shard_size"))
    chunks = list(chunked(scored, shard_size))
    shard_plans: list[AgenticTriageShardPlan] = []
    for shard_index, chunk in enumerate(chunks):
        payload = AgenticTriagePayload(
            candidates=[
                TriageCandidate(
                    group_id=candidate.group.id,
                    title=candidate.group.title,
                    culprit=candidate.group.culprit,
                    times_seen=candidate.group.times_seen,
                    first_seen=candidate.group.first_seen.isoformat(),
                    priority=priority_label(candidate.group.priority),
                    connected_repos=repos_by_project.get(candidate.group.project_id, []),
                    automation_tuning=tuning_by_project.get(candidate.group.project_id),
                )
                for candidate in chunk
            ],
            tweaks=TriageTweaks(
                intelligence_level=resolved_options["intelligence_level"],
                reasoning_effort=resolved_options["reasoning_effort"],
                extra_triage_instructions=resolved_options["extra_triage_instructions"],
            ),
        )
        num_candidates = len(payload.candidates)
        title = ngettext(
            "Agentic triage (%(count)d candidate)",
            "Agentic triage (%(count)d candidates)",
            num_candidates,
        ) % {"count": num_candidates}
        if len(chunks) > 1:
            title += f" — part {shard_index + 1} of {len(chunks)}"
        shard_plans.append(AgenticTriageShardPlan(payload=payload.dict(), title=title))

    return shard_plans, len(scored)


def _maybe_create_shard_plan(
    run: SeerWorkflowRun, shard_plans: Sequence[AgenticTriageShardPlan]
) -> None:
    using = router.db_for_write(SeerWorkflowRunExecution)
    with transaction.atomic(using=using):
        locked_run = SeerWorkflowRun.objects.select_for_update().get(id=run.id)
        if locked_run.executions.exists():
            return

        SeerWorkflowRunExecution.objects.bulk_create(
            [
                SeerWorkflowRunExecution(run=locked_run, extras=plan.to_extras())
                for plan in shard_plans
            ]
        )


def _dispatch_pending_shards(
    run: SeerWorkflowRun,
    organization: Organization,
    log_extra: dict[str, object],
    start_time: float,
) -> ShardDispatchStatus:
    """Dispatch every unlinked shard and return its durable completion status."""
    try:
        client = SeerAgentClient(organization)
    except SeerPermissionError:
        logger.info("night_shift.no_seer_access", extra=log_extra)
        _record_run_error(
            run,
            SeerAgenticTriageRunErrorType.NO_SEER_ACCESS,
            "Organization does not have Seer access",
        )
        return ShardDispatchStatus.NO_SEER_ACCESS

    using = router.db_for_write(SeerWorkflowRunExecution)
    planned_shards = list(run.executions.order_by("id"))
    dispatched = 0
    for shard_index, planned_shard in enumerate(planned_shards):
        with transaction.atomic(using=using):
            shard = SeerWorkflowRunExecution.objects.select_for_update().get(id=planned_shard.id)
            if shard.seer_run_id:
                dispatched += 1
                continue

            shard_plan = AgenticTriageShardPlan.from_extras(shard.extras)
            if shard_plan is None:
                logger.error(
                    "night_shift.invalid_shard_plan",
                    extra={**log_extra, "shard_index": shard_index},
                )
                _record_run_error(
                    run,
                    SeerAgenticTriageRunErrorType.INVALID_SHARD_PLAN,
                    "Invalid agentic triage shard plan",
                )
                return ShardDispatchStatus.INVALID_SHARD_PLAN

            def _link_shard(created: SeerRun) -> None:
                shard.seer_run = created
                shard.save(update_fields=["seer_run"])

            try:
                client.start_feature_run(
                    feature_id="night_shift",
                    payload=shard_plan.payload,
                    title=shard_plan.title,
                    flush=False,
                    on_run_created=_link_shard,
                    referrer="night_shift",
                )
            except Exception:
                logger.exception(
                    "night_shift.shard_dispatch_failed",
                    extra={
                        **log_extra,
                        "shard_index": shard_index,
                        "num_shards": len(planned_shards),
                    },
                )
                continue
            dispatched += 1

    if dispatched != len(planned_shards):
        failed_shards = len(planned_shards) - dispatched
        sentry_sdk.metrics.count("night_shift.shard_dispatch_failure", failed_shards)
        _record_run_error(
            run,
            SeerAgenticTriageRunErrorType.SHARD_DISPATCH_FAILED,
            f"Failed to dispatch {failed_shards} of {len(planned_shards)} triage shards",
        )
        logger.warning(
            "night_shift.partial_dispatch_failure",
            extra={
                **log_extra,
                "num_shards": len(planned_shards),
                "num_shards_dispatched": dispatched,
            },
        )
        return ShardDispatchStatus.PARTIAL_FAILURE

    sentry_sdk.metrics.distribution("night_shift.org_run_duration", time.monotonic() - start_time)
    logger.info(
        "night_shift.feature_dispatched",
        extra={
            **log_extra,
            "num_eligible_projects": (run.extras or {}).get("num_eligible_projects"),
            "num_candidates": (run.extras or {}).get("num_candidates"),
            "num_shards": len(planned_shards),
            "num_shards_dispatched": dispatched,
        },
    )
    return ShardDispatchStatus.COMPLETE
