"""
Periodic repo sync for SCM integrations.

The beat task (`scm_repo_sync_beat`) runs on a schedule and uses
CursoredScheduler to iterate over all active SCM OrganizationIntegrations.
For each one, it dispatches `sync_repos_for_org` which diffs the provider's
repo list against Sentry's Repository table and creates/disables/re-enables
as needed.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.utils import timezone
from taskbroker_client.retry import Retry, retry_task

from sentry import features, options
from sentry.constants import ObjectStatus
from sentry.integrations.github.repository import GitHubRepositoryProvider
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.services.integration_health import integration_health_service
from sentry.integrations.services.repository.model import RpcRepository, RpcRepositoryRename
from sentry.integrations.services.repository.service import repository_service
from sentry.integrations.source_code_management.constants import SYNC_DEADLINE_SECONDS
from sentry.integrations.source_code_management.metrics import (
    SCMIntegrationInteractionEvent,
    SCMIntegrationInteractionType,
)
from sentry.integrations.source_code_management.repo_audit import log_repo_change
from sentry.integrations.source_code_management.repo_rename import get_repo_rename
from sentry.integrations.source_code_management.repo_sync_status import (
    RepoSyncTrigger,
    record_batch_finished,
    record_sync_failed,
    record_sync_requested,
    record_synced,
)
from sentry.integrations.source_code_management.repository import (
    RepositoryInfo,
    RepositoryIntegration,
)
from sentry.integrations.types import HOST_HALT_REASONS, HaltReason
from sentry.integrations.utils.metrics import IntegrationEventLifecycle
from sentry.locks import locks
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.plugins.providers.integration_repository import get_integration_repository_provider
from sentry.shared_integrations.exceptions import (
    ApiPaginationTruncated,
    IntegrationError,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_control_tasks
from sentry.utils import metrics
from sentry.utils.cursored_scheduler import CursoredScheduler
from sentry.utils.iterators import chunked
from sentry.utils.locking import UnableToAcquireLock

logger = logging.getLogger(__name__)

# Providers to include in the periodic sync. Each must implement
# get_repositories() returning RepositoryInfo with all fields needed
# by their build_repository_config.
# Perforce syncs at depot granularity: get_repositories() enumerates depots
# (p4 depots) and derives a stable external_id from the depot path, matching
# what the manual-add path stores.
SCM_SYNC_PROVIDERS = [
    "github",
    "github_enterprise",
    "gitlab",
    "bitbucket",
    "bitbucket_server",
    "vsts",
    "perforce",
    "cursor_origin",
]

# Providers whose rename handling matches get_repo_rename and
# GitHubRepositoryProvider.build_repository_url. The others store their name
# and URL in provider-specific shapes.
RENAME_SYNC_PROVIDERS = frozenset({"github", "github_enterprise"})

SYNC_BATCH_SIZE = 100

# Final safety guard before auto-disabling a repo: if it has any commit, PR,
# or code review event row in the last DISABLE_ACTIVITY_CUTOFF_DAYS days, we
# skip the disable even if the provider isn't returning the repo right now.
DISABLE_ACTIVITY_CUTOFF_DAYS = 30


# Halts that can clear up within minutes. A sync someone is waiting for (`track_status`), such as
# after an install, retries them first. The daily sync mostly leaves them to the next run.
TRANSIENT_HALT_REASONS: frozenset[HaltReason] = frozenset(
    {"connection_reset", "host_timeout", "host_unreachable"}
)

# `migrate_repo` and the sync can both link a repository and create its webhook. When an install
# queues migrations, this gives them a head start.
MIGRATION_HEAD_START_SECONDS = 60


def bump_org_integration_last_sync(
    organization_integration_id: int, *, repos_changed: bool = False
) -> None:
    """
    Record the time we most recently synced repositories from the provider for
    a given OrganizationIntegration by stamping `config["last_sync"]`. When
    `repos_changed` is True, also stamp `config["last_repos_change"]` to record
    the last time the repo set actually changed.
    """
    oi = OrganizationIntegration.objects.get_or_none(id=organization_integration_id)
    if oi is None:
        return
    now = timezone.now().isoformat()
    oi.config["last_sync"] = now
    if repos_changed:
        oi.config["last_repos_change"] = now
    oi.save(update_fields=["config"])


def _record_access(organization_id: int, integration_id: int, reason: str | None) -> None:
    """
    Record whether the sync could reach and log in to the provider, so the customer can be told
    what to fix. Pass `reason=None` after a success. A failure here is logged, never raised, so
    it can't fail the sync.
    """
    if not options.get("integrations.repo-sync.record-health"):
        return
    try:
        integration_health_service.record_access(
            organization_id=organization_id, integration_id=integration_id, reason=reason
        )
    except Exception:
        logger.exception(
            "sync_repos_for_org.record_access_failed",
            extra={"organization_id": organization_id, "integration_id": integration_id},
        )


def _should_retry(
    installation: RepositoryIntegration, reason: HaltReason, track_status: bool
) -> bool:
    """
    Whether to try again before giving up on a halted sync. The daily sync does so only before
    telling the customer that Sentry can't reach their server: it may just be restarting, and
    the next sync is a day away.
    """
    if track_status:
        return reason in TRANSIENT_HALT_REASONS
    return reason in HOST_HALT_REASONS and installation.is_customer_hosted()


def _halt_broken_integration(
    lifecycle: IntegrationEventLifecycle,
    exc: BaseException,
    integration_id: int,
    organization_id: int,
    provider_key: str,
    reason: HaltReason,
) -> None:
    """Record a known broken-integration failure without paging.

    These are expected terminal states (expired OAuth token, suspended app
    install, etc.) that the periodic sync can't recover from. We halt the
    lifecycle so no Sentry issue is created, and bump a counter that can be
    dashboarded to watch the broken-integration population.
    """
    lifecycle.record_halt(exc, create_issue=False)
    metrics.incr(
        "scm.repo_sync.get_repositories_failed",
        tags={"provider": provider_key, "reason": reason},
        sample_rate=1.0,
    )
    logger.info(
        "sync_repos_for_org.broken_integration",
        extra={
            "integration_id": integration_id,
            "organization_id": organization_id,
            "provider": provider_key,
            "reason": reason,
        },
    )


@instrumented_task(
    name="sentry.integrations.source_code_management.sync_repos.sync_repos_for_org",
    namespace=integrations_control_tasks,
    retry=Retry(times=3, delay=120, on=(Exception,)),
    processing_deadline_duration=SYNC_DEADLINE_SECONDS,
    silo_mode=SiloMode.CONTROL,
)
def sync_repos_for_org(organization_integration_id: int, track_status: bool = False) -> None:
    """
    Sync repositories for a single OrganizationIntegration.

    Fetches all repos from the SCM provider, diffs against Sentry's
    Repository table, then dispatches batched apply tasks.
    """
    lock = locks.get(
        f"repo-sync:{organization_integration_id}",
        duration=SYNC_DEADLINE_SECONDS + 5 * 60,
        name="sync_repos_for_org",
    )
    try:
        lock.acquire()
    except UnableToAcquireLock:
        return

    try:
        _sync_repos_for_org(organization_integration_id, track_status)
    finally:
        lock.release()


def _sync_repos_for_org(organization_integration_id: int, track_status: bool) -> None:
    ctx = _get_sync_context(organization_integration_id)
    if ctx is None:
        return
    integration, rpc_org, provider_key = ctx

    provider = f"integrations:{provider_key}"

    with SCMIntegrationInteractionEvent(
        interaction_type=SCMIntegrationInteractionType.SYNC_REPOS,
        integration_id=integration.id,
        organization_id=rpc_org.id,
        provider_key=provider_key,
    ).capture() as lifecycle:
        installation = integration.get_installation(organization_id=rpc_org.id)
        assert isinstance(installation, RepositoryIntegration)

        fetch_truncated = False
        try:
            provider_repos = installation.get_repositories(raise_on_page_limit=True, parallel=True)
        except ApiPaginationTruncated as e:
            # The provider fetch stopped at a page or time limit with more data
            # still available. We keep the partial result for create/restore —
            # those are additive and safe — but skip the disable path so repos
            # the fetch didn't reach aren't wrongly removed.
            provider_repos = e.partial_data
            fetch_truncated = True
            logger.warning(
                "sync_repos_for_org.pagination_cap_hit",
                extra={
                    "integration_id": integration.id,
                    "organization_id": rpc_org.id,
                    "provider": provider_key,
                    "count": len(provider_repos),
                },
            )
            metrics.incr(
                "scm.repo_sync.pagination_cap_hit",
                tags={"provider": provider_key},
                sample_rate=1.0,
            )
        except IntegrationError as e:
            halt_reason = installation.is_broken_integration_error(e)
            if halt_reason:
                _halt_broken_integration(
                    lifecycle, e, integration.id, rpc_org.id, provider_key, halt_reason
                )
                if _should_retry(installation, halt_reason, track_status):
                    retry_task(raise_on_no_retries=False)
                if installation.is_customer_fixable(halt_reason):
                    _record_access(rpc_org.id, integration.id, halt_reason)
                if track_status:
                    record_sync_failed(rpc_org.id, integration.id, halt_reason)
                return
            raise
        except Exception as e:
            halt_reason = installation.is_broken_integration_error(e)
            if halt_reason:
                _halt_broken_integration(
                    lifecycle, e, integration.id, rpc_org.id, provider_key, halt_reason
                )
                if _should_retry(installation, halt_reason, track_status):
                    retry_task(raise_on_no_retries=False)
                if installation.is_customer_fixable(halt_reason):
                    _record_access(rpc_org.id, integration.id, halt_reason)
                if track_status:
                    record_sync_failed(rpc_org.id, integration.id, halt_reason)
                return
            raise

        _record_access(rpc_org.id, integration.id, None)

        provider_external_ids = {repo["external_id"] for repo in provider_repos}

        all_repos = repository_service.get_repositories(
            organization_id=rpc_org.id,
            integration_id=integration.id,
            providers=[provider],
        )
        active_repos = [r for r in all_repos if r.status == ObjectStatus.ACTIVE and r.external_id]
        disabled_repos = [
            r for r in all_repos if r.status == ObjectStatus.DISABLED and r.external_id
        ]
        # Repos that are being deleted must be excluded from the "new" set so
        # the sync doesn't attempt to re-create them while deletion is in flight.
        pending_deletion_repos = [
            r
            for r in all_repos
            if r.status in (ObjectStatus.PENDING_DELETION, ObjectStatus.DELETION_IN_PROGRESS)
            and r.external_id
        ]

        sentry_active_ids = {r.external_id for r in active_repos}
        sentry_disabled_ids = {r.external_id for r in disabled_repos}
        sentry_pending_ids = {r.external_id for r in pending_deletion_repos}

        new_ids = (
            provider_external_ids - sentry_active_ids - sentry_disabled_ids - sentry_pending_ids
        )
        # Skip removals entirely if we didn't manage to fetch all repos for this integration.
        # We have to do this, otherwise we'd incorrectly disable repos that weren't fetched
        removed_ids = set() if fetch_truncated else sentry_active_ids - provider_external_ids
        restored_ids = sentry_disabled_ids & provider_external_ids

        renames = (
            _find_renames(
                integration=integration,
                repos=active_repos + disabled_repos,
                provider_repos=provider_repos,
            )
            if _sync_renames_enabled(provider_key, rpc_org)
            else []
        )

        metric_tags = {
            "provider": provider_key,
        }
        metrics.distribution(
            "scm.repo_sync.new_repos", len(new_ids), tags=metric_tags, sample_rate=1.0
        )
        metrics.distribution(
            "scm.repo_sync.removed_repos", len(removed_ids), tags=metric_tags, sample_rate=1.0
        )
        metrics.distribution(
            "scm.repo_sync.restored_repos", len(restored_ids), tags=metric_tags, sample_rate=1.0
        )
        metrics.distribution(
            "scm.repo_sync.provider_total",
            len(provider_external_ids),
            tags=metric_tags,
            sample_rate=1.0,
        )
        metrics.distribution(
            "scm.repo_sync.sentry_active", len(sentry_active_ids), tags=metric_tags, sample_rate=1.0
        )
        metrics.distribution(
            "scm.repo_sync.sentry_disabled",
            len(sentry_disabled_ids),
            tags=metric_tags,
            sample_rate=1.0,
        )

        if new_ids or removed_ids or restored_ids:
            logger.info(
                "scm.repo_sync.diff",
                extra={
                    "provider": provider_key,
                    "integration_id": integration.id,
                    "organization_id": rpc_org.id,
                    "provider_total": len(provider_external_ids),
                    "sentry_active": len(sentry_active_ids),
                    "sentry_disabled": len(sentry_disabled_ids),
                    "new": len(new_ids),
                    "removed": len(removed_ids),
                    "restored": len(restored_ids),
                    "new_ids": list(new_ids),
                    "removed_ids": list(removed_ids),
                    "restored_ids": list(restored_ids),
                },
            )

        # Filter out any repo with recent activity (commits, PRs, code review
        # events) before disable.
        removed_id_list = list(removed_ids)
        active_skipped: set[str] = set()
        if removed_id_list:
            active_skipped = set(
                repository_service.find_recently_active_repo_external_ids(
                    organization_id=rpc_org.id,
                    integration_id=integration.id,
                    provider=provider,
                    external_ids=removed_id_list,
                    cutoff_days=DISABLE_ACTIVITY_CUTOFF_DAYS,
                )
            )
            if active_skipped:
                logger.info(
                    "scm.repo_sync.disable_skipped_due_to_activity",
                    extra={
                        "provider": provider_key,
                        "integration_id": integration.id,
                        "organization_id": rpc_org.id,
                        "candidate_count": len(removed_id_list),
                        "skipped_count": len(active_skipped),
                        "skipped_ids": list(active_skipped),
                        "cutoff_days": DISABLE_ACTIVITY_CUTOFF_DAYS,
                    },
                )
                metrics.distribution(
                    "scm.repo_sync.disable_skipped_due_to_activity",
                    len(active_skipped),
                    tags={"provider": provider_key},
                    sample_rate=1.0,
                )

        safe_to_disable = [eid for eid in removed_id_list if eid not in active_skipped]
        bump_org_integration_last_sync(
            organization_integration_id,
            repos_changed=bool(new_ids or restored_ids or safe_to_disable),
        )
        new_repo_configs = [
            {
                **repo,
                "identifier": str(repo["identifier"]),
                "integration_id": integration.id,
                "installation": integration.id,
            }
            for repo in provider_repos
            if repo["external_id"] in new_ids
        ]
        restored_id_list = list(restored_ids)
        create_batches = list(chunked(new_repo_configs, SYNC_BATCH_SIZE))
        restore_batches = list(chunked(restored_id_list, SYNC_BATCH_SIZE))
        # Count these batches before queueing them, so the status stays "syncing" until they
        # have added the repos.
        if track_status:
            record_synced(
                rpc_org.id, integration.id, batches=len(create_batches) + len(restore_batches)
            )

        for config_batch in create_batches:
            create_repos_batch.apply_async(
                kwargs={
                    "organization_integration_id": organization_integration_id,
                    "repo_configs": config_batch,
                    "track_status": track_status,
                }
            )

        for removed_batch in chunked(safe_to_disable, SYNC_BATCH_SIZE):
            disable_repos_batch.apply_async(
                kwargs={
                    "organization_integration_id": organization_integration_id,
                    "external_ids": removed_batch,
                }
            )

        for restored_batch in restore_batches:
            restore_repos_batch.apply_async(
                kwargs={
                    "organization_integration_id": organization_integration_id,
                    "external_ids": restored_batch,
                    "track_status": track_status,
                }
            )

        for rename_batch in chunked(renames, SYNC_BATCH_SIZE):
            rename_repos_batch.apply_async(
                kwargs={
                    "organization_integration_id": organization_integration_id,
                    "renames": rename_batch,
                }
            )


def _sync_renames_enabled(provider_key: str, organization: RpcOrganization) -> bool:
    return provider_key in RENAME_SYNC_PROVIDERS and features.has(
        "organizations:scm-repo-sync-renames", organization
    )


def _find_renames(
    *,
    integration: RpcIntegration,
    repos: list[RpcRepository],
    provider_repos: list[RepositoryInfo],
) -> list[dict[str, Any]]:
    """
    Find repos whose stored name or URL no longer matches the provider. A rename
    keeps the external id, so the diff above sees these repos as unchanged.
    """
    repo_provider = get_integration_repository_provider(integration)
    assert isinstance(repo_provider, GitHubRepositoryProvider)
    provider_repos_by_external_id = {repo["external_id"]: repo for repo in provider_repos}

    renames: list[dict[str, Any]] = []
    for repo in repos:
        if repo.external_id is None:
            continue
        provider_repo = provider_repos_by_external_id.get(repo.external_id)
        if provider_repo is None:
            continue
        name = str(provider_repo["identifier"])
        url = repo_provider.build_repository_url(integration, name)
        if get_repo_rename(repo, name=name, url=url) is None:
            continue
        rename = RpcRepositoryRename(
            id=repo.id,
            external_id=repo.external_id,
            expected_name=repo.name,
            expected_url=repo.url,
            expected_config_name=repo.config.get("name"),
            name=name,
            url=url,
        )
        renames.append(rename.dict())
    return renames


def _get_sync_context(
    organization_integration_id: int,
) -> tuple[RpcIntegration, RpcOrganization, str] | None:
    """Shared lookup for batch tasks. Returns (integration, rpc_org, provider_key) or None."""
    try:
        oi = OrganizationIntegration.objects.get(
            id=organization_integration_id,
            status=ObjectStatus.ACTIVE,
        )
    except OrganizationIntegration.DoesNotExist:
        logger.info(
            "sync_repos.missing_org_integration",
            extra={"organization_integration_id": organization_integration_id},
        )
        return None

    integration = integration_service.get_integration(
        integration_id=oi.integration_id, status=ObjectStatus.ACTIVE
    )
    if integration is None:
        logger.info(
            "sync_repos.missing_integration",
            extra={"integration_id": oi.integration_id},
        )
        return None

    org_context = organization_service.get_organization_by_id(
        id=oi.organization_id, include_projects=False, include_teams=False
    )
    if org_context is None:
        logger.info(
            "sync_repos.missing_organization",
            extra={"organization_id": oi.organization_id},
        )
        return None

    return integration, org_context.organization, integration.provider


@instrumented_task(
    name="sentry.integrations.source_code_management.sync_repos.create_repos_batch",
    namespace=integrations_control_tasks,
    retry=Retry(times=3, delay=120, on=(Exception,)),
    processing_deadline_duration=120,
    silo_mode=SiloMode.CONTROL,
)
def create_repos_batch(
    organization_integration_id: int,
    repo_configs: list[dict[str, object]],
    track_status: bool = False,
) -> None:
    ctx = _get_sync_context(organization_integration_id)
    if ctx is None:
        return
    integration, rpc_org, provider_key = ctx

    integration_repo_provider = get_integration_repository_provider(integration)
    created_repos, reactivated_repos, _ = integration_repo_provider.create_repositories(
        configs=repo_configs, organization=rpc_org
    )

    for repo in created_repos:
        log_repo_change(
            event_name="REPO_ADDED",
            organization_id=rpc_org.id,
            repo=repo,
            source="automatic SCM syncing",
            provider=provider_key,
        )

    for repo in reactivated_repos:
        log_repo_change(
            event_name="REPO_ENABLED",
            organization_id=rpc_org.id,
            repo=repo,
            source="automatic SCM syncing",
            provider=provider_key,
        )

    if created_repos:
        repository_service.auto_link_repos_by_name(
            organization_id=rpc_org.id, repo_ids=[r.id for r in created_repos]
        )

    if track_status:
        record_batch_finished(rpc_org.id, integration.id)


@instrumented_task(
    name="sentry.integrations.source_code_management.sync_repos.disable_repos_batch",
    namespace=integrations_control_tasks,
    retry=Retry(times=3, delay=120, on=(Exception,)),
    processing_deadline_duration=120,
    silo_mode=SiloMode.CONTROL,
)
def disable_repos_batch(
    organization_integration_id: int,
    external_ids: list[str],
) -> None:
    ctx = _get_sync_context(organization_integration_id)
    if ctx is None:
        return
    integration, rpc_org, provider_key = ctx
    provider = f"integrations:{provider_key}"

    repository_service.disable_repositories_by_external_ids(
        organization_id=rpc_org.id,
        integration_id=integration.id,
        provider=provider,
        external_ids=external_ids,
    )

    all_repos = repository_service.get_repositories(
        organization_id=rpc_org.id,
        integration_id=integration.id,
        providers=[provider],
        external_ids=external_ids,
    )
    repo_by_external_id = {r.external_id: r for r in all_repos}

    for eid in external_ids:
        removed_repo = repo_by_external_id.get(eid)
        if removed_repo:
            log_repo_change(
                event_name="REPO_DISABLED",
                organization_id=rpc_org.id,
                repo=removed_repo,
                source="automatic SCM syncing",
                provider=provider_key,
            )


@instrumented_task(
    name="sentry.integrations.source_code_management.sync_repos.restore_repos_batch",
    namespace=integrations_control_tasks,
    retry=Retry(times=3, delay=120, on=(Exception,)),
    processing_deadline_duration=120,
    silo_mode=SiloMode.CONTROL,
)
def restore_repos_batch(
    organization_integration_id: int,
    external_ids: list[str],
    track_status: bool = False,
) -> None:
    ctx = _get_sync_context(organization_integration_id)
    if ctx is None:
        return
    integration, rpc_org, provider_key = ctx
    provider = f"integrations:{provider_key}"

    restored_repos = repository_service.enable_repositories_by_external_ids(
        organization_id=rpc_org.id,
        integration_id=integration.id,
        provider=provider,
        external_ids=external_ids,
    )
    integration_repo_provider = get_integration_repository_provider(integration)
    for repo in restored_repos:
        log_repo_change(
            event_name="REPO_ENABLED",
            organization_id=rpc_org.id,
            repo=repo,
            source="automatic SCM syncing",
            provider=provider_key,
        )
        # the repo is already restored, so a failure here must not retry the batch
        try:
            integration_repo_provider.on_create_repository(repo, rpc_org)
        except Exception:
            logger.warning(
                "sync_repos.restore_repos_batch.on_create_failed",
                exc_info=True,
                extra={
                    "organization_id": rpc_org.id,
                    "integration_id": integration.id,
                    "repository_id": repo.id,
                },
            )

    if track_status:
        record_batch_finished(rpc_org.id, integration.id)


@instrumented_task(
    name="sentry.integrations.source_code_management.sync_repos.rename_repos_batch",
    namespace=integrations_control_tasks,
    retry=Retry(times=3, delay=120, on=(Exception,)),
    processing_deadline_duration=120,
    silo_mode=SiloMode.CONTROL,
)
def rename_repos_batch(
    organization_integration_id: int,
    renames: list[dict[str, Any]],
) -> None:
    ctx = _get_sync_context(organization_integration_id)
    if ctx is None:
        return
    integration, rpc_org, provider_key = ctx

    # The organization may have been removed from the rollout since this batch was queued.
    if not _sync_renames_enabled(provider_key, rpc_org):
        return

    renamed_ids = repository_service.rename_repositories(
        organization_id=rpc_org.id,
        integration_id=integration.id,
        provider=f"integrations:{provider_key}",
        renames=[RpcRepositoryRename(**rename) for rename in renames],
    )
    if not renamed_ids:
        return

    logger.info(
        "scm.repo_sync.renamed",
        extra={
            "provider": provider_key,
            "integration_id": integration.id,
            "organization_id": rpc_org.id,
            "repository_ids": renamed_ids,
        },
    )
    metrics.incr(
        "scm.repo_sync.renamed",
        amount=len(renamed_ids),
        tags={"provider": provider_key},
        sample_rate=1.0,
    )


def queue_sync_after_install(
    *, organization_id: int, integration_id: int, migrating_repos: bool = False
) -> None:
    """
    Sync after an install or reinstall, instead of waiting for the daily sync. Every SCM provider
    calls this from `post_install`. Pass `migrating_repos=True` if the install also queued
    `migrate_repo` tasks that create webhooks.
    """
    org_integration = integration_service.get_organization_integration(
        integration_id=integration_id, organization_id=organization_id
    )
    if org_integration is None:
        logger.warning(
            "sync_repos.after_install.no_org_integration",
            extra={"integration_id": integration_id, "organization_id": organization_id},
        )
        return

    record_sync_requested(organization_id, integration_id, RepoSyncTrigger.INSTALL)
    sync_repos_for_org.apply_async(
        kwargs={"organization_integration_id": org_integration.id, "track_status": True},
        countdown=MIGRATION_HEAD_START_SECONDS if migrating_repos else None,
    )


@instrumented_task(
    name="sentry.integrations.source_code_management.sync_repos.scm_repo_sync_beat",
    namespace=integrations_control_tasks,
    silo_mode=SiloMode.CONTROL,
)
def scm_repo_sync_beat() -> None:
    scheduler = CursoredScheduler(
        name="scm_repo_sync",
        schedule_key="scm-repo-sync-beat",
        queryset=OrganizationIntegration.objects.filter(
            integration__provider__in=SCM_SYNC_PROVIDERS,
            integration__status=ObjectStatus.ACTIVE,
            status=ObjectStatus.ACTIVE,
        ),
        task=sync_repos_for_org,
        cycle_duration=timedelta(hours=24),
    )
    scheduler.tick()
