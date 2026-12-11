from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from typing import TYPE_CHECKING

import sentry_sdk
from django.db import router, transaction
from scm import actions as scm_actions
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
from sentry_sdk import traces

from sentry.integrations.github.utils import is_github_rate_limit_sensitive
from sentry.models.organization import Organization
from sentry.models.repository import Repository
from sentry.scm.factory import new as make_scm
from sentry.seer.autofix.pr_iteration.feedback import Feedback, parse_feedback
from sentry.seer.autofix.pr_iteration.feedback_sources.github_comment import (
    GithubIssueComment,
    GithubPrCommentFeedbackSource,
    GithubPrCommentFeedbackType,
    GithubPrReviewBodyFeedbackSource,
    GithubPrReviewCommentFeedbackSource,
    PrCommentSource,
    feedback_id,
)
from sentry.seer.autofix.pr_iteration.iterations import (
    Iteration,
    get_iterations,
    iteration_repos,
)
from sentry.seer.autofix.pr_iteration.out_of_credits import (
    out_of_credits_marker,
    pr_iteration_out_of_credits,
)
from sentry.seer.autofix.pr_iteration.run_markers import get_seer_run
from sentry.seer.credits import OUT_OF_CREDITS
from sentry.seer.models.run import SeerRun, SeerRunFeedbackReaction
from sentry.utils import metrics

if TYPE_CHECKING:
    from sentry.seer.agent.client_models import SeerRunState

logger = logging.getLogger(__name__)


def _add_comment_reaction(
    scm: SourceCodeManager,
    *,
    source_type: GithubPrCommentFeedbackType,
    pr_number: int,
    comment_id: int,
    reaction: Reaction,
) -> str | None:
    """React to a PR comment and return the reaction's id, or None if that failed."""
    try:
        if source_type == "github-pr-review-comment":
            if not isinstance(scm, CreateReviewCommentReactionProtocol):
                logger.warning("autofix.pr_iteration.comment_trigger.unsupported_provider")
                return None
            result = scm_actions.create_review_comment_reaction(
                scm, str(pr_number), str(comment_id), reaction
            )
        else:
            if not isinstance(scm, CreatePullRequestCommentReactionProtocol):
                logger.warning("autofix.pr_iteration.comment_trigger.unsupported_provider")
                return None
            result = scm_actions.create_pull_request_comment_reaction(
                scm, str(pr_number), str(comment_id), reaction
            )
        return str(result["data"]["id"])
    except Exception as e:
        sentry_sdk.capture_exception(e)
        return None


def _delete_comment_reaction(
    scm: SourceCodeManager,
    *,
    source_type: GithubPrCommentFeedbackType,
    pr_number: int,
    comment_id: int,
    reaction_id: str,
) -> None:
    """Remove a reaction Seer added to a PR comment or review comment."""
    try:
        # GitHub keeps issue-comment and review-comment reactions in separate namespaces.
        if source_type == "github-pr-review-comment":
            if not isinstance(scm, DeleteReviewCommentReactionProtocol):
                logger.warning("autofix.pr_iteration.completion_reaction.unsupported_provider")
                return
            scm_actions.delete_review_comment_reaction(
                scm, str(pr_number), str(comment_id), reaction_id
            )
        else:
            if not isinstance(scm, DeletePullRequestCommentReactionProtocol):
                logger.warning("autofix.pr_iteration.completion_reaction.unsupported_provider")
                return
            scm_actions.delete_pull_request_comment_reaction(
                scm, str(pr_number), str(comment_id), reaction_id
            )
    except ResourceNotFound:
        # Someone already removed it.
        pass
    except Exception:
        logger.exception("autofix.pr_iteration.completion_reaction.delete_reaction_failed")


def _add_review_reaction(
    scm: SourceCodeManager,
    *,
    pr_number: int,
    review_id: int,
    reaction: Reaction,
) -> bool:
    """React to a submitted PR review's body. Returns whether the reaction was added."""
    if not isinstance(scm, CreatePullRequestReviewReactionProtocol):
        logger.warning("autofix.pr_iteration.review_trigger.unsupported_provider")
        return False
    try:
        scm_actions.create_pull_request_review_reaction(
            scm, str(pr_number), str(review_id), reaction
        )
    except Exception as e:
        sentry_sdk.capture_exception(e)
        return False
    return True


def _delete_own_review_reactions(
    scm: SourceCodeManager,
    *,
    pr_number: int,
    review_id: int,
    reactions: tuple[Reaction, ...],
) -> None:
    """Remove our own ``reactions`` from a review body, e.g. the trigger-time :eyes:."""
    if not isinstance(scm, DeletePullRequestReviewReactionProtocol):
        logger.warning("autofix.pr_iteration.completion_reaction.unsupported_provider")
        return
    # GitHub removes a review reaction by its content, so each one is its own call.
    for reaction in reactions:
        try:
            scm_actions.delete_pull_request_review_reaction(
                scm, str(pr_number), str(review_id), reaction
            )
        except Exception:
            logger.exception("autofix.pr_iteration.completion_reaction.delete_reaction_failed")


def _add_reaction(
    scm: SourceCodeManager, source: PrCommentSource, pr_number: int, reaction: Reaction
) -> tuple[bool, str | None]:
    """Add ``reaction``. Returns whether it was added, and its id: review bodies have none."""
    match source:
        case GithubPrReviewBodyFeedbackSource(review_id=int() as review_id):
            added = _add_review_reaction(
                scm, pr_number=pr_number, review_id=review_id, reaction=reaction
            )
            return added, None
        case (
            GithubPrCommentFeedbackSource(comment=GithubIssueComment(id=int() as comment_id))
            | GithubPrReviewCommentFeedbackSource(
                comment=GithubIssueComment(id=int() as comment_id)
            )
        ):
            reaction_id = _add_comment_reaction(
                scm,
                source_type=source.type,
                pr_number=pr_number,
                comment_id=comment_id,
                reaction=reaction,
            )
            return reaction_id is not None, reaction_id
    return False, None


def _remove_reaction(
    scm: SourceCodeManager,
    source: PrCommentSource,
    pr_number: int,
    reaction: Reaction,
    reaction_id: str | None,
) -> None:
    match source:
        case GithubPrReviewBodyFeedbackSource(review_id=int() as review_id):
            # GitHub removes a review reaction by its content, not an id.
            _delete_own_review_reactions(
                scm, pr_number=pr_number, review_id=review_id, reactions=(reaction,)
            )
        case (
            GithubPrCommentFeedbackSource(comment=GithubIssueComment(id=int() as comment_id))
            | GithubPrReviewCommentFeedbackSource(
                comment=GithubIssueComment(id=int() as comment_id)
            )
        ) if reaction_id is not None:
            _delete_comment_reaction(
                scm,
                source_type=source.type,
                pr_number=pr_number,
                comment_id=comment_id,
                reaction_id=reaction_id,
            )


def _set_reaction(
    scm: SourceCodeManager,
    seer_run: SeerRun,
    source: PrCommentSource,
    pr_number: int,
    new: Reaction,
    *,
    replaces: tuple[Reaction | None, ...],
    skip_failed_turns: bool = False,
) -> bool:
    """Swap Seer's reaction on ``source`` for ``new`` if it's one of ``replaces``.

    None in ``replaces`` means Seer hasn't reacted yet. Without it, feedback Seer has no
    record of reacting to is left alone. With ``skip_failed_turns``, so is feedback whose turn
    failed for a reason other than credits.
    """
    external_id = feedback_id(source)
    if external_id is None:
        return False
    with transaction.atomic(router.db_for_write(SeerRunFeedbackReaction)):
        # Locked until the GitHub calls finish, so changes to one comment apply in turn.
        rows = SeerRunFeedbackReaction.objects.select_for_update()
        if None in replaces:
            row, _ = rows.get_or_create(
                seer_run=seer_run, source_type=source.type, external_id=external_id
            )
        else:
            try:
                row = rows.get(seer_run=seer_run, source_type=source.type, external_id=external_id)
            except SeerRunFeedbackReaction.DoesNotExist:
                return False
        if row.reaction not in replaces:
            return False
        if skip_failed_turns and row.turn_failed:
            return False
        added, new_id = _add_reaction(scm, source, pr_number, new)
        if not added:
            metrics.incr("autofix.pr_iteration.reaction_add_failed", tags={"reaction": new})
            return False
        if row.reaction:
            _remove_reaction(scm, source, pr_number, row.reaction, row.reaction_id)
        row.reaction = new
        row.reaction_id = new_id
        row.save(update_fields=["reaction", "reaction_id", "date_updated"])
    return True


def ack_feedback(
    scm: SourceCodeManager,
    *,
    organization_id: int,
    run_id: int,
    source: PrCommentSource,
    pr_number: int,
) -> None:
    """React to feedback as it arrives: :eyes:, or :confused: while the run is out of credits."""
    try:
        organization = Organization.objects.get_from_cache(id=organization_id)
        if is_github_rate_limit_sensitive(organization.slug):
            # These orgs only ever get reactions added; see _react_add_only.
            _add_reaction(scm, source, pr_number, "eyes")
            return
        seer_run = get_seer_run(run_id=run_id, organization_id=organization_id)
        if seer_run is None:
            # A legacy run has nowhere to record the reaction.
            logger.warning(
                "autofix.pr_iteration.ack_reaction.no_seer_run", extra={"run_id": run_id}
            )
            return
        held = out_of_credits_marker(seer_run) is not None
        _set_reaction(
            scm, seer_run, source, pr_number, "confused" if held else "eyes", replaces=(None,)
        )
    except Exception:
        # Reactions are best effort; failing here would retry the webhook.
        logger.exception("autofix.pr_iteration.ack_reaction_failed", extra={"run_id": run_id})


def _record_completion_reaction(outcome: str, amount: int = 1) -> None:
    metrics.incr(
        "autofix.on_completion_hook.completion_reaction",
        amount=amount,
        tags={"outcome": outcome},
    )


def _recorder(outcomes: Counter[str]) -> Callable[[str], None]:
    def record(outcome: str) -> None:
        outcomes[outcome] += 1
        _record_completion_reaction(outcome)

    return record


def _pr_comment_sources(feedback: Iterable[Feedback]) -> list[PrCommentSource]:
    return [item.source for item in feedback if isinstance(item.source, PrCommentSource)]


def _repo_name_for_feedback(
    state: SeerRunState,
    source: PrCommentSource,
    run_id: int,
    organization_id: int,
) -> str | None:
    repo_name = getattr(source, "repo_name", None)
    if repo_name is not None:
        return repo_name
    if len(state.repo_pr_states) == 1:
        logger.info(
            "autofix.on_completion_hook.completion_reaction.legacy_repo_inference",
            extra={"run_id": run_id, "organization_id": organization_id},
        )
        return next(iter(state.repo_pr_states))
    logger.warning(
        "autofix.on_completion_hook.completion_reaction.repo_unresolved",
        extra={"run_id": run_id, "organization_id": organization_id},
    )
    return None


def _reaction_targets(
    organization: Organization,
    run_id: int,
    state: SeerRunState,
    sources: Iterable[PrCommentSource],
    record: Callable[[str], None],
) -> Iterator[tuple[PrCommentSource, SourceCodeManager, int, str]]:
    """Each source with its SCM client, PR number and repo. Records why any are skipped."""
    scm_by_repo: dict[str, SourceCodeManager] = {}
    for source in sources:
        repo_name = _repo_name_for_feedback(state, source, run_id, organization.id)
        if repo_name is None:
            record("no_repo_name")
            continue

        scm = scm_by_repo.get(repo_name)
        if scm is None:
            repo, resolution = Repository.objects.resolve_active(
                organization_id=organization.id,
                name=repo_name,
                normalized_provider=None,
            )
            if repo is None:
                logger.warning(
                    "autofix.on_completion_hook.completion_reaction.repo_not_found",
                    extra={
                        "run_id": run_id,
                        "organization_id": organization.id,
                        "resolution": resolution,
                    },
                )
                record("repo_not_found")
                continue
            try:
                scm = make_scm(organization.id, repo.id, referrer="seer")
            except Exception:
                logger.warning(
                    "autofix.on_completion_hook.completion_reaction.scm_init_failed",
                    extra={"run_id": run_id, "organization_id": organization.id},
                    exc_info=True,
                )
                record("scm_init_failed")
                continue
            scm_by_repo[repo_name] = scm

        pr_state = state.repo_pr_states.get(repo_name)
        if not pr_state or not pr_state.pr_number:
            record("no_pr_number")
            continue

        yield source, scm, pr_state.pr_number, repo_name


def _react(
    organization: Organization,
    run_id: int,
    state: SeerRunState,
    sources: Iterable[PrCommentSource],
    new: Reaction,
    replaces: tuple[Reaction | None, ...],
    outcome: str,
    record: Callable[[str], None],
    *,
    skip_failed_turns: bool = False,
) -> None:
    """Swap each source's reaction for ``new``, recording ``outcome`` for each one changed."""
    if is_github_rate_limit_sensitive(organization.slug):
        record("rate_limit_sensitive")
        return
    seer_run = get_seer_run(run_id=run_id, organization_id=organization.id)
    if seer_run is None:
        record("no_seer_run")
        return
    for source, scm, pr_number, _ in _reaction_targets(
        organization, run_id, state, sources, record
    ):
        if feedback_id(source) is None:
            record("no_comment_id")
            continue
        try:
            changed = _set_reaction(
                scm,
                seer_run,
                source,
                pr_number,
                new,
                replaces=replaces,
                skip_failed_turns=skip_failed_turns,
            )
        except Exception:
            # Reactions are best effort; failing here would retry the caller.
            logger.exception("autofix.pr_iteration.set_reaction_failed", extra={"run_id": run_id})
            record("failed")
            continue
        record(outcome if changed else "unchanged")


def _iteration_sources(iteration: Iteration) -> list[PrCommentSource]:
    raw = (iteration.blocks[0].message.metadata or {}).get("feedback")
    return _pr_comment_sources(parse_feedback(raw)) if raw else []


@traces.trace
def react_to_feedback_held_for_credits(
    organization: Organization,
    run_id: int,
    state: SeerRunState,
    feedback: Iterable[Feedback],
) -> Counter[str]:
    """Credits refused to run this feedback: :eyes: becomes :confused:."""
    outcomes: Counter[str] = Counter()
    # None: the drain can get here before the webhook's ack, while the ack's row isn't saved yet.
    _react(
        organization,
        run_id,
        state,
        _pr_comment_sources(feedback),
        "confused",
        (None, "eyes"),
        "reacted_out_of_credits",
        _recorder(outcomes),
    )
    return outcomes


@traces.trace
def resume_feedback_after_credits(
    organization: Organization,
    run_id: int,
    state: SeerRunState,
    feedback: Iterable[Feedback],
) -> Counter[str]:
    """An iteration started, so feedback credits held or stopped gets :eyes: back."""
    outcomes: Counter[str] = Counter()
    record = _recorder(outcomes)
    # None: the webhook's ack can read the out-of-credits marker before this drain takes it,
    # then save :confused: after this runs. Reacting first makes the ack leave it alone.
    _react(
        organization,
        run_id,
        state,
        _pr_comment_sources(feedback),
        "eyes",
        (None, "confused"),
        "reacted_resumed",
        record,
    )
    _react(
        organization,
        run_id,
        state,
        [source for it in get_iterations(state) for source in _iteration_sources(it)],
        "eyes",
        ("confused",),
        "reacted_resumed",
        record,
    )
    return outcomes


def _react_add_only(
    organization: Organization,
    run_id: int,
    state: SeerRunState,
    record: Callable[[str], None],
) -> None:
    """Rate-limit-sensitive orgs keep the simple flow: :eyes: on arrival, :tada: once the
    iteration's changes are pushed. Nothing is removed or recorded, which spares GitHub calls,
    so they never get :confused:."""
    if state.status != "completed":
        return
    if not state.has_code_changes()[1]:
        record("not_synced")
        return

    iterations = get_iterations(state)
    if not iterations or not (iterations[-1].blocks[0].message.metadata or {}).get("feedback"):
        record("no_feedback")
        return
    sources = _iteration_sources(iterations[-1])
    if not sources:
        record("no_pr_comment_sources")
        return

    changed_repos = iteration_repos(iterations[-1])
    for source, scm, pr_number, repo_name in _reaction_targets(
        organization, run_id, state, sources, record
    ):
        if feedback_id(source) is None:
            record("no_comment_id")
            continue
        # Review feedback only gets :tada: if this iteration committed to its repo.
        if not isinstance(source, GithubPrCommentFeedbackSource) and repo_name not in changed_repos:
            record("react_skipped_no_changes")
            continue
        added, _ = _add_reaction(scm, source, pr_number, "hooray")
        record("reacted" if added else "failed")


def _mark_turn_failed(
    organization: Organization, run_id: int, sources: Iterable[PrCommentSource]
) -> None:
    """Record that the turn handling ``sources`` failed, so a later push leaves them alone."""
    try:
        seer_run = get_seer_run(run_id=run_id, organization_id=organization.id)
        if seer_run is None:
            return
        for source in sources:
            external_id = feedback_id(source)
            if external_id is None:
                continue
            SeerRunFeedbackReaction.objects.filter(
                seer_run=seer_run, source_type=source.type, external_id=external_id
            ).update(turn_failed=True)
    except Exception:
        # Reactions are best effort; failing here would fail the completion hook.
        logger.exception("autofix.pr_iteration.mark_turn_failed_failed", extra={"run_id": run_id})


def _stopped_on_credits(organization: Organization, run_id: int, state: SeerRunState) -> bool:
    """Whether Seer credits stopped the latest iteration before its changes reached the PR."""
    out_of_credits = pr_iteration_out_of_credits(
        state, get_seer_run(run_id=run_id, organization_id=organization.id)
    )
    return out_of_credits is not None and out_of_credits.unfinished_action is not None


@traces.trace
def react_to_completed_iteration(
    organization: Organization,
    run_id: int,
    state: SeerRunState,
) -> Counter[str]:
    """React to PR comments once an iteration's turn ends: :tada: when its changes are
    pushed, or :confused: when Seer credits stopped it first. Comments from earlier
    iterations still waiting on their changes get the same, unless their turn failed for a
    reason other than credits."""
    outcomes: Counter[str] = Counter()
    record = _recorder(outcomes)

    if is_github_rate_limit_sensitive(organization.slug):
        _react_add_only(organization, run_id, state, record)
        return outcomes

    iterations = get_iterations(state)
    # A turn credits stopped gets finished by the next one; one that failed otherwise won't.
    if state.status == "error" and state.failure_reason != OUT_OF_CREDITS and iterations:
        _mark_turn_failed(organization, run_id, _iteration_sources(iterations[-1]))

    is_synced = state.status == "completed" and state.has_code_changes()[1]
    if not is_synced and not _stopped_on_credits(organization, run_id, state):
        if state.status == "completed":
            record("not_synced")
        return outcomes

    if not any((it.blocks[0].message.metadata or {}).get("feedback") for it in iterations):
        record("no_feedback")
        return outcomes

    # This turn's feedback, then feedback from earlier iterations. Earlier feedback whose turn
    # failed for a reason other than credits is left alone: nothing will make its changes.
    latest = _iteration_sources(iterations[-1])
    earlier = [source for it in reversed(iterations[:-1]) for source in _iteration_sources(it)]
    if not latest and not earlier:
        record("no_pr_comment_sources")
        return outcomes

    new: Reaction = "hooray" if is_synced else "confused"
    replaces: tuple[Reaction | None, ...] = ("eyes", "confused") if is_synced else ("eyes",)
    outcome = "reacted" if is_synced else "reacted_out_of_credits"
    _react(organization, run_id, state, latest, new, replaces, outcome, record)
    _react(
        organization,
        run_id,
        state,
        earlier,
        new,
        replaces,
        outcome,
        record,
        skip_failed_turns=True,
    )
    return outcomes
