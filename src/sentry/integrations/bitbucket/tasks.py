from __future__ import annotations

import logging
from itertools import takewhile
from typing import Any

from scm import actions as scm_actions
from scm.errors import SCMCodedError
from scm.types import GetCommitsProtocol
from taskbroker_client.retry import Retry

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
from sentry.integrations.bitbucket.repository import bitbucket_scm
from sentry.integrations.bitbucket.webhook import store_commits, update_repo_name
from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.metrics import IntegrationWebhookEvent, IntegrationWebhookEventType
from sentry.integrations.utils.webhook_viewer_context import webhook_viewer_context
from sentry.issues.action_log import ActionSource, GroupActionActor, action_context_scope
from sentry.models.repository import Repository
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

logger = logging.getLogger(__name__)

PROVIDER = IntegrationProviderSlug.BITBUCKET.value


@instrumented_task(
    name="sentry.integrations.bitbucket.tasks.sync_forge_installation",
    namespace=integrations_control_tasks,
    # Atlassian grants an installation's API access a little after the install event.
    retry=Retry(times=5, delay=60, on=(ApiError,)),
    expires=FORGE_INSTALLATION_PAYLOAD_TTL,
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
    truncated: bool = False,
) -> None:
    """Stores the commits of a Forge push event in each linked repository.

    Forge push events only carry each commit's hash, a possibly truncated message and
    the author's Atlassian account, so the commits are read from the commits API.
    `truncated` means the event left some of the pushed commits out.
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
            commits = _fetch_push_commits(scm, after, before, commit_hashes, truncated)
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


def _fetch_push_commits(
    scm: GetCommitsProtocol,
    after: str,
    before: str | None,
    commit_hashes: list[str],
    truncated: bool,
) -> list[dict[str, Any]]:
    """The pushed commits from the commits API, newest first like the push. One page of
    the history of `after` usually holds them all; any it misses, such as when the push
    has a merge, are read one by one.

    When the push left commits out, the rest come from that page, up to its 100 commits,
    stopping at `before`. Without `before` there's no telling where the push started.
    """
    from_listing = truncated and before is not None
    per_page = MAX_PUSH_COMMITS if from_listing else len(commit_hashes)
    listed = _list_commits(scm, after, per_page)
    if from_listing:
        listed = list(takewhile(lambda commit: commit["hash"] != before, listed))
    wanted = set(commit_hashes)
    found = {
        commit["hash"]: commit for commit in listed if from_listing or commit["hash"] in wanted
    }
    for sha in commit_hashes:
        if sha not in found:
            # Unlike scm's get_commit, this doesn't also read the commit's diff.
            found.update({commit["hash"]: commit for commit in _list_commits(scm, sha, 1)})
    order = [*found] if from_listing else commit_hashes
    return [found[sha] for sha in order if sha in found]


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
