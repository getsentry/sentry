from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, TypedDict, cast

from rest_framework.exceptions import PermissionDenied
from scm.types import GetBranchProtocol, GetRepositoryProtocol
from sentry_sdk import traces

from sentry import features
from sentry.analytics.events.autofix_events import (
    AiAutofixAgentHandoffEvent,
    AiAutofixCodeChangesCompletedEvent,
    AiAutofixCodeChangesStartedEvent,
    AiAutofixIterationCompletedEvent,
    AiAutofixIterationStartedEvent,
    AiAutofixPhaseEvent,
    AiAutofixPrCreatedStartedEvent,
    AiAutofixRootCauseCompletedEvent,
    AiAutofixRootCauseStartedEvent,
    AiAutofixSolutionCompletedEvent,
    AiAutofixSolutionStartedEvent,
)
from sentry.constants import ENABLE_SEER_CODING_DEFAULT
from sentry.integrations.models.external_issue import ExternalIssue
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.group import Group
from sentry.models.grouplink import GroupLink
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.autofix.analytics import record_autofix_event
from sentry.seer.autofix.commit_author import SeerCommitAuthor
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.exceptions import NoSeerQuotaException, SeerOutOfCreditsException
from sentry.seer.autofix.feature.dispatch import (
    AutofixFeatureArgs,
    autofix_run_targets_other_issue,
    check_autofix_billing,
    get_run_billing_feature,
    require_autofix_run_for_group,
    trigger_autofix_feature,
)
from sentry.seer.autofix.feature.models import (
    FEATURE_ID,
    LEGACY_FEATURE_ID,
    SINGLE_RUN_FEATURE_ID,
    CodeChangesStepArgs,
    PrIterationStepArgs,
    RCAStepArgs,
    RepoPin,
    RepoPins,
    SolutionStepArgs,
)
from sentry.seer.autofix.pr_iteration.constants import REVIEW_REQUEST_FLAG
from sentry.seer.autofix.pr_iteration.feedback import Feedback, serialize_feedback
from sentry.seer.autofix.pr_iteration.iterations import (
    PrIterationNoPullRequestException,
    get_open_iteration_index,
)
from sentry.seer.autofix.single_run import (
    SINGLE_RUN_ROOT_CAUSE_KEY,
    is_single_run,
    single_run_relevant_repos,
)
from sentry.seer.autofix.steps import AutofixStep
from sentry.seer.autofix.types import AutofixHandoffResponse
from sentry.seer.autofix.utils import (
    AutofixStoppingPoint,
    get_agentic_triage_cohort,
    get_event_matched_project_repo_ids,
    is_free_cohort_org,
    read_preference_from_sentry_db,
)
from sentry.seer.credits import SeerOperation, billing_feature_label
from sentry.seer.entrypoints.operator import (
    SeerActivityAttribution,
    SeerAutofixOperator,
    process_autofix_updates,
    record_seer_activity,
)
from sentry.seer.models import SeerApiError, SeerRepoDefinition
from sentry.seer.models.run import SeerAgentRun, SeerRun
from sentry.seer.models.seer_api_models import UNKNOWN_RUN_ID_FOR_GROUP, SeerPermissionError
from sentry.sentry_apps.event_types import SentryAppEventType
from sentry.sentry_apps.models.platformexternalissue import PlatformExternalIssue
from sentry.sentry_apps.tasks.sentry_apps import broadcast_webhooks_for_organization
from sentry.sentry_apps.utils.webhooks import SeerActionType
from sentry.utils import json, metrics
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor

if TYPE_CHECKING:
    from django.contrib.auth.models import AnonymousUser
    from scm.manager import SourceCodeManager

    from sentry.models.organization import Organization
    from sentry.users.models.user import User
    from sentry.users.services.user import RpcUser

logger = logging.getLogger(__name__)

# Most provider calls a single autofix kickoff makes at once while pinning repos.
_REPO_PIN_MAX_WORKERS = 8


class StepConfig:
    """Configuration for an autofix step."""

    def __init__(
        self,
        started_event: type[AiAutofixPhaseEvent] | None = None,
        completed_event: type[AiAutofixPhaseEvent] | None = None,
    ):
        self.started_event = started_event
        self.completed_event = completed_event


# Every step runs through Seer, see autofix/feature.py in seer for changing behavior
STEP_CONFIGS: dict[AutofixStep, StepConfig] = {
    AutofixStep.ROOT_CAUSE: StepConfig(
        started_event=AiAutofixRootCauseStartedEvent,
        completed_event=AiAutofixRootCauseCompletedEvent,
    ),
    AutofixStep.SOLUTION: StepConfig(
        started_event=AiAutofixSolutionStartedEvent,
        completed_event=AiAutofixSolutionCompletedEvent,
    ),
    AutofixStep.CODE_CHANGES: StepConfig(
        started_event=AiAutofixCodeChangesStartedEvent,
        completed_event=AiAutofixCodeChangesCompletedEvent,
    ),
    AutofixStep.PR_ITERATION: StepConfig(
        started_event=AiAutofixIterationStartedEvent,
        completed_event=AiAutofixIterationCompletedEvent,
    ),
}


def get_step_webhook_action_type(step: AutofixStep, is_completed: bool) -> SeerActionType:
    step_to_action_type = {
        AutofixStep.ROOT_CAUSE: {
            False: SeerActionType.ROOT_CAUSE_STARTED,
            True: SeerActionType.ROOT_CAUSE_COMPLETED,
        },
        AutofixStep.SOLUTION: {
            False: SeerActionType.SOLUTION_STARTED,
            True: SeerActionType.SOLUTION_COMPLETED,
        },
        AutofixStep.CODE_CHANGES: {
            False: SeerActionType.CODING_STARTED,
            True: SeerActionType.CODING_COMPLETED,
        },
        AutofixStep.PR_ITERATION: {
            False: SeerActionType.ITERATION_STARTED,
            True: SeerActionType.ITERATION_COMPLETED,
        },
    }
    return step_to_action_type[step][is_completed]


def _handle_step_started_events(
    group: Group,
    step: AutofixStep,
    run_id: int,
    sentry_run_uuid: str,
    referrer: AutofixReferrer,
    iteration_index: int | None = None,
    actor_user_id: int | None = None,
) -> None:
    config = STEP_CONFIGS[step]
    if config.started_event is not None:
        record_autofix_event(
            config.started_event(
                organization_id=group.organization.id,
                project_id=group.project_id,
                group_id=group.id,
                referrer=referrer.value,
                run_id=run_id,
                iteration_index=iteration_index,
            )
        )

    payload: dict[str, Any] = {
        "run_id": run_id,
        "sentry_run_id": sentry_run_uuid,
        "group_id": group.id,
    }
    if iteration_index is not None:
        payload["iteration_index"] = iteration_index

    webhook_action_type = get_step_webhook_action_type(step, is_completed=False)
    event_name = webhook_action_type.value

    event_type = f"seer.{event_name}"
    try:
        sentry_app_event_type = SentryAppEventType(event_type)
        if SeerAutofixOperator.has_access(organization=group.organization):
            activity_attribution: SeerActivityAttribution | None = None
            task_kwargs: dict[str, Any] = {
                "event_type": sentry_app_event_type,
                "event_payload": payload,
                "organization_id": group.organization.id,
                "activity_already_recorded": True,
            }
            if step == AutofixStep.PR_ITERATION:
                activity_attribution = {"referrer": referrer}
                if actor_user_id is not None:
                    activity_attribution["actor_user_id"] = actor_user_id
                task_kwargs["activity_attribution"] = activity_attribution
            elif actor_user_id is not None:
                activity_attribution = {
                    "referrer": referrer,
                    "actor_user_id": actor_user_id,
                }
            record_seer_activity(
                group=group,
                event_type=sentry_app_event_type,
                event_payload=payload,
                activity_attribution=activity_attribution,
            )
            process_autofix_updates.apply_async(kwargs=task_kwargs)
    except ValueError:
        logger.exception(
            "autofix.trigger.webhook_invalid_event_type",
            extra={"event_type": event_type},
        )

    try:
        broadcast_webhooks_for_organization.delay(
            resource_name="seer",
            event_name=event_name,
            organization_id=group.organization.id,
            payload=payload,
        )
    except Exception:
        logger.exception(
            "autofix.trigger.webhook_failed",
            extra={
                "organization_id": group.organization.id,
                "webhook_event": event_name,
                "step": step.value,
                "run_id": run_id,
                "group_id": group.id,
                "iteration_index": iteration_index,
            },
        )

    metrics.incr(
        "autofix.explorer.trigger",
        sample_rate=1.0,
        tags={
            "step": step.value,
            "referrer": referrer.value,
            "iteration_index": iteration_index,
        },
    )


def get_current_step(
    state: SeerRunState,
) -> tuple[AutofixStep, AutofixReferrer | None] | tuple[None, None]:
    """The run's latest step, with its referrer, from the newest block that names a step."""
    for block in reversed(state.blocks):
        message = block.message
        if message.metadata is not None:
            referrer = message.metadata.get("referrer")
            if referrer is not None:
                try:
                    autofix_referrer = AutofixReferrer(referrer)
                except ValueError:
                    autofix_referrer = None
            else:
                autofix_referrer = None

            # find the first message with a valid step metadata
            step = message.metadata.get("step")
            if step is not None:
                try:
                    autofix_step = AutofixStep(step)
                except ValueError:
                    continue

                return autofix_step, autofix_referrer

    return None, None


def _group_and_referrer_from_run(
    organization: Organization, run_id: int
) -> tuple[int | None, AutofixReferrer | None]:
    run_context = (
        SeerAgentRun.objects.filter(
            run__organization_id=organization.id,
            run__seer_run_state_id=run_id,
            source__in=(FEATURE_ID, LEGACY_FEATURE_ID, SINGLE_RUN_FEATURE_ID),
        )
        .values("group_id", "extras")
        .first()  # noqa: S035
    )
    if run_context is None:
        return None, None

    raw_referrer = (run_context["extras"] or {}).get("referrer")
    try:
        referrer = AutofixReferrer(raw_referrer) if isinstance(raw_referrer, str) else None
    except ValueError:
        referrer = None
    return run_context["group_id"], referrer


def resolve_run_group_id(
    organization: Organization, run_id: int, state: SeerRunState
) -> tuple[int | None, AutofixReferrer | None]:
    """The run's group id, from the run state or the Sentry-side run mirror."""
    metadata = state.metadata or {}
    group_id = metadata.get("group_id")
    mirror_group_id, run_referrer = _group_and_referrer_from_run(organization, run_id)
    if group_id is None:
        group_id = mirror_group_id
    return group_id, run_referrer


def fetch_run_group(organization: Organization, run_id: int, group_id: int) -> Group | None:
    """The run's group, scoped to the organization."""
    group = Group.objects.get_or_none(id=group_id, project__organization_id=organization.id)
    if group is None:
        logger.warning(
            "autofix.on_completion_hook.group_not_found",
            extra={
                "run_id": run_id,
                "organization_id": organization.id,
                "group_id": group_id,
            },
        )
    return group


def get_autofix_agent_client(
    group: Group,
    user: User | RpcUser | AnonymousUser | None = None,
) -> SeerAgentClient:
    from sentry.seer.autofix.on_completion_hook import (
        AutofixOnCompletionHook,  # nested to avoid circular import
    )

    return SeerAgentClient(
        organization=group.organization,
        project=group.project,
        group=group,
        user=user,
        category_key="autofix",
        category_value=str(group.id),
        on_completion_hook=AutofixOnCompletionHook,
        hook_call_on_failure=True,
    )


class SeerRepoAccess(TypedDict):
    repo_name: str
    has_write_access: bool | None


def can_write_any_repo(group: Group, run_id: int) -> bool:
    """Whether Seer reports write access to any repo the run would push to.

    Assumes it can when Seer can't say, since Seer checks access again when it pushes.
    """
    try:
        # Seer gives the completion hook 15 seconds and retries the whole hook past that.
        response = get_autofix_agent_client(group).get_repos(run_id, timeout=5)
        if response.status >= 400:
            return True
        repos: list[SeerRepoAccess] = response.json().get("repos", [])
        return not repos or any(repo["has_write_access"] is not False for repo in repos)
    except Exception:
        logger.warning(
            "autofix.repo_access_check_failed",
            extra={"run_id": run_id, "organization_id": group.organization.id},
            exc_info=True,
        )
        return True


def get_autofix_run_state(group: Group, run_id: int) -> SeerRunState:
    client = get_autofix_agent_client(group)
    return _get_group_run_state(client, group, run_id)


def _reject_foreign_autofix_run(group: Group, run_id: int) -> None:
    if autofix_run_targets_other_issue(group, run_id):
        raise SeerPermissionError(UNKNOWN_RUN_ID_FOR_GROUP)


def _validate_run_belongs_to_group(state: SeerRunState, group: Group) -> None:
    # The local mirror is the access check. Seer session metadata is fetched
    # with the caller-supplied run_id, so it cannot authorize the run.
    _reject_foreign_autofix_run(group, state.run_id)


def _get_group_run_state(client: SeerAgentClient, group: Group, run_id: int) -> SeerRunState:
    # Reject a foreign run before asking Seer for it, so a swapped run_id never
    # reads or continues another project's session.
    _reject_foreign_autofix_run(group, run_id)
    try:
        state = client.get_run(run_id)
    except ValueError:
        raise SeerPermissionError(UNKNOWN_RUN_ID_FOR_GROUP)

    _validate_run_belongs_to_group(state, group)
    return state


def _resolve_default_branch(
    group: Group, repo: SeerRepoDefinition, referrer: AutofixReferrer
) -> str | None:
    if repo.repository_id is None or repo.integration_id is None:
        return None
    from sentry.scm import factory as scm_factory

    try:
        scm = scm_factory.new(group.organization.id, repo.repository_id, referrer.value)
        if isinstance(scm, GetRepositoryProtocol):
            return scm.get_repository()["data"]["default_branch"]
    except Exception:
        logger.exception(
            "autofix.resolve_default_branch_failed",
            extra={"repo": f"{repo.owner}/{repo.name}", "group_id": group.id},
        )
    return None


def _build_repo_pins(group: Group, referrer: AutofixReferrer) -> RepoPins | None:
    preference = read_preference_from_sentry_db(
        group.project,
        limit_repos=True,
        priority_project_repo_ids=get_event_matched_project_repo_ids(group),
    )
    # Imported lazily to avoid a circular import: sentry.scm pulls in the
    # github/slack integrations, which import notifications templates that
    # import back into sentry.seer.autofix.
    from sentry.scm import factory as scm_factory

    # Building a client reads the database, so do it on this thread and run
    # only the provider calls (one or two per repo) in the pool.
    clients: list[tuple[SeerRepoDefinition, SourceCodeManager]] = []
    for repo in preference.repositories:
        # The SCM layer only serves integration-backed repos; legacy plugin repos have none.
        if repo.repository_id is None or repo.integration_id is None:
            continue
        try:
            scm = scm_factory.new(group.organization.id, repo.repository_id, referrer.value)
        except Exception:
            logger.exception(
                "autofix.repo_pins.resolve_failed",
                extra={"repo": f"{repo.owner}/{repo.name}", "group_id": group.id},
            )
            continue
        clients.append((repo, scm))

    if not clients:
        return None

    # Each repo's lookups are independent, so resolve them all at once: a kickoff
    # waits for the slowest repo instead of the sum of all of them. A project can
    # have many repos, so cap the pool to keep the burst of provider calls small;
    # the extra repos queue until a worker is free.
    with ContextPropagatingThreadPoolExecutor(
        thread_name_prefix=__name__,
        max_workers=min(len(clients), _REPO_PIN_MAX_WORKERS),
    ) as executor:
        pins = list(executor.map(lambda client: _resolve_repo_pin(group, *client), clients))

    # map keeps input order, so the pins keep the preference's repo order.
    repo_pins: RepoPins = {
        f"{repo.owner}/{repo.name}": pin for (repo, _), pin in zip(clients, pins) if pin is not None
    }
    return repo_pins or None


def _resolve_repo_pin(
    group: Group, repo: SeerRepoDefinition, scm: SourceCodeManager
) -> RepoPin | None:
    try:
        if repo.branch_name:
            branch: str | None = repo.branch_name
        elif isinstance(scm, GetRepositoryProtocol):
            branch = scm.get_repository()["data"]["default_branch"]
        else:
            return None
        if not branch or not isinstance(scm, GetBranchProtocol):
            return None
        sha = scm.get_branch(branch)["data"]["sha"]
    except Exception:
        logger.exception(
            "autofix.repo_pins.resolve_failed",
            extra={"repo": f"{repo.owner}/{repo.name}", "group_id": group.id},
        )
        return None

    if not sha:
        return None
    return RepoPin(sha=sha, branch=branch, base_sha=sha, base_branch=branch)


def _assert_existing_run_belongs_to_group(group: Group, run_id: int) -> None:
    require_autofix_run_for_group(group, run_id)


@traces.trace
def trigger_autofix_agent(
    group: Group,
    step: AutofixStep,
    referrer: AutofixReferrer,
    *,
    run_id: int | None = None,
    stopping_point: AutofixStoppingPoint | None = None,
    user_context: str | None = None,
    insert_index: int | None = None,
    feedback: Sequence[Feedback] | None = None,
    user: User | RpcUser | AnonymousUser | None = None,
    actor_user_id: int | None = None,
    commit_author: SeerCommitAuthor | None = None,
    iteration_id: int | None = None,
    allow_free_cohort: bool = False,
    single_run: bool = False,
    billing_feature: int | None = None,
) -> SeerRun:
    """
    Start or continue an agent-based autofix run.

    Args:
        group: The Sentry group (issue) to analyze
        step: Which autofix step to run
        run_id: Existing run ID to continue, or None for new run
        billing_feature: Internal-only. The feature the run is billed to for its whole life.
            Not exposed via the API.
        stopping_point: Where to stop the automated pipeline (only used for new runs)
        allow_free_cohort: Internal-only flag set by agentic triage to bypass
            quota for free cohort orgs. Not exposed via the API.
    """
    outcome = "success"
    reason = "none"
    try:
        if run_id is not None:
            _assert_existing_run_belongs_to_group(group, run_id)

        iteration_index: int | None = None
        step_args: RCAStepArgs | SolutionStepArgs | CodeChangesStepArgs | PrIterationStepArgs
        if step == AutofixStep.ROOT_CAUSE:
            step_args = RCAStepArgs(repo_pins=_build_repo_pins(group, referrer))
        elif step == AutofixStep.SOLUTION:
            step_args = SolutionStepArgs(should_run_repo_checks=True)
        elif step == AutofixStep.CODE_CHANGES:
            step_args = CodeChangesStepArgs(should_run_repo_checks=True)
        elif step == AutofixStep.PR_ITERATION:
            iteration_run_state = (
                get_autofix_run_state(group, run_id) if run_id is not None else None
            )
            if iteration_run_state is None or not iteration_run_state.repo_pr_states:
                raise PrIterationNoPullRequestException()

            step_args = PrIterationStepArgs(
                iteration_index=get_open_iteration_index(iteration_run_state),
                iteration_id=iteration_id,
                feedback=serialize_feedback(feedback) if feedback else None,
                commit_author=json.dumps(commit_author) if commit_author is not None else None,
                pr_urls={
                    pr.repo_name: pr.pr_url
                    for pr in iteration_run_state.repo_pr_states.values()
                    if pr.pr_url
                },
            )
            iteration_index = step_args.iteration_index

        args = AutofixFeatureArgs(
            step=step,
            referrer=referrer,
            step_args=step_args,
            existing_run_id=run_id,
            insert_index=insert_index,
            user_context=user_context,
            stopping_point=stopping_point,
            allow_free_cohort=allow_free_cohort,
            user=user,
            single_run=single_run,
            billing_feature=billing_feature,
        )
        feature_run = trigger_autofix_feature(group, args)
        feature_run_id = feature_run.seer_run_state_id

        if feature_run_id is None:
            # flush=True populates this on success; guard defensively.
            raise SeerApiError("autofix feature run has no run id", 500)

        logger.info(
            "autofix.trigger.routed_to_feature",
            extra={
                "group_id": group.id,
                "organization_id": group.organization.id,
                "run_id": feature_run_id,
                "referrer": referrer.value,
            },
        )

        _handle_step_started_events(
            group,
            step,
            feature_run_id,
            str(feature_run.uuid),
            referrer,
            iteration_index,
            actor_user_id=actor_user_id,
        )
        return feature_run
    except NoSeerQuotaException:
        outcome = "declined"
        reason = "no_quota"
        raise
    except SeerOutOfCreditsException:
        outcome = "declined"
        reason = "out_of_credits"
        raise
    except SeerPermissionError:
        outcome = "declined"
        reason = "permission"
        raise
    except PrIterationNoPullRequestException:
        outcome = "declined"
        reason = "no_pr"
        raise
    except BaseException:
        outcome = "error"
        raise
    finally:
        metrics.incr(
            "autofix.trigger.attempt",
            sample_rate=1.0,
            tags={
                "referrer": referrer.value,
                "step": step.value,
                "outcome": outcome,
                "reason": reason,
            },
        )


def get_autofix_agent_state(
    organization: Organization,
    group_id: int,
    sources: tuple[str, ...] = (FEATURE_ID, SINGLE_RUN_FEATURE_ID),
) -> SeerRunState | None:
    """
    Get the current state of an agent-based autofix run for a group.

    Returns:
        SeerRunState if a run exists, None otherwise
    """
    client = SeerAgentClient(
        organization=organization,
        user=None,
        category_key=FEATURE_ID,
        category_value=str(group_id),
    )
    return client.fetch_latest_run_state(group_id=group_id, sources=sources)


def generate_autofix_handoff_prompt(
    state: SeerRunState,
    instruction: str | None = None,
    short_id: str | None = None,
    issue_url: str | None = None,
    pr_description_links: Sequence[str] = (),
    issue_keys_for_branch_commits_and_title: Sequence[str] = (),
) -> str:
    """
    Generate a prompt for coding agents from autofix run state.

    Extracts root_cause and solution artifacts to create a comprehensive
    prompt for the coding agent.
    """
    parts = ["Please fix the following issue. Ensure that your fix is fully working."]

    if pr_description_links:
        formatted_links = "\n".join(pr_description_links)
        parts.append(
            "Include these exact references near the bottom of the PR description, one per line:\n"
            f"{formatted_links}"
        )
        if short_id and issue_url:
            parts.append(f"Also include 'Fixes [{short_id}]({issue_url})' in the commit message.")
    elif short_id:
        if issue_url:
            parts.append(
                f"Include 'Fixes [{short_id}]({issue_url})' in the commit message and PR description."
            )
        else:
            parts.append(f"Include 'Fixes {short_id}' in the commit message.")

    if issue_keys_for_branch_commits_and_title:
        keys = ", ".join(issue_keys_for_branch_commits_and_title)
        parts.append(
            f"This issue is linked to these external issues: {keys}. Their issue trackers"
            " link work to an issue only through its key in the branch name, a commit"
            " message, or the pull request title, so include each key in the name of any"
            " branch you create, in every commit message, and in the pull request title."
        )

    parts.append(
        " ".join(
            [
                "When you open a pull request, write a description that briefly explains the root",
                "cause and the solution at a high level, so a reviewer can understand the change",
                "without reading the diff. Base it on the changes you actually implemented, not on",
                "the proposed solution below. Keep it to a few sentences. State in the description",
                "that this pull request was triggered by a Seer handoff from Sentry.",
            ]
        )
    )

    if instruction and instruction.strip():
        parts.append(instruction.strip())

    artifacts = state.get_artifacts()

    single_run_root_cause = artifacts.get(SINGLE_RUN_ROOT_CAUSE_KEY)
    if single_run_root_cause and single_run_root_cause.data:
        parts.append("## Root Cause Analysis")
        for field in ("headline", "cause", "details"):
            if single_run_root_cause.data.get(field):
                parts.append(single_run_root_cause.data[field])

    # Add root cause if present
    root_cause = artifacts.get("root_cause")
    if root_cause and root_cause.data:
        parts.append("## Root Cause Analysis")
        if "one_line_description" in root_cause.data:
            parts.append(root_cause.data["one_line_description"])
        if "five_whys" in root_cause.data:
            for i, why in enumerate(root_cause.data["five_whys"], 1):
                parts.append(f"{i}. {why}")
        if "reproduction_steps" in root_cause.data:
            for step in root_cause.data["reproduction_steps"]:
                parts.append(f"- {step}")

    # Add solution if present
    solution = artifacts.get("solution")
    if solution and solution.data:
        parts.append("## Proposed Solution")
        if "one_line_summary" in solution.data:
            parts.append(solution.data["one_line_summary"])
        if "steps" in solution.data:
            for step in solution.data["steps"]:
                if isinstance(step, dict):
                    title = step.get("title", "")
                    desc = step.get("description", "")
                    parts.append(f"- **{title}**: {desc}")

    return "\n\n".join(parts)


def _get_relevant_repo(
    state: SeerRunState,
    repo_definitions: list[SeerRepoDefinition],
    run_id: int,
    group: Group,
) -> SeerRepoDefinition:
    # Most relevant first. Coding agents launch against one repo, so take the first the project
    # has configured.
    relevant_repos: list[str]
    if is_single_run(state):
        relevant_repos = single_run_relevant_repos(state)
    else:
        root_cause_artifact = state.get_artifacts().get("root_cause")
        relevant_repo = (
            (root_cause_artifact.data or {}).get("relevant_repo") if root_cause_artifact else None
        )
        relevant_repos = [relevant_repo] if relevant_repo else []
    warning_extras = {
        "organization_id": group.organization.id,
        "run_id": run_id,
        "project_id": group.project_id,
    }
    if relevant_repos:
        repos_by_name = {f"{r.owner}/{r.name}": r for r in repo_definitions}
        match = next((repos_by_name[n] for n in relevant_repos if n in repos_by_name), None)
        if match:
            return match
        logger.warning(
            "autofix.coding_agent_handoff.relevant_repo_not_found",
            extra={**warning_extras, "relevant_repos": relevant_repos},
        )
    else:
        logger.warning(
            "autofix.coding_agent_handoff.no_relevant_repo",
            extra=warning_extras,
        )
    return repo_definitions[0]


def _resolve_coding_agent_name(
    organization_id: int, integration_id: int | None, provider: str | None
) -> str | None:
    """Resolve a human-readable coding agent name for analytics."""
    if provider:
        return provider
    if integration_id is not None:
        try:
            integration = integration_service.get_integration(
                integration_id=integration_id,
            )
            if integration:
                return integration.provider
        except Exception:
            logger.exception(
                "autofix.resolve_coding_agent_name.error",
                extra={
                    "organization_id": organization_id,
                    "integration_id": integration_id,
                },
            )
    return None


def trigger_coding_agent_handoff(
    group: Group,
    run_id: int,
    referrer: AutofixReferrer,
    integration_id: int | None = None,
    provider: str | None = None,
    user_id: int | None = None,
    auto_create_pr: bool | None = None,
) -> AutofixHandoffResponse:
    """
    Trigger a coding agent handoff for an existing agent-based autofix run.

    This fetches the current run state, generates a prompt from artifacts
    (root cause, solution, file patches), and launches coding agents.

    Args:
        group: The Sentry group (issue)
        run_id: The existing agent run ID
        integration_id: The coding agent integration ID (e.g., Cursor)
        provider: The coding agent provider (e.g., 'github_copilot') - alternative to integration_id
        user_id: The user ID (required for user-authenticated providers like GitHub Copilot)
        auto_create_pr: Optional override for whether the coding agent should create a PR

    Returns:
        Dictionary with 'successes' and 'failures' lists
    """
    if not group.organization.get_option(
        "sentry:enable_seer_coding", default=ENABLE_SEER_CODING_DEFAULT
    ):
        raise PermissionDenied("Code generation is disabled for this organization")

    preference = read_preference_from_sentry_db(
        group.project,
        limit_repos=True,
        priority_project_repo_ids=get_event_matched_project_repo_ids(group),
    )
    repo_definitions: list[SeerRepoDefinition] = preference.repositories
    if auto_create_pr is None:
        auto_create_pr = False
        if preference.automation_handoff:
            auto_create_pr = preference.automation_handoff.auto_create_pr

    if not repo_definitions:
        return {
            "successes": [],
            "failures": [{"error_message": "No repositories configured in project preferences"}],
        }

    client = get_autofix_agent_client(group)
    state = _get_group_run_state(client, group, run_id)

    repo = _get_relevant_repo(state, repo_definitions, run_id, group)

    if not repo.branch_name:
        repo.branch_name = _resolve_default_branch(group, repo, referrer)

    short_id = group.qualified_short_id
    issue_url = group.get_absolute_url() if short_id else None

    linked_issues = get_linked_issues(group)
    prompt = generate_autofix_handoff_prompt(
        state,
        short_id=short_id,
        issue_url=issue_url,
        pr_description_links=_build_issue_reference_lines(group, linked_issues),
        issue_keys_for_branch_commits_and_title=_issue_keys_for_branch_commits_and_title(
            linked_issues
        ),
    )

    coding_agents = client.launch_coding_agents(
        run_id=run_id,
        integration_id=integration_id,
        provider=provider,
        user_id=user_id,
        prompt=prompt,
        repos=[repo],
        branch_name_base=f"seer/{group.title}" if group.title else "seer/fix",
        auto_create_pr=auto_create_pr,
        issue_short_id=short_id,
        issue_url=issue_url,
    )

    coding_agent_name = _resolve_coding_agent_name(group.organization.id, integration_id, provider)

    record_autofix_event(
        AiAutofixAgentHandoffEvent(
            organization_id=group.organization.id,
            project_id=group.project_id,
            group_id=group.id,
            referrer=referrer.value,
            run_id=run_id,
            coding_agent=coding_agent_name,
        )
    )

    metrics.incr(
        "autofix.explorer.trigger",
        sample_rate=1.0,
        tags={
            "step": "coding_agent_handoff",
            "referrer": referrer.value,
            "coding_agent": coding_agent_name or "unknown",
        },
    )

    # cast() sanctioned: `client.launch_coding_agents` returns loose
    # dict[str, list]; the runtime shape is the `{successes, failures}`
    # envelope captured by AutofixHandoffResponse.
    return cast(AutofixHandoffResponse, coding_agents)


def should_open_autofix_pr_as_draft(organization: Organization) -> bool:
    """Draft Autofix PRs when the green-CI undraft / review-request flow is on."""
    return features.has(REVIEW_REQUEST_FLAG, organization)


def trigger_push_changes(
    group: Group,
    run_id: int,
    referrer: AutofixReferrer,
    state: SeerRunState | None = None,
    repo_name: str | None = None,
    verify_content: bool = False,
    author: SeerCommitAuthor | None = None,
    user: User | RpcUser | AnonymousUser | None = None,
    allow_force_push: bool = True,
    source: str = "autofix",
) -> None:
    if not group.organization.get_option(
        "sentry:enable_seer_coding", default=ENABLE_SEER_CODING_DEFAULT
    ):
        raise PermissionDenied("Code generation is disabled for this organization")

    client = get_autofix_agent_client(group, user=user)

    if state is None:
        state = _get_group_run_state(client, group, run_id)
    else:
        _validate_run_belongs_to_group(state, group)

    billing_feature = get_run_billing_feature(state)
    try:
        check_autofix_billing(
            group.organization,
            billing_feature,
            SeerOperation.AUTOFIX_OPEN_PR,
            is_new_run=False,
        )
    except SeerOutOfCreditsException as e:
        logger.info(
            "autofix.push_changes.out_of_credits",
            extra={
                "group_id": group.id,
                "organization_id": group.organization.id,
                "run_id": run_id,
                "referrer": referrer.value,
                "source": source,
                "billing_feature": billing_feature_label(billing_feature),
                "denial_reason": e.denial_reason,
            },
        )
        raise

    record_autofix_event(
        AiAutofixPrCreatedStartedEvent(
            organization_id=group.organization.id,
            project_id=group.project_id,
            group_id=group.id,
            referrer=referrer.value,
            run_id=run_id,
        )
    )

    seer_run = SeerRun.objects.filter(
        organization_id=group.organization.id, seer_run_state_id=run_id
    ).first()  # noqa: S035

    # Draft when review-request/CI-green is enabled; mark ready once green fires.
    client.push_changes(
        run_id,
        repo_name=repo_name,
        pr_description_suffix=build_pr_description_suffix(
            group, seer_run.referrer if seer_run is not None else None
        ),
        ready_for_review=not should_open_autofix_pr_as_draft(group.organization),
        verify_content=verify_content,
        blocking=False,
        author=author,
        allow_force_push=allow_force_push,
        source=source,
    )

    metrics.incr(
        "autofix.explorer.trigger",
        sample_rate=1.0,
        tags={"step": "open_pr", "referrer": referrer.value},
    )


# Referrers for runs started without a user.
AUTOMATED_AUTOFIX_REFERRERS = frozenset(
    {
        AutofixReferrer.ISSUE_SUMMARY_POST_PROCESS_FIXABILITY,
        AutofixReferrer.AGENTIC_TRIAGE,
        AutofixReferrer.ADMIN_AUTOMATED,
    }
)


# Wraps the "Fixes <issue>" line so downstream readers (seer's duplicate-Fixes
# check, PR-description parsers) can find it without regexing free text.
SEER_FIXES_SENTRY_ISSUE_MARKER = "SEER_FIXES_SENTRY_ISSUE"


class LinkedIssuePlacement(Enum):
    PR_DESCRIPTION = "pr_description"
    BRANCH_COMMITS_AND_PR_TITLE = "branch_commits_and_pr_title"


@dataclass(frozen=True)
class LinkedIssueRule:
    placement: LinkedIssuePlacement
    stored_key_pattern: re.Pattern[str]
    to_display_key: Callable[[str], str] = lambda key: key


_JIRA_RULE = LinkedIssueRule(
    placement=LinkedIssuePlacement.BRANCH_COMMITS_AND_PR_TITLE,
    stored_key_pattern=re.compile(r"^[A-Z][A-Z0-9_]*-\d+$"),
)

# Keyed by Sentry App service type or integration provider.
LINKED_ISSUE_RULES: dict[str, LinkedIssueRule] = {
    # The Linear Sentry App stores keys as `PROJ#123`.
    "linear": LinkedIssueRule(
        placement=LinkedIssuePlacement.PR_DESCRIPTION,
        stored_key_pattern=re.compile(r"^[A-Z0-9]+#\d+$"),
        to_display_key=lambda key: key.replace("#", "-"),
    ),
    IntegrationProviderSlug.JIRA.value: _JIRA_RULE,
    IntegrationProviderSlug.JIRA_SERVER.value: _JIRA_RULE,
}


@dataclass(frozen=True)
class LinkedIssue:
    provider: str
    key: str
    url: str | None
    placement: LinkedIssuePlacement


def get_linked_issues(group: Group, *, include_integrations: bool = True) -> list[LinkedIssue]:
    candidates: list[tuple[str, str, str | None]] = [
        (issue.service_type, issue.display_name, issue.web_url)
        for issue in PlatformExternalIssue.objects.filter(group_id=group.id)
    ]

    external_issues = (
        list(
            ExternalIssue.objects.filter(
                id__in=GroupLink.objects.filter(
                    project_id=group.project_id,
                    group_id=group.id,
                    linked_type=GroupLink.LinkedType.issue,
                ).values_list("linked_id", flat=True),
                organization_id=group.organization.id,
            )
        )
        if include_integrations
        else []
    )
    if external_issues:
        provider_by_integration_id = {
            integration.id: integration.provider
            for integration in integration_service.get_integrations(
                organization_id=group.organization.id,
                integration_ids=list({issue.integration_id for issue in external_issues}),
            )
        }
        candidates.extend(
            (provider_by_integration_id[issue.integration_id], issue.key, None)
            for issue in external_issues
            if issue.integration_id in provider_by_integration_id
        )

    linked_issues: dict[tuple[str, str], LinkedIssue] = {}
    for provider, stored_key, url in candidates:
        rule = LINKED_ISSUE_RULES.get(provider)
        if rule is None:
            continue
        if not rule.stored_key_pattern.match(stored_key):
            logger.warning(
                "autofix.linked_issue.unknown-key",
                extra={
                    "group": group.id,
                    "project": group.project_id,
                    "provider": provider,
                    "key": stored_key,
                },
            )
            continue
        key = rule.to_display_key(stored_key)
        linked_issues.setdefault(
            (provider, key),
            LinkedIssue(provider=provider, key=key, url=url, placement=rule.placement),
        )

    return sorted(linked_issues.values(), key=lambda issue: issue.key)


def _issue_keys_for_branch_commits_and_title(linked_issues: Sequence[LinkedIssue]) -> list[str]:
    return [
        issue.key
        for issue in linked_issues
        if issue.placement is LinkedIssuePlacement.BRANCH_COMMITS_AND_PR_TITLE
    ]


def _build_issue_reference_lines(group: Group, linked_issues: Sequence[LinkedIssue]) -> list[str]:
    lines = []

    if group.qualified_short_id:
        issue_url = group.get_absolute_url(params={"seerDrawer": "true"})
        lines.append(
            f"<!-- {SEER_FIXES_SENTRY_ISSUE_MARKER} -->\n"
            f"Fixes [{group.qualified_short_id}]({issue_url})\n"
            f"<!-- /{SEER_FIXES_SENTRY_ISSUE_MARKER} -->"
        )
    else:
        logger.warning(
            "autofix.pr_description.no_short_id",
            extra={"group": group.id, "project": group.project_id},
        )

    for issue in linked_issues:
        if issue.placement is LinkedIssuePlacement.PR_DESCRIPTION:
            lines.append(f"Fixes [{issue.key}]({issue.url})" if issue.url else f"Fixes {issue.key}")

    return lines


_AUTOMATED_PR_NOTE = (
    "\n<sub>This PR was automatically generated by Sentry. "
    "You can [adjust this setting]({settings_url}) at any time.</sub>"
)
_FREE_AUTOMATED_PR_NOTE = (
    "\n<sub>This PR was automatically generated by Sentry at no cost. "
    "You can [adjust this setting]({settings_url}) at any time.</sub>"
)


def _automated_pr_note(organization: Organization, referrer: str | None) -> str:
    if features.has("organizations:seer-agentic-triage-cohort-gating", organization):
        # Only agentic triage runs are free for cohort orgs.
        if referrer != AutofixReferrer.AGENTIC_TRIAGE:
            return _AUTOMATED_PR_NOTE
        if get_agentic_triage_cohort(organization) is None:
            return _AUTOMATED_PR_NOTE
        return _FREE_AUTOMATED_PR_NOTE
    if is_free_cohort_org(organization):
        return _FREE_AUTOMATED_PR_NOTE
    return _AUTOMATED_PR_NOTE


def build_pr_description_suffix(group: Group, referrer: str | None) -> str | None:
    # Only description-placed links (Sentry Apps) are used here, so skip the integration lookup.
    lines = _build_issue_reference_lines(
        group, get_linked_issues(group, include_integrations=False)
    )
    lines.append(
        # One command per line, and one `<sub>` tag per line: a blank line
        # would close the tag and leave the next line full size.
        "\n<sub>`@sentry <feedback>`: Autofix iterates on these changes</sub>"
        "\n<sub>`@sentry stop iterating`: Autofix stops iterating on this run</sub>"
    )

    if referrer in AUTOMATED_AUTOFIX_REFERRERS:
        settings_url = group.organization.absolute_url(
            f"/settings/{group.organization.slug}/projects/{group.project.slug}/seer/"
        )
        lines.append(
            _automated_pr_note(group.organization, referrer).format(settings_url=settings_url)
        )

    if lines:
        return "\n".join(lines)

    return None
