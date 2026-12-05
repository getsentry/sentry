from collections import defaultdict
from collections.abc import Sequence
from typing import cast

import orjson
from django.db import router, transaction
from django.db.models import Q
from django.db.models.functions import Coalesce
from sentry_relay.exceptions import RelayError
from sentry_relay.processing import compare_version as compare_version_relay
from sentry_relay.processing import parse_release

from sentry import features
from sentry.models.activity import Activity
from sentry.models.groupresolution import GroupResolution
from sentry.models.project import Project
from sentry.models.release import (
    Release,
    ReleaseStatus,
    follows_semver_versioning_scheme,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import issues_tasks
from sentry.types.activity import ActivityType


def _version_raw(version: str) -> str:
    return cast(str, parse_release(version, json_loads=orjson.loads).get("version_raw"))


def _is_stale_successor(candidate: Release, anchor: Release, project: Project) -> bool:
    """
    Return True if `candidate` must not count as the release after `anchor`.

    Releases created from ingested events/sessions for old client versions
    arrive with a recent ``date_added`` but a version far below the versions
    the project is actually shipping. Resolving "in next release" into such a
    release (see getsentry/sentry#133357) marks the issue resolved in an old
    release, so later events from newer releases never regress it.

    Only applies to projects following semver; anything else (non-semver
    versions, unparseable versions) keeps the existing date-based behavior.
    """
    if not follows_semver_versioning_scheme(
        org_id=project.organization_id,
        project_id=project.id,
        release_version=candidate.version,
    ):
        return False
    try:
        return (
            compare_version_relay(
                _version_raw(candidate.version), _version_raw(anchor.version)
            )
            < 0
        )
    except RelayError:
        return False


def _get_next_release(project: Project, anchor: Release) -> Release | None:
    """
    First release after `anchor` in finalized order that is not a stale
    backfill (see `_is_stale_successor`).
    """
    candidate = anchor
    while True:
        try:
            candidate = Release.objects.get_next_release(
                project, candidate, use_finalized_order=True
            )
        except Release.DoesNotExist:
            return None
        if not _is_stale_successor(candidate, anchor, project):
            return candidate


@instrumented_task(
    name="sentry.tasks.clear_expired_resolutions",
    namespace=issues_tasks,
    processing_deadline_duration=15,
    silo_mode=SiloMode.CELL,
)
def clear_expired_resolutions(release_id: int) -> None:
    """
    This should be fired when ``release_id`` is created or its dates change, and will indicate to
    the system that any pending resolutions older than the given release can now
    be safely transitioned to resolved.

    This is currently only used for ``in_next_release`` resolution.
    """
    try:
        release = Release.objects.get(id=release_id)
    except Release.DoesNotExist:
        return

    if features.has("organizations:release-resolution-finalized-order", release.organization):
        _clear_finalized_resolutions(release)
        return

    # The legacy path assigns the triggering release directly. The finalized
    # path can also reevaluate an archived anchor, so it filters successors instead.
    if release.status not in (ReleaseStatus.OPEN, None):
        return

    resolution_list = list(
        GroupResolution.objects.filter(
            Q(type=GroupResolution.Type.in_next_release) | Q(type__isnull=True),
            release__projects__in=[p.id for p in release.projects.all()],
            release__date_added__lt=release.date_added,
            status=GroupResolution.Status.pending,
        )
        .exclude(release=release)
        .select_related("release", "group__project")
    )

    if not resolution_list:
        return

    # A release created from ingested data for an old client version must not
    # count as "the next release" (getsentry/sentry#133357). Its version can
    # be far below the anchor's even though its date_added is recent.
    eligible_resolutions = [
        resolution
        for resolution in resolution_list
        if not _is_stale_successor(
            release, resolution.release, resolution.group.project
        )
    ]

    if not eligible_resolutions:
        return

    GroupResolution.objects.filter(id__in=[r.id for r in eligible_resolutions]).update(
        release=release,
        type=GroupResolution.Type.in_release,
        status=GroupResolution.Status.resolved,
    )

    _update_resolution_activities(eligible_resolutions, release)


def _clear_finalized_resolutions(release: Release) -> None:
    release_order = release.date_released or release.date_added
    # A date edit can make this release a successor, or move an existing
    # resolution's anchor before a release that was already registered.
    pending = (
        GroupResolution.objects.filter(
            Q(type=GroupResolution.Type.in_next_release) | Q(type__isnull=True),
            status=GroupResolution.Status.pending,
            group__project_id__in=release.projects.values("id"),
            release__organization_id=release.organization_id,
        )
        .alias(resolution_release_order=Coalesce("release__date_released", "release__date_added"))
        .filter(
            Q(release=release)
            | Q(resolution_release_order__lt=release_order)
            | Q(resolution_release_order=release_order, release_id__lt=release.id)
        )
        .select_related("release", "group__project")
        .order_by("id")
    )
    next_releases: dict[tuple[int, int], Release | None] = {}
    resolutions_by_release: dict[Release, list[GroupResolution]] = defaultdict(list)
    with transaction.atomic(using=router.db_for_write(GroupResolution)):
        # Lock before choosing successors so concurrent tasks cannot overwrite
        # each other's assignments or a new manual resolution.
        for resolution in pending.select_for_update(of=("self",)):
            project = resolution.group.project
            key = (project.id, resolution.release_id)
            if key not in next_releases:
                next_releases[key] = _get_next_release(project, resolution.release)
            next_release = next_releases[key]
            if next_release is not None:
                resolutions_by_release[next_release].append(resolution)

        for next_release, resolutions in resolutions_by_release.items():
            GroupResolution.objects.filter(id__in=[r.id for r in resolutions]).update(
                release=next_release,
                type=GroupResolution.Type.in_release,
                status=GroupResolution.Status.resolved,
            )
            _update_resolution_activities(resolutions, next_release)


def _update_resolution_activities(resolutions: Sequence[GroupResolution], release: Release) -> None:
    for resolution in resolutions:
        try:
            activity = Activity.objects.filter(
                group=resolution.group_id,
                type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
                ident=resolution.id,
            ).order_by("-datetime")[0]
        except IndexError:
            continue

        # TODO: Do we need to write a `GroupHistory` row here?
        activity.update(data={**(activity.data or {}), "version": release.version})
