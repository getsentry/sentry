from datetime import UTC
from typing import Any

from django.db import router, transaction

from sentry.models.environment import Environment
from sentry.models.group import Group
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.grouprelease import GroupRelease
from sentry.models.release import Release
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.tasks.unmerge import get_group_event_fields
from sentry.taskworker.namespaces import issues_merge_tasks
from sentry.utils.snuba import parse_snuba_datetime, raw_query


@instrumented_task(
    name="sentry.tasks.refresh_unmerge_source",
    namespace=issues_merge_tasks,
    processing_deadline_duration=300,
    silo_mode=SiloMode.CELL,
)
def refresh_unmerge_source(project_id: int, source_id: int) -> None:
    source = Group.objects.select_related("project").get_or_none(
        project_id=project_id, id=source_id
    )
    if source is None:
        return
    org_id = source.project.organization_id
    # A group can span more releases than fit in one result page.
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
    latest = source.get_latest_event() if rows else None
    fields = {}
    if latest is not None and latest.data:
        fields = get_group_event_fields(latest)
        fields["data"] = {**(source.data or {}), **fields["data"], "title": latest.title}
    with transaction.atomic(using=router.db_for_write(Group)):
        seen_environments: set[int] = set()
        seen_releases: list[int] = []
        first_release_id = None
        for row in rows:
            name = Environment.get_name_or_default(row["environment"])
            env_id = environments.get(name)
            release_id = releases.get(row["release"])
            if env_id is not None and env_id not in seen_environments:
                GroupEnvironment.objects.update_or_create(
                    group_id=source_id,
                    environment_id=env_id,
                    defaults={"first_seen": row["first_seen"], "first_release_id": release_id},
                )
                seen_environments.add(env_id)
            if release_id is not None:
                first_release_id = first_release_id or release_id
                release, _ = GroupRelease.objects.update_or_create(
                    project_id=project_id,
                    group_id=source_id,
                    environment=name,
                    release_id=release_id,
                    defaults={"first_seen": row["first_seen"], "last_seen": row["last_seen"]},
                )
                seen_releases.append(release.id)
        GroupEnvironment.objects.filter(group_id=source_id).exclude(
            environment_id__in=seen_environments
        ).delete()
        GroupRelease.objects.filter(project_id=project_id, group_id=source_id).exclude(
            id__in=seen_releases
        ).delete()
        fields.update(
            times_seen=sum(row["times_seen"] for row in rows), first_release_id=first_release_id
        )
        if rows:
            fields.update(
                first_seen=rows[0]["first_seen"], last_seen=max(row["last_seen"] for row in rows)
            )
        source.update(**fields)
