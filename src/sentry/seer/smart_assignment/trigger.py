from __future__ import annotations

import logging
import random

from sentry import features, options
from sentry.issues.action_log.types import GroupAction, ImpactAssessmentAction
from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.ratelimits import backend as ratelimiter
from sentry.seer.agent.client import SeerAgentClient
from sentry.seer.agent.client_utils import AgentRunOptions
from sentry.seer.autofix.utils import bulk_read_preferences_from_sentry_db
from sentry.seer.models import SeerApiError, SeerPermissionError
from sentry.seer.models.run import SeerRun
from sentry.seer.smart_assignment.models import (
    RESOLUTION_ACTIVITIES,
    SEER_FEATURE_ID,
    SEER_START_ACTIVITIES,
    SmartAssignmentPayload,
    is_unscorable_assignment,
)
from sentry.seer.smart_assignment.scoring import record_ground_truth, resolver_user_id
from sentry.seer.utils import runs_for_group
from sentry.types.activity import ActivityType
from sentry.utils import metrics

logger = logging.getLogger(__name__)

# Rolling window (seconds) for the per-org and global dispatch caps below.
_RATE_LIMIT_WINDOW = 86400


def is_smart_assignment_enabled(organization: Organization) -> bool:
    return features.has("organizations:seer-added", organization) or features.has(
        "organizations:seat-based-seer-enabled", organization
    )


def trigger_smart_assignment(
    group: Group,
    activity_type: ActivityType,
    activity: Activity,
) -> None:
    """Trigger and/or score a Smart Assignment run for an issue.

    If we haven't run Smart Assignment yet on this issue, and the org is a Seer
    customer, and we haven't hit daily caps, _dispatch() smart assignment.

    Always call record_ground_truth(), which will record details from this
    activity (the user manually assigned to the issue) if it indicates
    what the smart assignment result *should* be.

    Activites that truly *need* a SA result--SEER_CODING_STARTED, etc.--
    won't have these. But activites like ASSIGNED will, because we're running
    SA simply to check if it would have the same result as ground truth.

    If SA ran earlier, it will score the ground truth against the SA result.
    If SA is running now, it will score when SA completes.
    If SA is running now and ground truth comes later, this trigger will be
    called again and we'll score then.
    """
    organization = group.organization

    if not is_smart_assignment_enabled(organization=organization):
        return

    if activity_type in RESOLUTION_ACTIVITIES and resolver_user_id(activity) is None:
        metrics.incr(
            "smart_assignment.trigger.skipped",
            tags={"reason": "automatic_resolution"},
            sample_rate=1.0,
        )
        return

    if is_unscorable_assignment(activity):
        # We only want to run Smart Assignment on issues that are manually assigned.
        metrics.incr(
            "smart_assignment.trigger.skipped",
            tags={"reason": "automatic_assignment"},
            sample_rate=1.0,
        )
        return

    # Policy gate: today we predict at most once per issue, ever. This lives in app
    # code (not a DB constraint) so re-runs are cheap to enable later -- e.g. gate on
    # a cooldown or a new-signal check against the latest run instead. The run mirror
    # is our durable record that a run was dispatched.
    if (
        not _is_bulk_resolution(activity_type, activity)
        and not _already_predicted(group)
        and _should_sample_for_eval(activity_type)
        and not _dispatch_rate_limited(organization)
    ):
        _dispatch(group, activity)

    record_ground_truth(group, activity_type, activity)


def trigger_smart_assignment_for_impact(group: Group, action: ImpactAssessmentAction) -> None:
    """Dispatch a Smart Assignment run when an impact assessment scores high enough."""
    if action.score is None or action.score < options.get("seer.smart_assignment.min_impact_score"):
        return

    organization = group.organization
    if not is_smart_assignment_enabled(organization=organization):
        return

    if not _already_predicted(group) and not _dispatch_rate_limited(organization):
        _dispatch(group=group, trigger=action)


def _is_bulk_resolution(activity_type: ActivityType, activity: Activity) -> bool:
    """Whether this resolution was one of many issues resolved in a single action.

    Bulk resolves are usually backlog cleanup, so the resolver says little about who
    owned any one issue.
    """
    if activity_type not in RESOLUTION_ACTIVITIES:
        return False
    if not (activity.data and activity.data.get("bulk")):
        return False
    metrics.incr(
        "smart_assignment.trigger.skipped",
        tags={"reason": "bulk_resolution"},
        sample_rate=1.0,
    )
    return True


def _already_predicted(group: Group) -> bool:
    """Whether a smart-assignment run has ever been dispatched for this group.

    Keyed off the Seer run mirror (source="smart_assignment"), a local query -- no
    cross-service call. Best-effort: a rare concurrent trigger could slip a second
    run past this before the first mirror commits, which the daily caps still bound.
    """
    return runs_for_group(group.id, SEER_FEATURE_ID).exists()


def _should_sample_for_eval(activity_type: ActivityType) -> bool:
    if activity_type in SEER_START_ACTIVITIES:
        return True
    rate = options.get("seer.smart_assignment.eval_sample_rate")
    if random.random() >= rate:
        metrics.incr(
            "smart_assignment.trigger.skipped",
            tags={"reason": "eval_sampled_out"},
            sample_rate=1.0,
        )
        return False
    return True


def _dispatch_rate_limited(organization: Organization) -> bool:
    """True if we've hit the per-org or global daily dispatch cap.

    A safety ceiling on Seer spend, layered on top of the flag and per-issue
    dedup. Both caps are rolling 24h windows backed by the Redis ratelimiter. We
    check the per-org bucket first so a single noisy org rejects without eating
    into the global budget.
    """
    if ratelimiter.is_limited(
        f"smart_assignment:dispatch:org:{organization.id}",
        limit=options.get("seer.smart_assignment.max_dispatches_per_org_per_day"),
        window=_RATE_LIMIT_WINDOW,
    ):
        metrics.incr(
            "smart_assignment.trigger.skipped",
            tags={"reason": "org_rate_limited"},
            sample_rate=1.0,
        )
        return True

    if ratelimiter.is_limited(
        "smart_assignment:dispatch:global",
        limit=options.get("seer.smart_assignment.max_dispatches_per_day"),
        window=_RATE_LIMIT_WINDOW,
    ):
        metrics.incr(
            "smart_assignment.trigger.skipped",
            tags={"reason": "global_rate_limited"},
            sample_rate=1.0,
        )
        return True

    return False


def _dispatch(group: Group, trigger: Activity | GroupAction) -> None:
    """Dispatch a Seer smart-assignment run and stamp the triggering activity.

    The run's Sentry-side mirror (`SeerAgentRun`) is created inside `start_feature_run`
    with `source=SEER_FEATURE_ID`, `group`, and the `extras` we seed here -- that's the
    dedup key and the scoring bookkeeping row. The triggering activity is stamped with
    a pointer to the run so an action can be traced to the run it kicked off.
    """
    organization = group.organization

    try:
        client = SeerAgentClient(organization, project=group.project, group=group)
    except SeerPermissionError:
        metrics.incr(
            "smart_assignment.trigger.skipped",
            tags={"reason": "no_seer_access"},
            sample_rate=1.0,
        )
        return

    if isinstance(trigger, Activity):
        activity_type = ActivityType(trigger.type)
        trigger_name = activity_type.name
        extras: dict[str, object] = {"trigger": trigger_name, "triggering_activity_id": trigger.id}
    else:
        trigger_name = trigger.get_type().name
        extras = {"trigger": trigger_name}
    # Sampled here, not in Seer, so the run's mirror records which tools it used and scoring
    # can split accuracy by mode.
    code_mode = random.random() < options.get("seer.smart_assignment.code_mode_sample_rate")
    extras["code_mode"] = code_mode

    preferences = bulk_read_preferences_from_sentry_db(
        organization.id, [group.project_id], limit_repos=True
    )
    preference = preferences.get(group.project_id)
    connected_repos = (
        [f"{repo.owner}/{repo.name}" for repo in preference.repositories] if preference else []
    )
    payload = SmartAssignmentPayload(
        group_id=group.id,
        project_slug=group.project.slug,
        connected_repos=connected_repos,
    )
    title = f"Smart assignment for {group.qualified_short_id or group.id}"
    try:
        run = client.start_feature_run(
            feature_id=SEER_FEATURE_ID,
            payload=payload.dict(),
            title=title,
            referrer=SEER_FEATURE_ID,
            flush=False,
            extras=extras,
            agent_run_options=AgentRunOptions(
                enable_code_mode_tools="only" if code_mode else "off"
            ),
        )
    except SeerApiError:
        logger.exception("smart_assignment.trigger.dispatch_failed", extra={"group_id": group.id})
        return

    if isinstance(trigger, Activity):
        _stamp_activity(trigger, run, activity_type)

    metrics.incr(
        "smart_assignment.trigger.dispatched",
        tags={"trigger": trigger_name, "code_mode": code_mode},
        sample_rate=1.0,
    )
    logger.info(
        "smart_assignment.trigger.dispatched",
        extra={
            "group_id": group.id,
            "organization_id": organization.id,
            "trigger": trigger_name,
        },
    )


def _stamp_activity(activity: Activity, run: SeerRun, activity_type: ActivityType) -> None:
    """Record a pointer to the dispatched run on the activity that triggered it.

    Written under the `seer_smart_assignment` key so an action (assignment, PR,
    resolution) can be traced to the run it kicked off. `data` is unindexed text JSON,
    so this is for display/traceability, not querying -- to list runs (and their
    triggering activity ids) use the `SeerAgentRun` mirror.
    """
    data = dict(activity.data or {})
    data["seer_smart_assignment"] = {
        "run_id": run.id,
        "run_uuid": str(run.uuid),
        "trigger": activity_type.name,
    }
    activity.data = data
    activity.save()
