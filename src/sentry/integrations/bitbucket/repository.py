from __future__ import annotations

import logging
from collections.abc import Mapping, MutableMapping, Sequence
from typing import TYPE_CHECKING, Any, cast

from sentry.integrations.bitbucket.tasks import update_repository_webhook
from sentry.integrations.bitbucket.webhook_config import (
    WEBHOOK_SECRET_FINGERPRINT_KEY,
    build_repository_webhook_data,
    target_webhook_secret,
    webhook_secret_fingerprint,
)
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
from sentry.shared_integrations.exceptions import ApiError
from sentry.utils.email import parse_email, parse_user_name

if TYPE_CHECKING:
    from sentry.integrations.bitbucket.integration import BitbucketIntegration  # NOQA

logger = logging.getLogger(__name__)


class BitbucketRepositoryProvider(IntegrationRepositoryProvider["BitbucketIntegration"]):
    name = "Bitbucket"
    repo_provider = IntegrationProviderSlug.BITBUCKET.value

    def get_repository_data(
        self, organization: Organization, config: MutableMapping[str, object]
    ) -> MutableMapping[str, object]:
        installation_id = cast(int | None, config.get("installation"))
        installation = self.get_installation(installation_id, organization.id)
        client = installation.get_client()
        identifier = cast(str, config["identifier"])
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
        installation = self.get_installation(repo.integration_id, repo.organization_id)
        secret = target_webhook_secret(installation.model.metadata)
        if repo.config.get("webhook_id"):
            # A restored or relinked repository keeps its hook, which may predate the
            # integration's current secret.
            if secret and repo.config.get(
                WEBHOOK_SECRET_FINGERPRINT_KEY
            ) != webhook_secret_fingerprint(secret):
                update_repository_webhook.delay(
                    installation.model.id, repo.organization_id, repo.id
                )
            return
        client = installation.get_client()
        try:
            resp = client.create_hook(
                repo.config["name"],
                build_repository_webhook_data(organization.id, secret or ""),
            )
        except Exception as e:
            installation.raise_error(e)
        webhook_id = resp["uuid"]
        config_updates: dict[str, object] = {"webhook_id": webhook_id}
        if secret:
            config_updates[WEBHOOK_SECRET_FINGERPRINT_KEY] = webhook_secret_fingerprint(secret)
        if repository_service.update_repository_config(
            organization_id=organization.id,
            id=repo.id,
            config_updates=config_updates,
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

    def on_delete_repository(self, repo: Repository) -> None:
        installation = self.get_installation(repo.integration_id, repo.organization_id)
        client = installation.get_client()

        try:
            client.delete_hook(repo.config["name"], repo.config["webhook_id"])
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

    def repository_external_slug(self, repo: Repository) -> str | None:
        return repo.name
