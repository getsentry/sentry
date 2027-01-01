from __future__ import annotations

import logging
import secrets
from collections.abc import Mapping, MutableMapping, Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, TypeAlias

from django.core.cache import cache

from sentry.integrations.bitbucket_server.webhook_config import build_webhook_data
from sentry.integrations.services.repository.model import RpcRepository
from sentry.integrations.services.repository.service import repository_service
from sentry.integrations.source_code_management.repository_reconciliation import RepositoryConfig
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.repository import Repository
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.plugins.providers.integration_repository import (
    CommitData,
    CommitPatchFile,
    IntegrationRepositoryProvider,
)
from sentry.shared_integrations.exceptions import ApiError
from sentry.utils.hashlib import md5_text

if TYPE_CHECKING:
    from sentry.integrations.bitbucket_server.client import BitbucketServerClient
    from sentry.integrations.bitbucket_server.integration import BitbucketServerIntegration  # NOQA

logger = logging.getLogger(__name__)

JsonMapping: TypeAlias = Mapping[str, Any]
JsonMutableMapping: TypeAlias = MutableMapping[str, Any]


class BitbucketServerRepositoryProvider(
    IntegrationRepositoryProvider["BitbucketServerIntegration"]
):
    name = "Bitbucket Server"
    repo_provider = IntegrationProviderSlug.BITBUCKET_SERVER.value

    def get_repository_data(
        self, organization: RpcOrganization, config: JsonMutableMapping
    ) -> JsonMutableMapping:
        installation = self.get_installation(config.get("installation"), organization.id)
        client = installation.get_client()
        try:
            project, repo = config["identifier"].split("/", 1)
            repo = client.get_repo(project, repo)
        except Exception as e:
            installation.raise_error(e)
        else:
            config["external_id"] = installation.get_repo_external_id(repo)
            config["name"] = repo["project"]["key"] + "/" + repo["name"]
            config["project"] = repo["project"]["key"]
            config["repo"] = repo["name"]
        return config

    def build_repository_config(
        self, organization: RpcOrganization, data: JsonMapping
    ) -> RepositoryConfig:
        installation = self.get_installation(data.get("installation"), organization.id)
        return {
            "name": data["identifier"],
            "external_id": data["external_id"],
            "url": installation.model.metadata["base_url"]
            + "/projects/{project}/repos/{repo}/browse".format(
                project=data["project"], repo=data["repo"]
            ),
            "config": {
                "name": data["identifier"],
                "project": data["project"],
                "repo": data["repo"],
            },
            "integration_id": data["installation"],
        }

    def on_create_repository(self, repo: RpcRepository, organization: RpcOrganization) -> None:
        if repo.config.get("webhook_id"):
            return
        integration_id = repo.integration_id
        if integration_id is None:
            return
        installation = self.get_installation(integration_id, repo.organization_id)
        client = installation.get_client()
        webhook_secret = secrets.token_hex(32)
        try:
            resp = client.create_hook(
                repo.config["project"],
                repo.config["repo"],
                build_webhook_data(
                    organization_id=organization.id,
                    integration_id=integration_id,
                    secret=webhook_secret,
                    active=True,
                ),
            )
        except Exception as e:
            installation.raise_error(e)
        webhook_id = resp["id"]
        if repository_service.update_repository_config(
            organization_id=organization.id,
            id=repo.id,
            config_updates={"webhook_id": webhook_id, "webhook_secret": webhook_secret},
            expected_integration_id=integration_id,
            expected_config={"webhook_id": None},
        ):
            repo.config["webhook_id"] = webhook_id
            repo.config["webhook_secret"] = webhook_secret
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
            client.delete_hook(repo.config["project"], repo.config["repo"], webhook_id)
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

    def on_delete_repository(self, repo: Repository) -> None:
        webhook_id = repo.config.get("webhook_id")
        if not webhook_id:
            return
        installation = self.get_installation(repo.integration_id, repo.organization_id)
        client = installation.get_client()

        try:
            client.delete_hook(repo.config["project"], repo.config["repo"], webhook_id)
        except ApiError as exc:
            if exc.code == 404:
                return
            raise

    def _format_commits(
        self,
        client: BitbucketServerClient,
        repo: Repository,
        commit_list: Sequence[JsonMapping],
    ) -> list[CommitData]:
        return [
            {
                "id": c["id"],
                "repository": repo.name,
                "author_email": c["author"]["emailAddress"],
                "author_name": c["author"].get("displayName", c["author"]["name"]),
                "message": c["message"],
                "timestamp": datetime.fromtimestamp(c["authorTimestamp"] / 1000, timezone.utc),
                "patch_set": self._get_patchset(
                    client, repo.config["project"], repo.config["repo"], c["id"]
                ),
            }
            for c in commit_list
        ]

    def compare_commits(
        self, repo: Repository, start_sha: str | None, end_sha: str
    ) -> Sequence[JsonMapping]:
        installation = self.get_installation(repo.integration_id, repo.organization_id)
        client = installation.get_client()

        try:
            if "0" * 40 == start_sha or start_sha is None:
                commit_list = client.get_last_commits(repo.config["project"], repo.config["repo"])
            else:
                commit_list = client.get_commits(
                    repo.config["project"], repo.config["repo"], start_sha, end_sha
                )
            return self._format_commits(client, repo, commit_list)
        except Exception as e:
            installation.raise_error(e)

    def repository_url_path(self, repo: Repository) -> str | None:
        return repo.name

    def repository_web_url(self, repo: Repository) -> str | None:
        return repo.url.removesuffix("/browse") if repo.url else None

    def repository_external_slug(self, repo: Repository) -> str:
        return repo.name

    def _get_patchset(
        self, client: BitbucketServerClient, project: str, repo: str, sha: str
    ) -> list[CommitPatchFile]:
        """
        Get the modified files for a commit
        """

        key = f"get_changelist:{md5_text(project + repo).hexdigest()}:{sha}"
        commit_files = cache.get(key)
        if commit_files is None:
            commit_files = client.get_commit_filechanges(project, repo, sha)
            cache.set(key, commit_files, 900)

        return self._transform_patchset(commit_files)

    def _transform_patchset(self, values: Sequence[JsonMapping]) -> list[CommitPatchFile]:
        """Convert the patch data from Bitbucket into our internal format

        See sentry.models.Release.set_commits
        """
        changes: list[CommitPatchFile] = []
        for change in values:
            if change["type"] == "MODIFY":
                changes.append({"path": change["path"]["toString"], "type": "M"})
            if change["type"] == "ADD":
                changes.append({"path": change["path"]["toString"], "type": "A"})
            if change["type"] == "DELETE":
                changes.append({"path": change["path"]["toString"], "type": "D"})
            if change["type"] == "MOVE":
                changes.append({"path": change["srcPath"]["toString"], "type": "D"})
                changes.append({"path": change["path"]["toString"], "type": "A"})
        return changes
