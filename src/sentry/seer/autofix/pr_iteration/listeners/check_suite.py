import logging

import meteorjson as orjson
import sentry_sdk
from pydantic import ValidationError
from sentry_sdk import traces

from sentry.integrations.utils.webhook_viewer_context import webhook_viewer_context
from sentry.scm.private.event_stream import scm_event_stream
from sentry.scm.types import CheckSuiteEvent
from sentry.seer.autofix.constants import AutofixReferrer
from sentry.seer.autofix.pr_iteration.cap_exhausted import assign_user_for_exhausted_cap
from sentry.seer.autofix.pr_iteration.check_suites import (
    FAILURE_CONCLUSIONS,
    GREEN_CONCLUSIONS,
    READY_FOR_REVIEW_EXTRA,
    REVIEW_REQUESTS_EXTRA,
    ResolvedGreenCheckSuite,
    confirm_green_check_suite,
    green_review_side_effects_enabled,
    resolve_green_check_suite,
    should_defer_pr_iteration,
)
from sentry.seer.autofix.pr_iteration.constants import PR_ITERATION_PROVIDER_SLUG
from sentry.seer.autofix.pr_iteration.emit import bootstrap_iteration
from sentry.seer.autofix.pr_iteration.feedback import (
    NOT_REQUESTED,
    Feedback,
    feedback_allowed_by_project,
)
from sentry.seer.autofix.pr_iteration.feedback_sources.base import ConsumeTriggerSource
from sentry.seer.autofix.pr_iteration.feedback_sources.check_suite import (
    CheckSuiteFeedbackSource,
    MissingCheckSuiteAutofixRun,
)
from sentry.seer.autofix.pr_iteration.logs import PrIterationLogContext
from sentry.seer.autofix.pr_iteration.queue import (
    enqueue_autofix_feedback,
    peek_queued_autofix_feedback,
    record_skipped_autofix_feedback,
)
from sentry.seer.autofix.pr_iteration.ready_for_review import mark_ready_for_review
from sentry.seer.autofix.pr_iteration.review_request import request_review_from_context
from sentry.seer.autofix.pr_iteration.run_markers import get_run_marker
from sentry.utils import metrics

logger = logging.getLogger(__name__)


@traces.trace
def _retrigger_deferred_iteration(
    log_ctx: PrIterationLogContext, resolved: ResolvedGreenCheckSuite
) -> None:
    """Pull forward consume if this head has parked check-suite feedback.

    Same identity as an enqueue/trigger: every gate logs ``feedback.trigger``
    so a green suite that did not pull the defer forward is searchable.

    Bail on rate-limit-sensitive orgs before the peek, since the sweep in
    ``should_defer_pr_iteration`` is the only reason to look; otherwise peek
    first so there is no GitHub call unless the queue already holds check-suite
    feedback on this head. One parked item is enough to ask: the deferral is
    per-head, not per-item, and re-scheduling per green suite would pile up one
    consume per CI app. ``should_consume`` drops items whose head no longer
    matches the run.
    """
    from sentry.integrations.github.utils import is_github_rate_limit_sensitive

    run_state = resolved.autofix_run.run_state
    if is_github_rate_limit_sensitive(resolved.organization.slug):
        log_ctx.info(
            "autofix.pr_iteration.feedback.trigger",
            trigger_source=ConsumeTriggerSource.GREEN_CHECK_SUITE_DEFER,
            outcome="not_triggered",
            reason="rate_limit_sensitive",
            countdown=None,
            trigger_id=None,
            bypass=True,
        )
        return

    head_sha = resolved.event.check_suite.head_sha
    parked = next(
        (
            item
            for item in peek_queued_autofix_feedback(run_state.run_id)
            if isinstance(item.feedback.source, CheckSuiteFeedbackSource)
            and item.feedback.source.event.check_suite.head_sha == head_sha
        ),
        None,
    )
    if parked is None:
        log_ctx.info(
            "autofix.pr_iteration.feedback.trigger",
            trigger_source=ConsumeTriggerSource.GREEN_CHECK_SUITE_DEFER,
            outcome="not_triggered",
            reason="no_parked_feedback",
            countdown=None,
            trigger_id=None,
            bypass=True,
        )
        return

    if should_defer_pr_iteration(resolved):
        log_ctx.info(
            "autofix.pr_iteration.feedback.trigger",
            trigger_source=ConsumeTriggerSource.GREEN_CHECK_SUITE_DEFER,
            outcome="not_triggered",
            reason="still_deferred",
            countdown=None,
            trigger_id=None,
            bypass=True,
            **parked.feedback.source.log_fields(run_state),
        )
        return

    from sentry.tasks.seer.pr_iteration import trigger_consume_pr_iteration_feedback

    trigger_consume_pr_iteration_feedback(
        log_ctx=log_ctx,
        run_id=run_state.run_id,
        organization_id=resolved.organization.id,
        feedback=parked.feedback,
        run_state=run_state,
        source=ConsumeTriggerSource.GREEN_CHECK_SUITE_DEFER,
    )


@scm_event_stream.listen_for(event_type="check_suite")
def pr_iteration_from_check_suite_listener(check_suite_event: CheckSuiteEvent) -> None:
    """Drop suites we can't act on, then queue the rest for a task that can retry."""
    with sentry_sdk.isolation_scope():
        traces.new_trace()
        with traces.start_span(
            name="pr_iteration.check_suite_listener",
            attributes={"sentry.op": "function"},
            parent_span=None,
        ):
            # GitHub Enterprise delivers the same check_suite events; turn it away
            # before queueing a task. See ``PR_ITERATION_PROVIDER``.
            if check_suite_event.subscription_event["type"] != PR_ITERATION_PROVIDER_SLUG:
                return None

            if check_suite_event.action != "completed":
                return None

            conclusion = check_suite_event.check_suite["conclusion"]
            is_green = conclusion in GREEN_CONCLUSIONS
            if not is_green and conclusion not in FAILURE_CONCLUSIONS:
                return None

            # Lazy: the task module can't load while this listener registers in AppConfig.ready.
            from sentry.scm.private.ipc import serialize_check_suite_event
            from sentry.tasks.seer.pr_iteration import process_pr_iteration_check_suite

            process_pr_iteration_check_suite.delay(
                event_data=serialize_check_suite_event(check_suite_event)
            )
            return None


def process_check_suite_event(check_suite_event: CheckSuiteEvent) -> None:
    """Act on a suite the listener let through; run by ``process_pr_iteration_check_suite``."""
    conclusion = check_suite_event.check_suite["conclusion"]
    is_green = conclusion in GREEN_CONCLUSIONS

    if is_green:
        resolved = resolve_green_check_suite(check_suite_event)
        if resolved is None:
            return None

        with webhook_viewer_context(resolved.organization.id):
            run_state = resolved.autofix_run.run_state
            # A green suite carries no feedback of its own: it pre-empts an iteration
            # some earlier feedback already deferred, so it never opens a row.
            log_ctx = bootstrap_iteration(
                logger=logger,
                run_state=run_state,
                organization_id=resolved.organization.id,
                group_id=resolved.autofix_run.group_id,
                create=False,
            )
            # Peek the queue for parked check-suite feedback on this head, then
            # ``should_defer_pr_iteration`` (GitHub sweep) only if something is
            # waiting. Isolated so a failure cannot swallow undraft / review-request
            # below.
            try:
                _retrigger_deferred_iteration(log_ctx, resolved)
            except Exception as e:
                log_ctx.error(
                    "autofix.pr_iteration.green_check_suite.retrigger_deferred_consume_failed",
                    error_type=type(e).__name__,
                )

            if not green_review_side_effects_enabled(resolved):
                return None

            # Cheap resolve → read markers once → skip SCM if both done → confirm
            # green → run only the missing side effects. Undraft before
            # review-request: GitHub may CODEOWNERS-request after undraft; see TODO
            # on ``request_review_from_context``.
            ready_for_review_marker = get_run_marker(
                resolved.seer_run, READY_FOR_REVIEW_EXTRA, resolved.repo_name
            )
            review_request_marker = get_run_marker(
                resolved.seer_run, REVIEW_REQUESTS_EXTRA, resolved.repo_name
            )
            if ready_for_review_marker is not None and review_request_marker is not None:
                return None
            ctx = confirm_green_check_suite(resolved)
            if ctx is None:
                return None
            if ready_for_review_marker is None:
                mark_ready_for_review(ctx)
            if review_request_marker is None:
                request_review_from_context(ctx)
            return None

    try:
        raw = orjson.loads(check_suite_event.subscription_event["event"])
        source = CheckSuiteFeedbackSource(event=raw)
        # Expensive: Seer RPCs (cached on source for should_trigger). PrivateAttr
        # so Django/Seer objects never hit Redis / history JSON.
        autofix_run = source.autofix_run
    except MissingCheckSuiteAutofixRun:
        # Expected for check suites on PRs without an Autofix run.
        return None
    except (orjson.JSONDecodeError, ValidationError, TypeError, ValueError) as e:
        # Malformed webhook payload — report and drop; do not fail the listener task.
        # Nothing parsed, so there is no source to describe the suite: fall back to
        # what the SCM stream attached before anyone touched the body.
        sentry_sdk.capture_exception(e)
        stream_extra = check_suite_event.subscription_event.get("extra") or {}
        logger.error(
            "autofix.pr_iteration.check_suite.unparseable_payload",
            extra={
                "installation_id": stream_extra.get("installation_id"),
                "repository_id": stream_extra.get("repository_id"),
                "check_suite_id": check_suite_event.check_suite["id"],
                "check_suite_conclusion": conclusion,
            },
            exc_info=True,
        )
        return None

    organization_id = autofix_run.repository.organization_id
    with webhook_viewer_context(organization_id):
        agent_state = autofix_run.run_state

        # Lazy: pr_state imports the SCM factory, which can't load while this listener registers.
        from sentry.seer.autofix.pr_iteration.pr_state import iteration_prs_any_external_head

        # Someone else has pushed to the PR, so CI is no longer judging Seer's work alone.
        if iteration_prs_any_external_head(organization_id, agent_state):
            logger.info(
                "autofix.pr_iteration.check_suite.external_head",
                extra={
                    "run_id": agent_state.run_id,
                    "organization_id": organization_id,
                    "check_suite_id": check_suite_event.check_suite["id"],
                },
            )
            return None

        feedback = Feedback(source=source)
        project_decision = feedback_allowed_by_project(
            organization_id=organization_id,
            group_id=autofix_run.group_id,
            feedback=feedback,
        )
        # One identity for both decisions below, so the queue line and the trigger
        # line of a single check suite are found by the same search. A suite the
        # project gate turns away opens no iteration row: nothing will run it.
        log_ctx = bootstrap_iteration(
            logger=logger,
            run_state=agent_state,
            organization_id=organization_id,
            group_id=autofix_run.group_id,
            create=project_decision.ok,
        )
        if not project_decision.ok:
            record_skipped_autofix_feedback(
                log_ctx=log_ctx,
                feedback=feedback,
                reason=project_decision.reason,
                referrer=AutofixReferrer.GITHUB_CHECK_SUITE,
                run_state=agent_state,
            )
            repo_name = source.event.repository.full_name
            pr_state = agent_state.repo_pr_states.get(repo_name) if repo_name else None
            if (
                project_decision.reason == NOT_REQUESTED
                and pr_state is not None
                and pr_state.pr_number is not None
            ):
                # Lazy: nudge imports the SCM factory, which can't load while this listener registers.
                from sentry.seer.autofix.pr_iteration.nudge import (
                    NudgeKind,
                    queue_not_requested_nudge,
                )

                queue_not_requested_nudge(
                    run_id=agent_state.run_id,
                    organization_id=organization_id,
                    repository_id=autofix_run.repository.id,
                    pr_number=pr_state.pr_number,
                    kind=NudgeKind.CI,
                )
            return None

        # Report failures here so they are searchable under the PR-iteration
        # identity, and swallow them so the task worker does not report the same
        # failure a second time.
        try:
            enqueue_autofix_feedback(
                log_ctx=log_ctx,
                run_id=agent_state.run_id,
                organization_id=organization_id,
                group_id=autofix_run.group_id,
                feedback=feedback,
                referrer=AutofixReferrer.GITHUB_CHECK_SUITE,
                run_state=agent_state,
            )

            # Defer Now/Later/skip to `should_trigger` (incomplete check runs schedule
            # a delayed consume rather than dropping the scheduled task entirely). It logs
            # `autofix.pr_iteration.feedback.trigger` either way.
            #
            # Lazy: tasks.seer.pr_iteration → scm.factory → github → jira client
            # which calls absolute_uri() at import time (needs options cache).
            # stream.py is loaded in AppConfig.ready before options init.
            from sentry.tasks.seer.pr_iteration import trigger_consume_pr_iteration_feedback

            decision = trigger_consume_pr_iteration_feedback(
                log_ctx=log_ctx,
                run_id=agent_state.run_id,
                organization_id=organization_id,
                feedback=feedback,
                run_state=agent_state,
            )
            if decision.task is None and decision.reason == "hard_cap_reached":
                # Nothing will drain this suite and the run would otherwise just go
                # quiet, so hand the PR to a human instead.
                assign_user_for_exhausted_cap(source.event, autofix_run)
        except Exception as e:
            sentry_sdk.capture_exception(e)
            metrics.incr(
                "autofix.pr_iteration.check_suite.failed",
                tags={"error_type": type(e).__name__},
            )
            log_ctx.error(
                "autofix.pr_iteration.check_suite.failed",
                error_type=type(e).__name__,
                **source.log_fields(agent_state),
            )
            return None
