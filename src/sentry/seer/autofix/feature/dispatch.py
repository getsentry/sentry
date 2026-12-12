from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from django.contrib.auth.models import AnonymousUser
from django.db import router, transaction
from django.db.models import Q, QuerySet
from sentry_protos.billing.v1.common.v1 import seer_billing_feature_pb2 as billing

from sentry import features, quotas
from sentry.constants import (
    ENABLE_SEER_CODING_DEFAULT,
    DataCategory,
)
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.seer.agent.billing import require_concrete_billing_feature
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.agent.client_utils import (
    AgentRunOptions,
    collect_user_org_context,
)
from sentry.seer.agent.on_completion_hook import extract_hook_definition
from sentry.seer.autofix.commit_author import SeerCommitAuthor
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.exceptions import NoSeerQuotaException, SeerOutOfCreditsException
from sentry.seer.autofix.feature.models import (
    FEATURE_ID,
    LEGACY_FEATURE_ID,
    SINGLE_RUN_FEATURE_ID,
    AutofixFeaturePayload,
    AutofixSingleRunFeaturePayload,
    AutofixSingleRunPrInternalSettings,
    CodeChangesStepArgs,
    PrIterationStepArgs,
    RCAStepArgs,
    SolutionStepArgs,
)
from sentry.seer.autofix.open_prs import get_open_prs
from sentry.seer.autofix.pr_iteration.feedback import (
    Feedback,
    serialize_feedback,
)
from sentry.seer.autofix.single_run import (
    CODING_AGENT_HANDOFF_KEY,
    SINGLE_RUN_ENABLE_CODING_KEY,
    hands_off_to_coding_agent,
)
from sentry.seer.autofix.steps import AutofixStep
from sentry.seer.autofix.utils import (
    AgenticTriageCohort,
    AutofixStoppingPoint,
    get_agentic_triage_cohort,
    get_automation_handoff,
    get_event_matched_project_repo_ids,
    is_free_cohort_org,
)
from sentry.seer.credits import (
    SeerOperation,
    billing_feature_label,
    check_seer_operation,
    get_denial_reason,
)
from sentry.seer.models.run import SeerAgentRun, SeerRun
from sentry.seer.models.seer_api_models import UNKNOWN_RUN_ID_FOR_GROUP, SeerPermissionError
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.utils import metrics

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AutofixFeatureArgs:
    step: AutofixStep
    referrer: AutofixReferrer
    step_args: RCAStepArgs | SolutionStepArgs | CodeChangesStepArgs | PrIterationStepArgs
    existing_run_id: int | None = None
    insert_index: int | None = None
    user_context: str | None = None
    stopping_point: AutofixStoppingPoint | None = None
    allow_free_cohort: bool = False
    user: User | RpcUser | AnonymousUser | None = None
    flush: bool = True
    single_run: bool = False
    billing_feature: int | None = None


def _run_mirrors(group: Group, run_id: int) -> QuerySet[SeerAgentRun]:
    return SeerAgentRun.objects.filter(
        run__organization_id=group.organization.id,
        run__seer_run_state_id=run_id,
    )


def _mirror_matches_issue(group: Group) -> Q:
    return Q(group_id=group.id, project_id=group.project_id)


def get_run_billing_feature(state: SeerRunState, *, legacy_feature: int) -> int:
    """Preserve a run's feature; attribute legacy runs at the current entry point."""
    return require_concrete_billing_feature(
        legacy_feature if state.billing_feature in (None, 0) else state.billing_feature
    )


def autofix_run_targets_other_issue(group: Group, run_id: int) -> bool:
    """True unless ``run_id`` is mirrored to this issue's group and project.

    Autofix runs are stored with both when they start, so a missing row is not
    this issue's run.
    """
    return not _run_mirrors(group, run_id).filter(_mirror_matches_issue(group)).exists()


def require_autofix_run_for_group(
    group: Group, run_id: int, sources: tuple[str, ...] = (FEATURE_ID, LEGACY_FEATURE_ID)
) -> SeerAgentRun:
    """The autofix run mirror for this issue, or a permission error.

    ``run_id`` comes from the request body. Org membership is not enough: the
    mirror must be this issue's group and project, or a member can continue a
    run on a project they cannot access by keeping their own issue in the URL.
    """
    agent_run = (
        _run_mirrors(group, run_id)
        .filter(source__in=sources)
        .select_related("run")
        .filter(_mirror_matches_issue(group))
        .first()
    )
    if agent_run is None:
        raise SeerPermissionError(UNKNOWN_RUN_ID_FOR_GROUP)
    return agent_run


def should_use_single_run(
    group: Group,
    step: str,
    *,
    existing_run_id: int | None = None,
    single_run_requested: bool = False,
) -> bool:
    # Only fresh root-cause starts qualify: later steps and retries continue step-by-step runs.
    if step != AutofixStep.ROOT_CAUSE or existing_run_id is not None:
        return False
    return single_run_requested or features.has(
        "organizations:autofix-single-run", group.organization
    )


def single_run_stopping_point(
    project: Project, requested: AutofixStoppingPoint | None
) -> AutofixStoppingPoint:
    if requested is not None and requested != AutofixStoppingPoint.OPEN_PR:
        return requested
    return (
        AutofixStoppingPoint.OPEN_PR
        if get_open_prs(project.get_option)
        else AutofixStoppingPoint.CODE_CHANGES
    )


def _single_run_pr_internal_settings(
    group: Group,
    referrer: AutofixReferrer,
    commit_author: SeerCommitAuthor | None = None,
) -> AutofixSingleRunPrInternalSettings:
    from sentry.seer.autofix.autofix_agent import (
        build_pr_description_suffix,
        should_open_autofix_pr_as_draft,
    )

    return AutofixSingleRunPrInternalSettings(
        description_suffix=build_pr_description_suffix(group, referrer),
        ready_for_review=not should_open_autofix_pr_as_draft(group.organization),
        commit_author=commit_author,
    )


_CODING_STOPPING_POINTS = (AutofixStoppingPoint.CODE_CHANGES, AutofixStoppingPoint.OPEN_PR)


def will_hand_off_to_coding_agent(
    group: Group, stopping_point: AutofixStoppingPoint | None
) -> bool:
    return (
        stopping_point in _CODING_STOPPING_POINTS
        and get_automation_handoff(group.project.get_option) is not None
    )


def single_run_writes_code(group: Group, requested: AutofixStoppingPoint | None) -> bool:
    return (
        single_run_stopping_point(group.project, requested) in _CODING_STOPPING_POINTS
        and not will_hand_off_to_coding_agent(group, requested)
        and _org_allows_coding(group)
    )


def _org_allows_coding(group: Group) -> bool:
    return bool(
        group.organization.get_option(
            "sentry:enable_seer_coding", default=ENABLE_SEER_CODING_DEFAULT
        )
    )


def check_autofix_billing(
    organization: Organization,
    billing_feature: int,
    operation: SeerOperation,
    *,
    is_new_run: bool,
    skip_quota_for_free_cohort: bool = False,
) -> bool:
    """
    Raise if the organization can't pay for the operation. Token-billed orgs are
    checked for credits under the run's billing feature, and everyone else is checked for
    quota once per run. Returns whether the operation uses quota.
    """
    # Check credits for token-billed orgs.
    if features.has("organizations:token-billed-seer-enabled", organization):
        credits = check_seer_operation(organization, billing_feature, operation)
        if not credits.has_enough_credits:
            raise SeerOutOfCreditsException(get_denial_reason(credits))
        return False

    # Check quota for non-token-billed orgs once per run.
    # Free cohort orgs skip quota when the caller passes skip_quota_for_free_cohort=True.
    # Only agentic triage does, and it is not exposed via API.
    skips_quota = skip_quota_for_free_cohort and (
        get_agentic_triage_cohort(organization) is AgenticTriageCohort.FREE
        if features.has("organizations:seer-agentic-triage-cohort-gating", organization)
        else is_free_cohort_org(organization)
    )
    uses_quota = is_new_run and not skips_quota
    if uses_quota and not quotas.backend.check_seer_quota(
        org_id=organization.id,
        data_category=DataCategory.SEER_AUTOFIX,
    ):
        raise NoSeerQuotaException()
    return uses_quota


def continue_single_run(
    agent_run: SeerAgentRun,
    group: Group,
    reply: str,
    *,
    referrer: AutofixReferrer,
    billing_feature: int,
    user: User | RpcUser,
    can_publish: bool,
    retry_block_id: str | None = None,
    retry_input_revision: int | None = None,
) -> SeerRun:
    # A run handing off to the project's coding agent never gets code tools, so Seer doesn't
    # write a fix the agent is also writing.
    enable_coding = not hands_off_to_coding_agent(agent_run) and _org_allows_coding(group)
    open_pr = enable_coding and can_publish
    return _continue_single_run(
        agent_run,
        group,
        reply=reply,
        user=user,
        enable_coding=enable_coding,
        pr_internal_settings=(
            _single_run_pr_internal_settings(group, referrer) if open_pr else None
        ),
        referrer=referrer,
        billing_feature=billing_feature,
        operation=SeerOperation.AUTOFIX_SINGLE_RUN_REPLY,
        retry_block_id=retry_block_id,
        retry_input_revision=retry_input_revision,
    )


def continue_single_run_from_pr_feedback(
    agent_run: SeerAgentRun,
    group: Group,
    *,
    reply: str,
    feedback: Sequence[Feedback],
    iteration_index: int,
    iteration_id: int | None,
    commit_author: SeerCommitAuthor | None,
    referrer: AutofixReferrer,
    billing_feature: int,
) -> SeerRun:
    enable_coding = _org_allows_coding(group)
    return _continue_single_run(
        agent_run,
        group,
        reply=reply,
        user=None,
        enable_coding=enable_coding,
        pr_internal_settings=(
            _single_run_pr_internal_settings(group, referrer, commit_author)
            if enable_coding
            else None
        ),
        referrer=referrer,
        billing_feature=billing_feature,
        operation=SeerOperation.AUTOFIX_PR_ITERATION,
        pr_feedback=PrIterationStepArgs(
            iteration_index=iteration_index,
            iteration_id=iteration_id,
            feedback=serialize_feedback(feedback),
        ),
    )


def _continue_single_run(
    agent_run: SeerAgentRun,
    group: Group,
    *,
    reply: str,
    user: User | RpcUser | None,
    enable_coding: bool,
    pr_internal_settings: AutofixSingleRunPrInternalSettings | None,
    referrer: AutofixReferrer,
    billing_feature: int,
    operation: SeerOperation,
    pr_feedback: PrIterationStepArgs | None = None,
    retry_block_id: str | None = None,
    retry_input_revision: int | None = None,
) -> SeerRun:
    from sentry.seer.autofix.on_completion_hook import AutofixOnCompletionHook

    billing_feature = require_concrete_billing_feature(billing_feature)
    try:
        check_autofix_billing(group.organization, billing_feature, operation, is_new_run=False)
    except SeerOutOfCreditsException as e:
        logger.info(
            "autofix_feature.dispatch.out_of_credits",
            extra={
                "group_id": group.id,
                "organization_id": group.organization.id,
                "run_id": agent_run.run.seer_run_state_id,
                "operation": operation.value,
                "referrer": referrer.value,
                "billing_feature": billing_feature_label(billing_feature),
                "denial_reason": e.denial_reason,
            },
        )
        raise

    if enable_coding and agent_run.extras.get(SINGLE_RUN_ENABLE_CODING_KEY) is not True:
        with transaction.atomic(router.db_for_write(SeerAgentRun)):
            locked = SeerAgentRun.objects.select_for_update().get(id=agent_run.id)
            extras = {**locked.extras, SINGLE_RUN_ENABLE_CODING_KEY: True}
            locked.update(extras=extras)
        agent_run.extras = extras

    payload = AutofixSingleRunFeaturePayload(
        group_id=group.id,
        project_id=group.project_id,
        short_id=group.qualified_short_id or str(group.id),
        title=group.title or "Unknown error",
        culprit=group.culprit or "unknown",
        on_completion_hook=extract_hook_definition(AutofixOnCompletionHook, call_on_failure=True),
        should_run_repo_checks=True,
        existing_run_id=agent_run.run.seer_run_state_id,
        reply=reply,
        retry_block_id=retry_block_id,
        retry_input_revision=retry_input_revision,
        pr_internal_settings=pr_internal_settings,
        coding_agent_handoff=hands_off_to_coding_agent(agent_run),
        pr_feedback=pr_feedback,
    )
    agent_run_options = AgentRunOptions(
        is_context_engine_enabled=False,
        enable_frontend_code_search=False,
        enable_coding=enable_coding,
        enable_write_pull_request=pr_internal_settings is not None,
    )

    client = SeerAgentClient(
        organization=group.organization,
        project=group.project,
        group=group,
        user=user,
        enable_coding=enable_coding,
    )
    return client.continue_feature_run(
        billing_feature=billing_feature,
        existing_agent_run=agent_run,
        payload=payload.dict(),
        referrer=referrer.value,
        user_org_context=collect_user_org_context(
            user,
            group.organization,
            priority_project_repo_ids=get_event_matched_project_repo_ids(group),
        ),
        agent_run_options=agent_run_options,
    )


def trigger_autofix_feature(
    group: Group,
    args: AutofixFeatureArgs,
) -> SeerRun:
    # Avoid a circular import through the legacy Autofix dispatcher.
    from sentry.seer.autofix.on_completion_hook import AutofixOnCompletionHook

    existing_agent_run: SeerAgentRun | None = None
    if args.existing_run_id is not None:
        existing_agent_run = require_autofix_run_for_group(group, args.existing_run_id)
    is_new_run = existing_agent_run is None

    billing_feature = args.billing_feature
    if is_new_run and billing_feature in (None, billing.SEER_BILLING_FEATURE_UNSPECIFIED):
        logger.warning(
            "autofix_feature.dispatch.missing_billing_feature",
            extra={
                "group_id": group.id,
                "organization_id": group.organization.id,
                "referrer": args.referrer.value,
                "billing_feature": billing_feature,
            },
        )
        billing_feature = billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS
    billing_feature = require_concrete_billing_feature(billing_feature)
    single_run = should_use_single_run(
        group,
        args.step,
        existing_run_id=args.existing_run_id,
        single_run_requested=args.single_run,
    )
    stopping_point = (
        single_run_stopping_point(group.project, args.stopping_point)
        if single_run
        else args.stopping_point
    )
    if single_run:
        # Only automated runs, which pass the project's stopping point, hand off to the coding
        # agent. A manual run names none, so Seer writes the fix and follows the project's Open PRs.
        hand_off = will_hand_off_to_coding_agent(group, args.stopping_point)
        enable_coding = single_run_writes_code(group, args.stopping_point)
    else:
        hand_off = False
        enable_coding = args.step in (AutofixStep.CODE_CHANGES, AutofixStep.PR_ITERATION)
    operation = (
        SeerOperation.AUTOFIX_SINGLE_RUN
        if single_run and enable_coding
        else args.step.seer_operation
    )
    try:
        uses_quota = check_autofix_billing(
            group.organization,
            billing_feature,
            operation,
            is_new_run=is_new_run,
            # Free cohort orgs bypass quota only when called from agentic triage
            # (allow_free_cohort=True). Not exposed via the API.
            skip_quota_for_free_cohort=args.allow_free_cohort,
        )
    except NoSeerQuotaException:
        logger.warning(
            "autofix_feature.dispatch.quota_denied",
            extra={
                "group_id": group.id,
                "organization_id": group.organization.id,
                "referrer": args.referrer.value,
            },
        )
        raise
    except SeerOutOfCreditsException as e:
        logger.info(
            "autofix_feature.dispatch.out_of_credits",
            extra={
                "group_id": group.id,
                "organization_id": group.organization.id,
                "run_id": args.existing_run_id,
                "operation": operation.value,
                "referrer": args.referrer.value,
                "billing_feature": billing_feature_label(billing_feature),
                "denial_reason": e.denial_reason,
            },
        )
        raise

    on_completion_hook = extract_hook_definition(AutofixOnCompletionHook, call_on_failure=True)
    short_id = group.qualified_short_id or str(group.id)
    title = group.title or "Unknown error"
    culprit = group.culprit or "unknown"

    payload: AutofixFeaturePayload | AutofixSingleRunFeaturePayload
    if single_run:
        if not isinstance(args.step_args, RCAStepArgs):
            raise ValueError("Single runs need root cause step args")
        payload = AutofixSingleRunFeaturePayload(
            group_id=group.id,
            project_id=group.project_id,
            short_id=short_id,
            title=title,
            culprit=culprit,
            on_completion_hook=on_completion_hook,
            intelligence_level=args.step_args.intelligence_level,
            reasoning_effort=args.step_args.reasoning_effort,
            repo_pins=args.step_args.repo_pins,
            user_context=args.user_context,
            should_run_repo_checks=True,
        )
        payload.coding_agent_handoff = hand_off
        open_pr = enable_coding and stopping_point == AutofixStoppingPoint.OPEN_PR
        if open_pr:
            payload.pr_internal_settings = _single_run_pr_internal_settings(group, args.referrer)
    else:
        payload = AutofixFeaturePayload(
            group_id=group.id,
            project_id=group.project_id,
            short_id=short_id,
            title=title,
            culprit=culprit,
            on_completion_hook=on_completion_hook,
            step=args.step,
            existing_run_id=args.existing_run_id,
            insert_index=args.insert_index,
            user_context=args.user_context,
            stopping_point=(args.stopping_point.value if args.stopping_point is not None else None),
            step_args=args.step_args,
        )
        open_pr = False

    client = SeerAgentClient(
        organization=group.organization,
        project=group.project,
        group=group,
        user=args.user,
        enable_coding=enable_coding,
    )

    agent_run_options = AgentRunOptions(
        is_context_engine_enabled=False,
        enable_frontend_code_search=False,
        enable_coding=enable_coding,
    )
    if args.step == AutofixStep.PR_ITERATION and features.has(
        "organizations:autofix-pr-iteration-pin-to-pr-head", group.organization
    ):
        agent_run_options["pin_to_pr_head"] = True
    if open_pr:
        agent_run_options["enable_write_pull_request"] = True

    extras: dict[str, Any] = {
        "referrer": args.referrer.value,
    }
    # Store the stopping point here for delivery to use when advancing steps.
    if stopping_point is not None:
        extras["stopping_point"] = stopping_point.value
    # Decided once here so the tools the run gets and the completion hook's handoff agree,
    # even if the project's handoff settings change mid-run.
    if hand_off:
        extras[CODING_AGENT_HANDOFF_KEY] = True
    if single_run:
        extras[SINGLE_RUN_ENABLE_CODING_KEY] = enable_coding

    user_org_context = collect_user_org_context(
        args.user,
        group.organization,
        priority_project_repo_ids=get_event_matched_project_repo_ids(group),
    )
    if is_new_run:
        run = client.start_feature_run(
            feature_id=SINGLE_RUN_FEATURE_ID if single_run else FEATURE_ID,
            billing_feature=billing_feature,
            payload=payload.dict(),
            referrer=args.referrer.value,
            user_org_context=user_org_context,
            agent_run_options=agent_run_options,
            title=f"Autofix — {short_id}" if single_run else f"Autofix RCA — {short_id}",
            flush=args.flush,
            extras=extras,
            enable_turn_queue=features.has(
                "organizations:seer-explorer-turn-queue", group.organization, actor=args.user
            ),
        )
    elif existing_agent_run is not None:
        run = client.continue_feature_run(
            billing_feature=billing_feature,
            existing_agent_run=existing_agent_run,
            payload=payload.dict(),
            referrer=args.referrer.value,
            user_org_context=user_org_context,
            agent_run_options=agent_run_options,
        )
    else:
        raise Exception("Unhandled run_id branch, this should never happen")

    if uses_quota:
        quotas.backend.record_seer_run(
            group.organization.id, group.project.id, DataCategory.SEER_AUTOFIX
        )

    metrics.incr(
        "autofix_feature.trigger",
        tags={
            "referrer": args.referrer.value,
            "step": args.step.value,
            "mode": "single_run" if single_run else "steps",
        },
        sample_rate=1,
    )

    logger.info(
        "autofix_feature.dispatch.started",
        extra={
            "step": args.step.value,
            "group_id": group.id,
            "organization_id": group.organization.id,
            "run_id": run.seer_run_state_id,
            "referrer": args.referrer.value,
            "stopping_point": stopping_point,
            "single_run": single_run,
            "flush": args.flush,
            "allow_free_cohort": args.allow_free_cohort,
            "has_user_context": args.user_context is not None,
        },
    )

    return run
