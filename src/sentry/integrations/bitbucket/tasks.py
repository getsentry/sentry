"""
Bring a Bitbucket Cloud integration's repository hooks up to date with its webhook secret.

The secret is rolled out in three steps so deliveries never fail mid-way:

1. ``update_all_repository_webhooks`` stores a new secret under the integration's
   pending key (unless it already has one), then fans out one task per repository.
2. ``update_repository_webhook`` updates the repository's hook with that secret, or
   recreates the hook if Bitbucket lost it, and records the secret's fingerprint on the
   repository.
3. Once every active repository of an organization carries the fingerprint, the
   organization integration records it too. Once every active organization integration
   does, the pending secret becomes the integration's ``webhook_secret``.
"""

from __future__ import annotations

import errno
import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING

from rest_framework import status
from taskbroker_client.retry import Retry

from sentry.constants import ObjectStatus
from sentry.integrations.bitbucket.webhook_config import (
    PENDING_WEBHOOK_SECRET_KEY,
    WEBHOOK_SECRET_FINGERPRINT_KEY,
    WEBHOOK_SECRET_KEY,
    build_repository_webhook_data,
    target_webhook_secret,
    webhook_secret_fingerprint,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import RpcIntegration, integration_service
from sentry.integrations.services.repository import RpcRepository, repository_service
from sentry.integrations.source_code_management.webhook_reconciliation import (
    check_rate_limit_deferral_budget,
    consume_webhook_reconciliation_capacity,
    fanout_countdown,
    limiter_wait_countdown,
    retry_after_countdown,
)
from sentry.locks import locks
from sentry.models.apitoken import generate_token
from sentry.shared_integrations.exceptions import (
    ApiError,
    ApiForbiddenError,
    ApiRateLimitedError,
    ApiUnauthorized,
    IntegrationConfigurationError,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_tasks
from sentry.utils import metrics
from sentry.utils.locking import UnableToAcquireLock
from sentry.utils.locking.lock import Lock

if TYPE_CHECKING:
    from sentry.integrations.bitbucket.client import BitbucketApiClient

logger = logging.getLogger(__name__)

# Bitbucket Cloud allows roughly 1000 API requests per hour per installation. A repository
# costs at most two requests (update, then create when the hook is gone); pricing it at 8
# tokens against a drip of 1 per second keeps a run near 450 repositories an hour.
WEBHOOK_RECONCILIATION_BURST = 16
WEBHOOK_RECONCILIATION_PER_SECOND = 1
WEBHOOK_RECONCILIATION_REPOSITORY_COST = 8
WEBHOOK_RECONCILIATION_RETRY_DELAY_SECONDS = 60
WEBHOOK_RECONCILIATION_FORCED_FANOUT_JITTER_MAX_SECONDS = 600

# Organization integrations in these states can still have their hooks repaired. Only
# active ones must finish before the secret is promoted; promotion logs the others.
REPAIRABLE_ORG_INTEGRATION_STATUSES = (ObjectStatus.ACTIVE, ObjectStatus.DISABLED)

BITBUCKET_RETRY_CODES = (
    status.HTTP_429_TOO_MANY_REQUESTS,
    status.HTTP_500_INTERNAL_SERVER_ERROR,
    status.HTTP_502_BAD_GATEWAY,
    status.HTTP_503_SERVICE_UNAVAILABLE,
    status.HTTP_504_GATEWAY_TIMEOUT,
    errno.ECONNRESET,
)


def _integration_secret_lock(integration_id: int) -> Lock:
    return locks.get(
        f"bitbucket:webhook-secret:{integration_id}",
        duration=60,
        name="bitbucket_webhook_secret",
    )


def _repository_webhook_lock(repository_id: int) -> Lock:
    return locks.get(
        f"bitbucket:repository-webhook:{repository_id}",
        duration=150,
        name="bitbucket_repository_webhook",
    )


def _get_active_integration(integration_id: int) -> RpcIntegration | None:
    # Read from the primary: a replica may not have the pending secret stored moments ago.
    return integration_service.get_integration(
        integration_id=integration_id,
        provider="bitbucket",
        status=ObjectStatus.ACTIVE,
    )


def _ensure_target_secret(integration_id: int) -> str | None:
    """Return the secret hooks should carry, storing a new pending one if there is none."""
    with _integration_secret_lock(integration_id).blocking_acquire(initial_delay=0.1, timeout=5):
        integration = _get_active_integration(integration_id)
        if integration is None:
            return None
        secret = target_webhook_secret(integration.metadata)
        if secret:
            return secret

        secret = generate_token()
        integration_service.update_integration(
            integration_id=integration_id,
            metadata={**integration.metadata, PENDING_WEBHOOK_SECRET_KEY: secret},
        )
        logger.info(
            "bitbucket.webhook_secret.pending_stored",
            extra={"integration_id": integration_id},
        )
        return secret


def _promote_pending_secret(integration_id: int, fingerprint: str) -> None:
    with _integration_secret_lock(integration_id).blocking_acquire(initial_delay=0.1, timeout=5):
        integration = _get_active_integration(integration_id)
        if integration is None:
            return
        pending = integration.metadata.get(PENDING_WEBHOOK_SECRET_KEY)
        if not isinstance(pending, str) or webhook_secret_fingerprint(pending) != fingerprint:
            return

        org_integrations = integration_service.get_organization_integrations(
            integration_id=integration_id
        )
        waiting = [
            oi.organization_id
            for oi in org_integrations
            if oi.status == ObjectStatus.ACTIVE
            and oi.config.get(WEBHOOK_SECRET_FINGERPRINT_KEY) != fingerprint
        ]
        if waiting:
            logger.info(
                "bitbucket.webhook_secret.waiting_on_organizations",
                extra={"integration_id": integration_id, "organization_ids": waiting},
            )
            return

        metadata = {
            key: value
            for key, value in integration.metadata.items()
            if key != PENDING_WEBHOOK_SECRET_KEY
        }
        metadata[WEBHOOK_SECRET_KEY] = pending
        integration_service.update_integration(integration_id=integration_id, metadata=metadata)
        logger.info(
            "bitbucket.webhook_secret.promoted",
            extra={
                "integration_id": integration_id,
                # Inactive organizations whose hooks may lack the secret; rerun the
                # reconciliation for them if they are re-enabled.
                "skipped_organization_ids": [
                    oi.organization_id
                    for oi in org_integrations
                    if oi.status != ObjectStatus.ACTIVE
                    and oi.config.get(WEBHOOK_SECRET_FINGERPRINT_KEY) != fingerprint
                ],
            },
        )


def _complete_organization_if_ready(
    integration_id: int, organization_id: int, fingerprint: str
) -> None:
    """Record the fingerprint on the organization integration once all its hooks carry it."""
    repositories = repository_service.get_repositories(
        integration_id=integration_id,
        organization_id=organization_id,
        status=ObjectStatus.ACTIVE,
    )
    waiting = [
        repo.id
        for repo in repositories
        if repo.config.get(WEBHOOK_SECRET_FINGERPRINT_KEY) != fingerprint
    ]
    if waiting:
        logger.info(
            "bitbucket.webhook_secret.waiting_on_repositories",
            extra={
                "integration_id": integration_id,
                "organization_id": organization_id,
                "repository_ids": waiting,
            },
        )
        return

    org_integration = integration_service.get_organization_integration(
        integration_id=integration_id, organization_id=organization_id
    )
    if (
        org_integration is not None
        and org_integration.status in REPAIRABLE_ORG_INTEGRATION_STATUSES
        and org_integration.config.get(WEBHOOK_SECRET_FINGERPRINT_KEY) != fingerprint
    ):
        integration_service.update_organization_integration(
            org_integration_id=org_integration.id,
            config={**org_integration.config, WEBHOOK_SECRET_FINGERPRINT_KEY: fingerprint},
        )
    # Promotion only waits on active organization integrations, so an organization that
    # is no longer repairable may be the last one holding it up.
    _promote_pending_secret(integration_id, fingerprint)


def _defer_update_repository_webhook(
    *,
    integration_id: int,
    organization_id: int,
    repository_id: int,
    rate_limit_deferrals: int,
    countdown: int,
) -> None:
    check_rate_limit_deferral_budget(rate_limit_deferrals)
    update_repository_webhook.apply_async(
        kwargs={
            "integration_id": integration_id,
            "organization_id": organization_id,
            "repository_id": repository_id,
            "rate_limit_deferrals": rate_limit_deferrals + 1,
        },
        countdown=countdown,
    )


# Outcomes of _push_repository_webhook after which the repository's hook carries the secret.
HOOK_PUSHED_OUTCOMES = frozenset({"updated", "created", "recreated"})


def _push_repository_webhook(
    client: BitbucketApiClient,
    repo: RpcRepository,
    *,
    integration_id: int,
    organization_id: int,
    secret: str,
    log_extra: Mapping[str, object],
) -> str:
    """
    Update the repository's hook to carry ``secret``, recreating it if Bitbucket no longer
    has it, and record the secret's fingerprint. Returns the outcome; the caller holds the
    repository's lock.
    """
    repo_name = repo.config["name"]
    data = build_repository_webhook_data(organization_id, secret)
    webhook_id = repo.config.get("webhook_id")
    hook = None
    if webhook_id:
        try:
            hook = client.update_hook(repo_name, webhook_id, data)
        except ApiError as e:
            if e.code != 404:
                raise
    if hook is None:
        hook = client.create_hook(repo_name, data)
        new_webhook_id = hook["uuid"]
        if not repository_service.update_repository_config(
            organization_id=organization_id,
            id=repo.id,
            config_updates={"webhook_id": new_webhook_id},
            expected_integration_id=integration_id,
            expected_config={"webhook_id": webhook_id},
        ):
            # Nothing references the new hook, so remove it.
            try:
                client.delete_hook(repo_name, new_webhook_id)
            except ApiError as e:
                if e.code != 404:
                    logger.warning(
                        "bitbucket.repository_webhook.discard_failed",
                        extra={**log_extra, "status_code": e.code},
                    )
            return "repository_changed"
        outcome = "recreated" if webhook_id else "created"
        webhook_id = new_webhook_id
    else:
        outcome = "updated"

    if hook.get("secret_set") is not True:
        return "secret_not_set"
    if not repository_service.update_repository_config(
        organization_id=organization_id,
        id=repo.id,
        config_updates={WEBHOOK_SECRET_FINGERPRINT_KEY: webhook_secret_fingerprint(secret)},
        expected_integration_id=integration_id,
        expected_config={"webhook_id": webhook_id},
    ):
        return "repository_changed"
    return outcome


def refresh_repository_webhook(
    integration: RpcIntegration | Integration, organization_id: int, repository_id: int
) -> None:
    """
    Make one repository's hook carry the integration's target secret, in the caller's
    process. Repository links run in either silo, so they can't rely on enqueueing
    ``update_repository_webhook``. This is best effort: failures are logged and the
    repository is left for the next reconciliation run.
    """
    log_extra = {
        "integration_id": integration.id,
        "organization_id": organization_id,
        "repository_id": repository_id,
    }
    if integration.status != ObjectStatus.ACTIVE:
        return
    secret = target_webhook_secret(integration.metadata)
    if secret is None:
        return
    fingerprint = webhook_secret_fingerprint(secret)

    outcome = "failure"
    try:
        try:
            # Nothing in here takes another lock, so a failure to acquire is this one.
            with _repository_webhook_lock(repository_id).acquire():
                outcome = _refresh_locked_repository_webhook(
                    integration, organization_id, repository_id, secret, log_extra
                )
        except UnableToAcquireLock:
            # A reconciliation task is updating this repository's hook right now.
            outcome = "locked"
            return

        # Only a rollout in progress has an organization or secret left to finish.
        if outcome in HOOK_PUSHED_OUTCOMES and PENDING_WEBHOOK_SECRET_KEY in integration.metadata:
            _complete_organization_if_ready(integration.id, organization_id, fingerprint)
    except Exception as e:
        logger.warning(
            "bitbucket.repository_webhook.refresh_failed",
            exc_info=True,
            extra={**log_extra, "status_code": e.code if isinstance(e, ApiError) else None},
        )
    finally:
        metrics.incr(
            "bitbucket.repository_webhook.reconcile", tags={"outcome": outcome, "source": "link"}
        )
        logger.info("bitbucket.repository_webhook.refresh", extra={**log_extra, "outcome": outcome})


def _refresh_locked_repository_webhook(
    integration: RpcIntegration | Integration,
    organization_id: int,
    repository_id: int,
    secret: str,
    log_extra: Mapping[str, object],
) -> str:
    repo = repository_service.get_repository(organization_id=organization_id, id=repository_id)
    if repo is None or repo.status != ObjectStatus.ACTIVE:
        return "repository_not_found"
    if repo.integration_id != integration.id:
        return "repository_changed"
    if repo.config.get(WEBHOOK_SECRET_FINGERPRINT_KEY) == webhook_secret_fingerprint(secret):
        return "up_to_date"
    if not repo.config.get("name"):
        return "missing_config"
    client = integration.get_installation(organization_id=organization_id).get_client()
    return _push_repository_webhook(
        client,
        repo,
        integration_id=integration.id,
        organization_id=organization_id,
        secret=secret,
        log_extra=log_extra,
    )


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.update_repository_webhook",
    namespace=integrations_tasks,
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=120,
    retry=Retry(
        times=3,
        delay=60,
        on=(Exception,),
        ignore=(Integration.DoesNotExist, IntegrationConfigurationError),
    ),
)
def update_repository_webhook(
    integration_id: int,
    organization_id: int,
    repository_id: int,
    rate_limit_deferrals: int = 0,
) -> None:
    """Make one repository's hook carry the integration's target secret."""
    log_extra = {
        "integration_id": integration_id,
        "organization_id": organization_id,
        "repository_id": repository_id,
    }
    integration = _get_active_integration(integration_id)
    if integration is None:
        logger.info("bitbucket.repository_webhook.integration_not_found", extra=log_extra)
        return
    secret = target_webhook_secret(integration.metadata)
    if secret is None:
        logger.info("bitbucket.repository_webhook.no_target_secret", extra=log_extra)
        return
    fingerprint = webhook_secret_fingerprint(secret)

    outcome = "failure"
    try:
        with _repository_webhook_lock(repository_id).blocking_acquire(initial_delay=0.1, timeout=5):
            repo = repository_service.get_repository(
                organization_id=organization_id, id=repository_id
            )
            if repo is None or repo.status != ObjectStatus.ACTIVE:
                outcome = "repository_not_found"
                return
            if repo.integration_id != integration_id:
                outcome = "repository_changed"
                return
            if repo.config.get(WEBHOOK_SECRET_FINGERPRINT_KEY) == fingerprint:
                outcome = "up_to_date"
                # A retry may land here after the fingerprint was saved but before the
                # organization finished, so finish it while the secret is still pending.
                if PENDING_WEBHOOK_SECRET_KEY in integration.metadata:
                    _complete_organization_if_ready(integration_id, organization_id, fingerprint)
                return
            if not repo.config.get("name"):
                outcome = "missing_config"
                return

            client = integration.get_installation(organization_id=organization_id).get_client()
            limit_info = consume_webhook_reconciliation_capacity(
                f"bitbucket:webhook-reconcile:{integration_id}",
                burst_limit=WEBHOOK_RECONCILIATION_BURST,
                drip_rate=WEBHOOK_RECONCILIATION_PER_SECOND,
                cost=WEBHOOK_RECONCILIATION_REPOSITORY_COST,
            )
            if limit_info.wait_time:
                _defer_update_repository_webhook(
                    integration_id=integration_id,
                    organization_id=organization_id,
                    repository_id=repository_id,
                    rate_limit_deferrals=rate_limit_deferrals,
                    countdown=limiter_wait_countdown(
                        limit_info.wait_time, WEBHOOK_RECONCILIATION_RETRY_DELAY_SECONDS
                    ),
                )
                outcome = "deferred"
                return

            outcome = _push_repository_webhook(
                client,
                repo,
                integration_id=integration_id,
                organization_id=organization_id,
                secret=secret,
                log_extra=log_extra,
            )
            if outcome not in HOOK_PUSHED_OUTCOMES:
                return

        _complete_organization_if_ready(integration_id, organization_id, fingerprint)
    except (ApiUnauthorized, ApiForbiddenError) as e:
        outcome = "forbidden" if e.code == 403 else "unauthorized"
    except ApiRateLimitedError as e:
        if e.retry_after is None:
            raise
        _defer_update_repository_webhook(
            integration_id=integration_id,
            organization_id=organization_id,
            repository_id=repository_id,
            rate_limit_deferrals=rate_limit_deferrals,
            countdown=retry_after_countdown(e.retry_after),
        )
        outcome = "rate_limited"
    except ApiError as e:
        if e.code in BITBUCKET_RETRY_CODES:
            raise
        outcome = "not_found" if e.code == 404 else "failure"
        logger.warning(
            "bitbucket.repository_webhook.failed",
            extra={**log_extra, "status_code": e.code},
        )
    finally:
        metrics.incr("bitbucket.repository_webhook.reconcile", tags={"outcome": outcome})
        logger.info(
            "bitbucket.repository_webhook.reconcile", extra={**log_extra, "outcome": outcome}
        )


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.update_all_repository_webhooks",
    namespace=integrations_tasks,
    silo_mode=SiloMode.CELL,
    retry=Retry(times=3, delay=60, on=(Exception,), ignore=(Integration.DoesNotExist,)),
)
def update_all_repository_webhooks(
    integration_id: int, organization_id: int, force: bool = False
) -> None:
    """Fan out ``update_repository_webhook`` to every active repository of the organization."""
    log_extra = {"integration_id": integration_id, "organization_id": organization_id}
    org_integration = integration_service.get_organization_integration(
        integration_id=integration_id, organization_id=organization_id
    )
    if org_integration is None or org_integration.status not in REPAIRABLE_ORG_INTEGRATION_STATUSES:
        logger.info("bitbucket.repository_webhooks.org_integration_not_found", extra=log_extra)
        return

    secret = _ensure_target_secret(integration_id)
    if secret is None:
        logger.info("bitbucket.repository_webhooks.integration_not_found", extra=log_extra)
        return
    fingerprint = webhook_secret_fingerprint(secret)

    repositories = repository_service.get_repositories(
        integration_id=integration_id,
        organization_id=organization_id,
        status=ObjectStatus.ACTIVE,
    )
    pending = [
        repo
        for repo in repositories
        if repo.config.get(WEBHOOK_SECRET_FINGERPRINT_KEY) != fingerprint
    ]
    if not pending:
        _complete_organization_if_ready(integration_id, organization_id, fingerprint)
        return

    for index, repo in enumerate(pending):
        countdown = fanout_countdown(
            index,
            cost=WEBHOOK_RECONCILIATION_REPOSITORY_COST,
            burst_limit=WEBHOOK_RECONCILIATION_BURST,
            drip_rate=WEBHOOK_RECONCILIATION_PER_SECOND,
            force=force,
            forced_jitter_max_seconds=WEBHOOK_RECONCILIATION_FORCED_FANOUT_JITTER_MAX_SECONDS,
        )
        if countdown is None:
            update_repository_webhook.delay(integration_id, organization_id, repo.id)
        else:
            update_repository_webhook.apply_async(
                args=(integration_id, organization_id, repo.id), countdown=countdown
            )

    logger.info(
        "bitbucket.repository_webhooks.tasks_spawned",
        extra={**log_extra, "total_repositories": len(pending)},
    )
