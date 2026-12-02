from __future__ import annotations

import hashlib
import hmac
import inspect
import logging
import time
from abc import ABC
from collections.abc import Collection, Iterable, Mapping, MutableMapping, Sequence
from contextlib import nullcontext
from datetime import timezone
from typing import Any, ClassVar, Protocol

import orjson
import sentry_sdk
from dateutil.parser import parse as parse_date
from django.conf import settings
from django.db import IntegrityError, router, transaction
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from sentry_sdk import traces

from sentry import analytics
from sentry.analytics.events.pr_iteration_events import (
    AiAutofixPrIterationMissingPermissionsEvent,
)
from sentry.analytics.events.webhook_repository_created import WebHookRepositoryCreatedEvent
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, all_silo_endpoint
from sentry.constants import EXTENSION_LANGUAGE_MAP, ObjectStatus
from sentry.identity.services.identity.service import identity_service
from sentry.integrations.base import IntegrationDomain
from sentry.integrations.github.client import GitHubApiClient, GitHubBaseClient
from sentry.integrations.github.delivery_context import (
    DeliveryContextOutcome,
    GitHubDeliveryContext,
    delivery_context_fallback,
    record_delivery_context_outcome,
    resolve_delivery_context,
    shadow_delivery_context_outcome,
)
from sentry.integrations.github.webhook_types import (
    GITHUB_WEBHOOK_TYPE_HEADER_KEY,
    GithubWebhookType,
    InstallationRepositoriesEvent,
)
from sentry.integrations.models.external_actor import ExternalActor
from sentry.integrations.pipeline import ensure_integration
from sentry.integrations.services.integration.model import (
    RpcIntegration,
    RpcOrganizationIntegration,
)
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.services.repository.service import repository_service
from sentry.integrations.source_code_management.repo_rename import get_repo_rename
from sentry.integrations.source_code_management.repo_sync_status import (
    RepoSyncTrigger,
    record_sync_requested,
)
from sentry.integrations.source_code_management.webhook import SCMWebhook
from sentry.integrations.types import (
    ExternalActorSource,
    ExternalProviders,
    IntegrationProviderSlug,
)
from sentry.integrations.utils.metrics import IntegrationWebhookEvent, IntegrationWebhookEventType
from sentry.integrations.utils.scm_actors import find_user_for_scm_actor
from sentry.integrations.utils.scope import clear_organization_info
from sentry.integrations.utils.status_sync import PROVIDER_EVENT_TIME_KEY
from sentry.integrations.utils.sync import sync_group_assignee_inbound_by_external_actor
from sentry.integrations.utils.webhook_viewer_context import webhook_viewer_context
from sentry.issues.action_log import (
    ActionSource,
    GroupActionActor,
    action_context_scope,
)
from sentry.issues.action_log.request import resolve_action_actor
from sentry.models.commit import Commit
from sentry.models.commitauthor import COMMIT_AUTHOR_EMAIL_LENGTH, CommitAuthor
from sentry.models.commitfilechange import CommitFileChange, post_bulk_create
from sentry.models.organization import Organization
from sentry.models.pullrequest import PullRequestLifecycleState
from sentry.models.repository import Repository
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.plugins.providers.integration_repository import (
    RepoExistsError,
    get_integration_repository_provider,
)
from sentry.pr_metrics.lifecycle_mapping import (
    parse_scm_timestamp,
    pull_request_lifecycle_state_from_github,
    update_pull_request_from_scm_snapshot,
)
from sentry.pr_metrics.webhooks import handle_activity as pr_metrics_handle_activity
from sentry.pr_metrics.webhooks import handle_attribution as pr_metrics_handle_attribution
from sentry.pr_metrics.webhooks import handle_check_run as pr_metrics_handle_check_run
from sentry.pr_metrics.webhooks import handle_check_suite as pr_metrics_handle_check_suite
from sentry.pr_metrics.webhooks import handle_comment as pr_metrics_handle_comment
from sentry.pr_metrics.webhooks import handle_emission as pr_metrics_handle_emission
from sentry.pr_metrics.webhooks import handle_metrics as pr_metrics_handle_metrics
from sentry.pr_metrics.webhooks import handle_review as pr_metrics_handle_review
from sentry.pr_metrics.webhooks import handle_review_comment as pr_metrics_handle_review_comment
from sentry.pr_metrics.webhooks import handle_review_thread as pr_metrics_handle_review_thread
from sentry.preprod.vcs.webhooks import handle_preprod_check_run_event
from sentry.scm.private.stream_producer import produce_event_to_scm_stream
from sentry.seer.autofix.pr_iteration.mention import handle_issue_comment_for_autofix_iteration
from sentry.seer.autofix.webhooks import (
    handle_github_pr_webhook_for_autofix,
    handle_pull_requests_merged_milestone,
)
from sentry.seer.code_review.contributor_seats import (
    record_contributor_action,
    track_contributor_seat,
)
from sentry.seer.code_review.utils import get_pr_author_id
from sentry.seer.code_review.webhooks.handlers import (
    handle_webhook_event as code_review_handle_webhook_event,
)
from sentry.shared_integrations.exceptions import ApiError
from sentry.silo.base import SiloMode
from sentry.users.services.user.service import user_service
from sentry.utils import metrics

from .integration import GitHubIntegrationProvider
from .repository import GitHubRepositoryProvider
from .tasks.query_commit_author_public_emails import query_commit_author_public_emails
from .types import IssueEvenntWebhookActionType

logger = logging.getLogger("sentry.webhooks")


# Functions that process webhook events need to have this signature.
# This is used to type check the webhook processors.
class WebhookProcessor(Protocol):
    def __call__(
        self,
        *,
        # This comes from the X-GitHub-Event header
        github_event: GithubWebhookType,
        # This comes from the webhook payload
        event: Mapping[str, Any],
        organization: Organization,
        repo: Repository,
        integration: RpcIntegration | None = None,
        **kwargs: Any,
    ) -> None: ...


def get_github_external_id(event: Mapping[str, Any], host: str | None = None) -> str | None:
    external_id: str | None = event.get("installation", {}).get("id")
    return f"{host}:{external_id}" if host else external_id


def get_scm_stream_extra(
    event: Mapping[str, Any],
) -> dict[str, str | None | bool | int | float]:
    """Identifiers an SCM-stream listener needs to resolve org/integration/repo context,
    surfaced so listeners don't have to re-parse the raw event body."""
    return {
        "installation_id": event.get("installation", {}).get("id"),
        "repository_id": event.get("repository", {}).get("id"),
    }


def get_file_language(filename: str) -> str | None:
    extension = filename.split(".")[-1]
    language = None
    if extension != filename:
        language = EXTENSION_LANGUAGE_MAP.get(extension)

    return language


def _handle_pr_webhook_for_autofix_processor(
    *,
    github_event: GithubWebhookType,
    event: Mapping[str, Any],
    organization: Organization,
    repo: Repository,
    **kwargs: Any,
) -> None:
    """
    Adapter to make handle_github_pr_webhook_for_autofix work with standard processor signature.

    This extracts the required parameters from the standardized webhook processor format
    and calls the legacy autofix handler with its expected signature.
    """
    pull_request = event.get("pull_request")
    if not pull_request:
        return

    action = event.get("action")
    user = pull_request.get("user")

    if organization and action and user:
        # Because we require that the sentry github integration be installed for autofix, we can piggyback
        # on this webhook for autofix for now. We may move to a separate autofix github integration in the future
        handle_github_pr_webhook_for_autofix(organization, action, pull_request, user, repo.id)


def _track_contributor_action_processor(
    *,
    github_event: GithubWebhookType,
    event: Mapping[str, Any],
    organization: Organization,
    repo: Repository,
    integration: RpcIntegration | None = None,
    **kwargs: Any,
) -> None:
    if integration is None:
        return

    pull_request = event.get("pull_request")
    author_id = get_pr_author_id(event)
    if not pull_request or author_id is None:
        return

    try:
        is_private = pull_request["head"]["repo"]["private"]
    except (KeyError, AttributeError, TypeError):
        is_private = False

    record_contributor_action(
        organization=organization,
        repo=repo,
        integration=integration,
        user_id=author_id,
        user_username=(pull_request.get("user") or {}).get("login"),
        pr_number=pull_request["number"],
        is_opened=event.get("action") == "opened",
        logs_extra={"github_event_action": event.get("action")},
        tags={"is_private": is_private},
    )


class GitHubWebhook(SCMWebhook, ABC):
    """
    Base class for GitHub webhooks handled in cell silos.
    """

    EVENT_TYPE: IntegrationWebhookEventType
    # When subclassing, add your webhook event processor here.
    WEBHOOK_EVENT_PROCESSORS: tuple[WebhookProcessor, ...] = ()

    USES_DELIVERY_CONTEXT: ClassVar[bool] = False
    """
    Whether a cell may run this handler on the routing context control signed onto
    the delivery, instead of asking control for the integration. The processors
    then get `integration=None`, so this is only for a handler whose processors do
    not read the integration and that has no `_handle` of its own.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not inspect.isabstract(cls) and not hasattr(cls, "EVENT_TYPE"):
            raise TypeError(f"{cls.__name__} must define EVENT_TYPE class attribute")
        if cls.USES_DELIVERY_CONTEXT and cls._handle is not GitHubWebhook._handle:
            raise TypeError(
                f"{cls.__name__} overrides _handle, which needs an integration, "
                "so it cannot set USES_DELIVERY_CONTEXT"
            )

    @property
    def event_type(self) -> IntegrationWebhookEventType:
        return self.EVENT_TYPE

    @property
    def provider(self) -> str:
        return IntegrationProviderSlug.GITHUB.value

    # _handle() is needed by _call() in the base class.
    # subclasses can now just add their function to the WEBHOOK_EVENT_PROCESSORS tuple
    # without needing to implement _handle()
    def _handle(
        self,
        github_event: GithubWebhookType,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        organization: Organization,
        repo: Repository,
        **kwargs: Any,
    ) -> None:
        self._run_processors(
            github_event=github_event,
            integration=integration,
            event=event,
            organization=organization,
            repo=repo,
            **kwargs,
        )

    def _run_processors(
        self,
        *,
        github_event: GithubWebhookType,
        integration: RpcIntegration | None,
        event: Mapping[str, Any],
        organization: Organization,
        repo: Repository,
        **kwargs: Any,
    ) -> None:
        for processor in self.WEBHOOK_EVENT_PROCESSORS:
            try:
                processor(
                    github_event=github_event,
                    event=event,
                    integration=integration,
                    organization=organization,
                    repo=repo,
                    **kwargs,
                )
            except Exception as e:
                # Continue processing other processors even if one fails.
                logger.warning(
                    "github.webhook.processor.error",
                    extra={"event_type": self.event_type.value, "error": str(e)},
                )
                metrics.incr(
                    "github.webhook.processor.error",
                    tags={"event_type": self.event_type.value},
                    sample_rate=1.0,
                )
                continue

    def __call__(self, event: Mapping[str, Any], **kwargs: Any) -> None:
        github_event = kwargs["github_event"]
        github_delivery_id = kwargs.get("github_delivery_id")
        external_id = get_github_external_id(event=event, host=kwargs.get("host"))
        delivery_context: GitHubDeliveryContext | None = None
        if self.USES_DELIVERY_CONTEXT:
            delivery_context = kwargs.get("delivery_context")

        if delivery_context is not None and delivery_context.enforce and "repository" in event:
            orgs, repos_qs = self._matching_repositories(event, delivery_context.organization_ids)
            repos = list(repos_qs)
            fallback = delivery_context_fallback(repos, delivery_context.integration_id)
            record_delivery_context_outcome(fallback or DeliveryContextOutcome.USED, github_event)
            if fallback is None:
                self._handle_repositories(
                    repos,
                    orgs=orgs,
                    event=event,
                    github_event=github_event,
                    github_delivery_id=github_delivery_id,
                    integration=None,
                )
                return
            # Nothing has been touched. Carry on as if there were no context.

        result = integration_service.organization_contexts(
            external_id=external_id, provider=self.provider
        )
        integration = result.integration
        installs = result.organization_integrations

        if integration is None or not installs:
            # It seems possible for the GH or GHE app to be installed on their
            # end, but the integration to not exist. Possibly from deleting in
            # Sentry first or from a failed install flow (where the integration
            # didn't get created in the first place)
            logger.info(
                "github.missing-integration",
                extra={
                    "action": event.get("action"),
                    "repository": event.get("repository", {}).get("full_name", None),
                    "external_id": str(external_id),
                },
            )
            metrics.incr("github.webhook.integration_does_not_exist")
            if delivery_context is not None and not delivery_context.enforce:
                # Control resolved an integration when it queued this.
                record_delivery_context_outcome(
                    DeliveryContextOutcome.SHADOW_MISMATCH, github_event
                )
            return

        if "repository" in event:
            organization_ids = [install.organization_id for install in installs]
            orgs, repos_qs = self._matching_repositories(event, organization_ids)
            repos = list(repos_qs)

            if delivery_context is not None and not delivery_context.enforce:
                record_delivery_context_outcome(
                    shadow_delivery_context_outcome(
                        delivery_context,
                        integration_id=integration.id,
                        organization_ids=organization_ids,
                        local_organization_ids=orgs.keys(),
                        repos=repos,
                    ),
                    github_event,
                )

            if not repos:
                provider = get_integration_repository_provider(integration)

                config = {
                    "integration_id": integration.id,
                    "external_id": str(event["repository"]["id"]),
                    "identifier": event.get("repository", {}).get("full_name", None),
                }

                for org in orgs.values():
                    rpc_org = serialize_rpc_organization(org)

                    try:
                        _, repo = provider.create_repository(
                            repo_config=config, organization=rpc_org
                        )
                    except RepoExistsError:
                        metrics.incr("sentry.integration_repo_provider.repo_exists")
                        continue

                    analytics.record(
                        WebHookRepositoryCreatedEvent(
                            organization_id=org.id,
                            repository_id=repo.id,
                            integration=IntegrationProviderSlug.GITHUB.value,
                        )
                    )
                    metrics.incr("github.webhook.repository_created")

                repos = list(repos_qs.all())

            self._handle_repositories(
                repos,
                orgs=orgs,
                event=event,
                github_event=github_event,
                github_delivery_id=github_delivery_id,
                integration=integration,
            )

    def _matching_repositories(
        self, event: Mapping[str, Any], organization_ids: Collection[int]
    ) -> tuple[dict[int, Organization], QuerySet[Repository]]:
        """Which of the organizations this cell has, and their repositories the event
        is about."""
        orgs = {org.id: org for org in Organization.objects.filter(id__in=organization_ids)}
        repos_qs = Repository.objects.filter(
            organization_id__in=orgs.keys(),
            provider=f"integrations:{self.provider}",
            external_id=str(event["repository"]["id"]),
        )
        return orgs, repos_qs

    def _handle_repositories(
        self,
        repos: Iterable[Repository],
        *,
        orgs: Mapping[int, Organization],
        event: Mapping[str, Any],
        github_event: GithubWebhookType,
        github_delivery_id: str | None,
        integration: RpcIntegration | None,
    ) -> None:
        """Run the handler for each repository. `integration` is None when the
        organizations came from the delivery context rather than from control."""
        for repo in repos:
            if repo.status == ObjectStatus.HIDDEN:
                continue
            self.update_repo_data(repo, event)
            with webhook_viewer_context(repo.organization_id):
                if integration is None:
                    # Only a USES_DELIVERY_CONTEXT handler gets here, and it has no
                    # `_handle` of its own to skip.
                    self._run_processors(
                        github_event=github_event,
                        integration=None,
                        event=event,
                        organization=orgs[repo.organization_id],
                        repo=repo,
                        github_delivery_id=github_delivery_id,
                    )
                else:
                    self._handle(
                        github_event=github_event,
                        integration=integration,
                        event=event,
                        organization=orgs[repo.organization_id],
                        repo=repo,
                        github_delivery_id=github_delivery_id,
                    )

    def update_repo_data(self, repo: Repository, event: Mapping[str, Any]) -> None:
        """
        Given a webhook payload, update stored repo data if needed.

        Assumes a 'repository' key in event payload, with certain subkeys.
        Rework this if that stops being a safe assumption.

        XXX(meredith): In it's current state, this tends to cause a lot of
        IntegrityErrors when we try to update the repo. Those would need to
        be handled should we decided to add this back in. Keeping the method
        for now, even though it's not currently used.
        """

        name_from_event = event["repository"]["full_name"]
        url_from_event = event["repository"]["html_url"]

        rename = get_repo_rename(repo, name=name_from_event, url=url_from_event)
        if rename is not None:
            try:
                repo.update(**rename)
            except IntegrityError:
                logger.warning(
                    "github.webhook.update_repo_data.integrity_error",
                    extra={
                        "repo_id": repo.id,
                        "new_name": name_from_event,
                        "new_url": url_from_event,
                        "old_name": repo.name,
                        "old_url": repo.url,
                    },
                )
                pass

    def is_anonymous_email(self, email: str) -> bool:
        return email[-25:] == "@users.noreply.github.com"

    def get_external_id(self, username: str) -> str:
        return f"github:{username}"

    def get_idp_external_id(self, integration: RpcIntegration, host: str | None = None) -> str:
        return str(settings.SENTRY_GITHUB_APP_ID)

    def maybe_create_external_actor(
        self,
        *,
        integration: RpcIntegration,
        organization: Organization,
        commit_author: CommitAuthor,
        gh_username: str | None,
        gh_user_id: str | int | None = None,
    ) -> None:
        """
        For a newly created CommitAuthor, create the matching GitHub ExternalActor
        mapping when we can confidently tie the author to a single Sentry user.

        We only create a mapping when:
        - the commit author has a GitHub username,
        - the email is not an anonymous GitHub noreply address, and
        - the email resolves to exactly one verified member of the organization.
        """
        if not gh_username:
            return

        if self.is_anonymous_email(commit_author.email):
            return

        users = commit_author.find_users()
        # Only create a mapping when the email unambiguously resolves to a
        # single Sentry user, otherwise we risk linking the wrong account.
        if len(users) != 1:
            return
        user = users[0]

        if integration.provider == IntegrationProviderSlug.GITHUB_ENTERPRISE.value:
            provider = ExternalProviders.GITHUB_ENTERPRISE.value
        else:
            provider = ExternalProviders.GITHUB.value

        external_name = f"@{gh_username.lstrip('@')}"

        # GitHub usernames are case-insensitive, and mapping resolution elsewhere
        # matches on external_name__iexact. Match the same way here so we don't
        # create a casing-variant duplicate (e.g. @User vs @user) that would split
        # assignment/codeowner resolution. The __iexact lookup is used only for the
        # match; the actual (case-preserving) value is written via defaults.
        ExternalActor.objects.get_or_create(
            organization_id=organization.id,
            provider=provider,
            external_name__iexact=external_name,
            user_id=user.id,
            defaults={
                "external_name": external_name,
                "integration_id": integration.id,
                "external_id": str(gh_user_id) if gh_user_id else None,
                "source": ExternalActorSource.COMMIT_AUTHOR.value,
            },
        )


class InstallationEventWebhook(GitHubWebhook):
    """
    Unlike other GitHub webhooks, installation webhooks are handled in control silo.

    https://developer.github.com/v3/activity/events/types/#installationevent
    """

    EVENT_TYPE = IntegrationWebhookEventType.INSTALLATION

    def __call__(self, event: Mapping[str, Any], **kwargs: Any) -> None:
        installation = event["installation"]

        if not installation:
            return

        if event["action"] == "created":
            state = {
                "installation_id": event["installation"]["id"],
                "sender": {
                    "id": event["sender"]["id"],
                    "login": event["sender"]["login"],
                },
            }
            data = GitHubIntegrationProvider().build_integration(state)
            ensure_integration(IntegrationProviderSlug.GITHUB.value, data)

        if event["action"] == "new_permissions_accepted":
            self._handle_new_permissions_accepted(event, **kwargs)
            return

        if event["action"] == "deleted":
            external_id = event["installation"]["id"]
            if host := kwargs.get("host"):
                external_id = "{}:{}".format(host, event["installation"]["id"])
            result = integration_service.organization_contexts(
                provider=self.provider,
                external_id=external_id,
            )
            integration = result.integration
            org_integrations = result.organization_integrations

            if integration is not None:
                self._handle_organization_deletion(
                    integration, event, org_integrations=org_integrations
                )
            else:
                # It seems possible for the GH or GHE app to be installed on their
                # end, but the integration to not exist. Possibly from deleting in
                # Sentry first or from a failed install flow (where the integration
                # didn't get created in the first place)
                logger.warning(
                    "github.deletion-missing-integration",
                    extra={
                        "action": event["action"],
                        "installation_name": installation["account"]["login"],
                        "external_id": str(external_id),
                    },
                )

    def _handle_new_permissions_accepted(self, event: Mapping[str, Any], **kwargs: Any) -> None:
        external_id = event["installation"]["id"]
        if host := kwargs.get("host"):
            external_id = "{}:{}".format(host, event["installation"]["id"])

        result = integration_service.organization_contexts(
            provider=self.provider,
            external_id=external_id,
        )
        integration = result.integration
        if integration is None:
            logger.warning(
                "github.new-permissions-missing-integration",
                extra={
                    "action": event["action"],
                    "installation_name": event["installation"]["account"]["login"],
                    "external_id": str(external_id),
                },
            )
            return

        # Expire the stored access token so the refresh below persists the
        # permissions GitHub returns with the newly scoped token.
        metadata = {
            **integration.metadata,
            "access_token": None,
            "expires_at": None,
        }
        updated = integration_service.update_integration(
            integration_id=integration.id, metadata=metadata
        )
        if updated is None:
            logger.warning(
                "github.new-permissions-integration-update-failed",
                extra={"integration_id": integration.id, "external_id": str(external_id)},
            )
            return

        logger.info(
            "InstallationEventWebhook._handle_new_permissions_accepted",
            extra={
                "external_id": str(external_id),
                "integration_id": integration.id,
            },
        )

        for organization_integration in result.organization_integrations:
            try:
                analytics.record(
                    AiAutofixPrIterationMissingPermissionsEvent(
                        action="permissions_accepted",
                        organization_id=organization_integration.organization_id,
                        integration_id=integration.id,
                    )
                )
            except Exception:
                logger.exception(
                    "github.new-permissions-analytics-failed",
                    extra={
                        "organization_id": organization_integration.organization_id,
                        "integration_id": integration.id,
                    },
                )

        # Eagerly refresh the token so it's valid immediately and the stored
        # permissions are confirmed against GitHub. Non-fatal: the token also
        # refreshes lazily on the next request if this fails.
        try:
            self._get_token_refresh_client(updated).get_access_token()
        except Exception:
            logger.exception(
                "github.new-permissions-token-refresh-failed",
                extra={"integration_id": integration.id, "external_id": str(external_id)},
            )

    def _get_token_refresh_client(self, integration: RpcIntegration) -> GitHubBaseClient:
        return GitHubApiClient(integration=integration)

    def _handle_organization_deletion(
        self,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        org_integrations: Sequence[RpcOrganizationIntegration],
    ) -> None:
        org_ids = [oi.organization_id for oi in org_integrations]

        logger.info(
            "InstallationEventWebhook._handle_delete",
            extra={
                "external_id": event["installation"]["id"],
                "integration_id": integration.id,
                "organization_id_list": org_ids,
            },
        )
        integration_service.update_integration(
            integration_id=integration.id, status=ObjectStatus.DISABLED
        )
        for organization_id in org_ids:
            repository_service.disable_repositories_for_integration(
                organization_id=organization_id,
                provider=f"integrations:{self.provider}",
                integration_id=integration.id,
            )


class InstallationRepositoriesEventWebhook(GitHubWebhook):
    """
    Handles installation_repositories events when repos are added to or
    removed from the GitHub App installation. Runs in control silo.

    https://docs.github.com/en/webhooks/webhook-events-and-payloads#installation_repositories
    """

    EVENT_TYPE = IntegrationWebhookEventType.INSTALLATION_REPOSITORIES

    def __call__(  # type: ignore[override]
        self, event: InstallationRepositoriesEvent, host: str | None = None, **kwargs: Any
    ) -> None:
        external_id = get_github_external_id(event=event, host=host)
        if external_id is None:
            return

        result = integration_service.organization_contexts(
            provider=self.provider,
            external_id=external_id,
        )
        integration = result.integration

        if integration is None:
            logger.warning(
                "github.installation_repositories.missing_integration",
                extra={"external_id": str(external_id)},
            )
            return

        action = event["action"]
        repos_added = event["repositories_added"]
        repos_removed = event["repositories_removed"]
        repository_selection = event["repository_selection"]

        if not repos_added and not repos_removed:
            return

        from .tasks.sync_repos_on_install_change import sync_repos_on_install_change

        if repos_added:
            for org_integration in result.organization_integrations:
                record_sync_requested(
                    org_integration.organization_id, integration.id, RepoSyncTrigger.WEBHOOK
                )
        sync_repos_on_install_change.apply_async(
            kwargs={
                "integration_id": integration.id,
                "action": action,
                "repos_added": repos_added,
                "repos_removed": repos_removed,
                "repository_selection": repository_selection,
            }
        )


class PushEventWebhook(GitHubWebhook):
    """https://developer.github.com/v3/activity/events/types/#pushevent"""

    EVENT_TYPE = IntegrationWebhookEventType.PUSH

    def should_ignore_commit(self, commit: Mapping[str, Any]) -> bool:
        return GitHubRepositoryProvider.should_ignore_commit(commit["message"])

    def _handle(
        self,
        github_event: GithubWebhookType,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        organization: Organization,
        repo: Repository,
        **kwargs: Any,
    ) -> None:
        authors = {}
        client = integration.get_installation(organization_id=organization.id).get_client()
        gh_username_cache: MutableMapping[str, str | None] = {}

        languages = set()
        for commit in event["commits"]:
            if not commit["distinct"]:
                continue

            if self.should_ignore_commit(commit):
                continue

            author_email = commit["author"]["email"]
            if "@" not in author_email:
                author_email = f"{author_email[:65]}@localhost"
            # try to figure out who anonymous emails are
            elif self.is_anonymous_email(author_email):
                gh_username: str | None = commit["author"].get("username")
                # bot users don't have usernames
                if gh_username:
                    external_id = self.get_external_id(gh_username)
                    if gh_username in gh_username_cache:
                        author_email = gh_username_cache[gh_username] or author_email
                    else:
                        try:
                            commit_author = CommitAuthor.objects.get(
                                external_id=external_id, organization_id=organization.id
                            )
                        except CommitAuthor.DoesNotExist:
                            commit_author = None

                        if commit_author is not None and not self.is_anonymous_email(
                            commit_author.email
                        ):
                            author_email = commit_author.email
                            gh_username_cache[gh_username] = author_email
                        else:
                            try:
                                gh_user = client.get_user(gh_username)
                            except ApiError:
                                logger.warning("Github user is missing.")
                            else:
                                # even if we can't find a user, set to none so we
                                # don't re-query
                                gh_username_cache[gh_username] = None
                                identity_user = None
                                # TODO(hybrid-cloud): Combine into a single RPC call if possible
                                identity = identity_service.get_identity(
                                    filter={
                                        "identity_ext_id": gh_user["id"],
                                        "provider_type": self.provider,
                                        "provider_ext_id": self.get_idp_external_id(
                                            integration, kwargs.get("host")
                                        ),
                                    }
                                )
                                if identity is not None:
                                    identity_user = user_service.get_user(user_id=identity.user_id)
                                if identity_user is not None:
                                    author_email = identity_user.email
                                    gh_username_cache[gh_username] = author_email
                                    if commit_author is not None:
                                        try:
                                            with transaction.atomic(
                                                router.db_for_write(CommitAuthor)
                                            ):
                                                commit_author.update(
                                                    email=author_email, external_id=external_id
                                                )
                                        except IntegrityError:
                                            pass

                        if commit_author is not None:
                            authors[author_email] = commit_author

            if len(author_email) > COMMIT_AUTHOR_EMAIL_LENGTH:
                author = None
            else:
                if author_email not in authors:
                    author, author_created = CommitAuthor.objects.get_or_create(
                        organization_id=organization.id,
                        email=author_email,
                        defaults={"name": commit["author"]["name"][:128]},
                    )
                    authors[author_email] = author
                else:
                    # Reuse the author we already resolved earlier in this push. A
                    # later commit can still carry information (e.g. a GitHub
                    # username) that the first commit for this email was missing, so
                    # we continue through the upsert logic below rather than stopping
                    # here.
                    author = authors[author_email]
                    author_created = False

                update_kwargs = {}

                if author.name != commit["author"]["name"][:128]:
                    update_kwargs["name"] = commit["author"]["name"][:128]

                gh_username = commit["author"].get("username")
                if gh_username:
                    external_id = self.get_external_id(gh_username)
                    if author.external_id != external_id and not self.is_anonymous_email(
                        author.email
                    ):
                        update_kwargs["external_id"] = external_id

                if update_kwargs:
                    try:
                        with transaction.atomic(router.db_for_write(CommitAuthor)):
                            author.update(**update_kwargs)
                    except IntegrityError:
                        pass

                # Create the ExternalActor mapping when the author was just created or
                # when we've only now associated a GitHub username with an existing
                # author. GitHub omits the commit author's username when the email is
                # not tied to a GitHub account, so an author created by an earlier
                # commit (in this push or a previous one) may not gain its username
                # until a later commit. Gating solely on creation would skip those
                # authors forever.
                if author_created or "external_id" in update_kwargs:
                    try:
                        self.maybe_create_external_actor(
                            integration=integration,
                            organization=organization,
                            commit_author=author,
                            gh_username=gh_username,
                        )
                    except Exception:
                        # Never let external actor creation disrupt the main webhook flow.
                        logger.exception(
                            "github.webhook.external_actor.error",
                            extra={"organization_id": organization.id},
                        )

            if author:
                author.preload_users()
            try:
                with transaction.atomic(router.db_for_write(Commit)):
                    c = Commit.objects.create(
                        organization_id=organization.id,
                        repository_id=repo.id,
                        key=commit["id"],
                        message=commit["message"],
                        author=author,
                        date_added=parse_date(commit["timestamp"]).astimezone(timezone.utc),
                    )

                    file_changes: list[CommitFileChange] = []

                    for fname in commit["added"]:
                        languages.add(get_file_language(fname))
                        file_changes.append(
                            CommitFileChange(
                                organization_id=organization.id,
                                commit_id=c.id,
                                filename=fname,
                                type="A",
                            )
                        )

                    for fname in commit["removed"]:
                        languages.add(get_file_language(fname))
                        file_changes.append(
                            CommitFileChange(
                                organization_id=organization.id,
                                commit_id=c.id,
                                filename=fname,
                                type="D",
                            )
                        )

                    for fname in commit["modified"]:
                        languages.add(get_file_language(fname))
                        file_changes.append(
                            CommitFileChange(
                                organization_id=organization.id,
                                commit_id=c.id,
                                filename=fname,
                                type="M",
                            )
                        )

                    if file_changes:
                        CommitFileChange.objects.bulk_create(file_changes)
                        post_bulk_create(file_changes)

            except IntegrityError:
                pass

        languages.discard(None)
        repo.languages = list(
            set(repo.languages or []).union({lang for lang in languages if lang is not None})
        )
        repo.save()

        # Hand the authors seen in this push off to an async task to look up
        # their public profile email and (maybe) create ExternalActor mappings.
        # The task is gated by CommitAuthor.public_email_queried_at, so re-seeing
        # a recent author is cheap; we don't need them to be brand-new.
        if authors and integration.provider in (
            IntegrationProviderSlug.GITHUB.value,
            IntegrationProviderSlug.GITHUB_ENTERPRISE.value,
        ):
            query_commit_author_public_emails.apply_async(
                kwargs={
                    "organization_id": organization.id,
                    "integration_id": integration.id,
                    "commit_author_ids": sorted(author.id for author in authors.values()),
                }
            )


class IssuesEventWebhook(GitHubWebhook):
    """https://developer.github.com/v3/activity/events/types/#issuesevent"""

    # Inbound sync because we are handling assignment and status changes.
    EVENT_TYPE = IntegrationWebhookEventType.INBOUND_SYNC

    def _handle(
        self,
        github_event: GithubWebhookType,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        organization: Organization,
        repo: Repository,
        **kwargs: Any,
    ) -> None:
        """
        Handle GitHub issue events, particularly assignment and status changes.
        """

        action = event.get("action")

        external_issue_key = self._extract_issue_key(integration, event)

        if not external_issue_key:
            logger.warning(
                "github.webhook.issues.missing-external-issue-key",
                extra={
                    "integration_id": integration.id,
                    "action": action,
                },
            )
            return

        # Route to appropriate handler based on action
        if action in [
            IssueEvenntWebhookActionType.ASSIGNED.value,
            IssueEvenntWebhookActionType.UNASSIGNED.value,
        ]:
            self._handle_assignment(integration, event, external_issue_key, action)
        elif action in [
            IssueEvenntWebhookActionType.CLOSED.value,
            IssueEvenntWebhookActionType.REOPENED.value,
        ]:
            self._handle_status_change(
                integration,
                external_issue_key,
                action,
                event.get("issue", {}).get("updated_at"),
            )

    def _handle_assignment(
        self,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        external_issue_key: str,
        action: str,
    ) -> None:
        """
        Handle issue assignment and unassignment events.

        When switching assignees, GitHub sends two webhooks (assigned and unassigned) in
        non-deterministic order. To avoid race conditions, we sync based on the current
        state in issue.assignees rather than the delta in the assignee field, and pass
        `issue.updated_at` along so stale deliveries can be dropped.

        Args:
            integration: The GitHub integration
            event: The webhook event payload
            external_issue_key: The formatted issue key
            action: The action type ('assigned' or 'unassigned')
        """
        # Use issue.assignees (current state) instead of assignee (delta) to avoid race conditions
        issue = event.get("issue", {})
        assignees = issue.get("assignees", [])
        updated_at = issue.get("updated_at")

        # If there are no assignees, deassign
        if not assignees:
            sync_group_assignee_inbound_by_external_actor(
                integration=integration,
                external_user_name="",  # Not used for deassignment
                external_issue_key=external_issue_key,
                assign=False,
                provider_event_updated_at=updated_at,
            )
            logger.info(
                "github.webhook.assignment.synced",
                extra={
                    "integration_id": integration.id,
                    "external_issue_key": external_issue_key,
                    "assignee_name": None,
                    "action": "deassigned",
                },
            )
            return

        # GitHub supports multiple assignees, but Sentry currently only supports one
        # Take the first assignee from the current state
        first_assignee = assignees[0]
        assignee_gh_name = first_assignee.get("login")

        if not assignee_gh_name:
            logger.warning(
                "github.webhook.missing-assignee",
                extra={
                    "integration_id": integration.id,
                    "external_issue_key": external_issue_key,
                    "action": action,
                },
            )
            return

        # Sentry uses the @username format for assignees
        assignee_name = f"@{assignee_gh_name}"

        sync_group_assignee_inbound_by_external_actor(
            integration=integration,
            external_user_name=assignee_name,
            external_issue_key=external_issue_key,
            assign=True,
            provider_event_updated_at=updated_at,
        )

        logger.info(
            "github.webhook.assignment.synced",
            extra={
                "integration_id": integration.id,
                "external_issue_key": external_issue_key,
                "assignee_name": assignee_name,
                "action": action,
                "total_assignees": len(assignees),
            },
        )

    def _handle_status_change(
        self,
        integration: RpcIntegration,
        external_issue_key: str,
        action: str,
        updated_at: str | None,
    ) -> None:
        """
        Handle issue status changes (closed/reopened).

        Args:
            integration: The GitHub integration
            external_issue_key: The formatted issue key
            action: The action type ('closed' or 'reopened')
            updated_at: GitHub's own timestamp, used to order deliveries
        """
        org_integrations = integration_service.get_organization_integrations(
            integration_id=integration.id,
            providers=[integration.provider],
            status=ObjectStatus.ACTIVE,
        )

        for oi in org_integrations:
            installation = integration.get_installation(oi.organization_id)

            if hasattr(installation, "sync_status_inbound"):
                installation.sync_status_inbound(
                    external_issue_key,
                    {"action": action, PROVIDER_EVENT_TIME_KEY: updated_at},
                )

                logger.info(
                    "github.webhook.status-change.synced",
                    extra={
                        "integration_id": integration.id,
                        "organization_id": oi.organization_id,
                        "external_issue_key": external_issue_key,
                        "action": action,
                    },
                )

    def _extract_issue_key(
        self, integration: RpcIntegration, event: Mapping[str, Any]
    ) -> str | None:
        """
        Extract and validate the external issue key from the event.

        Returns the external issue key in format 'repo_full_name#issue_number' or None if invalid.
        """
        issue = event.get("issue", {})
        repository = event.get("repository", {})
        repo_full_name = repository.get("full_name")
        issue_number = issue.get("number")

        if not repo_full_name or not issue_number:
            logger.warning(
                "github.webhook.missing-data",
                extra={
                    "integration_id": integration.id,
                    "repo": repo_full_name,
                    "issue_number": issue_number,
                    "action": event.get("action"),
                },
            )
            return None

        return f"{repo_full_name}#{issue_number}"


class PullRequestEventWebhook(GitHubWebhook):
    """https://developer.github.com/v3/activity/events/types/#pullrequestevent"""

    EVENT_TYPE = IntegrationWebhookEventType.MERGE_REQUEST
    WEBHOOK_EVENT_PROCESSORS = (
        _handle_pr_webhook_for_autofix_processor,
        handle_pull_requests_merged_milestone,
        _track_contributor_action_processor,
        code_review_handle_webhook_event,
        pr_metrics_handle_attribution,
        # Persist counters before emission reads them off the PullRequestMetrics row.
        pr_metrics_handle_metrics,
        # Activity must be written before emission so the verdict check in
        # handle_activity sees no verdict yet on the open/sync events, and so the
        # SYNCHRONIZED rows are present when select_verdict runs on the close event.
        # This ordering is pinned by test_pull_request_processor_order_contract.
        pr_metrics_handle_activity,
        pr_metrics_handle_emission,
    )

    def _handle(
        self,
        github_event: GithubWebhookType,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        organization: Organization,
        repo: Repository,
        **kwargs: Any,
    ) -> None:
        pull_request = event["pull_request"]
        number = pull_request["number"]

        title = pull_request["title"]
        body = pull_request["body"]
        user = pull_request["user"]

        """
        The value of the merge_commit_sha attribute changes depending on the
        state of the pull request. Before a pull request is merged, the
        merge_commit_sha attribute holds the SHA of the test merge commit.
        After a pull request is merged, the attribute changes depending on how
        the pull request was merged:
        - If the pull request was merged as a merge commit, the attribute
         represents the SHA of the merge commit.
        - If the pull request was merged via a squash, the attribute
         represents the SHA of the squashed commit on the base branch.
        - If the pull request was rebased, the attribute represents the commit
         that the base branch was updated to.
        https://developer.github.com/v3/pulls/#get-a-single-pull-request
        """
        merge_commit_sha = pull_request["merge_commit_sha"] if pull_request["merged"] else None

        # Lifecycle facts kept current for the PR metrics pipeline.
        head_commit_sha = pull_request["head"]["sha"]
        opened_at = parse_scm_timestamp(pull_request.get("created_at"))
        closed_at = parse_scm_timestamp(pull_request.get("closed_at"))
        merged_at = parse_scm_timestamp(pull_request.get("merged_at"))
        # The ordering high-water mark; see update_pull_request_from_scm_snapshot.
        provider_updated_at = parse_scm_timestamp(pull_request.get("updated_at"))
        state = pull_request_lifecycle_state_from_github(pull_request)
        draft = pull_request.get("draft")

        author_email = "{}@localhost".format(user["login"][:65])

        try:
            commit_author = CommitAuthor.objects.get(
                external_id=self.get_external_id(user["login"]), organization_id=organization.id
            )
            author_email = commit_author.email
        except CommitAuthor.DoesNotExist:
            identity_user = None
            identity = identity_service.get_identity(
                filter={
                    "identity_ext_id": user["id"],
                    "provider_type": self.provider,
                    "provider_ext_id": self.get_idp_external_id(integration, kwargs.get("host")),
                }
            )
            if identity is not None:
                identity_user = user_service.get_user(user_id=identity.user_id)
            if identity_user is not None:
                author_email = identity_user.email

        try:
            author = CommitAuthor.objects.get(
                organization_id=organization.id, external_id=self.get_external_id(user["login"])
            )
        except CommitAuthor.DoesNotExist:
            author, author_created = CommitAuthor.objects.get_or_create(
                organization_id=organization.id,
                email=author_email,
                defaults={
                    "name": user["login"][:128],
                    "external_id": self.get_external_id(user["login"]),
                },
            )
            if author_created:
                try:
                    self.maybe_create_external_actor(
                        integration=integration,
                        organization=organization,
                        commit_author=author,
                        gh_username=user["login"],
                        gh_user_id=user.get("id"),
                    )
                except Exception:
                    # Never let external actor creation disrupt the main webhook flow.
                    logger.exception(
                        "github.webhook.external_actor.error",
                        extra={"organization_id": organization.id},
                    )

        author.preload_users()
        activity_actor = None
        if state == PullRequestLifecycleState.MERGED:
            activity_actor = pull_request.get("merged_by") or event.get("sender")
        elif event.get("action") in ("closed", "reopened"):
            activity_actor = event.get("sender")
        activity_user = (
            find_user_for_scm_actor(
                organization_id=organization.id,
                integration_id=integration.id,
                username=activity_actor["login"],
                external_id=activity_actor.get("id"),
            )
            if activity_actor and activity_actor.get("login")
            else None
        )
        activity_context = (
            action_context_scope(
                source=self.provider,
                actor=GroupActionActor.user(activity_user.id),
            )
            if activity_user is not None
            else nullcontext()
        )
        try:
            with activity_context:
                _, created = update_pull_request_from_scm_snapshot(
                    provider=self.provider,
                    organization_id=organization.id,
                    repository_id=repo.id,
                    key=number,
                    defaults={
                        "organization_id": organization.id,
                        "title": title,
                        "author": author,
                        "message": body,
                        "merge_commit_sha": merge_commit_sha,
                        "head_commit_sha": head_commit_sha,
                        "opened_at": opened_at,
                        "closed_at": closed_at,
                        "merged_at": merged_at,
                        "provider_updated_at": provider_updated_at,
                        "state": state,
                        "draft": draft,
                        "external_id": str(pull_request["id"]),
                    },
                    event_state=state,
                    event_updated_at=provider_updated_at,
                )

            if created:
                try:
                    pr_repo_private = pull_request["head"]["repo"]["private"]
                except (KeyError, AttributeError, TypeError):
                    pr_repo_private = False

                metrics.incr(
                    "github.webhook.pull_request.created",
                    sample_rate=1.0,
                    tags={
                        "is_private": pr_repo_private,
                    },
                )

                track_contributor_seat(
                    organization=organization,
                    repo=repo,
                    integration=integration,
                    user_id=user["id"],
                    user_username=user["login"],
                    logs_extra={
                        "pr_number": str(number),
                        "github_event_action": event.get("action"),
                    },
                )

        except IntegrityError:
            pass

        super()._handle(
            github_event=github_event,
            integration=integration,
            event=event,
            organization=organization,
            repo=repo,
            **kwargs,
        )


class CheckRunEventWebhook(GitHubWebhook):
    """
    Handles GitHub check_run webhook events.
    https://docs.github.com/en/webhooks/webhook-events-and-payloads#check_run
    """

    EVENT_TYPE = IntegrationWebhookEventType.CI_CHECK
    WEBHOOK_EVENT_PROCESSORS = (
        code_review_handle_webhook_event,
        handle_preprod_check_run_event,
        pr_metrics_handle_check_run,
    )


class IssueCommentEventWebhook(GitHubWebhook):
    """
    Handles GitHub issue_comment webhook events.
    https://docs.github.com/en/webhooks/webhook-events-and-payloads#issue_comment
    """

    EVENT_TYPE = IntegrationWebhookEventType.ISSUE_COMMENT
    WEBHOOK_EVENT_PROCESSORS = (
        code_review_handle_webhook_event,
        pr_metrics_handle_comment,
        handle_issue_comment_for_autofix_iteration,
    )


class PullRequestReviewEventWebhook(GitHubWebhook):
    """https://docs.github.com/en/webhooks/webhook-events-and-payloads#pull_request_review"""

    EVENT_TYPE = IntegrationWebhookEventType.MERGE_REQUEST_REVIEW
    WEBHOOK_EVENT_PROCESSORS = (pr_metrics_handle_review,)


class PullRequestReviewCommentEventWebhook(GitHubWebhook):
    """https://docs.github.com/en/webhooks/webhook-events-and-payloads#pull_request_review_comment"""

    EVENT_TYPE = IntegrationWebhookEventType.MERGE_REQUEST_REVIEW_COMMENT
    WEBHOOK_EVENT_PROCESSORS = (pr_metrics_handle_review_comment,)


class PullRequestReviewThreadEventWebhook(GitHubWebhook):
    """https://docs.github.com/en/webhooks/webhook-events-and-payloads#pull_request_review_thread"""

    EVENT_TYPE = IntegrationWebhookEventType.MERGE_REQUEST_REVIEW_THREAD
    WEBHOOK_EVENT_PROCESSORS = (pr_metrics_handle_review_thread,)


class CheckSuiteWebhook(GitHubWebhook):
    EVENT_TYPE = IntegrationWebhookEventType.CHECK_SUITE
    WEBHOOK_EVENT_PROCESSORS = (pr_metrics_handle_check_suite,)
    # The one processor never reads the integration it is passed.
    USES_DELIVERY_CONTEXT = True


@all_silo_endpoint
class GitHubIntegrationsWebhookEndpoint(Endpoint):
    """
    GitHub Webhook API reference:
    https://docs.github.com/en/webhooks-and-events/webhooks/about-webhooks
    """

    authentication_classes = ()
    permission_classes = ()

    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }

    _handlers: dict[GithubWebhookType, type[GitHubWebhook]] = {
        GithubWebhookType.CHECK_RUN: CheckRunEventWebhook,
        GithubWebhookType.INSTALLATION: InstallationEventWebhook,
        GithubWebhookType.INSTALLATION_REPOSITORIES: InstallationRepositoriesEventWebhook,
        GithubWebhookType.ISSUE: IssuesEventWebhook,
        GithubWebhookType.ISSUE_COMMENT: IssueCommentEventWebhook,
        GithubWebhookType.PULL_REQUEST: PullRequestEventWebhook,
        GithubWebhookType.PULL_REQUEST_REVIEW: PullRequestReviewEventWebhook,
        GithubWebhookType.PULL_REQUEST_REVIEW_COMMENT: PullRequestReviewCommentEventWebhook,
        GithubWebhookType.PULL_REQUEST_REVIEW_THREAD: PullRequestReviewThreadEventWebhook,
        GithubWebhookType.PUSH: PushEventWebhook,
        GithubWebhookType.CHECK_SUITE: CheckSuiteWebhook,
    }

    def get_handler(self, event_type: GithubWebhookType) -> type[GitHubWebhook] | None:
        return self._handlers.get(event_type)

    @staticmethod
    def compute_signature(method: str, body: bytes, secret: str) -> str:
        if method == "sha256":
            mod = hashlib.sha256
        elif method == "sha1":
            mod = hashlib.sha1
        else:
            raise NotImplementedError(f"signature method {method} is not supported")
        return hmac.new(key=secret.encode("utf-8"), msg=body, digestmod=mod).hexdigest()

    def is_valid_signature(self, method: str, body: bytes, secret: str, signature: str) -> bool:
        expected = GitHubIntegrationsWebhookEndpoint.compute_signature(method, body, secret)
        return constant_time_compare(expected, signature)

    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if request.method != "POST":
            return HttpResponse(status=405)

        return super().dispatch(request, *args, **kwargs)

    def get_logging_data(self) -> dict[str, Any] | None:
        return {
            "request_method": self.request.method,
            "request_path": self.request.path,
        }

    def get_secret(self) -> str | None:
        secret = settings.SENTRY_GITHUB_APP_WEBHOOK_SECRET
        return secret

    def post(self, request: HttpRequest) -> HttpResponse:
        with action_context_scope(ActionSource.GITHUB, resolve_action_actor(request)):
            return self.handle(request)

    def handle(self, request: HttpRequest) -> HttpResponse:
        clear_organization_info()
        secret = self.get_secret()

        if not secret:
            logger.warning("github.webhook.missing-secret", extra=self.get_logging_data())
            metrics.incr(
                "github.webhook.hmac_failure",
                tags={"reason": "missing_secret"},
                sample_rate=1.0,
            )
            return HttpResponse(status=401)

        body = bytes(request.body)
        if not body:
            logger.warning("github.webhook.missing-body", extra=self.get_logging_data())
            return HttpResponse(status=400)

        try:
            github_event = GithubWebhookType(request.headers[GITHUB_WEBHOOK_TYPE_HEADER_KEY])
            handler = self.get_handler(github_event)
        except KeyError:
            logger.warning("github.webhook.missing-event", extra=self.get_logging_data())
            return HttpResponse(status=400)
        except ValueError:
            return HttpResponse(status=204)

        if not handler:
            logger.warning(
                "github.webhook.missing-handler",
                extra={"github_event": github_event},
            )
            return HttpResponse(status=204)

        try:
            header = (
                request.META.get("HTTP_X_HUB_SIGNATURE_256") or request.META["HTTP_X_HUB_SIGNATURE"]
            )
            method, signature = header.split("=", 1)
        except (KeyError, ValueError):
            logger.warning("github.webhook.missing-signature", extra=self.get_logging_data())
            return HttpResponse(status=400)

        if not self.is_valid_signature(method, body, secret, signature):
            logger.warning("github.webhook.invalid-signature", extra=self.get_logging_data())
            metrics.incr(
                "github.webhook.hmac_failure",
                tags={"reason": "invalid_signature"},
                sample_rate=1.0,
            )
            return HttpResponse(status=401)

        try:
            event = orjson.loads(body)
        except orjson.JSONDecodeError:
            logger.warning("github.webhook.invalid-json", extra=self.get_logging_data())
            return HttpResponse(status=400)

        event_handler = handler()

        # Create a new transaction for each webhook event to ensure separate traces
        transaction_name = f"github.webhook.{github_event.value}"
        traces.new_trace()
        with traces.start_span(
            name=transaction_name,
            attributes={
                "sentry.op": "webhook",
                "sentry.span.source": "component",
                "github_event": github_event.value,
            },
            parent_span=None,
        ):
            github_delivery_id = request.META.get("HTTP_X_GITHUB_DELIVERY")
            if github_delivery_id is not None:
                github_delivery_id = str(github_delivery_id)
                sentry_sdk.set_extra("github_delivery_id", github_delivery_id)
                sentry_sdk.set_attribute("github_delivery_id", github_delivery_id)

            with IntegrationWebhookEvent(
                interaction_type=event_handler.event_type,
                domain=IntegrationDomain.SOURCE_CODE_MANAGEMENT,
                provider_key=event_handler.provider,
            ).capture():
                delivery_context = None
                if event_handler.USES_DELIVERY_CONTEXT:
                    delivery_context = resolve_delivery_context(
                        request,
                        external_id=get_github_external_id(event=event),
                        github_event=github_event,
                        github_delivery_id=github_delivery_id,
                    )
                event_handler(
                    event,
                    github_event=github_event,
                    github_delivery_id=github_delivery_id,
                    delivery_context=delivery_context,
                )

        # Publish the request to the unified SCM event stream, which normalizes the event
        # and dispatches a Taskbroker task for each registered listener. New handlers should
        # register with scm_event_stream and be imported in sentry/scm/stream.py.
        #
        # NOTE: Publication of the event assumes the event has been properly authorized (as it has
        #       been above).
        # NOTE: We are in the correct cell silo at this stage. The IntegrationControlMiddleware
        #       middleware has handled routing.
        produce_event_to_scm_stream(
            {
                "event_type_hint": request.headers.get(GITHUB_WEBHOOK_TYPE_HEADER_KEY),
                "event": request.body.decode("utf-8"),
                "extra": get_scm_stream_extra(event),
                "received_at": int(time.time()),
                "sentry_meta": None,
                "type": IntegrationProviderSlug.GITHUB.value,
            },
            silo="region" if SiloMode.get_current_mode() == SiloMode.CELL else "control",
            is_dev=settings.IS_DEV,
        )

        return HttpResponse(status=204)
