from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import partial
from time import monotonic, time
from typing import Any

from django.db import router, transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone as django_timezone
from taskbroker_client.state import current_task

from sentry import analytics
from sentry.analytics.events.issue_auto_resolved import IssueAutoResolvedEvent
from sentry.db.models.manager.base_query_set import BaseQuerySet
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.integrations.tasks.kick_off_status_syncs import kick_off_status_syncs
from sentry.issues import grouptype
from sentry.issues.action_log import SYSTEM_ACTOR, ActionSource, action_context_scope
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.grouphistory import GroupHistoryStatus, record_group_history
from sentry.models.groupopenperiod import update_group_open_period
from sentry.models.options.project_option import ProjectOption
from sentry.models.project import Project
from sentry.signals import issue_resolved, post_update
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import issues_tasks
from sentry.taskworker.selfchain_idempotency import already_spawned, mark_spawned
from sentry.types.activity import ActivityType
from sentry.utils import metrics

TEN_MINUTES = 10 * 60
# Leave time to finish the current issue and queue the next batch before the 90s deadline.
WORK_BUDGET_SECONDS = 60
_TASK_KEY = "auto_resolve_project_issues"


@instrumented_task(
    name="sentry.tasks.schedule_auto_resolution",
    namespace=issues_tasks,
    processing_deadline_duration=75,
    silo_mode=SiloMode.CELL,
)
def schedule_auto_resolution() -> None:
    options_qs = ProjectOption.objects.filter(
        key__in=["sentry:resolve_age", "sentry:_last_auto_resolve"]
    )
    opts_by_project: dict[int, dict[str, Any]] = defaultdict(dict)
    for opt in options_qs:
        opts_by_project[opt.project_id][opt.key] = opt.value

    cutoff = time() - TEN_MINUTES
    for project_id, options in opts_by_project.items():
        if not options.get("sentry:resolve_age"):
            # kill the option to avoid it coming up in the future
            ProjectOption.objects.filter(
                key__in=["sentry:_last_auto_resolve", "sentry:resolve_age"], project=project_id
            ).delete()
            continue

        if int(options.get("sentry:_last_auto_resolve", 0)) > cutoff:
            continue

        auto_resolve_project_issues.apply_async(
            args=[project_id],
            expires=TEN_MINUTES,
            headers={"sentry-propagate-traces": False},
        )


@instrumented_task(
    name="sentry.tasks.auto_resolve_project_issues",
    namespace=issues_tasks,
    processing_deadline_duration=90,
    silo_mode=SiloMode.CELL,
)
def auto_resolve_project_issues(
    project_id: int,
    cutoff: int | None = None,
    chunk_size: int = 1000,
    **kwargs: Any,
) -> None:
    deadline = monotonic() + WORK_BUDGET_SECONDS
    task = current_task()
    if task and already_spawned(_TASK_KEY, task.id):
        return

    try:
        project = Project.objects.get_from_cache(id=project_id)
    except Project.DoesNotExist:
        # The project was deleted after scheduling, or the read replica does not
        # have it yet. Nothing is written before this point, so the next
        # scheduler run enqueues a lagging project again.
        return

    age = project.get_option("sentry:resolve_age", None)
    if not age:
        return

    project.update_option("sentry:_last_auto_resolve", int(time()))

    if cutoff:
        cutoff_dt = datetime.fromtimestamp(cutoff, timezone.utc)
    else:
        cutoff_dt = django_timezone.now() - timedelta(hours=int(age))

    enabled_auto_resolve_types = [
        group_type.type_id
        for group_type in grouptype.registry.all()
        if group_type.enable_auto_resolve
    ]
    recently_reopened = Exists(
        Activity.objects.get_recent_unresolved_activities(project.id, cutoff_dt).filter(
            group_id=OuterRef("id")
        )
    )
    # The reverse manager populates group.project for history and signal handlers.
    eligible = project.group_set.filter(
        last_seen__lte=cutoff_dt,
        status=GroupStatus.UNRESOLVED,
        type__in=enabled_auto_resolve_types,
    ).exclude(recently_reopened)
    candidates = list(eligible.order_by("last_seen", "id")[: chunk_size + 1])
    if not candidates:
        return

    resolved = 0
    reason = "limit" if len(candidates) > chunk_size else "complete"
    for group in candidates[:chunk_size]:
        if monotonic() >= deadline:
            reason = "time"
            break
        if _resolve_group(group, eligible, age):
            resolved += 1

    metrics.distribution(
        "issues.auto_resolve.resolved", resolved, tags={"reason": reason}, sample_rate=1.0
    )
    # Successful updates remove rows from the next page. If we made no
    # progress, let the scheduler retry instead of chaining the same page.
    if resolved and reason != "complete":
        auto_resolve_project_issues.apply_async(
            args=[project_id],
            kwargs={"cutoff": int(cutoff_dt.strftime("%s")), "chunk_size": chunk_size},
            expires=TEN_MINUTES,
            headers={"sentry-propagate-traces": False},
        )
        if task:
            mark_spawned(_TASK_KEY, task.id)


def _resolve_group(group: Group, eligible: BaseQuerySet[Group], age: int) -> bool:
    project = group.project
    resolution_time = django_timezone.now()
    using = router.db_for_write(Group)
    with transaction.atomic(using=using):
        # Recheck eligibility in the UPDATE. A concurrent reopening whose
        # SET_UNRESOLVED activity hasn't committed yet can still race this write.
        happened = (
            eligible.filter(id=group.id)
            .with_post_update_signal(False)
            .update(status=GroupStatus.RESOLVED, resolved_at=resolution_time, substatus=None)
        )
        if not happened:
            return False

        group.status = GroupStatus.RESOLVED
        group.resolved_at = resolution_time
        group.substatus = None

        # The default post_update receiver publishes a search snapshot immediately.
        # Defer the signal, including cache invalidation, until the writes commit.
        transaction.on_commit(
            partial(
                post_update.send,
                sender=Group,
                updated_fields=["status", "resolved_at", "substatus"],
                model_ids=[group.id],
            ),
            using=using,
        )
        # A synchronous drain failure would skip later commit hooks and stop the batch.
        # Commit the outbox row with the issue and let the scheduled worker deliver it.
        with action_context_scope(ActionSource.SYSTEM, SYSTEM_ACTOR), outbox_context(flush=False):
            Activity.objects.create(
                group=group,
                project=project,
                type=ActivityType.SET_RESOLVED_BY_AGE.value,
                data={"age": age},
            )
        record_group_history(group, GroupHistoryStatus.AUTO_RESOLVED)
        update_group_open_period(
            group=group,
            new_status=GroupStatus.RESOLVED,
            resolution_time=resolution_time,
        )
        transaction.on_commit(partial(_notify_resolution, group), using=using)
    return True


def _notify_resolution(group: Group) -> None:
    project = group.project
    kick_off_status_syncs.apply_async(kwargs={"project_id": group.project_id, "group_id": group.id})

    analytics.record(
        IssueAutoResolvedEvent(
            project_id=project.id,
            organization_id=project.organization_id,
            group_id=group.id,
            issue_type=group.issue_type.slug,
            issue_category=group.issue_category.name.lower(),
        )
    )
    issue_resolved.send_robust(
        organization_id=project.organization_id,
        user=None,
        group=group,
        project=project,
        resolution_type="autoresolve",
        commit_id=None,
        sender="auto_resolve_issues",
    )
