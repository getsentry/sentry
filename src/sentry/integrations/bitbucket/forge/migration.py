"""Moving Bitbucket workspaces from the Connect app to the Forge app.

A workspace that installs the Forge app gets a Forge integration keyed by its workspace
UUID. Its Connect integration is keyed by the Connect clientKey and records the same
UUID in its metadata, which is how the two are matched.

Each organization moves on its own. Its link to the Connect integration is pointed at
the Forge integration in place, so it keeps its ID and config, then the organization's
repositories, code mappings, external actors and external issues are moved in its cell,
and the repository webhooks the Connect app created for it are deleted. Once no
organization is linked to the Connect integration, the Connect app is uninstalled from
the workspace.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from enum import StrEnum
from typing import Any
from urllib.parse import quote

from django.db import IntegrityError, router, transaction
from django.db.models import Exists
from django.utils import timezone

from sentry import options
from sentry.constants import ObjectStatus
from sentry.hybridcloud.models.outbox import outbox_context
from sentry.integrations.bitbucket.client import BitbucketApiClient, BitbucketConnectAuth
from sentry.integrations.bitbucket.forge.invocation import braced_uuid
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.repository import repository_service
from sentry.integrations.services.repository.model import RepointIntegrationOp
from sentry.integrations.types import IntegrationProviderSlug
from sentry.shared_integrations.exceptions import ApiError
from sentry.utils import metrics

logger = logging.getLogger(__name__)

PROVIDER = IntegrationProviderSlug.BITBUCKET.value
# Set on an organization's link while its cell data still points at the Connect
# integration it moved from. Holds that integration's ID.
MOVED_FROM_INTEGRATION_KEY = "forge_moved_from_integration_id"
LINKED_STATUSES = (ObjectStatus.ACTIVE, ObjectStatus.DISABLED)
REPOSITORY_PROVIDER = f"integrations:{PROVIDER}"
# Set in a Forge integration's debug data: Connect integrations of the workspace that
# no organization uses anymore, whose app is being uninstalled.
CONNECT_TO_RETIRE_KEY = "connect_integrations_to_retire"
DELETING_STATUSES = (ObjectStatus.PENDING_DELETION, ObjectStatus.DELETION_IN_PROGRESS)


class MoveOutcome(StrEnum):
    MOVED = "moved"
    PAUSED = "paused"
    ALREADY_MOVED = "already_moved"
    MISSING = "missing"
    CONFLICT = "conflict"
    # Bitbucket doesn't accept the Connect integration's credentials for the workspace.
    UNVERIFIED = "unverified"


def is_linked_through_forge(workspace_uuid: object, organization_id: int) -> bool:
    """Whether the organization already has the workspace through the Forge app.

    Such an organization must not link the workspace through Connect as well, which
    would move it back. This holds after the Forge app is uninstalled too: the
    organization's link stays until it's removed.
    """
    external_id = braced_uuid(workspace_uuid)
    if external_id is None:
        return False
    integration = integration_service.get_integration(provider=PROVIDER, external_id=external_id)
    if integration is None:
        return False
    org_integration = integration_service.get_organization_integration(
        integration_id=integration.id, organization_id=organization_id
    )
    return org_integration is not None and org_integration.status in LINKED_STATUSES


def _was_connect_integration_of(integration: Integration, workspace_uuid: str) -> bool:
    """Like `_is_connect_integration_of`, but also for an integration being deleted."""
    return (
        integration.provider == PROVIDER
        and integration.external_id != workspace_uuid
        and integration.metadata.get("forge") is None
        and braced_uuid(integration.metadata.get("uuid")) == workspace_uuid
    )


def _is_connect_integration_of(integration: Integration, workspace_uuid: str) -> bool:
    return integration.status not in DELETING_STATUSES and _was_connect_integration_of(
        integration, workspace_uuid
    )


def find_connect_org_integrations(forge_integration: Integration) -> list[OrganizationIntegration]:
    """The organization links of the workspace's Connect integrations.

    Integration metadata is encrypted, so the workspace UUID can't be searched for.
    A Connect integration is named after the workspace's slug at install time, which
    narrows it down, and the UUID in its metadata confirms it. A workspace renamed
    since then isn't found here; its organizations move when linked from the Forge
    app's settings page instead.
    """
    workspace_uuid = forge_integration.external_id
    connect_ids = [
        integration.id
        for integration in Integration.objects.filter(
            provider=PROVIDER, name=forge_integration.name
        )
        if _is_connect_integration_of(integration, workspace_uuid)
    ]
    if not connect_ids:
        return []
    return list(
        OrganizationIntegration.objects.filter(
            integration_id__in=connect_ids, status__in=LINKED_STATUSES
        ).order_by("id")
    )


def find_connect_org_integration_for_organization(
    forge_integration: Integration, organization_id: int
) -> OrganizationIntegration | None:
    """The organization's link to a Connect integration of the same workspace."""
    org_integrations = (
        OrganizationIntegration.objects.filter(
            organization_id=organization_id,
            integration__provider=PROVIDER,
            status__in=LINKED_STATUSES,
        )
        .exclude(integration_id=forge_integration.id)
        .select_related("integration")
        .order_by("id")
    )
    for org_integration in org_integrations:
        if _is_connect_integration_of(org_integration.integration, forge_integration.external_id):
            return org_integration
    return None


def is_migration_enabled() -> bool:
    return options.get("bitbucket.forge.connect-migration.enabled")


def update_debug_data(
    integration_id: int, change: Callable[[dict[str, Any]], dict[str, Any]]
) -> bool:
    """Applies `change` to an integration's debug data, only if nothing changed it since
    it was read. Returns whether it was saved."""
    for _attempt in range(3):
        integration = Integration.objects.get_or_none(id=integration_id)
        if integration is None:
            return False
        current = integration.debug_data or {}
        if Integration.objects.filter(id=integration_id, debug_data=integration.debug_data).update(
            debug_data=change(dict(current))
        ):
            return True
    logger.warning(
        "bitbucket.forge.move.debug_data_contended", extra={"integration_id": integration_id}
    )
    return False


def find_unfinished_moves(forge_integration: Integration) -> list[int]:
    """Organization links that moved to the integration but whose cell data hasn't."""
    return list(
        OrganizationIntegration.objects.filter(
            integration_id=forge_integration.id, config__has_key=MOVED_FROM_INTEGRATION_KEY
        )
        .order_by("id")
        .values_list("id", flat=True)
    )


def connect_reaches_workspace(connect_integration: Integration, workspace_uuid: str) -> bool:
    """Whether Bitbucket accepts the Connect integration's credentials for the workspace.

    The workspace a Connect integration names comes from its install request, which
    older installs didn't check with Bitbucket. This is the check `installed.py` makes
    on new installs. Raises ApiError when Bitbucket fails.
    """
    if not connect_integration.metadata.get("shared_secret"):
        return False
    try:
        BitbucketApiClient(
            BitbucketConnectAuth.for_integration(connect_integration)
        ).get_workspace_hooks(workspace_uuid)
    except ApiError as e:
        if e.code is not None and 400 <= e.code < 500 and e.code != 429:
            logger.warning(
                "bitbucket.forge.move.connect_not_accepted",
                extra={"integration_id": connect_integration.id, "status_code": e.code},
            )
            return False
        raise
    return True


def move_org_integration_to_forge(
    org_integration_id: int, forge_integration_id: int, *, verify_connect: bool
) -> MoveOutcome:
    """Points an organization's Connect link at the Forge integration.

    The link keeps its ID and config, and records the Connect integration so its cell
    data can follow (`finish_move_to_forge`). Safe to run again.

    With `verify_connect`, the link only moves if Bitbucket accepts the Connect
    integration's credentials for the Forge integration's workspace. Moves Sentry starts
    on its own need it; a move the organization confirms from a Forge app link doesn't.
    """
    if not is_migration_enabled():
        return _record(MoveOutcome.PAUSED)
    org_integration = OrganizationIntegration.objects.get_or_none(id=org_integration_id)
    if org_integration is None:
        return _record(MoveOutcome.MISSING)
    if org_integration.integration_id == forge_integration_id:
        return _record(MoveOutcome.ALREADY_MOVED)
    # Linked twice, e.g. through two Connect installs of the same workspace. Nothing
    # is merged; it's left for someone to look at.
    if OrganizationIntegration.objects.filter(
        organization_id=org_integration.organization_id, integration_id=forge_integration_id
    ).exists():
        logger.warning(
            "bitbucket.forge.move.already_linked",
            extra={
                "org_integration_id": org_integration.id,
                "organization_id": org_integration.organization_id,
                "forge_integration_id": forge_integration_id,
            },
        )
        return _record(MoveOutcome.CONFLICT)
    if verify_connect:
        connect_integration = Integration.objects.get_or_none(id=org_integration.integration_id)
        forge_integration = Integration.objects.get_or_none(id=forge_integration_id)
        if connect_integration is None or forge_integration is None:
            return _record(MoveOutcome.MISSING)
        if not connect_reaches_workspace(connect_integration, forge_integration.external_id):
            return _record(MoveOutcome.UNVERIFIED)
    # Once the link moves, the organization's cell data must follow, so the cell has to
    # allow the move first. Repointing an integration to itself moves nothing and
    # reports whether it's allowed.
    if not repository_service.repoint_organization_integration_data(
        organization_id=org_integration.organization_id,
        old_integration_id=forge_integration_id,
        new_integration_id=forge_integration_id,
        op=RepointIntegrationOp.BITBUCKET_CONNECT_TO_FORGE.value,
    ).applied:
        return _record(MoveOutcome.PAUSED)

    connect_integration_id = org_integration.integration_id
    config = {**org_integration.config, MOVED_FROM_INTEGRATION_KEY: connect_integration_id}
    try:
        with outbox_context(
            transaction.atomic(using=router.db_for_write(OrganizationIntegration)), flush=False
        ):
            # Only if nothing changed the link since it was read.
            updated = OrganizationIntegration.objects.filter(
                id=org_integration.id,
                integration_id=connect_integration_id,
                config=org_integration.config,
                status__in=LINKED_STATUSES,
            ).update(
                integration_id=forge_integration_id, config=config, date_updated=timezone.now()
            )
            if updated:
                org_integration.refresh_from_db()
                for outbox in org_integration.outboxes_for_update():
                    outbox.save()
    except IntegrityError:
        # The organization was linked to the Forge integration in the meantime.
        return _record(MoveOutcome.CONFLICT)
    if not updated:
        return _record(MoveOutcome.CONFLICT)

    logger.info(
        "bitbucket.forge.move.moved",
        extra={
            "org_integration_id": org_integration.id,
            "organization_id": org_integration.organization_id,
            "connect_integration_id": connect_integration_id,
            "forge_integration_id": forge_integration_id,
        },
    )
    return _record(MoveOutcome.MOVED)


def finish_move_to_forge(org_integration_id: int) -> tuple[int, int] | None:
    """Moves the organization's cell data to the integration its link now points at.

    Returns the IDs of the Connect integration it moved from and of the integration it
    moved to, or None when there was no move to finish. Safe to run again: the cell update
    changes nothing the second time, and the link's marker is only cleared once it
    and the webhook deletion have succeeded. Raises ApiError when Bitbucket fails.
    """
    org_integration = OrganizationIntegration.objects.get_or_none(id=org_integration_id)
    if org_integration is None:
        return None
    connect_integration_id = org_integration.config.get(MOVED_FROM_INTEGRATION_KEY)
    # Runs while moves are paused too: the link has already moved, so the
    # organization's data has to follow.
    if not isinstance(connect_integration_id, int):
        return None
    # Gone if it was deleted since the link moved. The organization's data still follows.
    connect_integration = Integration.objects.get_or_none(id=connect_integration_id)
    if connect_integration is not None and not _was_connect_integration_of(
        connect_integration, org_integration.integration.external_id
    ):
        logger.warning(
            "bitbucket.forge.move.unexpected_marker",
            extra={
                "org_integration_id": org_integration.id,
                "organization_id": org_integration.organization_id,
                "connect_integration_id": connect_integration_id,
            },
        )
        metrics.incr("bitbucket.forge.move.unexpected_marker")
        return None

    result = repository_service.repoint_organization_integration_data(
        organization_id=org_integration.organization_id,
        old_integration_id=connect_integration_id,
        new_integration_id=org_integration.integration_id,
        op=RepointIntegrationOp.BITBUCKET_CONNECT_TO_FORGE.value,
    )
    if not result.applied:
        # The cell doesn't allow this move yet. The marker stays, so a later run
        # finishes it.
        logger.warning(
            "bitbucket.forge.move.refused_by_cell",
            extra={
                "org_integration_id": org_integration.id,
                "organization_id": org_integration.organization_id,
            },
        )
        metrics.incr("bitbucket.forge.move.refused_by_cell")
        return None

    delete_connect_repository_webhooks(
        org_integration.organization_id, connect_integration_id, org_integration.integration_id
    )
    # Queued before the marker is cleared, so the hourly sync still uninstalls the Connect
    # app if the task that does it is never queued. It stays installed while it's in use.
    _set_connect_to_retire(org_integration.integration_id, connect_integration_id, add=True)

    config = {
        key: value
        for key, value in org_integration.config.items()
        if key != MOVED_FROM_INTEGRATION_KEY
    }
    with outbox_context(
        transaction.atomic(using=router.db_for_write(OrganizationIntegration)), flush=False
    ):
        # A config change in the meantime keeps the marker; the next run clears it.
        updated = OrganizationIntegration.objects.filter(
            id=org_integration.id, config=org_integration.config
        ).update(config=config, date_updated=timezone.now())
        if updated:
            org_integration.refresh_from_db()
            for outbox in org_integration.outboxes_for_update():
                outbox.save()

    logger.info(
        "bitbucket.forge.move.finished",
        extra={
            "org_integration_id": org_integration.id,
            "organization_id": org_integration.organization_id,
            "connect_integration_id": connect_integration_id,
            "forge_integration_id": org_integration.integration_id,
            "repositories": result.repositories,
            "code_mappings": result.code_mappings,
            "external_actors": result.external_actors,
            "external_issues": result.external_issues,
        },
    )
    metrics.incr("bitbucket.forge.move.finished")
    return connect_integration_id, org_integration.integration_id


def delete_connect_repository_webhooks(
    organization_id: int, connect_integration_id: int, forge_integration_id: int
) -> None:
    """Deletes the webhooks the Connect app created on the organization's repositories,
    which have moved to the Forge integration. Pushes reach the Forge app through its
    own events.

    Raises ApiError when Bitbucket fails, for the caller to retry. A webhook that is
    already gone counts as deleted.
    """
    connect_integration = Integration.objects.get_or_none(id=connect_integration_id)
    shared_secret = (
        connect_integration.metadata.get("shared_secret") if connect_integration else None
    )
    # Once the Connect app is uninstalled, by the customer or once every organization
    # moved off it, Bitbucket rejects its credentials and the webhooks can't be deleted.
    client = (
        BitbucketApiClient(BitbucketConnectAuth.for_integration(connect_integration))
        if connect_integration is not None
        and connect_integration.status == ObjectStatus.ACTIVE
        and shared_secret
        else None
    )
    repositories = repository_service.get_repositories(
        organization_id=organization_id,
        integration_id=forge_integration_id,
        providers=[REPOSITORY_PROVIDER],
    )
    retry_error: ApiError | None = None
    for repository in repositories:
        webhook_id = repository.config.get("webhook_id")
        name = repository.config.get("name")
        if not webhook_id:
            continue
        if client is not None and name:
            try:
                client.delete(f"/2.0/repositories/{name}/hooks/{quote(webhook_id, safe='')}")
            except ApiError as e:
                if e.code is None or e.code >= 500 or e.code == 429:
                    # Bitbucket may be briefly unreachable. Try the other repositories,
                    # then raise so this one is retried.
                    retry_error = retry_error or e
                    continue
                # 404 means it's already deleted. Any other client error won't change
                # on retry (e.g. the app lost access to the repository), so the webhook
                # is left behind; deliveries to Forge integrations are skipped.
                if e.code != 404:
                    logger.warning(
                        "bitbucket.forge.move.webhook_not_deleted",
                        extra={"repository_id": repository.id, "status_code": e.code},
                    )
                    metrics.incr("bitbucket.forge.move.webhook_not_deleted")
        repository_service.update_repository_config(
            organization_id=organization_id,
            id=repository.id,
            config_updates={},
            config_deletions=["webhook_id"],
            expected_config={"webhook_id": webhook_id},
        )
        metrics.incr("bitbucket.forge.move.webhook_deleted")
    if retry_error is not None:
        raise retry_error


def find_connect_integrations_to_retire(forge_integration: Integration) -> list[int]:
    """Connect integrations organizations moved off but whose app is still installed."""
    pending = (forge_integration.debug_data or {}).get(CONNECT_TO_RETIRE_KEY) or []
    return [integration_id for integration_id in pending if isinstance(integration_id, int)]


def _set_connect_to_retire(
    forge_integration_id: int, connect_integration_id: int, add: bool
) -> None:
    def change(debug_data: dict[str, Any]) -> dict[str, Any]:
        pending = [
            integration_id
            for integration_id in debug_data.get(CONNECT_TO_RETIRE_KEY) or []
            if integration_id != connect_integration_id
        ]
        if add:
            pending.append(connect_integration_id)
        if pending:
            debug_data[CONNECT_TO_RETIRE_KEY] = pending
        else:
            debug_data.pop(CONNECT_TO_RETIRE_KEY, None)
        return debug_data

    update_debug_data(forge_integration_id, change)


def retire_connect_integration(connect_integration_id: int, forge_integration_id: int) -> bool:
    """Uninstalls the Connect app from the workspace once no organization uses it.

    The Connect integration is disabled first, only if no organization is linked to it
    or still has a move off it to finish, so nothing can link it while it's uninstalled. Until Bitbucket confirms, it stays
    queued on the Forge integration for the hourly sync to retry.

    Returns whether it was uninstalled. Raises ApiError when Bitbucket fails.
    """
    if not is_migration_enabled():
        # The moves that queued it are already finished, so nothing else would queue it
        # again. It stays queued for the hourly sync to retry once moves resume.
        _set_connect_to_retire(forge_integration_id, connect_integration_id, add=True)
        return False
    integration = Integration.objects.get_or_none(id=connect_integration_id, provider=PROVIDER)
    if (
        integration is None
        or integration.metadata.get("forge") is not None
        or not integration.metadata.get("shared_secret")
        or integration.status not in (ObjectStatus.ACTIVE, ObjectStatus.DISABLED)
    ):
        _set_connect_to_retire(forge_integration_id, connect_integration_id, add=False)
        return False

    # Any link, including one being removed, keeps it.
    linked = OrganizationIntegration.objects.filter(integration_id=integration.id)
    # So does a link that moved off it but whose move isn't finished: finishing it
    # deletes the organization's repository webhooks with the Connect credentials. A
    # move repoints the link and records this in one update, so the link is always
    # matched by one of the two. Every such link points at the workspace's Forge
    # integration.
    unfinished = OrganizationIntegration.objects.filter(
        integration_id=forge_integration_id,
        **{f"config__{MOVED_FROM_INTEGRATION_KEY}": integration.id},
    )
    disabled = (
        Integration.objects.filter(id=integration.id, status=ObjectStatus.ACTIVE)
        .exclude(Exists(linked))
        .exclude(Exists(unfinished))
        .update(status=ObjectStatus.DISABLED, date_updated=timezone.now())
    )
    if not disabled and unfinished.exists():
        # The last of those moves to finish queues it too.
        _set_connect_to_retire(forge_integration_id, connect_integration_id, add=True)
        return False
    if not disabled:
        # Another retire may have disabled it since it was loaded: that one's uninstall
        # can still fail, so it must stay queued.
        integration.refresh_from_db(fields=["status"])
    if not disabled and (integration.status != ObjectStatus.DISABLED or linked.exists()):
        # Still in use. A later move queues it again.
        _set_connect_to_retire(forge_integration_id, connect_integration_id, add=False)
        return False
    _set_connect_to_retire(forge_integration_id, connect_integration_id, add=True)

    try:
        # Deletes the installation the JWT identifies. Bitbucket then calls the
        # uninstalled hook, which finds the integration already disabled.
        BitbucketApiClient(BitbucketConnectAuth.for_integration(integration)).delete("/2.0/addon")
    except ApiError as e:
        if e.code == 401:
            # Bitbucket no longer knows the installation the JWT names: most likely the
            # customer uninstalled the Connect app already. Retrying can't change that.
            logger.warning(
                "bitbucket.forge.move.connect_uninstall_unauthorized",
                extra={"integration_id": integration.id},
            )
            metrics.incr("bitbucket.forge.move.connect_uninstall_unauthorized")
        elif e.code != 404:
            raise
    _set_connect_to_retire(forge_integration_id, connect_integration_id, add=False)
    logger.info(
        "bitbucket.forge.move.connect_uninstalled", extra={"integration_id": integration.id}
    )
    metrics.incr("bitbucket.forge.move.connect_uninstalled")
    return True


def _record(outcome: MoveOutcome) -> MoveOutcome:
    metrics.incr("bitbucket.forge.move", tags={"outcome": outcome.value})
    return outcome
