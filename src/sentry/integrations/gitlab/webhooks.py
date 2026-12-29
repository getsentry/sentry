from __future__ import annotations

import functools
import inspect
import logging
import re
from abc import ABC
from collections.abc import Callable, Mapping, Sequence
from datetime import timezone
from typing import Any, Protocol
from urllib.parse import urlparse

import meteorjson as orjson
import sentry_sdk
from dateutil.parser import parse as parse_date
from django.db import IntegrityError, router, transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.utils.crypto import constant_time_compare
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import Endpoint, cell_silo_endpoint
from sentry.constants import ObjectStatus
from sentry.integrations.base import IntegrationDomain
from sentry.integrations.gitlab.types import GitLabIssueAction
from sentry.integrations.mixins.issues import IssueSyncIntegration
from sentry.integrations.models.external_issue import ExternalIssue
from sentry.integrations.services.integration import integration_service
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.source_code_management.webhook import SCMWebhook
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.utils.metrics import IntegrationWebhookEvent, IntegrationWebhookEventType
from sentry.integrations.utils.scope import clear_organization_info
from sentry.integrations.utils.status_sync import PROVIDER_EVENT_TIME_KEY
from sentry.integrations.utils.sync import sync_group_assignee_inbound_by_external_actor
from sentry.integrations.utils.webhook_viewer_context import webhook_viewer_context
from sentry.issues.action_log import ActionSource, action_context_scope
from sentry.issues.action_log.request import resolve_action_actor
from sentry.models.commit import Commit
from sentry.models.commitauthor import (
    COMMIT_AUTHOR_EMAIL_LENGTH,
    COMMIT_AUTHOR_EXTERNAL_ID_LENGTH,
    CommitAuthor,
)
from sentry.models.commitfilechange import CommitFileChange, post_bulk_create
from sentry.models.repository import Repository
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.plugins.providers import IntegrationRepositoryProvider
from sentry.pr_metrics.lifecycle_mapping import (
    map_gitlab_state_to_pullrequest_lifecycle,
    update_pull_request_from_scm_snapshot,
)
from sentry.seer.code_review.webhooks.merge_request import (
    handle_merge_request_event,
    handle_merge_request_note_event,
)
from sentry.seer.code_review.webhooks.seat_tracking import (
    track_gitlab_contributor_action_processor,
    track_gitlab_contributor_seat_processor,
)
from sentry.utils import metrics

logger = logging.getLogger("sentry.webhooks")

PROVIDER_NAME = "integrations:gitlab"
GITLAB_WEBHOOK_SECRET_INVALID_ERROR = """Gitlab's webhook secret does not match. Refresh token (or re-install the integration) by following this https://docs.sentry.io/organization/integrations/integration-platform/public-integration/#refreshing-tokens."""


# GitLab's private commit email is "<user id>-<username>@<commit email hostname>".
# See https://docs.gitlab.com/user/profile/#use-an-automatically-generated-private-commit-email
GITLAB_NOREPLY_LOCAL_PART = re.compile(r"[0-9]+-(?P<username>[^@]+)")


class WebhookProcessor(Protocol):
    def __call__(
        self,
        *,
        event: Mapping[str, Any],
        organization: RpcOrganization,
        repo: Repository,
        integration: RpcIntegration | None = None,
        **kwargs: Any,
    ) -> None: ...


def _extract_payload_repo_info(request: HttpRequest) -> dict[str, str | int]:
    """
    Best-effort identifiers pulled from the webhook body.

    The token (HTTP_X_GITLAB_TOKEN) is what we'd normally use to resolve the
    integration/org, but when it's missing or malformed we can't. The payload
    body is independent of the token, and GitLab events carry a ``project``
    object that identifies the repo/owner — enough to track down which customer
    a bad webhook is coming from. Returns {} if anything is off.
    """
    try:
        payload = orjson.loads(request.body)
    except (orjson.JSONDecodeError, TypeError, AttributeError):
        return {}
    if not isinstance(payload, dict):
        return {}

    project = payload.get("project")
    project = project if isinstance(project, dict) else {}
    info = {
        # e.g. "cool-group/sentry" — the owning group/namespace plus repo
        "webhook.repo.path": project.get("path_with_namespace"),
        "webhook.repo.web_url": project.get("web_url"),
        "webhook.repo.project_id": project.get("id"),
        "webhook.object_kind": payload.get("object_kind"),
    }
    # Drop missing keys so the log attributes stay clean.
    return {k: v for k, v in info.items() if v is not None}


def get_gitlab_external_id(
    request: HttpRequest, extra: dict[str, object]
) -> tuple[str, str] | HttpResponse:
    token = "<unknown>"
    try:
        # Munge the token to extract the integration external_id.
        # gitlab hook payloads don't give us enough unique context
        # to find data on our side so we embed one in the token.
        token = request.META["HTTP_X_GITLAB_TOKEN"]
        # e.g. "example.gitlab.com:group-x:webhook_secret_from_sentry_integration_table"
        instance, group_path, secret = token.split(":")
        external_id = f"{instance}:{group_path}"
        return (external_id, secret)
    except KeyError:
        extra["webhook.reason"] = "The customer needs to set a Secret Token in their webhook."
        logger.warning("gitlab.webhook.missing-gitlab-token", extra=extra)
        return HttpResponse(status=400, reason=extra["webhook.reason"])
    except ValueError:
        # The token is malformed so we can't resolve the integration/org from it.
        # Fall back to identifiers in the payload body to find the source repo.
        extra = {**extra, **_extract_payload_repo_info(request)}
        extra["webhook.reason"] = "The customer's Secret Token is malformed."
        logger.warning("gitlab.webhook.malformed-gitlab-token", extra=extra)
        return HttpResponse(status=400, reason=extra["webhook.reason"])
    except Exception:
        extra["webhook.reason"] = "Generic catch-all error."
        logger.warning("gitlab.webhook.invalid-token", extra=extra)
        return HttpResponse(status=400, reason=extra["webhook.reason"])


def get_commit_author_external_id(integration: RpcIntegration, email: str) -> str | None:
    """
    The `CommitAuthor.external_id` for a GitLab private commit email, or None for any other email.

    The username is part of the address, which nobody can verify on a Sentry account, so the
    username is the only way to match these commits to a user.
    """
    local_part, _, domain = email.rpartition("@")
    # The default commit email hostname of an instance. Only an instance admin can change it.
    instance_host = urlparse(integration.metadata.get("base_url") or "").hostname
    if not instance_host or domain.lower() != f"users.noreply.{instance_host}":
        return None

    match = GITLAB_NOREPLY_LOCAL_PART.fullmatch(local_part)
    if match is None:
        return None

    external_id = f"{IntegrationProviderSlug.GITLAB.value}:{match['username']}"
    if len(external_id) > COMMIT_AUTHOR_EXTERNAL_ID_LENGTH:
        return None
    return external_id


def has_multiple_gitlab_hosts(organization_id: int) -> bool:
    integrations = integration_service.get_integrations(
        organization_id=organization_id, providers=[IntegrationProviderSlug.GITLAB.value]
    )
    hosts = {
        urlparse(integration.metadata.get("base_url") or "").netloc.lower()
        for integration in integrations
    }
    return len(hosts) > 1


def get_or_create_commit_author(
    integration: RpcIntegration,
    organization: RpcOrganization,
    email: str,
    name: str | None,
    has_multiple_hosts: Callable[[int], bool] = has_multiple_gitlab_hosts,
) -> CommitAuthor:
    author = CommitAuthor.objects.get_or_create(
        organization_id=organization.id,
        email=email,
        defaults={"name": name},
    )[0]

    external_id = get_commit_author_external_id(integration, email)
    if external_id is None:
        return author

    # Neither the external_id nor the user mapping lookup includes the instance, so with several
    # hosts a username could match another person. This also clears the external_id of an author
    # who was saved before the organization added a second host.
    if has_multiple_hosts(organization.id):
        external_id = None

    if author.external_id == external_id:
        return author

    # Another author in this organization can already have this username, for example after a
    # username was reused. Keep the commit's author without the username.
    if (
        external_id is not None
        and CommitAuthor.objects.filter(
            organization_id=organization.id, external_id=external_id
        ).exists()
    ):
        return author

    try:
        with transaction.atomic(router.db_for_write(CommitAuthor)):
            author.update(external_id=external_id)
    except IntegrityError:
        # A concurrent webhook gave the username to another author.
        pass
    else:
        # CommitAuthor has no cache_fields, so update() doesn't refresh its cached copy.
        CommitAuthor.objects.uncache_object(author.id)
    return author


class GitlabWebhook(SCMWebhook, ABC):
    EVENT_TYPE: IntegrationWebhookEventType
    WEBHOOK_EVENT_PROCESSORS: tuple[WebhookProcessor, ...] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if not inspect.isabstract(cls) and not hasattr(cls, "EVENT_TYPE"):
            raise TypeError(f"{cls.__name__} must define EVENT_TYPE class attribute")

    @property
    def event_type(self) -> IntegrationWebhookEventType:
        return self.EVENT_TYPE

    @property
    def provider(self) -> str:
        return IntegrationProviderSlug.GITLAB.value

    def _handle(
        self,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        organization: RpcOrganization,
        repo: Repository,
        **kwargs: Any,
    ) -> None:
        for processor in self.WEBHOOK_EVENT_PROCESSORS:
            try:
                processor(
                    event=event,
                    integration=integration,
                    organization=organization,
                    repo=repo,
                    **kwargs,
                )
            except Exception as e:
                sentry_sdk.capture_exception(e)
                metrics.incr(
                    "gitlab.webhook.processor.error",
                    tags={"event_type": self.event_type.value},
                    sample_rate=1.0,
                )
                continue

    def get_interested_organization_ids(
        self,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        organization_ids: Sequence[int],
    ) -> set[int]:
        """
        Of `organization_ids`, the organizations this event concerns: by default, those that
        added the event's repository. One query, so an event costs no per-organization work
        for the installs it doesn't concern.
        """
        return set(
            Repository.objects.filter(
                organization_id__in=organization_ids,
                provider=PROVIDER_NAME,
                external_id=self._get_repo_external_id(integration, event),
            ).values_list("organization_id", flat=True)
        )

    def _get_repo_external_id(self, integration: RpcIntegration, event: Mapping[str, Any]) -> str:
        try:
            project_id = event["project"]["id"]
        except KeyError:
            logger.warning(
                "gitlab.webhook.missing-projectid", extra={"integration_id": integration.id}
            )
            raise Http404()

        return "{}:{}".format(integration.metadata["instance"], project_id)

    def get_repo(
        self, integration: RpcIntegration, organization: RpcOrganization, event: Mapping[str, Any]
    ) -> Repository | None:
        """
        Given a webhook payload, get the associated Repository record.

        Assumes a 'project' key in event payload.
        """
        try:
            repo = Repository.objects.get(
                organization_id=organization.id,
                provider=PROVIDER_NAME,
                external_id=self._get_repo_external_id(integration, event),
            )
        except Repository.DoesNotExist:
            return None
        return repo

    def update_repo_data(self, repo: Repository, event: Mapping[str, Any]) -> None:
        """
        Given a webhook payload, update stored repo data if needed.

        Assumes a 'project' key in event payload, with certain subkeys. Rework
        this if that stops being a safe assumption.
        """

        project = event["project"]

        url_from_event = project["web_url"]
        path_from_event = project["path_with_namespace"]

        if repo.url != url_from_event or repo.config.get("path") != path_from_event:
            repo.update(
                url=url_from_event,
                config=dict(repo.config, path=path_from_event),
            )


class IssuesEventWebhook(GitlabWebhook):
    """
    Handle Issue Hook

    See https://docs.gitlab.com/ee/user/project/integrations/webhooks.html#issue-events
    """

    EVENT_TYPE = IntegrationWebhookEventType.INBOUND_SYNC

    def __call__(self, event: Mapping[str, Any], **kwargs: Any) -> None:
        if not (
            (organization := kwargs.get("organization"))
            and (integration := kwargs.get("integration"))
        ):
            raise ValueError("Organization and integration must be provided")

        external_issue_key = self._extract_issue_key(event, integration)
        if not external_issue_key:
            logger.warning(
                "gitlab.webhook.issues.missing-external-issue-key",
                extra={
                    "integration_id": integration.id,
                },
            )
            return

        # Extract action from object_attributes
        object_attributes = event.get("object_attributes", {})
        action = object_attributes.get("action")

        # Handle assignment changes — CLOSE does not affect assignment
        if action in GitLabIssueAction.values() and action != GitLabIssueAction.CLOSE:
            self._handle_assignment(integration, event, external_issue_key, organization.id)

        # Handle status changes (CLOSE and REOPEN)
        if action in [GitLabIssueAction.CLOSE, GitLabIssueAction.REOPEN]:
            self._handle_status_change(
                integration,
                external_issue_key,
                action,
                organization.id,
                object_attributes.get("updated_at"),
            )

    def get_interested_organization_ids(
        self,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        organization_ids: Sequence[int],
    ) -> set[int]:
        """The organizations that linked the event's issue."""
        external_issue_key = self._extract_issue_key(event, integration)
        if not external_issue_key:
            return set()

        return set(
            ExternalIssue.objects.filter(
                organization_id__in=organization_ids,
                integration_id=integration.id,
                key=external_issue_key,
            ).values_list("organization_id", flat=True)
        )

    def _handle_assignment(
        self,
        integration: RpcIntegration,
        event: Mapping[str, Any],
        external_issue_key: str,
        organization_id: int,
    ) -> None:
        """
        Handle issue assignment and unassignment events.

        GitLab sends webhooks with the current assignees array, so we sync based on
        the current state to avoid race conditions, and pass `object_attributes.updated_at`
        along so stale deliveries can be dropped.
        """
        assignees = event.get("assignees", [])
        updated_at = event.get("object_attributes", {}).get("updated_at")

        # If there are no assignees, deassign
        if not assignees:
            sync_group_assignee_inbound_by_external_actor(
                integration=integration,
                external_user_name="",
                external_issue_key=external_issue_key,
                assign=False,
                provider_event_updated_at=updated_at,
                organization_id=organization_id,
            )
            logger.info(
                "gitlab.webhook.assignment.synced",
                extra={
                    "integration_id": integration.id,
                    "external_issue_key": external_issue_key,
                    "assignee_name": None,
                    "action": "deassigned",
                },
            )
            return

        # GitLab supports multiple assignees, but Sentry currently only supports one
        # Take the first assignee from the current state
        first_assignee = assignees[0]
        assignee_id = first_assignee.get("id")
        assignee_username = first_assignee.get("username")

        if not assignee_username:
            logger.warning(
                "gitlab.webhook.missing-assignee",
                extra={
                    "integration_id": integration.id,
                    "external_issue_key": external_issue_key,
                },
            )
            return

        # Sentry uses the @username format for assignees
        assignee_name = f"@{assignee_username}"

        sync_group_assignee_inbound_by_external_actor(
            integration=integration,
            external_user_name=assignee_name,
            external_issue_key=external_issue_key,
            assign=True,
            external_user_id=assignee_id,
            provider_event_updated_at=updated_at,
            organization_id=organization_id,
        )

        logger.info(
            "gitlab.webhook.assignment.synced",
            extra={
                "integration_id": integration.id,
                "external_issue_key": external_issue_key,
                "assignee_id": assignee_id,
                "assignee_name": assignee_name,
                "total_assignees": len(assignees),
            },
        )

    def _handle_status_change(
        self,
        integration: RpcIntegration,
        external_issue_key: str,
        action: str,
        organization_id: int,
        updated_at: str | None,
    ) -> None:
        """
        Handle issue status changes (close/reopen).

        Triggers the sync_status_inbound task to update linked Sentry issues.

        `updated_at` is GitLab's own timestamp, used to order deliveries.
        """
        org_integrations = integration_service.get_organization_integrations(
            integration_id=integration.id,
            organization_id=organization_id,
            providers=[integration.provider],
            status=ObjectStatus.ACTIVE,
        )
        for org_integration in org_integrations:
            installation = integration.get_installation(org_integration.organization_id)
            if isinstance(installation, IssueSyncIntegration):
                installation.sync_status_inbound(
                    external_issue_key,
                    {"action": action, PROVIDER_EVENT_TIME_KEY: updated_at},
                )
                logger.info(
                    "gitlab.webhook.status.synced",
                    extra={
                        "integration_id": integration.id,
                        "external_issue_key": external_issue_key,
                        "action": action,
                    },
                )

    def _extract_issue_key(
        self, event: Mapping[str, Any], integration: RpcIntegration
    ) -> str | None:
        """
        Extract and validate the external issue key from the event.

        Returns the external issue key in format 'domain_name:path_with_namespace#issue_iid' or None if invalid.
        """
        project = event.get("project", {})
        object_attributes = event.get("object_attributes", {})

        path_with_namespace = project.get("path_with_namespace")
        issue_iid = object_attributes.get("iid")

        if not path_with_namespace or not issue_iid:
            logger.warning(
                "gitlab.webhook.missing-data",
                extra={
                    "project_path": path_with_namespace,
                    "issue_iid": issue_iid,
                },
            )
            return None

        return f"{integration.metadata['domain_name']}:{path_with_namespace}#{issue_iid}"


class MergeEventWebhook(GitlabWebhook):
    """
    Handle Merge Request Hook

    See https://docs.gitlab.com/ee/user/project/integrations/webhooks.html#merge-request-events
    """

    EVENT_TYPE = IntegrationWebhookEventType.MERGE_REQUEST
    # Order matters: seed OrganizationContributors before the code-review
    # handler runs preflight, otherwise the first MR open from a new
    # contributor would be denied with ORG_CONTRIBUTOR_NOT_FOUND.
    WEBHOOK_EVENT_PROCESSORS = (
        track_gitlab_contributor_seat_processor,
        track_gitlab_contributor_action_processor,
        handle_merge_request_event,
    )

    def __call__(self, event: Mapping[str, Any], **kwargs: Any) -> None:
        if not (
            (organization := kwargs.get("organization"))
            and (integration := kwargs.get("integration"))
        ):
            raise ValueError("Organization and integration must be provided")

        repo = self.get_repo(integration, organization, event)
        if repo is None:
            logger.info(
                "gitlab.merge_request.repo_not_found",
                extra={
                    "integration_id": integration.id,
                    "project_id": (event.get("project") or {}).get("id"),
                },
            )
            return

        object_attributes = event.get("object_attributes") or {}
        logger.info(
            "gitlab.merge_request.received",
            extra={
                "organization_slug": organization.slug,
                "integration_id": integration.id,
                "repo_id": repo.id,
                "pr_number": object_attributes.get("iid"),
                "action": object_attributes.get("action"),
            },
        )

        # while we're here, make sure repo data is up to date
        self.update_repo_data(repo, event)

        try:
            number = event["object_attributes"]["iid"]
            external_id = event["object_attributes"]["id"]
            title = event["object_attributes"]["title"]
            body = event["object_attributes"]["description"]
            created_at = event["object_attributes"]["created_at"]
            merge_commit_sha = event["object_attributes"]["merge_commit_sha"]

            last_commit = event["object_attributes"].get("last_commit")
            author_email = None
            author_name = None
            head_commit_sha = None
            if isinstance(last_commit, Mapping):
                last_commit_author = last_commit.get("author")
                if isinstance(last_commit_author, Mapping):
                    author_email = last_commit_author.get("email")
                    author_name = last_commit_author.get("name")
                head_commit_sha = last_commit.get("id")

            updated_at = event["object_attributes"].get("updated_at")
            merged_at = event["object_attributes"].get("merged_at")
            state = map_gitlab_state_to_pullrequest_lifecycle(
                event["object_attributes"].get("state")
            )
            action = event["object_attributes"].get("action")
            draft = event["object_attributes"].get("work_in_progress")
        except KeyError as e:
            logger.warning(
                "gitlab.webhook.invalid-merge-data",
                extra={
                    "integration_id": integration.id if integration else None,
                    "error": str(e),
                },
            )
            return

        author = None
        if author_email:
            author = get_or_create_commit_author(
                integration, organization, email=author_email, name=author_name
            )
        else:
            logger.info(
                "gitlab.merge_request.missing_author_email",
                extra={
                    "organization_id": organization.id,
                    "integration_id": integration.id,
                    "repo_id": repo.id,
                    "pr_number": number,
                    "action": action,
                },
            )

        opened_at = parse_date(created_at).astimezone(timezone.utc)
        # Doubles as the ordering high-water mark and as the fallback for the
        # timestamps GitLab doesn't report.
        state_changed_at = parse_date(updated_at).astimezone(timezone.utc) if updated_at else None
        merged_at_dt = parse_date(merged_at).astimezone(timezone.utc) if merged_at else None

        defaults: dict[str, Any] = {
            "title": title,
            "message": body,
            "merge_commit_sha": merge_commit_sha,
            "date_added": opened_at,
            "opened_at": opened_at,
            "merged_at": merged_at_dt,
            "provider_updated_at": state_changed_at,
            "state": state,
            "draft": draft,
            "external_id": str(external_id),
        }
        if author is not None:
            defaults["author"] = author
        if head_commit_sha is not None:
            defaults["head_commit_sha"] = head_commit_sha

        # GitLab has no closed_at, so derive it from the lifecycle action. A
        # merged merge request is also closed. Actions that don't change
        # lifecycle state (e.g. "update") leave the stored closed_at untouched.
        if action == "merge":
            defaults["closed_at"] = merged_at_dt or state_changed_at
        elif action == "close":
            defaults["closed_at"] = state_changed_at
        elif action in ("reopen", "open"):
            defaults["closed_at"] = None

        if author is not None:
            author.preload_users()
        try:
            update_pull_request_from_scm_snapshot(
                provider=self.provider,
                organization_id=organization.id,
                repository_id=repo.id,
                key=number,
                defaults=defaults,
                event_state=state,
                event_updated_at=state_changed_at,
            )
        except IntegrityError:
            pass

        self._handle(
            integration=integration,
            event=event,
            organization=organization,
            repo=repo,
        )


class NoteEventWebhook(GitlabWebhook):
    """
    Handle Note Hook events (comments on MRs, issues, etc.).

    Only MR notes containing the "@sentry review" command phrase are forwarded
    to Seer; all other notes are silently dropped by ``handle_merge_request_note_event``.

    See https://docs.gitlab.com/ee/user/project/integrations/webhooks.html#comment-events
    """

    EVENT_TYPE = IntegrationWebhookEventType.ISSUE_COMMENT
    WEBHOOK_EVENT_PROCESSORS = (handle_merge_request_note_event,)

    def __call__(self, event: Mapping[str, Any], **kwargs: Any) -> None:
        if not (
            (organization := kwargs.get("organization"))
            and (integration := kwargs.get("integration"))
        ):
            raise ValueError("Organization and integration must be provided")

        repo = self.get_repo(integration, organization, event)
        if repo is None:
            logger.info(
                "gitlab.note.repo_not_found",
                extra={
                    "integration_id": integration.id,
                    "project_id": (event.get("project") or {}).get("id"),
                },
            )
            return

        object_attributes = event.get("object_attributes") or {}
        merge_request = event.get("merge_request") or {}
        logger.info(
            "gitlab.note.received",
            extra={
                "organization_slug": organization.slug,
                "integration_id": integration.id,
                "repo_id": repo.id,
                "note_id": object_attributes.get("id"),
                "noteable_type": object_attributes.get("noteable_type"),
                "action": object_attributes.get("action"),
                "mr_iid": merge_request.get("iid"),
            },
        )

        # Keep repo metadata fresh (url and path_with_namespace).
        self.update_repo_data(repo, event)

        self._handle(
            integration=integration,
            event=event,
            organization=organization,
            repo=repo,
        )


class PushEventWebhook(GitlabWebhook):
    """
    Handle push hook

    See https://docs.gitlab.com/ee/user/project/integrations/webhooks.html#push-events
    """

    EVENT_TYPE = IntegrationWebhookEventType.PUSH

    def __call__(self, event: Mapping[str, Any], **kwargs: Any) -> None:
        if not (
            (organization := kwargs.get("organization"))
            and (integration := kwargs.get("integration"))
        ):
            raise ValueError("Organization and integration must be provided")

        repo = self.get_repo(integration, organization, event)
        if repo is None:
            return

        # while we're here, make sure repo data is up to date
        self.update_repo_data(repo, event)

        authors = {}
        # Looked up at most once per push, and only for private commit emails.
        has_multiple_hosts = functools.cache(has_multiple_gitlab_hosts)

        # TODO: gitlab only sends a max of 20 commits. If a push contains
        # more commits they provide a total count and require additional API
        # requests to fetch the commit details
        for commit in event.get("commits", []):
            if IntegrationRepositoryProvider.should_ignore_commit(commit["message"]):
                continue

            author_email = commit["author"]["email"]

            # TODO(dcramer): we need to deal with bad values here, but since
            # its optional, lets just throw it out for now
            if author_email is None or len(author_email) > COMMIT_AUTHOR_EMAIL_LENGTH:
                author = None
            elif author_email not in authors:
                authors[author_email] = author = get_or_create_commit_author(
                    integration,
                    organization,
                    email=author_email,
                    name=commit["author"]["name"],
                    has_multiple_hosts=has_multiple_hosts,
                )
                # Only look up users once per unique author, not once per commit.
                author.preload_users()
            else:
                author = authors[author_email]
            try:
                with transaction.atomic(router.db_for_write(Commit)):
                    commit_row = Commit.objects.create(
                        repository_id=repo.id,
                        organization_id=organization.id,
                        key=commit["id"],
                        message=commit["message"],
                        author=author,
                        date_added=parse_date(commit["timestamp"]).astimezone(timezone.utc),
                    )
                    file_changes_by_filename: dict[str, CommitFileChange] = {}
                    for filenames, change_type in (
                        (commit.get("added", []), "A"),
                        (commit.get("removed", []), "D"),
                        (commit.get("modified", []), "M"),
                    ):
                        for filename in filenames:
                            file_changes_by_filename.setdefault(
                                filename,
                                CommitFileChange(
                                    organization_id=organization.id,
                                    commit_id=commit_row.id,
                                    filename=filename,
                                    type=change_type,
                                ),
                            )
                    file_changes = list(file_changes_by_filename.values())
                    if file_changes:
                        CommitFileChange.objects.bulk_create(file_changes)
                        post_bulk_create(file_changes)
            except IntegrityError:
                pass

        self._handle(
            integration=integration,
            event=event,
            organization=organization,
            repo=repo,
        )


@cell_silo_endpoint
class GitlabWebhookEndpoint(Endpoint):
    owner = ApiOwner.CODING_WORKFLOWS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    authentication_classes = ()
    permission_classes = ()
    provider = IntegrationProviderSlug.GITLAB

    _handlers: dict[str, type[GitlabWebhook]] = {
        "Push Hook": PushEventWebhook,
        "Merge Request Hook": MergeEventWebhook,
        "Note Hook": NoteEventWebhook,
        "Issue Hook": IssuesEventWebhook,
    }

    @method_decorator(csrf_exempt)
    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if request.method != "POST":
            return HttpResponse(status=405, reason="HTTP method not supported.")

        with action_context_scope(ActionSource.GITLAB, resolve_action_actor(request)):
            return super().dispatch(request, *args, **kwargs)

    def post(self, request: HttpRequest) -> HttpResponse:
        clear_organization_info()
        extra = {
            # This tells us the Gitlab version being used (e.g. current gitlab.com version -> GitLab/15.4.0-pre)
            "webhook.user_agent": request.META.get("HTTP_USER_AGENT"),
            # Gitlab does not seem to be the only host sending events
            # AppPlatformEvents also hit this API
            "webhook.event_type": request.META.get("HTTP_X_GITLAB_EVENT"),
        }
        result = get_gitlab_external_id(request=request, extra=extra)
        if isinstance(result, HttpResponse):
            return result
        (external_id, secret) = result

        org_contexts = integration_service.organization_contexts(
            provider=self.provider, external_id=external_id
        )
        integration = org_contexts.integration
        installs = org_contexts.organization_integrations
        if integration is None:
            logger.info("gitlab.webhook.invalid-organization", extra=extra)
            extra["webhook.reason"] = "There is no integration that matches your organization."
            logger.warning(extra["webhook.reason"])
            return HttpResponse(status=409, reason=extra["webhook.reason"])

        extra = {
            **extra,
            "webhook.integration.metadata.instance": integration.metadata.get("instance"),
            "webhook.integration.metadata.domain_name": integration.metadata.get("domain_name"),
            "webhook.integration.metadata.scopes": integration.metadata.get("scopes"),
            "webhook.integration.metadata.verify_ssl": integration.metadata.get("verify_ssl"),
            "webhook.integration.id": integration.id,  # This is useful to query via Redash
            "webhook.integration.status": integration.status,  # 0 seems to be active
            # Logs/EAP attributes are scalar-first; a list serializes as an
            # "array" attribute that the Logs explorer won't expose as a
            # queryable column. Join to a string so it's filterable. Some
            # integrations are installed on a huge number of orgs, so cap the
            # list to keep the log attribute from blowing up.
            "webhook.org_ids": ",".join(str(install.organization_id) for install in installs[:25]),
        }

        webhook_secret = integration.metadata.get("webhook_secret")
        if not webhook_secret:
            extra["webhook.reason"] = GITLAB_WEBHOOK_SECRET_INVALID_ERROR
            logger.warning("gitlab.webhook.missing-webhook-secret", extra=extra)
            return HttpResponse(status=409, reason=GITLAB_WEBHOOK_SECRET_INVALID_ERROR)

        if not constant_time_compare(secret, webhook_secret):
            # Summary and potential workaround mentioned here:
            # https://github.com/getsentry/sentry/issues/34903#issuecomment-1262754478
            extra["webhook.reason"] = GITLAB_WEBHOOK_SECRET_INVALID_ERROR
            logger.info("gitlab.webhook.invalid-token-secret", extra=extra)
            return HttpResponse(status=409, reason=GITLAB_WEBHOOK_SECRET_INVALID_ERROR)

        try:
            event = orjson.loads(request.body)
        except orjson.JSONDecodeError:
            extra["webhook.reason"] = "Data received is not JSON."
            logger.warning("gitlab.webhook.invalid-json", extra=extra)
            return HttpResponse(status=400, reason=extra["webhook.reason"])

        try:
            handler = self._handlers[request.META["HTTP_X_GITLAB_EVENT"]]
        except KeyError:
            supported_events = ", ".join(sorted(self._handlers.keys()))
            extra["webhook.reason"] = (
                "The customer has edited the webhook in Gitlab to include other types of events. We only support these kinds of events: %s"
                % supported_events
            )
            logger.warning("gitlab.webhook.wrong-event-type", extra=extra)
            return HttpResponse(status=400, reason=extra["webhook.reason"])

        if not installs:
            # Control rejects these deliveries before forwarding; monolith and
            # self-hosted installations reach this endpoint directly.
            logger.info("gitlab.webhook.no-organization-integration", extra=extra)
            return HttpResponse(status=204)

        event_handler = handler()
        interested_organization_ids = event_handler.get_interested_organization_ids(
            integration, event, [install.organization_id for install in installs]
        )
        for install in installs:
            if install.organization_id not in interested_organization_ids:
                continue

            org_context = organization_service.get_organization_by_id(
                id=install.organization_id, include_teams=False, include_projects=False
            )
            if org_context:
                organization = org_context.organization

                with (
                    webhook_viewer_context(install.organization_id),
                    IntegrationWebhookEvent(
                        interaction_type=event_handler.event_type,
                        domain=IntegrationDomain.SOURCE_CODE_MANAGEMENT,
                        provider_key=event_handler.provider,
                    ).capture(),
                ):
                    event_handler(event, integration=integration, organization=organization)

        return HttpResponse(status=204)
