import logging
import time
from collections import defaultdict
from collections.abc import Sequence

from django.conf import settings
from django.db import IntegrityError
from taskbroker_client.retry import Retry

from sentry.conf.types.sentry_config import SentryMode
from sentry.locks import locks
from sentry.models.organizationmember import OrganizationMember
from sentry.models.organizationmemberteam import OrganizationMemberTeam
from sentry.models.team import Team, TeamStatus
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import auth_tasks
from sentry.users.services.user.model import RpcUser, UserUpdateArgs
from sentry.users.services.user.service import user_service
from sentry.utils.iterators import chunked
from sentry.utils.locking.lock import Lock

logger = logging.getLogger(__name__)
audit_logger = logging.getLogger("sentry.audit.user")

SUPERUSER_WRITE_PERMISSION = "superuser.write"
FULL_SYNC_ACTOR = "scim:full-sync"
USER_FETCH_BATCH_SIZE = 100
FULL_SYNC_DEADLINE_SECONDS = 20 * 60


def _resolve_privilege_attrs(team_slug: str, member_team_slugs: set[str]) -> dict[str, bool]:
    """Map a privileged team slug to the user attrs implied by the user's current teams."""
    if team_slug == settings.SENTRY_SCIM_STAFF_TEAM_SLUG:
        return {"is_staff": team_slug in member_team_slugs}
    superuser_slugs = {
        settings.SENTRY_SCIM_SUPERUSER_READ_TEAM_SLUG,
        settings.SENTRY_SCIM_SUPERUSER_WRITE_TEAM_SLUG,
    }
    if team_slug in superuser_slugs:
        return {"is_superuser": bool(superuser_slugs & member_team_slugs)}
    return {}


def _get_member_team_slugs(organization_id: int, user_ids: Sequence[int]) -> dict[int, set[str]]:
    """Return the active team slugs each user currently belongs to in the organization."""
    member_team_slugs: dict[int, set[str]] = defaultdict(set)
    for user_id, team_slug in OrganizationMemberTeam.objects.filter(
        organizationmember__organization_id=organization_id,
        organizationmember__user_id__in=user_ids,
        team__status=TeamStatus.ACTIVE,
    ).values_list("organizationmember__user_id", "team__slug"):
        if user_id is not None:
            member_team_slugs[user_id].add(team_slug)
    return member_team_slugs


def _privilege_lock(organization_id: int, duration: int = 600) -> Lock:
    return locks.get(
        f"scim:privilege-sync:{organization_id}", duration=duration, name="scim_privilege_sync"
    )


def _slug_to_permission() -> dict[str, str]:
    """Build a reverse map from team slug to permission string."""
    return {slug: perm for perm, slug in settings.SENTRY_SCIM_PERMISSION_TEAM_SLUGS.items()}


def _resolve_managed_permission(team_slug: str) -> str | None:
    """Return the UserPermission string managed by this team slug, if any."""
    if team_slug == settings.SENTRY_SCIM_SUPERUSER_WRITE_TEAM_SLUG:
        return SUPERUSER_WRITE_PERMISSION
    return _slug_to_permission().get(team_slug)


def _privileged_slugs() -> set[str]:
    slugs = (
        settings.SENTRY_SCIM_STAFF_TEAM_SLUG,
        settings.SENTRY_SCIM_SUPERUSER_READ_TEAM_SLUG,
        settings.SENTRY_SCIM_SUPERUSER_WRITE_TEAM_SLUG,
        *settings.SENTRY_SCIM_PERMISSION_TEAM_SLUGS.values(),
    )
    return {slug for slug in slugs if slug}


def _is_privileged_slug(team_slug: str) -> bool:
    return team_slug in _privileged_slugs()


def _audit_permission_change(
    user_id: int,
    permission: str | None,
    *,
    grant: bool,
    actor: str = "scim",
    actor_id: int | None = None,
) -> None:
    audit_logger.info(
        "user.add-permission" if grant else "user.delete-permission",
        extra={
            "actor": actor,
            "actor_id": actor_id,
            "user_id": user_id,
            "permission_name": permission,
        },
    )


def update_privilege(
    user_id: int,
    attrs: dict[str, bool],
    *,
    grant: bool,
    managed_permission: str | None,
) -> None:
    """
    Update a single user's privilege flags and optionally manage a UserPermission.

    For grants with a permission: adds permission first, rolls back on failure.
    For revokes with a permission: removes permission first (fail-secure).
    """
    permission_added = False

    if managed_permission:
        if grant:
            permission_added = user_service.add_permission(
                user_id=user_id, permission=managed_permission
            )
        else:
            removed = user_service.remove_permission(user_id=user_id, permission=managed_permission)
            if removed:
                _audit_permission_change(user_id, managed_permission, grant=False)

    if not attrs:
        if permission_added:
            _audit_permission_change(user_id, managed_permission, grant=True)
        return

    try:
        user_service.update_user(user_id=user_id, attrs=attrs)
    except IntegrityError:
        logger.warning(
            "scim.privilege.update_failed_user_deleted",
            extra={"user_id": user_id},
        )
        if permission_added:
            user_service.remove_permission(user_id=user_id, permission=managed_permission)
        return
    except Exception:
        if permission_added:
            user_service.remove_permission(user_id=user_id, permission=managed_permission)
        raise

    if permission_added:
        _audit_permission_change(user_id, managed_permission, grant=True)


@instrumented_task(
    name="sentry.tasks.scim.privilege_sync.sync_scim_team_privileges",
    namespace=auth_tasks,
    retry=Retry(times=3, on=(Exception,)),
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=600,  # 10 minutes
)
def sync_scim_team_privileges(
    team_slug: str,
    organization_id: int,
    user_ids_to_grant: list[int],
    user_ids_to_revoke: list[int],
) -> None:
    if settings.SENTRY_MODE != SentryMode.SAAS or organization_id != settings.SUPERUSER_ORG_ID:
        return

    if not _is_privileged_slug(team_slug):
        return

    user_ids = sorted(set(user_ids_to_grant) | set(user_ids_to_revoke))
    if not user_ids:
        return

    managed_permission = _resolve_managed_permission(team_slug)

    # A single Okta group push sends several PATCH requests, each dispatching its own
    # task. Apply the current team membership under a lock instead of the per-request
    # grant/revoke lists, so the outcome doesn't depend on the order the tasks run in.
    with _privilege_lock(organization_id).blocking_acquire(initial_delay=0.1, timeout=300):
        member_team_slugs = _get_member_team_slugs(organization_id, user_ids)
        for user_id in user_ids:
            is_member = team_slug in member_team_slugs[user_id]
            attrs = _resolve_privilege_attrs(team_slug, member_team_slugs[user_id])
            try:
                update_privilege(
                    user_id, attrs, grant=is_member, managed_permission=managed_permission
                )
            except Exception:
                logger.exception(
                    "scim.task.privilege_grant_failed"
                    if is_member
                    else "scim.task.privilege_revocation_failed",
                    extra={
                        "organization_id": organization_id,
                        "team_slug": team_slug,
                        "user_id": user_id,
                    },
                )
                raise
            logger.info(
                "scim.privilege.granted" if is_member else "scim.privilege.revoked",
                extra={"user_id": user_id, "team_slug": team_slug},
            )


def _existing_privileged_slugs(organization_id: int) -> set[str]:
    """
    Privileged slugs whose team exists and is active in the organization. A missing team
    must not read as "no members", or a renamed or deleted team would revoke the
    privilege from everyone.
    """
    return set(
        Team.objects.filter(
            organization_id=organization_id,
            slug__in=_privileged_slugs(),
            status=TeamStatus.ACTIVE,
        ).values_list("slug", flat=True)
    )


def _desired_privileges(
    synced_slugs: set[str], member_team_slugs: set[str]
) -> tuple[UserUpdateArgs, dict[str, bool]]:
    """Return the user attrs and managed permissions implied by the user's teams."""
    attrs: UserUpdateArgs = {}
    if settings.SENTRY_SCIM_STAFF_TEAM_SLUG in synced_slugs:
        attrs["is_staff"] = settings.SENTRY_SCIM_STAFF_TEAM_SLUG in member_team_slugs
    superuser_slugs = synced_slugs & {
        settings.SENTRY_SCIM_SUPERUSER_READ_TEAM_SLUG,
        settings.SENTRY_SCIM_SUPERUSER_WRITE_TEAM_SLUG,
    }
    if superuser_slugs:
        attrs["is_superuser"] = bool(superuser_slugs & member_team_slugs)

    permissions: dict[str, bool] = {}
    for slug in synced_slugs:
        permission = _resolve_managed_permission(slug)
        if permission:
            permissions[permission] = slug in member_team_slugs
    return attrs, permissions


def _apply_full_sync(
    user: RpcUser,
    attrs: UserUpdateArgs,
    permissions: dict[str, bool],
    *,
    actor_id: int | None,
) -> bool:
    """
    Bring one user to the desired privileges. Revocations run first and grants last, so
    a failure partway never leaves the user with more access than their teams allow.
    Returns whether anything changed.
    """
    to_revoke = sorted(p for p, want in permissions.items() if not want and p in user.permissions)
    to_grant = sorted(p for p, want in permissions.items() if want and p not in user.permissions)
    attrs_to_update: UserUpdateArgs = {}
    if "is_staff" in attrs and attrs["is_staff"] != user.is_staff:
        attrs_to_update["is_staff"] = attrs["is_staff"]
    if "is_superuser" in attrs and attrs["is_superuser"] != user.is_superuser:
        attrs_to_update["is_superuser"] = attrs["is_superuser"]

    for permission in to_revoke:
        if user_service.remove_permission(user_id=user.id, permission=permission):
            _audit_permission_change(
                user.id, permission, grant=False, actor=FULL_SYNC_ACTOR, actor_id=actor_id
            )

    if attrs_to_update:
        user_service.update_user(user_id=user.id, attrs=attrs_to_update)
        audit_logger.info(
            "user.edit",
            extra={
                "actor": FULL_SYNC_ACTOR,
                "actor_id": actor_id,
                "user_id": user.id,
                "form_data": attrs_to_update,
            },
        )

    for permission in to_grant:
        if user_service.add_permission(user_id=user.id, permission=permission):
            _audit_permission_change(
                user.id, permission, grant=True, actor=FULL_SYNC_ACTOR, actor_id=actor_id
            )

    return bool(to_revoke or to_grant or attrs_to_update)


@instrumented_task(
    name="sentry.tasks.scim.privilege_sync.full_sync_scim_team_privileges",
    namespace=auth_tasks,
    silo_mode=SiloMode.CELL,
    # Covers up to 10 minutes waiting for the lock plus the sync itself.
    processing_deadline_duration=FULL_SYNC_DEADLINE_SECONDS,
)
def full_sync_scim_team_privileges(organization_id: int, actor_id: int | None = None) -> None:
    """
    Sync every member of the superuser organization to the privileges their snty-*
    teams grant. Users outside the organization are not changed.
    """
    if settings.SENTRY_MODE != SentryMode.SAAS or organization_id != settings.SUPERUSER_ORG_ID:
        return

    # The lock must outlive the task, or a per-request sync could take it mid-run.
    lock = _privilege_lock(organization_id, duration=FULL_SYNC_DEADLINE_SECONDS)
    with lock.blocking_acquire(initial_delay=0.1, timeout=600):
        started_at = time.monotonic()
        synced_slugs = _existing_privileged_slugs(organization_id)
        if not synced_slugs:
            logger.warning(
                "scim.privilege.full_sync.no_privileged_teams",
                extra={"organization_id": organization_id, "actor_id": actor_id},
            )
            return

        user_ids = sorted(
            user_id
            for user_id in OrganizationMember.objects.filter(
                organization_id=organization_id, user_id__isnull=False
            ).values_list("user_id", flat=True)
            if user_id is not None
        )
        changed_user_ids: list[int] = []
        failed_user_ids: list[int] = []
        for batch in chunked(user_ids, USER_FETCH_BATCH_SIZE):
            # Read uncached users so the diff starts from the stored values.
            for user in user_service.get_many(filter={"user_ids": batch}):
                # Read teams after the user, so a membership removed since the batch
                # started can't be applied from an older read.
                team_slugs = _get_member_team_slugs(organization_id, [user.id])[user.id]
                attrs, permissions = _desired_privileges(synced_slugs, team_slugs)
                try:
                    if _apply_full_sync(user, attrs, permissions, actor_id=actor_id):
                        changed_user_ids.append(user.id)
                except Exception:
                    logger.exception(
                        "scim.privilege.full_sync.user_failed",
                        extra={"organization_id": organization_id, "user_id": user.id},
                    )
                    failed_user_ids.append(user.id)
        duration_seconds = time.monotonic() - started_at

    logger.info(
        "scim.privilege.full_sync.completed",
        extra={
            "organization_id": organization_id,
            "actor_id": actor_id,
            "synced_team_slugs": sorted(synced_slugs),
            "member_count": len(user_ids),
            "changed_user_ids": changed_user_ids,
            "failed_user_ids": failed_user_ids,
            "duration_seconds": duration_seconds,
        },
    )
