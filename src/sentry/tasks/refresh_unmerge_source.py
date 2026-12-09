import logging
from datetime import UTC, timedelta
from functools import partial
from time import monotonic
from typing import Any

from django.db import router, transaction
from django.db.models.functions import Now

from sentry.db.models.fields.bounded import BoundedPositiveIntegerField
from sentry.issues.merge_logging import log_operation
from sentry.issues.models.issuemergeoperation import (
    IssueUnmergeOperation,
    OperationStatus,
)
from sentry.killswitches import killswitch_matches_context
from sentry.models.environment import Environment
from sentry.models.group import Group
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.grouprelease import GroupRelease
from sentry.models.release import Release
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.tasks.unmerge import get_group_event_fields
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.utils.cache import cache
from sentry.utils.snuba import parse_snuba_datetime, raw_query


@instrumented_task(
    name="sentry.tasks.refresh_unmerge_source_group_records",
    namespace=issues_merge_tasks,
    processing_deadline_duration=300,
    silo_mode=SiloMode.CELL,
)
def refresh_unmerge_source_group_records(project_id: int, operation_id: int) -> None:
    """Rebuild the source issue's summary, environment records, and release records after an unmerge.

    The legacy worker updates the source as it scans all its events. The resumable worker
    only reads events being moved. Run this refresh after Snuba confirms the move, when
    querying the source returns the events that stayed behind.
    """
    operation = IssueUnmergeOperation.objects.get_or_none(id=operation_id, project_id=project_id)
    if operation is None:
        return
    if killswitch_matches_context("unmerge.killswitch-projects", {"project_id": project_id}):
        log_operation(
            operation, "issue_unmerge.paused", stage="refresh_source", reason="project_killswitch"
        )
        return
    token = operation.claim(
        status=OperationStatus.REFRESHING_SOURCE, lease_duration=timedelta(minutes=10)
    )
    if token is None:
        return
    log_operation(operation, "issue_unmerge.worker_started", stage="refresh_source")
    started = monotonic()
    owned = IssueUnmergeOperation.objects.filter(
        id=operation.id,
        project_id=project_id,
        status=OperationStatus.REFRESHING_SOURCE,
        worker_token=token,
        lease_expires_at__gt=Now(),
    )
    source_id = operation.source_group_id
    source_group = Group.objects.select_related("project").get_or_none(
        project_id=project_id, id=source_id
    )
    if source_group is None:
        if owned.update(
            status=OperationStatus.NEEDS_ATTENTION,
            worker_token=None,
            lease_expires_at=None,
            date_updated=Now(),
        ):
            log_operation(
                operation,
                "issue_unmerge.needs_attention",
                level=logging.WARNING,
                reason="refresh_source_missing",
            )
        return
    org_id = source_group.project.organization_id
    db = router.db_for_write(Group)
    # One source query covers every unmerge whose historical move was already
    # confirmed when the query began. Later confirmations need a fresh query.
    refreshes = IssueUnmergeOperation.objects.using(db).filter(
        project_id=project_id, source_group_id=source_id, status=OperationStatus.REFRESHING_SOURCE
    )
    covered_ids = list(refreshes.values_list("id", flat=True))

    # Only remove links that already existed when we started reading Snuba. Ingestion
    # can create a link while the query runs, before its event appears in the results.
    source_environments = GroupEnvironment.objects.filter(group_id=source_id)
    source_releases = GroupRelease.objects.filter(project_id=project_id, group_id=source_id)
    environment_links_to_remove = set(source_environments.values_list("id", flat=True))
    release_links_to_remove = {
        link_id: (release_id, environment)
        for link_id, release_id, environment in source_releases.values_list(
            "id", "release_id", "environment"
        )
    }

    # Snuba returns a count and first/last seen for each environment and release pair.
    # Fetch every page before deciding which pairs no longer exist on the source.
    rows: list[dict[str, Any]] = []
    page_size = 1000
    while True:
        page = raw_query(
            filter_keys={"project_id": [project_id], "group_id": [source_id]},
            groupby=["environment", "release"],
            orderby=["environment", "release"],
            aggregations=[
                ["count", None, "times_seen"],
                ["min", "timestamp", "first_seen"],
                ["max", "timestamp", "last_seen"],
            ],
            offset=len(rows),
            limit=page_size,
            referrer="unmerge",
            tenant_ids={"organization_id": org_id},
        )["data"]
        rows.extend(page)
        if len(page) < page_size:
            break
    for row in rows:
        row["first_seen"] = parse_snuba_datetime(row["first_seen"]).replace(tzinfo=UTC)
        row["last_seen"] = parse_snuba_datetime(row["last_seen"]).replace(tzinfo=UTC)
    rows.sort(key=lambda row: row["first_seen"])

    # Snuba returns environment names and release versions. GroupEnvironment uses environment
    # IDs, and both GroupEnvironment and GroupRelease refer to releases by ID.
    releases = dict(
        Release.objects.filter(
            organization_id=org_id,
            version__in={row["release"] for row in rows if row["release"]},
        ).values_list("version", "id")
    )
    environments = dict(
        Environment.objects.filter(
            organization_id=org_id,
            name__in={Environment.get_name_or_default(row["environment"]) for row in rows},
        ).values_list("name", "id")
    )

    # Only the newest remaining event supplies the issue's title, message and culprit.
    latest_event = source_group.get_latest_event() if rows else None
    fields = {}
    if latest_event is not None and latest_event.data:
        fields = get_group_event_fields(latest_event)
        fields["data"] = {
            **(source_group.data or {}),
            **fields["data"],
            "title": latest_event.title,
        }

    # Keep the environment and release records that still have events. Remove the others
    # after all remaining pairs have been accounted for.
    with transaction.atomic(using=db):
        # A newer refresh may already have written a summary covering this operation.
        # Serialize the writes on the source, then check the worker still owns its row.
        Group.objects.select_for_update().filter(project_id=project_id, id=source_id).exists()
        if not owned.select_for_update().exists():
            return
        covered_refreshes = refreshes.filter(id__in=covered_ids)
        covered = list(covered_refreshes.select_for_update())
        covered_refreshes.update(
            status=OperationStatus.COMPLETE,
            retries_without_progress=0,
            worker_token=None,
            lease_expires_at=None,
            date_updated=Now(),
        )
        seen_environments: set[int] = set()
        first_release_id = None
        for row in rows:
            env_name = Environment.get_name_or_default(row["environment"])
            env_id = environments.get(env_name)
            release_id = releases.get(row["release"])
            if env_id is not None and env_id not in seen_environments:
                link, _ = GroupEnvironment.objects.update_or_create(
                    group_id=source_id,
                    environment_id=env_id,
                    defaults={"first_seen": row["first_seen"], "first_release_id": release_id},
                )
                seen_environments.add(env_id)
                environment_links_to_remove.discard(link.id)
            if release_id is not None:
                first_release_id = first_release_id or release_id
                release, _ = GroupRelease.objects.update_or_create(
                    project_id=project_id,
                    group_id=source_id,
                    environment=env_name,
                    release_id=release_id,
                    defaults={"first_seen": row["first_seen"], "last_seen": row["last_seen"]},
                )
                release_links_to_remove.pop(release.id, None)
        source_environments.filter(id__in=environment_links_to_remove).delete()
        if release_links_to_remove:
            source_releases.filter(id__in=release_links_to_remove).delete()
            cache_keys = [
                GroupRelease.get_cache_key(source_id, release_id, environment)
                for release_id, environment in release_links_to_remove.values()
            ]
            transaction.on_commit(partial(cache.delete_many, cache_keys), using=db)

        # Combine the per-pair counts and dates into the summary on the source issue.
        fields.update(
            times_seen=min(
                sum(row["times_seen"] for row in rows), BoundedPositiveIntegerField.MAX_VALUE
            ),
            first_release_id=first_release_id,
        )
        if rows:
            fields.update(
                first_seen=rows[0]["first_seen"], last_seen=max(row["last_seen"] for row in rows)
            )
        if not source_group.update(**fields):
            # The source disappeared during the read. Roll back its related records and
            # the completion marker; the next attempt will find the missing source.
            raise Group.DoesNotExist(source_id)
    for finished in covered:
        log_operation(
            finished,
            "issue_unmerge.complete",
            duration_ms=round((monotonic() - started) * 1000),
            environment_release_pairs=len(rows),
            refresh_operation_id=operation.id,
        )
