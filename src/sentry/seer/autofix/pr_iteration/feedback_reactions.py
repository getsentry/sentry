from __future__ import annotations

from collections.abc import Iterable
from contextlib import suppress
from typing import Any, Protocol, cast, runtime_checkable

from scm.errors import ResourceNotFound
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

from sentry.integrations.github.utils import is_github_rate_limit_sensitive
from sentry.locks import locks
from sentry.scm.factory import new as make_scm
from sentry.seer.agent.client_models import SeerRunState
from sentry.seer.autofix.pr_iteration.feedback import Feedback, blocks_feedback
from sentry.seer.autofix.pr_iteration.run_markers import get_seer_run
from sentry.seer.models.run import SeerRunFeedbackReaction
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import seer_tasks

SYNC_SECONDS = 120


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


def wanted_reaction(*, pushed: bool, out_of_credits: bool) -> Reaction:
    if pushed:
        return "hooray"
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
        has_github_id = item.feedback_id.isdigit()
        if has_github_id:
            SeerRunFeedbackReaction.objects.get_or_create(
                seer_run=seer_run,
                source_type=item.source.type,
                source_id=item.feedback_id,
                defaults={"repository_id": repository_id, "pr_number": pr_number},
            )
    sync_feedback_reactions.delay(run_id=run_id, organization_id=organization_id)


def record_pushed_feedback(run_id: int, organization_id: int, state: SeerRunState) -> None:
    if state.status != "completed" or not state.has_code_changes().all_changes_pushed:
        return
    worked_on = {(item.source.type, item.feedback_id) for item in blocks_feedback(state.blocks)}
    waiting = SeerRunFeedbackReaction.objects.filter(
        seer_run__seer_run_state_id=run_id, seer_run__organization_id=organization_id, pushed=False
    )
    pushed_ids = [row.id for row in waiting if (row.source_type, row.source_id) in worked_on]
    if pushed_ids:
        SeerRunFeedbackReaction.objects.filter(id__in=pushed_ids).update(pushed=True)
        sync_feedback_reactions.delay(run_id=run_id, organization_id=organization_id)


@instrumented_task(
    name="sentry.tasks.autofix.sync_feedback_reactions",
    namespace=seer_tasks,
    processing_deadline_duration=SYNC_SECONDS,
    retry=Retry(times=5, delay=5, on=(Exception,)),
)
def sync_feedback_reactions(run_id: int, organization_id: int, **kwargs: Any) -> None:
    from sentry.seer.autofix.pr_iteration.out_of_credits import out_of_credits_marker

    lock = locks.get(
        f"autofix:feedback_reactions:{run_id}", duration=SYNC_SECONDS, name="feedback_reactions"
    )
    with lock.acquire():
        seer_run = get_seer_run(run_id=run_id, organization_id=organization_id)
        if seer_run is None:
            return
        out_of_credits = out_of_credits_marker(seer_run) is not None
        remove_replaced = not is_github_rate_limit_sensitive(seer_run.organization.slug)
        failures: list[Exception] = []
        for row in seer_run.feedback_reactions.order_by("id"):
            wanted = wanted_reaction(pushed=row.pushed, out_of_credits=out_of_credits)
            if row.reaction == wanted:
                continue
            try:
                scm = make_scm(organization_id, row.repository_id, referrer="seer")
                _replace_reaction(scm, row, wanted, remove_replaced)
            except ResourceNotFound:
                row.delete()
            except Exception as error:
                failures.append(error)
    if failures:
        raise failures[0]


def _replace_reaction(
    scm: SourceCodeManager, row: SeerRunFeedbackReaction, wanted: Reaction, remove_replaced: bool
) -> None:
    if not isinstance(scm, ReactionScm):
        return
    pull_request, target = str(row.pr_number), row.source_id
    match row.source_type:
        case "github-pr-review-body":
            added = scm.create_pull_request_review_reaction(pull_request, target, wanted)
        case "github-pr-review-comment":
            added = scm.create_review_comment_reaction(pull_request, target, wanted)
        case _:
            added = scm.create_pull_request_comment_reaction(pull_request, target, wanted)
    if row.reaction and remove_replaced:
        replaced = cast(Reaction, row.reaction)
        with suppress(ResourceNotFound):
            match row.source_type:
                case "github-pr-review-body":
                    scm.delete_pull_request_review_reaction(pull_request, target, replaced)
                case "github-pr-review-comment":
                    scm.delete_review_comment_reaction(pull_request, target, row.reaction_id)
                case _:
                    scm.delete_pull_request_comment_reaction(pull_request, target, row.reaction_id)
    row.update(reaction=wanted, reaction_id=str(added["data"]["id"]))
