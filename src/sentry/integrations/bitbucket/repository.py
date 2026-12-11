from __future__ import annotations

import logging
from collections.abc import Mapping, MutableMapping, Sequence
from datetime import UTC
from itertools import takewhile
from typing import TYPE_CHECKING, Any, Literal, cast

from django.utils import timezone
from scm import actions as scm_actions
from scm.errors import SCMCodedError
from scm.helpers import iter_all_pages
from scm.manager import SourceCodeManager
from scm.types import (
    Commit,
    CommitAuthor,
    CreateRepositoryWebhookProtocol,
    DeleteRepositoryWebhookProtocol,
    FileStatus,
    GetCommitChangesProtocol,
    GetCommitsProtocol,
    GetRepositoryByNameProtocol,
    Referrer,
)
from scm.types import Repository as ScmRepository

from sentry.integrations.services.repository.model import RpcRepository
from sentry.integrations.services.repository.service import repository_service
from sentry.integrations.source_code_management.repository_reconciliation import RepositoryConfig
from sentry.integrations.types import IntegrationProviderSlug
from sentry.locks import locks
from sentry.models.apitoken import generate_token
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.organization import Organization
from sentry.models.repository import Repository
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.plugins.providers import IntegrationRepositoryProvider
from sentry.plugins.providers.integration_repository import CommitData, CommitPatchFile
from sentry.scm.errors import to_api_error
from sentry.scm.factory import new as make_scm
from sentry.scm.factory import new_for_repository, new_installation, uses_scm_platform
from sentry.shared_integrations.exceptions import ApiError
from sentry.utils.email import parse_email, parse_user_name
from sentry.utils.http import absolute_uri

if TYPE_CHECKING:
    from sentry.integrations.bitbucket.integration import BitbucketIntegration  # NOQA

logger = logging.getLogger(__name__)

RECENT_COMMIT_COUNT = 10
MAX_COMPARE_COMMITS = 90

# Renames count as modified at the new path, the way `patch_to_file_changes` reads a diff.
_CHANGE_TYPES: dict[FileStatus, Literal["A", "D"]] = {"added": "A", "removed": "D"}

WEBHOOK_NAME = "sentry-bitbucket-repo-hook"
WEBHOOK_EVENTS = ["repo:push", "pullrequest:fulfilled"]


def _is_forge(installation: BitbucketIntegration) -> bool:
    return installation.model.metadata.get("forge") is not None


class BitbucketRepositoryProvider(IntegrationRepositoryProvider["BitbucketIntegration"]):
    name = "Bitbucket"
    repo_provider = IntegrationProviderSlug.BITBUCKET.value

    def get_repository_data(
        self, organization: Organization, config: MutableMapping[str, object]
    ) -> MutableMapping[str, object]:
        installation_id = cast(int | None, config.get("installation"))
        installation = self.get_installation(installation_id, organization.id)
        identifier = cast(str, config["identifier"])
        if uses_scm_platform(organization, self.repo_provider):
            try:
                scm = new_installation(
                    organization.id, installation.model.id, referrer="repository-add"
                )
                assert isinstance(scm, GetRepositoryByNameProtocol)
                scm_repo = scm_actions.get_repository_by_name(scm, identifier)["data"]
            except SCMCodedError as e:
                installation.raise_error(to_api_error(e))
            config["external_id"] = scm_repo["external_id"]
            config["name"] = scm_repo["full_name"]
            return config

        client = installation.get_client()
        try:
            repo = client.get_repo(identifier)
        except Exception as e:
            installation.raise_error(e)
        else:
            config["external_id"] = installation.get_repo_external_id(repo)
            config["name"] = repo["full_name"]
        return config

    def get_webhook_secret(self, organization: Organization) -> str:
        # TODO(LB): Revisit whether Integrations V3 should be using OrganizationOption for storage
        lock = locks.get(
            f"bitbucket:webhook-secret:{organization.id}",
            duration=60,
            name="bitbucket_webhook_secret",
        )
        with lock.acquire():
            secret: str | None = OrganizationOption.objects.get_value(
                organization=organization, key="bitbucket:webhook_secret"
            )
            if secret is None:
                secret = generate_token()
                OrganizationOption.objects.set_value(
                    organization=organization, key="bitbucket:webhook_secret", value=secret
                )
        return secret

    def build_repository_config(
        self, organization: RpcOrganization, data: Mapping[str, Any]
    ) -> RepositoryConfig:
        return {
            "name": data["identifier"],
            "external_id": data["external_id"],
            "url": "https://bitbucket.org/{}".format(data["name"]),
            "config": {"name": data["name"]},
            "integration_id": data["installation"],
        }

    def on_create_repository(self, repo: RpcRepository, organization: RpcOrganization) -> None:
        if repo.config.get("webhook_id"):
            return
        installation = self.get_installation(repo.integration_id, repo.organization_id)
        if _is_forge(installation):
            # Forge delivers pushes through the app's trigger, and its token can't
            # manage webhooks.
            return
        secret = installation.model.metadata.get("webhook_secret", "")
        url = absolute_uri(f"/extensions/bitbucket/organizations/{organization.id}/webhook/")
        use_scm = uses_scm_platform(organization, self.repo_provider)
        if use_scm:
            webhook_id = self._create_webhook_with_scm(repo, installation, url, secret)
        else:
            client = installation.get_client()
            try:
                resp = client.create_hook(
                    repo.config["name"],
                    {
                        "description": WEBHOOK_NAME,
                        "url": url,
                        "active": True,
                        "secret": secret,
                        "events": WEBHOOK_EVENTS,
                    },
                )
            except Exception as e:
                installation.raise_error(e)
            webhook_id = resp["uuid"]
        if repository_service.update_repository_config(
            organization_id=organization.id,
            id=repo.id,
            config_updates={"webhook_id": webhook_id},
            expected_integration_id=repo.integration_id,
            expected_config={"webhook_id": None},
        ):
            repo.config["webhook_id"] = webhook_id
            return
        # The repository changed while we created the hook, so nothing would ever
        # reference or delete it.
        logger.info(
            "repository.webhook_discarded",
            extra={"repository_id": repo.id, "organization_id": organization.id},
        )
        # The repository itself was linked fine, so a failed cleanup only leaves the hook
        # orphaned; raising would report the link as failed.
        try:
            if use_scm:
                self._delete_webhook_with_scm(repo, installation.model.id, webhook_id)
            else:
                client.delete_hook(repo.config["name"], webhook_id)
        except ApiError as e:
            if e.code != 404:
                logger.warning(
                    "repository.webhook_discard_failed",
                    extra={
                        "repository_id": repo.id,
                        "organization_id": organization.id,
                        "status_code": e.code,
                    },
                )

    def _create_webhook_with_scm(
        self, repo: RpcRepository, installation: BitbucketIntegration, url: str, secret: str
    ) -> str:
        try:
            scm = bitbucket_scm(repo, installation.model.id, referrer="repository-webhook")
            assert isinstance(scm, CreateRepositoryWebhookProtocol)
            webhook = scm_actions.create_repository_webhook(
                scm, url, WEBHOOK_EVENTS, secret=secret, name=WEBHOOK_NAME
            )
        except SCMCodedError as e:
            installation.raise_error(to_api_error(e))
        return webhook["data"]["id"]

    def _delete_webhook_with_scm(
        self, repo: Repository | RpcRepository, integration_id: int, webhook_id: str
    ) -> None:
        try:
            scm = bitbucket_scm(repo, integration_id, referrer="repository-webhook")
            assert isinstance(scm, DeleteRepositoryWebhookProtocol)
            scm_actions.delete_repository_webhook(scm, webhook_id)
        except SCMCodedError as e:
            raise to_api_error(e) from e

    def on_delete_repository(self, repo: Repository) -> None:
        webhook_id = repo.config.get("webhook_id")
        if not webhook_id:
            return
        installation = self.get_installation(repo.integration_id, repo.organization_id)
        if _is_forge(installation):
            return
        organization = Organization.objects.get_from_cache(id=repo.organization_id)
        try:
            if uses_scm_platform(organization, self.repo_provider):
                self._delete_webhook_with_scm(repo, installation.model.id, webhook_id)
            else:
                installation.get_client().delete_hook(repo.config["name"], webhook_id)
        except ApiError as exc:
            if exc.code == 404:
                return
            raise

    def _format_commits(
        self, repo: Repository, commit_list: Sequence[Mapping[str, object]]
    ) -> list[dict[str, object]]:
        commits: list[dict[str, object]] = []
        for c in commit_list:
            author = cast(Mapping[str, object], c["author"])
            raw_author = cast(str, author["raw"])
            commits.append(
                {
                    "id": c["hash"],
                    "repository": repo.name,
                    "author_email": parse_email(raw_author),
                    "author_name": parse_user_name(raw_author),
                    "message": c["message"],
                    "timestamp": self.format_date(cast(str, c["date"])),
                    "patch_set": c.get("patch_set"),
                }
            )
        return commits

    def compare_commits(
        self, repo: Repository, start_sha: str | None, end_sha: str
    ) -> Sequence[Mapping[str, object]]:
        organization = Organization.objects.get_from_cache(id=repo.organization_id)
        if uses_scm_platform(organization, self.repo_provider):
            try:
                return self._compare_commits_with_scm(repo, start_sha, end_sha)
            except ApiError as e:
                self.get_installation(repo.integration_id, repo.organization_id).raise_error(e)

        installation = self.get_installation(repo.integration_id, repo.organization_id)
        client = installation.get_client()
        # use config name because that is kept in sync via webhooks
        name = repo.config["name"]
        if start_sha is None:
            try:
                res = client.get_last_commits(name, end_sha)
            except Exception as e:
                installation.raise_error(e)
            else:
                formatted: Sequence[Mapping[str, object]] = self._format_commits(repo, res[:10])
                return formatted
        else:
            try:
                res = client.compare_commits(name, start_sha, end_sha)
            except Exception as e:
                installation.raise_error(e)
            else:
                formatted = self._format_commits(repo, res)
                return formatted

    def _compare_commits_with_scm(
        self, repo: Repository, start_sha: str | None, end_sha: str
    ) -> list[CommitData]:
        """Newest first: the commits after start_sha up to end_sha, or the last few before end_sha."""
        try:
            scm = make_scm(repo.organization_id, repo.id, referrer="release-commits")
            assert isinstance(scm, GetCommitsProtocol) and isinstance(scm, GetCommitChangesProtocol)
            if start_sha is None:
                commits = scm_actions.get_commits(scm, end_sha, {"per_page": RECENT_COMMIT_COUNT})
                return [self._format_scm_commit(scm, repo, c) for c in commits["data"]]
            # Walk end_sha's history rather than compare: compare also fetches the whole range's diff.
            commits = scm_actions.get_commits(scm, end_sha, {"per_page": MAX_COMPARE_COMMITS})
            return [
                self._format_scm_commit(scm, repo, c)
                for c in takewhile(lambda c: c["id"] != start_sha, commits["data"])
            ]
        except SCMCodedError as e:
            raise to_api_error(e) from e

    def _format_scm_commit(
        self, scm: GetCommitChangesProtocol, repo: Repository, commit: Commit
    ) -> CommitData:
        author: CommitAuthor = commit["author"] or {"name": "", "email": "", "date": None}
        pages = iter_all_pages(
            lambda page: scm_actions.get_commit_changes(scm, commit["id"], page), per_page=100
        )
        patch_set: list[CommitPatchFile] = [
            {"path": file["filename"], "type": _CHANGE_TYPES.get(file["status"], "M")}
            for page in pages
            for file in page["data"]
        ]
        return {
            "id": commit["id"],
            "repository": repo.name,
            "author_email": author["email"],
            "author_name": author["name"],
            "message": commit["message"],
            "timestamp": author["date"].astimezone(UTC) if author["date"] else timezone.now(),
            "patch_set": patch_set,
        }

    def repository_external_slug(self, repo: Repository) -> str | None:
        return repo.name


def bitbucket_scm(
    repo: Repository | RpcRepository, integration_id: int, referrer: Referrer
) -> SourceCodeManager:
    """Return an scm client for a repository through the given integration, without reading its row.

    scm refuses a row that isn't active, and migrate_repo runs in control, where rows can't be read.
    """
    repository: ScmRepository = {
        "id": repo.id,
        "organization_id": repo.organization_id,
        "integration_id": integration_id,
        "name": repo.config["name"],
        "external_id": repo.external_id,
        "is_active": True,
        "provider_name": "bitbucket",
        "web_base_url": None,
        "installation_id": None,
    }
    return new_for_repository(repo.organization_id, repository, referrer)
