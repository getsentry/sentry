from __future__ import annotations

import logging
from typing import Any, Protocol

from django.core.cache import cache
from scm import actions as scm_actions
from scm.errors import SCMCodedError
from scm.types import CompareCommitsProtocol, GetCommitsProtocol
from taskbroker_client.retry import Retry
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry import options
from sentry.constants import ObjectStatus
from sentry.integrations.atlassian_forge.client import ForgeTokenAuth
from sentry.integrations.atlassian_forge.installation import (
    FORGE_INSTALLATION_PAYLOAD_TTL,
    decrypt_installation_payload,
    report_stale_forge_tokens,
    store_forge_installation,
    was_uninstalled_after,
)
from sentry.integrations.base import IntegrationDomain
from sentry.integrations.bitbucket.client import BitbucketApiClient
from sentry.integrations.bitbucket.forge.migration import (
    MoveOutcome,
    find_connect_integrations_to_retire,
    find_connect_org_integrations,
    find_unfinished_moves,
    finish_move_to_forge,
    is_migration_enabled,
    move_org_integration_to_forge,
    retire_connect_integration,
)
from sentry.integrations.bitbucket.repository import bitbucket_scm
from sentry.integrations.bitbucket.webhook import store_commits, update_repo_name
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.services.repository import repository_service
from sentry.integrations.services.repository.serial import serialize_repository
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.metrics import IntegrationWebhookEvent, IntegrationWebhookEventType
from sentry.integrations.utils.webhook_viewer_context import webhook_viewer_context
from sentry.issues.action_log import ActionSource, GroupActionActor, action_context_scope
from sentry.models.repository import Repository
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.plugins.providers.integration_repository import get_integration_repository_provider
from sentry.scm.errors import to_api_error
from sentry.shared_integrations.exceptions import (
    ApiConnectionResetError,
    ApiError,
    ApiHostError,
    ApiRateLimitedError,
    ApiRetryError,
    ApiTimeoutError,
    ApiUnauthorized,
)
from sentry.silo.base import SiloMode
from sentry.tasks.base import instrumented_task
from sentry.taskworker.namespaces import integrations_control_tasks, integrations_tasks
from sentry.utils import redis
from sentry.utils.query import RangeQuerySetWrapper

logger = logging.getLogger(__name__)

PROVIDER = IntegrationProviderSlug.BITBUCKET.value
REPOSITORY_PROVIDER = f"integrations:{PROVIDER}"
# How often a Forge installation looks for organizations still linked through Connect.
CONNECT_ORGS_SEARCH_INTERVAL_SECONDS = 6 * 60 * 60
# Set on repos the integration can't reach, so the backfill stops retrying them.
WEBHOOK_UNAVAILABLE_KEY = "webhook_backfill_skipped"
BACKFILL_CURSOR_KEY = "bitbucket:webhook-backfill:cursor"
BACKFILL_CURSOR_TTL_SECONDS = 30 * 24 * 60 * 60
# Repo ids each run looks at past the cursor, so a run's scan stays bounded when few repos qualify.
BACKFILL_SCAN_WINDOW = 100_000


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.sync_forge_installation",
    namespace=integrations_control_tasks,
    # Atlassian grants an installation's API access a little after the install event.
    retry=Retry(times=5, delay=60, on=(ApiError,)),
    expires=FORGE_INSTALLATION_PAYLOAD_TTL,
    # A Bitbucket request can take up to 30 seconds.
    processing_deadline_duration=2 * 60,
    silo_mode=SiloMode.CONTROL,
)
def sync_forge_installation(key_id: str, encrypted_payload: str) -> None:
    """Record a workspace's Forge installation and system token on its integration,
    creating the integration on the first install."""
    payload = decrypt_installation_payload(key_id, encrypted_payload)
    workspace_uuid = payload["workspace_uuid"]
    if was_uninstalled_after(
        PROVIDER, payload["installation_id"], payload["system_token_expires_at"]
    ):
        return

    # Forge integrations are keyed by workspace UUID. Connect ones are keyed by the
    # Connect clientKey, so a workspace that has both gets a separate Forge integration.
    integration = Integration.objects.get_or_none(provider=PROVIDER, external_id=workspace_uuid)
    if integration is None:
        workspace = BitbucketApiClient(
            ForgeTokenAuth(payload["system_token"]), base_url=payload["api_base_url"]
        ).get_workspace(workspace_uuid)
        slug = workspace["slug"]
        integration, _ = Integration.objects.get_or_create(
            provider=PROVIDER,
            external_id=workspace_uuid,
            defaults={
                "name": slug,
                "metadata": {
                    "domain_name": f"bitbucket.org/{slug}",
                    "icon": ((workspace.get("links") or {}).get("avatar") or {}).get("href"),
                    "uuid": workspace_uuid,
                    "type": "team",
                },
            },
        )

    store_forge_installation(
        integration,
        provider=PROVIDER,
        forge={
            "workspace_uuid": workspace_uuid,
            "installation_id": payload["installation_id"],
            "api_base_url": payload["api_base_url"],
            "system_token": payload["system_token"],
            "system_token_expires_at": payload["system_token_expires_at"],
        },
        identity_key="workspace_uuid",
    )

    # Move the organizations that had the workspace through Connect. Finding them reads
    # every Bitbucket integration named like the workspace, so only look every few hours.
    # Looking again is what recovers a move that was paused, lost or out of retries.
    searched_key = f"bitbucket:forge:connect-orgs-searched:{integration.id}"
    if is_migration_enabled() and not cache.get(searched_key):
        for org_integration in find_connect_org_integrations(integration):
            move_connect_link_to_forge.delay(
                org_integration_id=org_integration.id, forge_integration_id=integration.id
            )
        # Only once every move is queued, so a run that dies before that starts over.
        cache.set(searched_key, True, CONNECT_ORGS_SEARCH_INTERVAL_SECONDS)
    # Every run, including the hourly one, picks up moves whose cell data didn't follow,
    # and Connect installations that weren't uninstalled yet.
    for org_integration_id in find_unfinished_moves(integration):
        finish_move_to_forge_task.delay(org_integration_id=org_integration_id)
    for connect_integration_id in find_connect_integrations_to_retire(integration):
        retire_connect_integration_task.delay(
            integration_id=connect_integration_id, forge_integration_id=integration.id
        )


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.move_connect_link_to_forge",
    namespace=integrations_control_tasks,
    # ProcessingDeadlineExceeded isn't an Exception.
    retry=Retry(times=5, delay=60, on=(Exception, ProcessingDeadlineExceeded)),
    # It calls Bitbucket, which can take up to 30 seconds, then the cell.
    processing_deadline_duration=2 * 60,
    silo_mode=SiloMode.CONTROL,
)
def move_connect_link_to_forge(org_integration_id: int, forge_integration_id: int) -> None:
    """Moves one organization's link from a workspace's Connect integration to its Forge
    integration, then its cell data."""
    outcome = move_org_integration_to_forge(
        org_integration_id, forge_integration_id, verify_connect=True
    )
    if outcome in (MoveOutcome.MOVED, MoveOutcome.ALREADY_MOVED):
        finish_move_to_forge_task.delay(org_integration_id=org_integration_id)


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.finish_move_to_forge",
    namespace=integrations_control_tasks,
    # The cell or Bitbucket may be briefly unreachable. Anything left is retried by the
    # hourly sync.
    retry=Retry(times=5, delay=60, on=(Exception,)),
    # Deleting the Connect webhooks makes one Bitbucket call per repository.
    processing_deadline_duration=15 * 60,
    silo_mode=SiloMode.CONTROL,
)
def finish_move_to_forge_task(org_integration_id: int) -> None:
    moved = finish_move_to_forge(org_integration_id)
    if moved is not None:
        connect_integration_id, forge_integration_id = moved
        retire_connect_integration_task.delay(
            integration_id=connect_integration_id, forge_integration_id=forge_integration_id
        )


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.retire_connect_integration",
    namespace=integrations_control_tasks,
    retry=Retry(times=5, delay=60, on=(ApiError,)),
    # A Bitbucket request can take up to 30 seconds.
    processing_deadline_duration=2 * 60,
    silo_mode=SiloMode.CONTROL,
)
def retire_connect_integration_task(integration_id: int, forge_integration_id: int) -> None:
    """Uninstalls a workspace's Connect app once every organization moved off it."""
    retire_connect_integration(integration_id, forge_integration_id)


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.find_stale_forge_tokens",
    namespace=integrations_control_tasks,
    silo_mode=SiloMode.CONTROL,
    processing_deadline_duration=15 * 60,
)
def find_stale_forge_tokens() -> None:
    """Reports Bitbucket integrations whose Forge installation stopped refreshing its
    token, most likely because the app was uninstalled."""
    report_stale_forge_tokens(PROVIDER)


# Bitbucket's commits API returns at most 100 commits a page.
MAX_PUSH_COMMITS = 100

# 401 is retried too: the stored token can expire between Forge's hourly refreshes.
_TRANSIENT_API_ERRORS = (
    ApiHostError,
    ApiRetryError,
    ApiTimeoutError,
    ApiRateLimitedError,
    ApiConnectionResetError,
    ApiUnauthorized,
)


def _is_transient(error: ApiError) -> bool:
    return isinstance(error, _TRANSIENT_API_ERRORS) or (error.code or 0) >= 500


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.store_forge_push_commits",
    namespace=integrations_tasks,
    retry=Retry(times=3, delay=60, on=(ApiError,)),
    silo_mode=SiloMode.CELL,
)
def store_forge_push_commits(
    integration_id: int,
    repository_ids: list[int],
    workspace_uuid: str,
    repository_uuid: str,
    after: str,
    before: str | None,
    commit_hashes: list[str],
) -> None:
    """Stores the commits of a Forge push event in each linked repository.

    Forge push events only carry each commit's hash, a possibly truncated message and
    the author's Atlassian account, so the commits are read from the commits API.
    """
    integration = integration_service.get_integration(
        integration_id=integration_id, status=ObjectStatus.ACTIVE
    )
    if integration is None:
        return
    repositories = list(
        Repository.objects.filter(
            id__in=repository_ids, integration_id=integration_id, status=ObjectStatus.ACTIVE
        )
    )
    if not repositories:
        return

    with IntegrationWebhookEvent(
        interaction_type=IntegrationWebhookEventType.PUSH,
        domain=IntegrationDomain.SOURCE_CODE_MANAGEMENT,
        provider_key=PROVIDER,
    ).capture() as lifecycle:
        try:
            scm = bitbucket_scm(
                repositories[0],
                integration_id,
                referrer="push-commits",
                # Addressed by UUID, so a renamed repository still resolves.
                name=f"{workspace_uuid}/{repository_uuid}",
            )
            assert isinstance(scm, GetCommitsProtocol)
            assert isinstance(scm, CompareCommitsProtocol)
            commits = _fetch_push_commits(scm, after, before, commit_hashes)
        except SCMCodedError as e:
            # Lost access, an unlinked organization or a bad request won't get better on a
            # retry, and none of them is a bug to report.
            error = to_api_error(e)
            lifecycle.record_halt(error)
            if _is_transient(error):
                raise error from e
            return
        if not commits:
            return
        full_name = (commits[0].get("repository") or {}).get("full_name")
        for repo in repositories:
            if full_name:
                update_repo_name(repo, full_name)
            with (
                webhook_viewer_context(repo.organization_id),
                action_context_scope(
                    ActionSource.BITBUCKET, GroupActionActor.org(repo.organization_id)
                ),
            ):
                store_commits(repo, repo.organization_id, commits)


class _PushCommitsSCM(GetCommitsProtocol, CompareCommitsProtocol, Protocol):
    pass


def _fetch_push_commits(
    scm: _PushCommitsSCM,
    after: str,
    before: str | None,
    commit_hashes: list[str],
) -> list[dict[str, Any]]:
    """The pushed commits from the commits API, newest first like the push.

    With `before`, that's the commits of `after` that `before` doesn't have, up to 100,
    which also covers the commits the push event left out. Without it, such as for a new
    branch, there's no telling where the push started, so only the pushed hashes are read:
    one page of the history of `after` usually holds them all, and any it misses, such as
    when the push has a merge, are read one by one.
    """
    if before is not None:
        compared = _compare_commits(scm, before, after)
        if compared is not None:
            return compared
    listed = _list_commits(scm, after, len(commit_hashes))
    found = {commit["hash"]: commit for commit in listed}
    for sha in commit_hashes:
        if sha not in found:
            # Unlike scm's get_commit, this doesn't also read the commit's diff.
            found.update({commit["hash"]: commit for commit in _list_commits(scm, sha, 1)})
    return [found[sha] for sha in commit_hashes if sha in found]


def _compare_commits(
    scm: CompareCommitsProtocol, before: str, after: str
) -> list[dict[str, Any]] | None:
    """The commits of `after` that `before` doesn't have, newest first. None if either is
    gone, such as `before` after a force push."""
    try:
        result = scm_actions.compare_commits(
            scm, before, after, {"per_page": MAX_PUSH_COMMITS}, include_diff=False
        )
    except SCMCodedError as e:
        if to_api_error(e).code == 404:
            return None
        raise
    commits: list[dict[str, Any]] = result["raw"]["data"]["values"]
    return commits


def _list_commits(scm: GetCommitsProtocol, sha: str, per_page: int) -> list[dict[str, Any]]:
    """Bitbucket's own commits, newest first from `sha`. Empty if it's gone since the push,
    such as after a force push."""
    try:
        result = scm_actions.get_commits(scm, sha, {"per_page": per_page})
    except SCMCodedError as e:
        if to_api_error(e).code == 404:
            return []
        raise
    commits: list[dict[str, Any]] = result["raw"]["data"]["values"]
    return commits


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.backfill_repository_webhooks",
    namespace=integrations_tasks,
    silo_mode=SiloMode.CELL,
    processing_deadline_duration=15 * 60,
)
def backfill_repository_webhooks() -> None:
    """Creates the repo webhooks that Bitbucket's hourly webhook limit kept us from creating.

    Each run looks at one window of repo ids past a cursor, and starts over after the last repo.
    """
    limit = options.get("bitbucket.webhook-backfill.hourly-limit")
    if limit <= 0:
        return
    client = redis.redis_clusters.get("default")
    start = int(client.get(BACKFILL_CURSOR_KEY) or 0)
    end = start + BACKFILL_SCAN_WINDOW
    # provider isn't indexed and config is JSON text, so bound the scan by primary key.
    window = Repository.objects.filter(
        id__gt=start, id__lte=end, provider=REPOSITORY_PROVIDER, status=ObjectStatus.ACTIVE
    )
    repos: list[Repository] = []
    for repo in RangeQuerySetWrapper(window, step=1000):
        if _needs_webhook(repo):
            repos.append(repo)
            if len(repos) == limit:
                break
    cursor = repos[-1].id if len(repos) == limit else end

    integrations: dict[int, RpcIntegration | None] = {}
    organizations: dict[int, RpcOrganization | None] = {}
    failed_integrations: set[int] = set()
    for repo in repos:
        integration_id = repo.integration_id
        if integration_id is None or integration_id in failed_integrations:
            continue
        if integration_id not in integrations:
            integrations[integration_id] = integration_service.get_integration(
                integration_id=integration_id, status=ObjectStatus.ACTIVE
            )
        if repo.organization_id not in organizations:
            organizations[repo.organization_id] = organization_service.get(id=repo.organization_id)
        integration = integrations[integration_id]
        organization = organizations[repo.organization_id]
        if integration is None or organization is None:
            continue

        try:
            get_integration_repository_provider(integration).on_create_repository(
                serialize_repository(repo), organization
            )
        except Exception as e:
            status = _error_status(e)
            if status == 429:
                # The limit may cover every workspace, so retry this repo on the next run.
                cursor = repo.id - 1
                break
            if status in (403, 404):
                repository_service.update_repository_config(
                    organization_id=repo.organization_id,
                    id=repo.id,
                    config_updates={WEBHOOK_UNAVAILABLE_KEY: status},
                    expected_config={"webhook_id": None},
                )
                continue
            logger.warning(
                "bitbucket.webhook_backfill.failed",
                exc_info=True,
                extra={
                    "organization_id": repo.organization_id,
                    "integration_id": integration_id,
                    "repository_id": repo.id,
                },
            )
            failed_integrations.add(integration_id)

    last_id = Repository.objects.order_by("-id").values_list("id", flat=True).first() or 0
    if cursor >= last_id:
        client.delete(BACKFILL_CURSOR_KEY)
    else:
        client.set(BACKFILL_CURSOR_KEY, cursor, ex=BACKFILL_CURSOR_TTL_SECONDS)


def _needs_webhook(repo: Repository) -> bool:
    return not repo.config.get("webhook_id") and not repo.config.get(WEBHOOK_UNAVAILABLE_KEY)


def _error_status(error: BaseException | None) -> int | None:
    # on_create_repository re-raises Bitbucket errors as IntegrationError, so read the
    # status from the error it wraps.
    while error is not None:
        if isinstance(error, ApiError):
            return error.code
        if isinstance(error, SCMCodedError):
            return to_api_error(error).code
        error = error.__cause__ or error.__context__
    return None
