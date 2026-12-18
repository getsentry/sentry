from __future__ import annotations

import logging
from collections.abc import Iterable
from contextlib import suppress
from typing import Any, Protocol, cast, runtime_checkable

from scm.errors import (
    ProviderNotFound,
    RateLimitExceeded,
    RepositoryInactive,
    RepositoryNotFound,
    ResourceGone,
    ResourceNotFound,
    ResourceUnprocessableContent,
)
from scm.manager import SourceCodeManager
from scm.types import (
    CreatePullRequestCommentReactionProtocol,
    CreatePullRequestReviewReactionProtocol,
    CreateReviewCommentReactionProtocol,
    DeletePullRequestCommentReactionProtocol,
    DeletePullRequestReviewReactionProtocol,
    DeleteReviewCommentReactionProtocol,
    Reaction,
)
from taskbroker_client.retry import Retry
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry.locks import locks
from sentry.models.repository import Repository
from sentry.scm.factory import new as make_scm
from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.autofix.pr_iteration.feedback import Feedback, blocks_feedback
from sentry.seer.autofix.pr_iteration.iterations import (
    Iteration,
    get_iterations,
    iteration_repos,
)
from sentry.seer.autofix.pr_iteration.run_markers import (
    OUT_OF_CREDITS_EXTRA,
    get_run_extra,
    get_seer_run,
)
from sentry.seer.credits import OUT_OF_CREDITS
from sentry.seer.models.run import SeerRunFeedbackReaction
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks
from sentry.utils import metrics
from sentry.utils.locking import UnableToAcquireLock

logger = logging.getLogger(__name__)

SYNC_SECONDS = 60
RETRY_SECONDS = 10
PUSHED = "pushed"
UNCHANGED = "unchanged"
COMMENT_TYPES = ("github-pr-comment", "github-pr-review-comment", "github-pr-review-body")
PERMANENT_ERRORS = (
    ProviderNotFound,
    RepositoryInactive,
    RepositoryNotFound,
    ResourceGone,
    ResourceNotFound,
    ResourceUnprocessableContent,
)


@runtime_checkable
class ReactionScm(
    CreatePullRequestCommentReactionProtocol,
    DeletePullRequestCommentReactionProtocol,
    CreateReviewCommentReactionProtocol,
    DeleteReviewCommentReactionProtocol,
    CreatePullRequestReviewReactionProtocol,
    DeletePullRequestReviewReactionProtocol,
    Protocol,
):
    pass


def wanted_reaction(*, outcome: str, out_of_credits: bool) -> Reaction | None:
    if outcome == PUSHED:
        return "hooray"
    if outcome == UNCHANGED:
        return None
    if out_of_credits:
        return "confused"
    return "eyes"


def track_feedback(
    run_id: int, organization_id: int, repository_id: int, pr_number: int, items: Iterable[Feedback]
) -> None:
    seer_run = get_seer_run(run_id=run_id, organization_id=organization_id)
    if seer_run is None:
        return
    for item in items:
        is_github_comment = item.source.type in COMMENT_TYPES and item.feedback_id.isdigit()
        if is_github_comment:
            SeerRunFeedbackReaction.objects.get_or_create(
                seer_run=seer_run,
                source_type=item.source.type,
                source_id=item.feedback_id,
                defaults={"repository_id": repository_id, "pr_number": pr_number},
            )
    sync_feedback_reactions.delay(run_id=run_id, organization_id=organization_id)


def track_started_turn(
    run_id: int, organization_id: int, state: SeerRunState, items: Iterable[Feedback]
) -> None:
    pull_requests = [
        (pull_request.repo_name, pull_request.pr_number)
        for pull_request in state.repo_pr_states.values()
        if pull_request.pr_number is not None
    ]
    if len(pull_requests) == 1:
        repository_name, pr_number = pull_requests[0]
        repository, _ = Repository.objects.resolve_active(
            organization_id=organization_id, name=repository_name, normalized_provider=None
        )
        if repository is not None:
            track_feedback(run_id, organization_id, repository.id, pr_number, items)
            return
    sync_feedback_reactions.delay(run_id=run_id, organization_id=organization_id)


def record_finished_feedback(run_id: int, organization_id: int, state: SeerRunState) -> None:
    try:
        _mark_finished_feedback(run_id, organization_id, state)
    except Exception:
        logger.exception(
            "autofix.pr_iteration.feedback_reaction.record_failed",
            extra={"run_id": run_id, "organization_id": organization_id},
        )


def _mark_finished_feedback(run_id: int, organization_id: int, state: SeerRunState) -> None:
    turns = get_iterations(state)
    turn_of: dict[tuple[str, str], Iteration] = {
        (item.source.type, item.feedback_id): turn
        for turn in turns
        for item in blocks_feedback(turn.blocks)
    }
    waiting = SeerRunFeedbackReaction.objects.filter(
        seer_run__seer_run_state_id=run_id, seer_run__organization_id=organization_id, outcome=""
    )
    taken = [row for row in waiting if (row.source_type, row.source_id) in turn_of]
    if state.status == "error" and state.failure_reason != OUT_OF_CREDITS:
        for row in taken:
            row.delete()
        return
    if state.status != "completed" or not state.has_code_changes().all_changes_pushed:
        return
    repository_names = dict(
        Repository.objects.filter(
            organization_id=organization_id, id__in={row.repository_id for row in taken}
        ).values_list("id", "name")
    )
    for row in taken:
        own_turn = turn_of[(row.source_type, row.source_id)]
        changed = iteration_repos(own_turn) | iteration_repos(turns[-1])
        is_pr_comment = row.source_type == "github-pr-comment"
        repository_changed = repository_names.get(row.repository_id) in changed
        row.update(outcome=PUSHED if is_pr_comment or repository_changed else UNCHANGED)
    if taken:
        sync_feedback_reactions.delay(run_id=run_id, organization_id=organization_id)


@instrumented_task(
    name="sentry.tasks.autofix.sync_feedback_reactions",
    namespace=seer_tasks,
    processing_deadline_duration=SYNC_SECONDS,
    retry=Retry(
        times=3,
        delay=RETRY_SECONDS,
        on=(Exception, ProcessingDeadlineExceeded),
        ignore=(RateLimitExceeded,),
    ),
    silenced_exceptions=(UnableToAcquireLock,),
)
def sync_feedback_reactions(run_id: int, organization_id: int, **kwargs: Any) -> None:
    lock = locks.get(
        f"autofix:feedback_reactions:{run_id}", duration=SYNC_SECONDS, name="feedback_reactions"
    )
    with lock.acquire():
        seer_run = get_seer_run(run_id=run_id, organization_id=organization_id)
        if seer_run is None:
            return
        out_of_credits = get_run_extra(seer_run, OUT_OF_CREDITS_EXTRA) is not None
        failures: list[Exception] = []
        scms: dict[int, SourceCodeManager] = {}
        for row in seer_run.feedback_reactions.order_by("id"):
            wanted = wanted_reaction(outcome=row.outcome, out_of_credits=out_of_credits)
            if row.reaction == wanted:
                continue
            try:
                if row.repository_id not in scms:
                    scms[row.repository_id] = make_scm(organization_id, row.repository_id, "seer")
                _replace_reaction(scms[row.repository_id], row, wanted)
                result: str = wanted or "removed"
            except PERMANENT_ERRORS:
                row.delete()
                result = "gone"
            except RateLimitExceeded:
                raise
            except Exception as error:
                failures.append(error)
                result = "failed"
            metrics.incr("autofix.pr_iteration.feedback_reaction", tags={"outcome": result})
    if failures:
        raise failures[0]


def _replace_reaction(
    scm: SourceCodeManager, row: SeerRunFeedbackReaction, wanted: Reaction | None
) -> None:
    if not isinstance(scm, ReactionScm):
        return
    added_id = _add_reaction(scm, row, wanted) if wanted else ""
    if row.reaction:
        with suppress(ResourceNotFound):
            _remove_reaction(scm, row)
    if wanted:
        row.update(reaction=wanted, reaction_id=added_id)
    else:
        row.delete()


def _add_reaction(scm: ReactionScm, row: SeerRunFeedbackReaction, reaction: Reaction) -> str:
    pull_request, target = str(row.pr_number), row.source_id
    match row.source_type:
        case "github-pr-review-body":
            added = scm.create_pull_request_review_reaction(pull_request, target, reaction)
        case "github-pr-review-comment":
            added = scm.create_review_comment_reaction(pull_request, target, reaction)
        case _:
            added = scm.create_pull_request_comment_reaction(pull_request, target, reaction)
    return str(added["data"]["id"])


def _remove_reaction(scm: ReactionScm, row: SeerRunFeedbackReaction) -> None:
    pull_request, target = str(row.pr_number), row.source_id
    match row.source_type:
        case "github-pr-review-body":
            shown = cast(Reaction, row.reaction)
            scm.delete_pull_request_review_reaction(pull_request, target, shown)
        case "github-pr-review-comment":
            scm.delete_review_comment_reaction(pull_request, target, row.reaction_id)
        case _:
            scm.delete_pull_request_comment_reaction(pull_request, target, row.reaction_id)
