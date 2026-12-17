from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from time import monotonic, time
from typing import Any

from django.db.models import Exists, OuterRef
from django.utils import timezone as django_timezone

from sentry import analytics
from sentry.analytics.events.issue_auto_resolved import IssueAutoResolvedEvent
from sentry.integrations.tasks.kick_off_status_syncs import kick_off_status_syncs
from sentry.issues import grouptype
from sentry.issues.action_log import SYSTEM_ACTOR, ActionSource, action_context_scope
from sentry.models.activity import Activity
from sentry.models.group import Group, GroupStatus
from sentry.models.grouphistory import GroupHistoryStatus, record_group_history
from sentry.models.groupopenperiod import update_group_open_period
from sentry.models.options.project_option import ProjectOption
from sentry.models.project import Project
from sentry.signals import issue_resolved
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import issues_tasks
from sentry.types.activity import ActivityType

TEN_MINUTES = 10 * 60
# Leave time to finish the current issue and queue the next batch before the 90s deadline.
WORK_BUDGET_SECONDS = 60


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

    filter_conditions: dict[str, Any] = {
        "project": project,
        "last_seen__lte": cutoff_dt,
        "status": GroupStatus.UNRESOLVED,
    }

    enabled_auto_resolve_types = [
        group_type.type_id
        for group_type in grouptype.registry.all()
        if group_type.enable_auto_resolve
    ]
    filter_conditions["type__in"] = enabled_auto_resolve_types

    recently_reopened = Exists(
        Activity.objects.get_recent_unresolved_activities(project.id, cutoff_dt).filter(
            group_id=OuterRef("id")
        )
    )
    queryset = list(
        Group.objects.filter(**filter_conditions).exclude(recently_reopened)[:chunk_size]
    )

    might_have_more = len(queryset) == chunk_size
    made_progress = False

    for group in queryset:
        if monotonic() >= deadline:
            might_have_more = True
            break

        resolution_time = django_timezone.now()
        # Recheck this issue's Activity in the UPDATE: it may have been reopened
        # after candidate selection. Status and Activity writes are not atomic,
        # so a reopening whose Activity is not yet committed can still race.
        happened = (
            Group.objects.filter(id=group.id, **filter_conditions)
            .exclude(recently_reopened)
            .update(status=GroupStatus.RESOLVED, resolved_at=resolution_time, substatus=None)
        )
        if not happened:
            continue

        made_progress = True
        group.status = GroupStatus.RESOLVED
        group.resolved_at = resolution_time
        group.substatus = None

        with action_context_scope(ActionSource.SYSTEM, SYSTEM_ACTOR):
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

        kick_off_status_syncs.apply_async(
            kwargs={"project_id": group.project_id, "group_id": group.id}
        )

        analytics.record(
            IssueAutoResolvedEvent(
                project_id=project.id,
                organization_id=project.organization_id,
                group_id=group.id,
                issue_type=group.issue_type.slug,
                issue_category=group.issue_category.name.lower(),
            )
        )
        # auto-resolve is a kind of resolve and this signal makes
        # sure all things that need to happen after resolve are triggered
        # examples are analytics and webhooks
        issue_resolved.send_robust(
            organization_id=project.organization_id,
            user=None,
            group=group,
            project=project,
            resolution_type="autoresolve",
            commit_id=None,
            sender="auto_resolve_issues",
        )

    # If setup used the entire budget, let the scheduler retry instead of chaining the same page.
    if made_progress and might_have_more:
        auto_resolve_project_issues.apply_async(
            args=[project_id],
            kwargs={"cutoff": int(cutoff_dt.strftime("%s")), "chunk_size": chunk_size},
            expires=TEN_MINUTES,
            headers={"sentry-propagate-traces": False},
        )
