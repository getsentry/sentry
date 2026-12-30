import errno
import socket
import ssl
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
import responses
from requests.exceptions import TooManyRedirects
from taskbroker_client.retry import RetryTaskError

from sentry import audit_log
from sentry.auth.exceptions import IdentityNotValid
from sentry.constants import ObjectStatus
from sentry.exceptions import RestrictedIPAddress
from sentry.integrations.github.integration import GitHubIntegrationProvider
from sentry.integrations.github_enterprise.integration import GitHubEnterpriseIntegrationProvider
from sentry.integrations.gitlab.integration import GitlabIntegration
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.integration_health import IntegrationHealth
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.perforce.client import PerforceConfigurationError
from sentry.integrations.perforce.integration import PerforceIntegrationProvider
from sentry.integrations.perforce.p4protocol.protocol import P4Exception
from sentry.integrations.services.repository.impl import DatabaseBackedRepositoryService
from sentry.integrations.source_code_management import sync_repos as sync_repos_module
from sentry.integrations.source_code_management.repo_audit import log_repo_change
from sentry.integrations.source_code_management.repo_sync_status import (
    FEATURE,
    RepoSyncFailed,
    RepoSyncOk,
    RepoSyncTrigger,
    get_status,
    record_sync_requested,
)
from sentry.integrations.source_code_management.repository import RepositoryIntegration
from sentry.integrations.source_code_management.sync_repos import (
    create_repos_batch,
    sync_repos_for_org,
)
from sentry.locks import locks
from sentry.models.auditlogentry import AuditLogEntry
from sentry.models.commit import Commit
from sentry.models.repository import Repository
from sentry.shared_integrations.exceptions import (
    ApiConnectionResetError,
    ApiError,
    ApiForbiddenError,
    ApiHostError,
    ApiPaginationTruncated,
    ApiRateLimitedError,
    ApiTimeoutError,
    ApiUnauthorized,
    IntegrationConfigurationError,
    IntegrationError,
    ProxiedApiAuthorizationError,
    UnsupportedResponseType,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import IntegrationTestCase, TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode, assume_test_silo_mode_of, control_silo_test
from sentry.users.models.identity import Identity
from sentry.utils import json

RENAME_FEATURE = "organizations:scm-repo-sync-renames"


@control_silo_test
@patch("sentry.integrations.github.client.get_jwt", return_value="jwt_token_1")
class SyncReposForOrgTestCase(IntegrationTestCase):
    provider = GitHubIntegrationProvider
    base_url = "https://api.github.com"
    key = "github"

    def setUp(self) -> None:
        super().setUp()
        self.oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=self.integration
        )

    def _add_repos_response(self, repos: list[dict[str, object]]) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=200,
            json={
                "total_count": len(repos),
                "repositories": repos,
            },
        )

    @responses.activate
    def test_creates_new_repos(self, _: MagicMock) -> None:
        self._add_repos_response(
            [
                {"id": 1, "full_name": "getsentry/sentry", "name": "sentry"},
                {"id": 2, "full_name": "getsentry/snuba", "name": "snuba"},
            ]
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.filter(organization_id=self.organization.id).order_by("name")

        assert len(repos) == 2
        assert repos[0].name == "getsentry/sentry"
        assert repos[0].provider == "integrations:github"
        assert repos[1].name == "getsentry/snuba"

        with assume_test_silo_mode_of(AuditLogEntry):
            entries = AuditLogEntry.objects.filter(
                organization_id=self.organization.id,
                event=audit_log.get_event_id("REPO_ADDED"),
            )
            assert entries.count() == 2

    @responses.activate
    def test_creates_new_repos_with_auto_link(self, _: MagicMock) -> None:
        from sentry.models.projectrepository import ProjectRepository, ProjectRepositorySource

        with assume_test_silo_mode(SiloMode.CELL):
            self.create_project(organization=self.organization, slug="sentry")

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.get(organization_id=self.organization.id, external_id="1")
            assert ProjectRepository.objects.filter(
                repository=repo,
                source=ProjectRepositorySource.AUTO_NAME_MATCH,
                project__slug="sentry",
            ).exists()

    @responses.activate
    def test_disables_removed_repos(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/old-repo",
                external_id="99",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )

        # GitHub no longer returns this repo
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.DISABLED

            # The new repo should also be created
            assert Repository.objects.filter(
                organization_id=self.organization.id, external_id="1"
            ).exists()

        with assume_test_silo_mode_of(AuditLogEntry):
            assert AuditLogEntry.objects.filter(
                organization_id=self.organization.id,
                event=audit_log.get_event_id("REPO_DISABLED"),
            ).exists()
            assert AuditLogEntry.objects.filter(
                organization_id=self.organization.id,
                event=audit_log.get_event_id("REPO_ADDED"),
            ).exists()

    @responses.activate
    @with_feature(RENAME_FEATURE)
    def test_renames_repos(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/old-name",
                url="https://github.com/getsentry/old-name",
                config={"name": "getsentry/old-name", "other": "kept"},
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/new-name", "name": "new-name"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.name == "getsentry/new-name"
            assert repo.url == "https://github.com/getsentry/new-name"
            assert repo.config == {"name": "getsentry/new-name", "other": "kept"}
            assert repo.status == ObjectStatus.ACTIVE
            assert Repository.objects.filter(organization_id=self.organization.id).count() == 1

    @responses.activate
    @with_feature(RENAME_FEATURE)
    def test_renames_disabled_repos(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/old-name",
                url="https://github.com/getsentry/old-name",
                config={"name": "getsentry/old-name"},
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.DISABLED,
            )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/new-name", "name": "new-name"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.name == "getsentry/new-name"
            assert repo.url == "https://github.com/getsentry/new-name"
            assert repo.status == ObjectStatus.ACTIVE

    @responses.activate
    def test_restores_without_queuing_renames_when_flag_is_off(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = self.create_repo(
                name="org/old",
                provider="integrations:github",
                integration_id=self.integration.id,
                external_id="1",
            )
            repo.update(status=ObjectStatus.DISABLED)
        self._add_repos_response([{"id": 1, "full_name": "org/new", "name": "new"}])

        with (
            self.feature({RENAME_FEATURE: False}),
            patch.object(sync_repos_module.rename_repos_batch, "apply_async") as enqueue,
            self.tasks(),
        ):
            sync_repos_for_org(self.oi.id)

        enqueue.assert_not_called()
        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.ACTIVE
            assert repo.name == "org/old"

    @responses.activate
    def test_queued_rename_skipped_after_flag_is_disabled(self, _: MagicMock) -> None:
        repo = self.create_repo(
            name="org/old",
            provider="integrations:github",
            integration_id=self.integration.id,
            external_id="1",
        )
        self._add_repos_response([{"id": 1, "full_name": "org/new", "name": "new"}])
        with (
            self.feature(RENAME_FEATURE),
            patch.object(sync_repos_module.rename_repos_batch, "apply_async") as enqueue,
        ):
            sync_repos_for_org(self.oi.id)
        enqueue.assert_called_once()

        with self.feature({RENAME_FEATURE: False}):
            sync_repos_module.rename_repos_batch(**enqueue.call_args.kwargs["kwargs"])

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.name == "org/old"

    @responses.activate
    @patch("sentry.integrations.source_code_management.sync_repos.rename_repos_batch.apply_async")
    @with_feature(RENAME_FEATURE)
    def test_does_not_rename_unchanged_repos(self, mock_rename: MagicMock, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/sentry",
                url="https://github.com/getsentry/sentry",
                config={"name": "getsentry/sentry"},
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        mock_rename.assert_not_called()

    @responses.activate
    @with_feature(RENAME_FEATURE)
    def test_repairs_url_when_only_url_is_stale(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/sentry",
                url=None,
                config={"name": "getsentry/sentry"},
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.name == "getsentry/sentry"
            assert repo.url == "https://github.com/getsentry/sentry"

    @responses.activate
    @patch("sentry.integrations.source_code_management.sync_repos.SYNC_BATCH_SIZE", 2)
    @patch("sentry.integrations.source_code_management.sync_repos.rename_repos_batch.apply_async")
    @with_feature(RENAME_FEATURE)
    def test_dispatches_renames_in_batches(self, mock_rename: MagicMock, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            for i in range(1, 4):
                Repository.objects.create(
                    organization_id=self.organization.id,
                    name=f"old-org/repo-{i}",
                    url=f"https://github.com/old-org/repo-{i}",
                    config={"name": f"old-org/repo-{i}"},
                    external_id=str(i),
                    provider="integrations:github",
                    integration_id=self.integration.id,
                    status=ObjectStatus.ACTIVE,
                )

        self._add_repos_response(
            [{"id": i, "full_name": f"new-org/repo-{i}", "name": f"repo-{i}"} for i in range(1, 4)]
        )

        sync_repos_for_org(self.oi.id)

        batches = [call.kwargs["kwargs"]["renames"] for call in mock_rename.call_args_list]
        assert [len(batch) for batch in batches] == [2, 1]
        assert {rename["name"] for batch in batches for rename in batch} == {
            "new-org/repo-1",
            "new-org/repo-2",
            "new-org/repo-3",
        }

    @responses.activate
    @with_feature(RENAME_FEATURE)
    def test_rename_skips_repo_deleted_after_sync_read_it(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/old-name",
                url="https://github.com/getsentry/old-name",
                config={"name": "getsentry/old-name"},
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/new-name", "name": "new-name"}])

        find_renames = sync_repos_module._find_renames

        def find_renames_then_delete(**kwargs: Any) -> list[dict[str, Any]]:
            renames = find_renames(**kwargs)
            with assume_test_silo_mode(SiloMode.CELL):
                Repository.objects.filter(id=repo.id).update(status=ObjectStatus.PENDING_DELETION)
            return renames

        with (
            patch.object(sync_repos_module, "_find_renames", side_effect=find_renames_then_delete),
            self.tasks(),
        ):
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.PENDING_DELETION
            assert repo.name == "getsentry/old-name"
            assert repo.url == "https://github.com/getsentry/old-name"

    @responses.activate
    def test_restore_keeps_rename_that_lands_first(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/old-name",
                url="https://github.com/getsentry/old-name",
                config={"name": "getsentry/old-name"},
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.DISABLED,
            )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/new-name", "name": "new-name"}])

        enable = DatabaseBackedRepositoryService.enable_repositories_by_external_ids

        def rename_then_enable(self: DatabaseBackedRepositoryService, **kwargs: Any) -> Any:
            # The rename commits between the sync's read and the restore write.
            Repository.objects.filter(id=repo.id).update(
                name="getsentry/new-name",
                url="https://github.com/getsentry/new-name",
                config={"name": "getsentry/new-name"},
            )
            return enable(self, **kwargs)

        with (
            patch.object(
                DatabaseBackedRepositoryService,
                "enable_repositories_by_external_ids",
                rename_then_enable,
            ),
            self.tasks(),
        ):
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.ACTIVE
            assert repo.name == "getsentry/new-name"
            assert repo.url == "https://github.com/getsentry/new-name"

    @responses.activate
    @with_feature(RENAME_FEATURE)
    def test_rename_skips_repo_renamed_by_webhook_after_sync_read_it(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/old-name",
                url=None,
                config={"name": "getsentry/old-name"},
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )

        # The sync sees a stale URL and queues a URL-only repair for the old name.
        self._add_repos_response([{"id": 1, "full_name": "getsentry/old-name", "name": "old-name"}])

        find_renames = sync_repos_module._find_renames

        def find_renames_then_webhook(**kwargs: Any) -> list[dict[str, Any]]:
            renames = find_renames(**kwargs)
            with assume_test_silo_mode(SiloMode.CELL):
                Repository.objects.filter(id=repo.id).update(
                    name="getsentry/new-name",
                    url="https://github.com/getsentry/new-name",
                    config={"name": "getsentry/new-name"},
                )
            return renames

        with (
            patch.object(sync_repos_module, "_find_renames", side_effect=find_renames_then_webhook),
            self.tasks(),
        ):
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.name == "getsentry/new-name"
            assert repo.url == "https://github.com/getsentry/new-name"
            assert repo.config == {"name": "getsentry/new-name"}

    @responses.activate
    def test_skips_disable_for_repo_with_recent_activity(self, _: MagicMock) -> None:
        # A repo that's missing from the provider's listing AND has a recent
        # commit row should NOT be disabled — the activity says it's still
        # live, so the provider listing is more likely wrong than the repo
        # being deleted. Used as a final safety guard before disable.
        with assume_test_silo_mode(SiloMode.CELL):
            still_active_repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/old-but-active-repo",
                external_id="99",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )
            Commit.objects.create(
                organization_id=self.organization.id,
                repository_id=still_active_repo.id,
                key="abc123",
            )

        # Provider isn't returning the active repo
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            still_active_repo.refresh_from_db()
            assert still_active_repo.status == ObjectStatus.ACTIVE

    @responses.activate
    def test_re_enables_restored_repos(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/sentry",
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.DISABLED,
            )

        # GitHub returns the repo again
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.ACTIVE

        with assume_test_silo_mode_of(AuditLogEntry):
            assert AuditLogEntry.objects.filter(
                organization_id=self.organization.id,
                event=audit_log.get_event_id("REPO_ENABLED"),
            ).exists()

    @responses.activate
    @patch(
        "sentry.plugins.providers.integration_repository.IntegrationRepositoryProvider.on_create_repository"
    )
    def test_restored_repos_run_on_create(self, mock_on_create: MagicMock, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/sentry",
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.DISABLED,
            )
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        mock_on_create.assert_called_once()
        assert mock_on_create.call_args.args[0].id == repo.id

    @responses.activate
    @patch(
        "sentry.plugins.providers.integration_repository.IntegrationRepositoryProvider.on_create_repository",
        side_effect=IntegrationError("hook creation failed"),
    )
    def test_restore_continues_when_on_create_fails(
        self, mock_on_create: MagicMock, _: MagicMock
    ) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repos = [
                Repository.objects.create(
                    organization_id=self.organization.id,
                    name=f"getsentry/{name}",
                    external_id=external_id,
                    provider="integrations:github",
                    integration_id=self.integration.id,
                    status=ObjectStatus.DISABLED,
                )
                for external_id, name in (("1", "sentry"), ("2", "snuba"))
            ]
        self._add_repos_response(
            [
                {"id": 1, "full_name": "getsentry/sentry", "name": "sentry"},
                {"id": 2, "full_name": "getsentry/snuba", "name": "snuba"},
            ]
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        assert mock_on_create.call_count == 2
        with assume_test_silo_mode(SiloMode.CELL):
            for repo in repos:
                repo.refresh_from_db()
                assert repo.status == ObjectStatus.ACTIVE

    @patch(
        "sentry.plugins.providers.integration_repository.IntegrationRepositoryProvider.on_create_repository"
    )
    def test_restore_retry_finishes_repos_after_partial_failure(
        self, mock_on_create: MagicMock, _: MagicMock
    ) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            for external_id, name in (("1", "sentry"), ("2", "snuba")):
                Repository.objects.create(
                    organization_id=self.organization.id,
                    name=f"getsentry/{name}",
                    external_id=external_id,
                    provider="integrations:github",
                    integration_id=self.integration.id,
                    status=ObjectStatus.DISABLED,
                )

        calls = 0

        def fail_first_audit(**kwargs: Any) -> None:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise Exception("audit write failed")
            log_repo_change(**kwargs)

        with patch.object(sync_repos_module, "log_repo_change", side_effect=fail_first_audit):
            # The first attempt enables both repos, then fails on the first audit write.
            with pytest.raises(Exception, match="audit write failed"):
                sync_repos_module.restore_repos_batch(
                    organization_integration_id=self.oi.id, external_ids=["1", "2"]
                )
            sync_repos_module.restore_repos_batch(
                organization_integration_id=self.oi.id, external_ids=["1", "2"]
            )

        assert mock_on_create.call_count == 2
        with assume_test_silo_mode_of(AuditLogEntry):
            assert (
                AuditLogEntry.objects.filter(
                    organization_id=self.organization.id,
                    event=audit_log.get_event_id("REPO_ENABLED"),
                ).count()
                == 2
            )

    @responses.activate
    def test_no_changes_needed(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/sentry",
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.filter(organization_id=self.organization.id)
            assert len(repos) == 1
            assert repos[0].status == ObjectStatus.ACTIVE

    @responses.activate
    def test_transfers_repo_from_other_integration_in_same_org(self, _: MagicMock) -> None:
        old_integration = self.create_integration(
            organization=self.organization, external_id="old-gh-org", provider="github"
        )
        old_oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=old_integration
        )
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="old-org/sentry",
                url="https://github.com/old-org/sentry",
                external_id="1",
                provider="integrations:github",
                integration_id=old_integration.id,
                status=ObjectStatus.ACTIVE,
                config={"name": "old-org/sentry", "webhook_id": 5},
            )
            Commit.objects.create(
                organization_id=self.organization.id, repository_id=repo.id, key="abc123"
            )
        code_mapping = self.create_code_mapping(
            project=self.project, repo=repo, organization_integration=old_oi
        )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.filter(organization_id=self.organization.id).count() == 1
            repo.refresh_from_db()
            assert repo.integration_id == self.integration.id
            assert repo.status == ObjectStatus.ACTIVE
            assert repo.name == "getsentry/sentry"
            assert repo.url == "https://github.com/getsentry/sentry"
            assert repo.config == {"name": "getsentry/sentry", "webhook_id": 5}
            assert Commit.objects.filter(repository_id=repo.id).exists()

            code_mapping.refresh_from_db()
            assert code_mapping.integration_id == self.integration.id
            assert code_mapping.organization_integration_id == self.oi.id

    @responses.activate
    def test_transfers_disabled_repo_from_other_integration(self, _: MagicMock) -> None:
        old_integration = self.create_integration(
            organization=self.organization, external_id="old-gh-org", provider="github"
        )
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="old-org/sentry",
                external_id="1",
                provider="integrations:github",
                integration_id=old_integration.id,
                status=ObjectStatus.DISABLED,
            )
        code_mapping = self.create_code_mapping(
            project=self.project,
            repo=repo,
            organization_integration=old_integration.organizationintegration_set.get(),
        )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.integration_id == self.integration.id
            assert repo.status == ObjectStatus.ACTIVE
            assert repo.name == "getsentry/sentry"

            code_mapping.refresh_from_db()
            assert code_mapping.integration_id == self.integration.id
            assert code_mapping.organization_integration_id == self.oi.id

    @responses.activate
    @patch(
        "sentry.integrations.services.repository.repository_service.transfer_repository_to_integration",
        return_value=False,
    )
    def test_does_not_report_repo_when_transfer_does_not_apply(
        self, mock_transfer: MagicMock, _: MagicMock
    ) -> None:
        old_integration = self.create_integration(
            organization=self.organization, external_id="old-gh-org", provider="github"
        )
        self.create_repo(
            project=self.project,
            name="old-org/sentry",
            external_id="1",
            provider="integrations:github",
            integration_id=old_integration.id,
        )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        assert mock_transfer.called
        with assume_test_silo_mode_of(AuditLogEntry):
            assert not AuditLogEntry.objects.filter(
                organization_id=self.organization.id,
                event=audit_log.get_event_id("REPO_ENABLED"),
            ).exists()

    @responses.activate
    def test_does_not_transfer_repo_in_other_org(self, _: MagicMock) -> None:
        other_org = self.create_organization()
        other_integration = self.create_integration(
            organization=other_org, external_id="old-gh-org", provider="github"
        )
        with assume_test_silo_mode(SiloMode.CELL):
            other_repo = Repository.objects.create(
                organization_id=other_org.id,
                name="old-org/sentry",
                external_id="1",
                provider="integrations:github",
                integration_id=other_integration.id,
                status=ObjectStatus.ACTIVE,
            )

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            other_repo.refresh_from_db()
            assert other_repo.integration_id == other_integration.id
            assert other_repo.name == "old-org/sentry"
            new_repo = Repository.objects.get(organization_id=self.organization.id)
            assert new_repo.integration_id == self.integration.id

    @responses.activate
    def test_stamps_last_sync_on_org_integration(self, _: MagicMock) -> None:
        self.oi.config = {
            "last_sync": "2020-01-01T00:00:00+00:00",
            "last_repos_change": "2020-01-01T00:00:00+00:00",
        }
        self.oi.save()

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        self.oi.refresh_from_db()
        assert self.oi.config["last_sync"] > "2020-01-01T00:00:00+00:00"
        assert self.oi.config["last_repos_change"] > "2020-01-01T00:00:00+00:00"

    @responses.activate
    def test_does_not_stamp_last_repos_change_when_no_diff(self, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/sentry",
                external_id="1",
                integration_id=self.integration.id,
                provider="integrations:github",
            )

        self.oi.config = {
            "last_sync": "2020-01-01T00:00:00+00:00",
            "last_repos_change": "2020-01-01T00:00:00+00:00",
        }
        self.oi.save()

        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        self.oi.refresh_from_db()
        assert self.oi.config["last_sync"] > "2020-01-01T00:00:00+00:00"
        assert self.oi.config["last_repos_change"] == "2020-01-01T00:00:00+00:00"

    def test_missing_org_integration(self, _: MagicMock) -> None:
        sync_repos_for_org(0)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    def test_inactive_integration(self, _: MagicMock) -> None:
        self.integration.update(status=ObjectStatus.DISABLED)

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @with_feature(FEATURE)
    @responses.activate
    def test_requested_sync_is_done_once_its_batches_finish(self, _: MagicMock) -> None:
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])
        record_sync_requested(self.organization.id, self.integration.id, RepoSyncTrigger.MANUAL)

        with patch.object(create_repos_batch, "apply_async") as mock_create_repos_batch:
            sync_repos_for_org(self.oi.id, track_status=True)

        assert get_status(self.organization.id, self.integration.id) == RepoSyncOk(
            state="syncing", trigger=RepoSyncTrigger.MANUAL
        )

        create_repos_batch(**mock_create_repos_batch.call_args.kwargs["kwargs"])

        assert get_status(self.organization.id, self.integration.id) == RepoSyncOk(
            state="done", trigger=RepoSyncTrigger.MANUAL
        )

    @with_feature(FEATURE)
    @responses.activate
    def test_requested_sync_records_why_it_halted(self, _: MagicMock) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=403,
            json={"message": "API rate limit exceeded"},
        )
        record_sync_requested(self.organization.id, self.integration.id, RepoSyncTrigger.MANUAL)

        sync_repos_for_org(self.oi.id, track_status=True)

        assert get_status(self.organization.id, self.integration.id) == RepoSyncFailed(
            trigger=RepoSyncTrigger.MANUAL, reason="rate_limited"
        )

    @with_feature(FEATURE)
    @responses.activate
    def test_requested_sync_retries_a_provider_outage(self, _: MagicMock) -> None:
        responses.add(
            responses.GET, self.base_url + "/installation/repositories?per_page=100", status=502
        )
        record_sync_requested(self.organization.id, self.integration.id, RepoSyncTrigger.INSTALL)

        with (
            patch("taskbroker_client.retry.current_task") as mock_task,
            pytest.raises(RetryTaskError),
        ):
            mock_task.return_value.retries_remaining = True
            sync_repos_for_org(self.oi.id, track_status=True)

        assert get_status(self.organization.id, self.integration.id) == RepoSyncOk(
            state="syncing", trigger=RepoSyncTrigger.INSTALL
        )

        with patch("taskbroker_client.retry.current_task") as mock_task:
            mock_task.return_value.retries_remaining = False
            sync_repos_for_org(self.oi.id, track_status=True)

        assert get_status(self.organization.id, self.integration.id) == RepoSyncFailed(
            trigger=RepoSyncTrigger.INSTALL, reason="host_unreachable"
        )

    @responses.activate
    def test_daily_sync_does_not_retry_a_provider_outage(self, _: MagicMock) -> None:
        responses.add(
            responses.GET, self.base_url + "/installation/repositories?per_page=100", status=502
        )

        sync_repos_for_org(self.oi.id)

    @with_feature(FEATURE)
    @responses.activate
    def test_daily_sync_batch_does_not_finish_a_requested_sync(self, _: MagicMock) -> None:
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])
        record_sync_requested(self.organization.id, self.integration.id, RepoSyncTrigger.MANUAL)
        with patch.object(create_repos_batch, "apply_async") as mock_create_repos_batch:
            sync_repos_for_org(self.oi.id, track_status=True)

        batch = mock_create_repos_batch.call_args.kwargs["kwargs"]
        create_repos_batch(**{**batch, "track_status": False})

        assert get_status(self.organization.id, self.integration.id) == RepoSyncOk(
            state="syncing", trigger=RepoSyncTrigger.MANUAL
        )

    @responses.activate
    def test_fetches_pages_in_parallel(self, _: MagicMock) -> None:
        url = self.base_url + "/installation/repositories"
        # Only the parallel path reads rel="last"; the serial one follows rel="next".
        responses.add(
            responses.GET,
            url,
            match=[responses.matchers.query_param_matcher({"per_page": "100"})],
            json={
                "total_count": 2,
                "repositories": [{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}],
            },
            headers={"Link": f'<{url}?per_page=100&page=2>; rel="last"'},
        )
        responses.add(
            responses.GET,
            url,
            match=[responses.matchers.query_param_matcher({"per_page": "100", "page": "2"})],
            json={
                "total_count": 2,
                "repositories": [{"id": 2, "full_name": "getsentry/snuba", "name": "snuba"}],
            },
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert set(Repository.objects.values_list("external_id", flat=True)) == {"1", "2"}

    @responses.activate
    def test_daily_sync_has_no_status(self, _: MagicMock) -> None:
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        assert get_status(self.organization.id, self.integration.id) is None

    @responses.activate
    def test_rate_limited_halts_without_retry(self, _: MagicMock) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=403,
            json={
                "message": "API rate limit exceeded",
                "documentation_url": "https://docs.github.com/rest/overview/resources-in-the-rest-api#rate-limiting",
            },
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_installation_suspended_halts_without_retry(
        self, mock_get_repositories: MagicMock, _: MagicMock
    ) -> None:
        mock_get_repositories.side_effect = ApiForbiddenError(
            '{"message":"This installation has been suspended"}'
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @responses.activate
    def test_skips_create_for_pending_deletion_repos(self, _: MagicMock) -> None:
        # A repo in PENDING_DELETION state should be treated as already known;
        # the sync must not re-create it just because the provider still lists it.
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/sentry",
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.PENDING_DELETION,
            )

        # Provider still returns this repo.
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            # Still exactly one row, still in PENDING_DELETION — not duplicated.
            repos = Repository.objects.filter(organization_id=self.organization.id, external_id="1")
            assert repos.count() == 1
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.PENDING_DELETION

    @responses.activate
    def test_skips_create_for_deletion_in_progress_repos(self, _: MagicMock) -> None:
        # A repo in DELETION_IN_PROGRESS state must also be excluded so the
        # sync doesn't race with an ongoing deletion and re-create the row.
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/sentry",
                external_id="1",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.DELETION_IN_PROGRESS,
            )

        # Provider still returns this repo.
        self._add_repos_response([{"id": 1, "full_name": "getsentry/sentry", "name": "sentry"}])

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.filter(organization_id=self.organization.id, external_id="1")
            assert repos.count() == 1
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.DELETION_IN_PROGRESS

    @patch("sentry.integrations.github.client.GitHubBaseClient.get_repos")
    def test_truncated_fetch_skips_disable(self, mock_get_repos: MagicMock, _: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="getsentry/old-repo",
                external_id="99",
                provider="integrations:github",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
            )

        # Raw GitHub API response shape — the integration must transform this
        # into RepositoryInfo before it reaches sync_repos.
        mock_get_repos.side_effect = ApiPaginationTruncated(
            partial_data=[
                {"id": 1, "full_name": "getsentry/sentry", "name": "sentry"},
            ]
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.ACTIVE  # not disabled
            # Creation still runs on the transformed partial list
            assert Repository.objects.filter(
                organization_id=self.organization.id, external_id="1"
            ).exists()


@control_silo_test
class SyncReposForOrgGHETestCase(TestCase):
    @patch("sentry.integrations.github.client.GitHubBaseClient.get_repos")
    def test_creates_new_repos_for_ghe(self, mock_get_repos: MagicMock) -> None:
        GitHubEnterpriseIntegrationProvider().setup()

        integration = self.create_integration(
            organization=self.organization,
            external_id="35.232.149.196:12345",
            provider="github_enterprise",
            metadata={
                "domain_name": "35.232.149.196/testorg",
                "installation_id": "12345",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )
        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )

        mock_get_repos.return_value = [
            {"id": 1, "full_name": "testorg/repo1", "name": "repo1"},
            {"id": 2, "full_name": "testorg/repo2", "name": "repo2"},
        ]

        with self.tasks():
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.filter(organization_id=self.organization.id).order_by("name")

        assert len(repos) == 2
        assert repos[0].provider == "integrations:github_enterprise"

    @patch("sentry.integrations.github.client.GitHubBaseClient.get_repos")
    @with_feature(RENAME_FEATURE)
    def test_renames_repos_for_ghe(self, mock_get_repos: MagicMock) -> None:
        GitHubEnterpriseIntegrationProvider().setup()
        integration = self._create_ghe_integration("ghe.example.com")
        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )
        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="testorg/old-name",
                url="https://ghe.example.com/testorg/old-name",
                config={"name": "testorg/old-name"},
                external_id="1",
                provider="integrations:github_enterprise",
                integration_id=integration.id,
                status=ObjectStatus.ACTIVE,
            )

        mock_get_repos.return_value = [
            {"id": 1, "full_name": "testorg/new-name", "name": "new-name"}
        ]

        with self.tasks():
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.name == "testorg/new-name"
            assert repo.url == "https://ghe.example.com/testorg/new-name"
            assert repo.config == {"name": "testorg/new-name"}

    def _create_ghe_integration(self, host: str) -> Integration:
        return self.create_integration(
            organization=self.organization,
            external_id=f"{host}:12345",
            provider="github_enterprise",
            metadata={
                "domain_name": f"{host}/testorg",
                "installation_id": "12345",
                "installation": {"id": "2", "private_key": "private_key", "verify_ssl": True},
            },
        )

    def _assert_other_integration_repo_untouched(
        self, other_integration: Integration, status: int
    ) -> Integration:
        """
        Syncs a GHE integration that lists repo id 1 while the org already has a repo with
        id 1 on ``other_integration``, and asserts that repo is left alone. Returns the
        synced integration so callers can check what, if anything, it got.
        """
        GitHubEnterpriseIntegrationProvider().setup()
        provider = f"integrations:{other_integration.provider}"
        integration = self._create_ghe_integration("10.0.0.2")
        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )
        with assume_test_silo_mode(SiloMode.CELL):
            other_repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="testorg/other",
                external_id="1",
                provider=provider,
                integration_id=other_integration.id,
                status=status,
            )

        with (
            patch(
                "sentry.integrations.github.client.GitHubBaseClient.get_repos",
                return_value=[{"id": 1, "full_name": "testorg/repo1", "name": "repo1"}],
            ),
            self.tasks(),
        ):
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            other_repo.refresh_from_db()
            assert other_repo.integration_id == other_integration.id
            assert other_repo.provider == provider
            assert other_repo.name == "testorg/other"
            assert other_repo.status == status
        return integration

    def _assert_nothing_linked(self, integration: Integration) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            assert not Repository.objects.filter(
                organization_id=self.organization.id, integration_id=integration.id
            ).exists()

    def test_does_not_transfer_repo_between_ghe_integrations(self) -> None:
        # Same numeric ID on a different host is a different repository.
        integration = self._assert_other_integration_repo_untouched(
            self._create_ghe_integration("10.0.0.1"), ObjectStatus.ACTIVE
        )
        self._assert_nothing_linked(integration)

    def test_does_not_transfer_disabled_repo_between_ghe_integrations(self) -> None:
        integration = self._assert_other_integration_repo_untouched(
            self._create_ghe_integration("10.0.0.1"), ObjectStatus.DISABLED
        )
        self._assert_nothing_linked(integration)

    def test_does_not_reuse_disabled_github_repo_for_ghe(self) -> None:
        # github.com and GHE number repositories independently.
        github_integration = self.create_integration(
            organization=self.organization, external_id="gh-org", provider="github"
        )
        self._assert_other_integration_repo_untouched(github_integration, ObjectStatus.DISABLED)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.filter(
                organization_id=self.organization.id,
                provider="integrations:github_enterprise",
                external_id="1",
                status=ObjectStatus.ACTIVE,
            ).exists()

    @patch("sentry.integrations.github.client.GitHubBaseClient.get_repos")
    def test_truncated_fetch_skips_disable_for_ghe(self, mock_get_repos: MagicMock) -> None:
        # Same partial-data transformation as the GitHub path: when GHE's
        # client raises ApiPaginationTruncated with raw API dicts, the
        # integration must transform them to RepositoryInfo before re-raising
        # so sync_repos doesn't KeyError on `external_id`.

        GitHubEnterpriseIntegrationProvider().setup()

        integration = self.create_integration(
            organization=self.organization,
            external_id="35.232.149.196:12345",
            provider="github_enterprise",
            metadata={
                "domain_name": "35.232.149.196/testorg",
                "installation_id": "12345",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )
        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )

        with assume_test_silo_mode(SiloMode.CELL):
            repo = Repository.objects.create(
                organization_id=self.organization.id,
                name="testorg/old-repo",
                external_id="99",
                provider="integrations:github_enterprise",
                integration_id=integration.id,
                status=ObjectStatus.ACTIVE,
            )

        # Raw GHE API dicts in partial_data — must be transformed by the
        # integration before sync_repos sees them.
        mock_get_repos.side_effect = ApiPaginationTruncated(
            partial_data=[{"id": 1, "full_name": "testorg/repo1", "name": "repo1"}]
        )

        with self.tasks():
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repo.refresh_from_db()
            assert repo.status == ObjectStatus.ACTIVE  # not disabled
            # Creation still runs on the transformed partial list — fails
            # if partial_data wasn't run through the transform.
            assert Repository.objects.filter(
                organization_id=self.organization.id, external_id="1"
            ).exists()


@control_silo_test
class SyncReposForOrgGitLabTestCase(TestCase):
    @responses.activate
    def test_creates_new_repos_for_gitlab(self) -> None:
        integration = self.create_provider_integration(
            provider="gitlab",
            name="Example Gitlab",
            external_id="example.gitlab.com:group-x",
            metadata={
                "instance": "example.gitlab.com",
                "base_url": "https://example.gitlab.com",
                "domain_name": "example.gitlab.com/group-x",
                "verify_ssl": False,
                "group_id": 1,
                "webhook_secret": "secret123",
            },
        )
        identity = Identity.objects.create(
            idp=self.create_identity_provider(type="gitlab", config={}),
            user=self.user,
            external_id="gitlab123",
            data={"access_token": "123456789"},
        )
        integration.add_organization(self.organization, self.user, identity.id)

        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )

        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/groups/1/projects?search=&simple=True&include_subgroups=False&page=1&per_page=100&order_by=last_activity_at",
            json=[
                {
                    "id": 10,
                    "name_with_namespace": "getsentry / sentry",
                    "path_with_namespace": "getsentry/sentry",
                    "web_url": "https://example.gitlab.com/getsentry/sentry",
                },
                {
                    "id": 20,
                    "name_with_namespace": "getsentry / snuba",
                    "path_with_namespace": "getsentry/snuba",
                    "web_url": "https://example.gitlab.com/getsentry/snuba",
                },
            ],
        )

        # Webhook creation for each new repo
        responses.add(
            responses.POST,
            "https://example.gitlab.com/api/v4/projects/10/hooks",
            json={"id": 99},
        )
        responses.add(
            responses.POST,
            "https://example.gitlab.com/api/v4/projects/20/hooks",
            json={"id": 100},
        )

        with self.tasks():
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.filter(organization_id=self.organization.id).order_by("name")

        assert len(repos) == 2
        assert repos[0].provider == "integrations:gitlab"

    @responses.activate
    def test_error_dict_response_raises_integration_error(self) -> None:
        integration = self.create_provider_integration(
            provider="gitlab",
            name="Example Gitlab 2",
            external_id="example2.gitlab.com:group-y",
            metadata={
                "instance": "example.gitlab.com",
                "base_url": "https://example.gitlab.com",
                "domain_name": "example.gitlab.com/group-y",
                "verify_ssl": False,
                "group_id": 1,
                "webhook_secret": "secret123",
            },
        )
        identity = Identity.objects.create(
            idp=self.create_identity_provider(type="gitlab", config={}),
            user=self.user,
            external_id="gitlab456",
            data={"access_token": "123456789"},
        )
        integration.add_organization(self.organization, self.user, identity.id)
        installation = integration.get_installation(organization_id=self.organization.id)

        responses.add(
            responses.GET,
            "https://example.gitlab.com/api/v4/groups/1/projects?search=&simple=True&include_subgroups=False&page=1&per_page=100&order_by=last_activity_at",
            json={"status": "error", "error": "group not accessible"},
        )

        assert isinstance(installation, GitlabIntegration)
        with pytest.raises(IntegrationError, match="Expected list of projects"):
            installation.get_repositories()


@control_silo_test
class SyncReposForOrgBitbucketTestCase(TestCase):
    def setUp(self) -> None:
        integration = self.create_provider_integration(
            provider="bitbucket",
            external_id="connect:1234567",
            name="sentryuser",
            metadata={
                "base_url": "https://api.bitbucket.org",
                "domain_name": "bitbucket.org/sentryuser",
                "shared_secret": "secret123",
                "subject": "connect:1234567",
            },
        )
        integration.add_organization(self.organization, self.user)
        self.integration = integration
        self.oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )

    def add_repos_response(self, repo_numbers: tuple[int, ...]) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser",
            json={
                "values": [
                    {
                        "uuid": f"{{uuid-00{i}}}",
                        "full_name": f"sentryuser/repo{i}",
                        "mainbranch": {"name": "main"},
                        "is_private": True,
                        "size": 1000,
                        "description": "",
                    }
                    for i in repo_numbers
                ]
            },
        )

    def add_hook_response(self, i: int) -> None:
        responses.add(
            responses.POST,
            f"https://api.bitbucket.org/2.0/repositories/sentryuser/repo{i}/hooks",
            json={
                "uuid": f"{{hook-00{i}}}",
                "url": f"http://testserver/extensions/bitbucket/organizations/{self.organization.id}/webhook/",
                "events": ["repo:push", "pullrequest:fulfilled"],
                "active": True,
            },
            status=201,
        )

    @responses.activate
    def test_creates_new_repos(self) -> None:
        self.add_repos_response((1, 2))
        for i in (1, 2):
            self.add_hook_response(i)

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.filter(organization_id=self.organization.id).order_by("name")
            assert [(r.name, r.external_id, r.url, r.config) for r in repos] == [
                (
                    f"sentryuser/repo{i}",
                    f"{{uuid-00{i}}}",
                    f"https://bitbucket.org/sentryuser/repo{i}",
                    {"name": f"sentryuser/repo{i}", "webhook_id": f"{{hook-00{i}}}"},
                )
                for i in (1, 2)
            ]

    @responses.activate
    def test_failed_webhook_does_not_block_batch(self) -> None:
        self.add_repos_response((1, 2, 3))
        responses.add(
            responses.POST,
            "https://api.bitbucket.org/2.0/repositories/sentryuser/repo1/hooks",
            status=403,
            json={"type": "error", "error": {"message": "Forbidden"}},
        )
        for i in (2, 3):
            self.add_hook_response(i)

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = {
                r.name: r
                for r in Repository.objects.filter(
                    organization_id=self.organization.id, status=ObjectStatus.ACTIVE
                )
            }
        assert set(repos) == {"sentryuser/repo1", "sentryuser/repo2", "sentryuser/repo3"}
        assert "webhook_id" not in repos["sentryuser/repo1"].config
        assert repos["sentryuser/repo2"].config["webhook_id"] == "{hook-002}"
        assert repos["sentryuser/repo3"].config["webhook_id"] == "{hook-003}"

        with assume_test_silo_mode_of(AuditLogEntry):
            assert (
                AuditLogEntry.objects.filter(
                    organization_id=self.organization.id,
                    event=audit_log.get_event_id("REPO_ADDED"),
                ).count()
                == 3
            )

    @with_feature(FEATURE)
    @responses.activate
    def test_unauthorized_halts_with_its_reason(self) -> None:
        responses.add(
            responses.GET,
            "https://api.bitbucket.org/2.0/repositories/sentryuser",
            status=401,
            json={"type": "error", "error": {"message": "Unauthorized"}},
        )
        record_sync_requested(self.organization.id, self.integration.id, RepoSyncTrigger.MANUAL)

        sync_repos_for_org(self.oi.id, track_status=True)

        assert get_status(self.organization.id, self.integration.id) == RepoSyncFailed(
            trigger=RepoSyncTrigger.MANUAL, reason="unauthorized"
        )


@control_silo_test
class SyncReposForOrgVstsTestCase(TestCase):
    @patch("sentry.integrations.vsts.integration.VstsIntegration.get_client")
    def test_creates_new_repos_for_vsts(self, mock_get_client: MagicMock) -> None:
        integration = self.create_provider_integration(
            provider="vsts",
            external_id="vsts-account-id",
            name="MyVSTSAccount",
            metadata={"domain_name": "https://myvstsaccount.visualstudio.com/"},
        )
        identity = Identity.objects.create(
            idp=self.create_identity_provider(type="vsts"),
            user=self.user,
            external_id="vsts123",
            data={
                "access_token": "123456789",
                "expires": 9999999999,
                "refresh_token": "rxxx",
                "token_type": "jwt-bearer",
            },
        )
        integration.add_organization(self.organization, self.user, identity.id)

        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )

        mock_client = MagicMock()
        mock_client.get_repos.return_value = {
            "value": [
                {
                    "id": "repo-uuid-1",
                    "name": "cool-service",
                    "project": {"name": "ProjectA"},
                    "webUrl": "https://myvstsaccount.visualstudio.com/_git/cool-service",
                },
                {
                    "id": "repo-uuid-2",
                    "name": "other-service",
                    "project": {"name": "ProjectA"},
                    "webUrl": "https://myvstsaccount.visualstudio.com/_git/other-service",
                },
            ]
        }
        mock_get_client.return_value = mock_client

        with self.tasks():
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.filter(organization_id=self.organization.id).order_by("name")

        assert len(repos) == 2
        assert repos[0].provider == "integrations:vsts"

    def _create_vsts_integration(self) -> OrganizationIntegration:
        integration = self.create_provider_integration(
            provider="vsts",
            external_id="vsts-account-id",
            name="MyVSTSAccount",
            metadata={"domain_name": "https://myvstsaccount.visualstudio.com/"},
        )
        identity = Identity.objects.create(
            idp=self.create_identity_provider(type="vsts"),
            user=self.user,
            external_id="vsts123",
            data={
                "access_token": "123456789",
                "expires": 9999999999,
                "refresh_token": "rxxx",
                "token_type": "jwt-bearer",
            },
        )
        integration.add_organization(self.organization, self.user, identity.id)
        return OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )

    @patch("sentry.integrations.vsts.integration.VstsIntegration.get_repositories")
    def test_vsts_wrapped_unauthorized_halts_without_retry(
        self, mock_get_repositories: MagicMock
    ) -> None:
        def _wrap_unauthorized(*args: object, **kwargs: object) -> None:
            # Mirror VSTS's real wrapping: raise IntegrationError from inside the
            # ApiUnauthorized except block so __context__ is populated.
            try:
                raise ApiUnauthorized("bad token")
            except ApiUnauthorized:
                raise IntegrationError(
                    "Unauthorized: either your access token was invalid or you do not have access"
                )

        mock_get_repositories.side_effect = _wrap_unauthorized

        oi = self._create_vsts_integration()
        with self.tasks():
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @patch("sentry.integrations.vsts.integration.VstsIntegration.get_repositories")
    def test_vsts_wrapped_identity_not_valid_halts_without_retry(
        self, mock_get_repositories: MagicMock
    ) -> None:
        # VSTS wraps IdentityNotValid in IntegrationError with ERR_INTERNAL,
        # so the message does NOT contain "Unauthorized". The sync code must
        # still halt by detecting the original via __context__.

        def _wrap_identity_not_valid(*args: object, **kwargs: object) -> None:
            try:
                raise IdentityNotValid()
            except IdentityNotValid:
                raise IntegrationError(
                    "An internal error occurred with the integration and the Sentry team has been notified"
                )

        mock_get_repositories.side_effect = _wrap_identity_not_valid

        oi = self._create_vsts_integration()
        with self.tasks():
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    def test_vsts_message_from_error_handles_string_json(self) -> None:
        integration = self.create_provider_integration(
            provider="vsts",
            external_id="vsts-account-id-2",
            name="MyVSTSAccount",
            metadata={"domain_name": "https://myvstsaccount.visualstudio.com/"},
        )
        integration.add_organization(self.organization, self.user)
        installation = integration.get_installation(organization_id=self.organization.id)

        exc = ApiForbiddenError("ADO OAuth tokens disabled")
        exc.json = "ADO OAuth tokens disabled"  # type: ignore[assignment]
        msg = installation.message_from_error(exc)
        assert "unknown error" in msg


@control_silo_test
class SyncReposForOrgBrokenIdentityTestCase(TestCase):
    @patch("sentry.integrations.gitlab.integration.GitlabIntegration.get_repositories")
    def test_identity_not_valid_halts_without_retry(self, mock_get_repositories: MagicMock) -> None:
        integration = self.create_provider_integration(
            provider="gitlab",
            name="Example Gitlab",
            external_id="example.gitlab.com:group-x",
            metadata={
                "instance": "example.gitlab.com",
                "base_url": "https://example.gitlab.com",
                "domain_name": "example.gitlab.com/group-x",
                "verify_ssl": False,
                "group_id": 1,
                "webhook_secret": "secret123",
            },
        )
        identity = Identity.objects.create(
            idp=self.create_identity_provider(type="gitlab", config={}),
            user=self.user,
            external_id="gitlab123",
            data={"access_token": "123456789"},
        )
        integration.add_organization(self.organization, self.user, identity.id)
        oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=integration
        )

        mock_get_repositories.side_effect = IdentityNotValid()

        with self.tasks():
            sync_repos_for_org(oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0


@control_silo_test
@patch("sentry.integrations.github.client.get_jwt", return_value="jwt_token_1")
class SyncReposLockTestCase(IntegrationTestCase):
    provider = GitHubIntegrationProvider
    base_url = "https://api.github.com"
    key = "github"

    def setUp(self) -> None:
        super().setUp()
        self.oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=self.integration
        )

    @responses.activate
    @patch("sentry.integrations.source_code_management.sync_repos._sync_repos_for_org")
    def test_skips_when_locked(self, mock_inner: MagicMock, _: MagicMock) -> None:
        lock = locks.get(
            f"repo-sync:{self.oi.id}",
            duration=300,
            name="sync_repos_for_org",
        )
        with lock.acquire():
            sync_repos_for_org(self.oi.id)

        mock_inner.assert_not_called()

    @responses.activate
    def test_lock_released_after_sync(self, _: MagicMock) -> None:
        responses.add(
            responses.GET,
            self.base_url + "/installation/repositories?per_page=100",
            status=200,
            json={"total_count": 0, "repositories": []},
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        # A second call should succeed (lock was released).
        with self.tasks():
            sync_repos_for_org(self.oi.id)


@control_silo_test
class BitbucketServerIsBrokenIntegrationErrorTestCase(TestCase):
    """Tests for the BitbucketServerIntegration.is_broken_integration_error override."""

    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_provider_integration(
            provider="bitbucket_server",
            name="Example Bitbucket",
            metadata={"verify_ssl": False, "base_url": "https://bitbucket.example.com"},
        )
        identity = Identity.objects.create(
            idp=self.create_identity_provider(
                external_id="bitbucket.example.com:sentry-test", type="bitbucket_server"
            ),
            user=self.user,
            external_id="bitbucket-server-123",
            data={
                "consumer_key": "sentry-test",
                "private_key": "fake-key",
                "access_token": "access-token",
                "access_token_secret": "access-token-secret",
            },
        )
        self.integration.add_organization(self.organization, self.user, identity.id)
        self.installation = self.integration.get_installation(organization_id=self.organization.id)

    def test_api_error_403_returns_unauthorized(self) -> None:
        exc = ApiError("forbidden", code=403)
        assert self.installation.is_broken_integration_error(exc) == "unauthorized"

    def test_api_error_404_returns_configuration_error(self) -> None:
        exc = ApiError("not found", code=404)
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_api_error_500_not_terminal(self) -> None:
        exc = ApiError("server error", code=500)
        assert self.installation.is_broken_integration_error(exc) is None

    def test_base_class_cases_still_work(self) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiUnauthorized("bad token"))
            == "unauthorized"
        )
        assert (
            self.installation.is_broken_integration_error(IdentityNotValid())
            == "identity_not_valid"
        )
        assert self.installation.is_broken_integration_error(RuntimeError("boom")) is None


@control_silo_test
class IsBrokenIntegrationErrorTestCase(TestCase):
    """Tests for the RepositoryIntegration.is_broken_integration_error base implementation."""

    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_provider_integration(
            provider="github",
            external_id="12345",
            name="test-gh",
            metadata={
                "access_token": "xxx",
                "expires_at": "",
            },
        )
        self.integration.add_organization(self.organization, self.user)
        self.installation = self.integration.get_installation(organization_id=self.organization.id)

    def test_identity_not_valid(self) -> None:
        assert (
            self.installation.is_broken_integration_error(IdentityNotValid())
            == "identity_not_valid"
        )

    def test_identity_does_not_exist(self) -> None:
        assert (
            self.installation.is_broken_integration_error(Identity.DoesNotExist())
            == "identity_not_found"
        )

    def test_api_unauthorized(self) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiUnauthorized("bad token"))
            == "unauthorized"
        )

    def test_api_forbidden_returns_unauthorized(self) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiForbiddenError("forbidden"))
            == "unauthorized"
        )

    def test_api_forbidden_suspended_returns_installation_suspended(self) -> None:
        exc = ApiForbiddenError('{"message":"This installation has been suspended"}')
        assert self.installation.is_broken_integration_error(exc) == "installation_suspended"

    def test_api_host_error(self) -> None:
        exc = ApiHostError.from_exception(Exception("host down"))
        assert self.installation.is_broken_integration_error(exc) == "host_unreachable"

    def test_api_timeout_error(self) -> None:
        exc = ApiTimeoutError("timed out")
        assert self.installation.is_broken_integration_error(exc) == "host_timeout"

    def test_proxied_authorization_error(self) -> None:
        exc = ProxiedApiAuthorizationError(
            "Unable to authorize the request to host: api.github.com (via integration proxy)",
            url="https://api.github.com/repos/test/example/contents/README.md",
        )
        assert self.installation.is_broken_integration_error(exc) == "authorization_failed"

    def test_api_connection_reset(self) -> None:
        assert (
            self.installation.is_broken_integration_error(
                ApiConnectionResetError("Connection reset")
            )
            == "connection_reset"
        )

    def test_unsupported_response_type(self) -> None:
        assert (
            self.installation.is_broken_integration_error(UnsupportedResponseType("text/html"))
            == "unsupported_response"
        )

    def test_api_rate_limited(self) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiRateLimitedError("slow down"))
            == "rate_limited"
        )

    def test_integration_configuration_error(self) -> None:
        assert (
            self.installation.is_broken_integration_error(
                IntegrationConfigurationError("bad config")
            )
            == "configuration_error"
        )

    def test_integration_error_wrapping_terminal_cause(self) -> None:
        exc = IntegrationError("wrapped")
        exc.__context__ = IdentityNotValid()
        assert self.installation.is_broken_integration_error(exc) == "identity_not_valid"

    def test_integration_error_wrapping_non_terminal_cause(self) -> None:
        exc = IntegrationError("wrapped")
        exc.__context__ = ValueError("not terminal")
        assert self.installation.is_broken_integration_error(exc) is None

    def test_integration_error_without_context(self) -> None:
        assert self.installation.is_broken_integration_error(IntegrationError("plain")) is None

    def test_too_many_redirects(self) -> None:
        assert (
            self.installation.is_broken_integration_error(TooManyRedirects())
            == "too_many_redirects"
        )

    def test_generic_api_error_not_terminal(self) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiError("server error", code=500))
            is None
        )

    def test_unrelated_exception_not_terminal(self) -> None:
        assert self.installation.is_broken_integration_error(RuntimeError("boom")) is None

    def test_rate_limited_via_is_rate_limited_error(self) -> None:
        exc = ApiForbiddenError('{"message":"API rate limit exceeded"}')
        with patch.object(type(self.installation), "is_rate_limited_error", return_value=True):
            assert self.installation.is_broken_integration_error(exc) == "rate_limited"


@control_silo_test
class GitlabIsBrokenIntegrationErrorTestCase(TestCase):
    """Tests for the GitlabIntegration.is_broken_integration_error override."""

    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_provider_integration(
            provider="gitlab",
            name="Example Gitlab",
            external_id="example.gitlab.com:group-x",
            metadata={
                "instance": "example.gitlab.com",
                "base_url": "https://example.gitlab.com",
                "domain_name": "example.gitlab.com/group-x",
                "verify_ssl": False,
                "group_id": 1,
                "webhook_secret": "secret123",
            },
        )
        identity = Identity.objects.create(
            idp=self.create_identity_provider(type="gitlab", config={}),
            user=self.user,
            external_id="gitlab123",
            data={"access_token": "123456789"},
        )
        self.integration.add_organization(self.organization, self.user, identity.id)
        self.installation = self.integration.get_installation(organization_id=self.organization.id)

    def test_api_error_403_returns_unauthorized(self) -> None:
        exc = ApiError("forbidden", code=403)
        assert self.installation.is_broken_integration_error(exc) == "unauthorized"

    def test_api_error_404_returns_configuration_error(self) -> None:
        exc = ApiError("not found", code=404)
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_api_forbidden_error_returns_unauthorized(self) -> None:
        exc = ApiForbiddenError("blocked")
        assert self.installation.is_broken_integration_error(exc) == "unauthorized"

    def test_refused_repository_listing_returns_unauthorized(self) -> None:
        assert isinstance(self.installation, GitlabIntegration)
        for error in (ApiForbiddenError("blocked"), ApiUnauthorized("bad token")):
            with (
                patch(
                    "sentry.integrations.gitlab.client.GitLabApiClient.search_projects",
                    side_effect=error,
                ),
                pytest.raises(IntegrationConfigurationError) as exc_info,
            ):
                self.installation.get_repositories()
            assert self.installation.is_broken_integration_error(exc_info.value) == "unauthorized"

    def test_other_configuration_errors_keep_their_reason(self) -> None:
        exc = IntegrationConfigurationError("Identity not found.")
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_api_error_500_not_terminal(self) -> None:
        exc = ApiError("server error", code=500)
        assert self.installation.is_broken_integration_error(exc) is None

    def test_api_error_no_code_not_terminal(self) -> None:
        exc = ApiError("something")
        assert self.installation.is_broken_integration_error(exc) is None

    def test_api_error_bad_gateway_returns_host_unreachable(self) -> None:
        exc = ApiError("Bad Gateway", code=502)
        assert self.installation.is_broken_integration_error(exc) == "host_unreachable"

    def test_api_error_cloudflare_origin_error_returns_host_unreachable(self) -> None:
        exc = ApiError("error code: 1033", code=530)
        assert self.installation.is_broken_integration_error(exc) == "host_unreachable"

    def test_valueerror_html_response_returns_unsupported_response(self) -> None:
        exc = ValueError("Not a valid response type: <html><head><title>gitlab.support</title>")
        assert self.installation.is_broken_integration_error(exc) == "unsupported_response"

    def test_valueerror_unrelated_not_terminal(self) -> None:
        exc = ValueError("some other value error")
        assert self.installation.is_broken_integration_error(exc) is None

    def test_base_class_cases_still_work(self) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiUnauthorized("bad token"))
            == "unauthorized"
        )
        assert (
            self.installation.is_broken_integration_error(IdentityNotValid())
            == "identity_not_valid"
        )
        assert self.installation.is_broken_integration_error(RuntimeError("boom")) is None


@control_silo_test
@patch("sentry.integrations.github.client.get_jwt", return_value="jwt_token_1")
class GitHubIsBrokenIntegrationErrorTestCase(IntegrationTestCase):
    """Tests for the GitHubIntegration.is_broken_integration_error override."""

    provider = GitHubIntegrationProvider
    base_url = "https://api.github.com"
    key = "github"

    def setUp(self) -> None:
        super().setUp()
        self.installation = self.integration.get_installation(organization_id=self.organization.id)

    def test_forbidden_ip_allow_list_returns_ip_allow_list(self, _: MagicMock) -> None:
        exc = ApiForbiddenError(
            '{"message":"Although you appear to have the correct authorization credentials, '
            "the `acme` organization has an IP allow list enabled, and 192.0.2.1 is not "
            'permitted to access this resource."}'
        )
        assert self.installation.is_broken_integration_error(exc) == "ip_allow_list"

    def test_forbidden_suspended_returns_installation_suspended(self, _: MagicMock) -> None:
        exc = ApiForbiddenError('{"message":"This installation has been suspended"}')
        assert self.installation.is_broken_integration_error(exc) == "installation_suspended"

    def test_forbidden_generic_returns_unauthorized(self, _: MagicMock) -> None:
        exc = ApiForbiddenError("some other 403")
        assert self.installation.is_broken_integration_error(exc) == "unauthorized"

    def test_rate_limited_forbidden_returns_rate_limited(self, _: MagicMock) -> None:
        for message in [
            "API rate limit exceeded",
            "You have exceeded a secondary rate limit. Please wait a few minutes.",
        ]:
            exc = ApiForbiddenError(json.dumps({"message": message}))
            assert self.installation.is_broken_integration_error(exc) == "rate_limited"

    def test_access_token_not_found_returns_installation_not_found(self, _: MagicMock) -> None:
        exc = ApiError(
            '{"message":"Not Found"}',
            code=404,
            url="https://api.github.com/app/installations/12345/access_tokens",
        )
        assert self.installation.is_broken_integration_error(exc) == "installation_not_found"

    def test_proxied_token_mint_not_found_returns_installation_not_found(
        self, _: MagicMock
    ) -> None:
        exc = ProxiedApiAuthorizationError(
            "Unable to authorize the request to host: api.github.com (via integration proxy)",
            url="https://api.github.com/repos/org/repo/contents/README.md",
            provider_status=404,
        )
        assert self.installation.is_broken_integration_error(exc) == "installation_not_found"

    def test_other_not_found_not_terminal(self, _: MagicMock) -> None:
        exc = ApiError(
            '{"message":"Not Found"}',
            code=404,
            url="https://api.github.com/repos/org/repo",
        )
        assert self.installation.is_broken_integration_error(exc) is None

    def test_base_class_cases_still_work(self, _: MagicMock) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiUnauthorized("bad token"))
            == "unauthorized"
        )
        assert self.installation.is_broken_integration_error(RuntimeError("boom")) is None


@control_silo_test
class GHEIsBrokenIntegrationErrorTestCase(TestCase):
    """Tests for the GitHubEnterpriseIntegration.is_broken_integration_error override."""

    def setUp(self) -> None:
        super().setUp()
        GitHubEnterpriseIntegrationProvider().setup()
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="35.232.149.196:99999",
            provider="github_enterprise",
            metadata={
                "domain_name": "35.232.149.196/testorg",
                "installation_id": "99999",
                "installation": {
                    "id": "2",
                    "private_key": "private_key",
                    "verify_ssl": True,
                },
            },
        )
        self.installation = self.integration.get_installation(organization_id=self.organization.id)

    def test_forbidden_returns_unauthorized(self) -> None:
        exc = ApiForbiddenError("some other 403")
        assert self.installation.is_broken_integration_error(exc) == "unauthorized"

    def test_forbidden_ip_allow_list_returns_ip_allow_list(self) -> None:
        exc = ApiForbiddenError(
            '{"message":"the `acme` organization has an IP allow list enabled"}'
        )
        assert self.installation.is_broken_integration_error(exc) == "ip_allow_list"

    def test_forbidden_suspended_returns_installation_suspended(self) -> None:
        exc = ApiForbiddenError('{"message":"This installation has been suspended"}')
        assert self.installation.is_broken_integration_error(exc) == "installation_suspended"

    def test_rate_limited_forbidden_returns_rate_limited(self) -> None:
        for message in [
            "API rate limit exceeded",
            "You have exceeded a secondary rate limit. Please wait a few minutes.",
        ]:
            exc = ApiForbiddenError(json.dumps({"message": message}))
            assert self.installation.is_broken_integration_error(exc) == "rate_limited"

    def test_access_token_not_found_returns_installation_not_found(self) -> None:
        exc = ApiError(
            '{"message":"Integration not found"}',
            code=404,
            url="https://35.232.149.196/api/v3/app/installations/99999/access_tokens",
        )
        assert self.installation.is_broken_integration_error(exc) == "installation_not_found"

    def test_access_token_method_not_allowed_returns_configuration_error(self) -> None:
        exc = ApiError(
            "<html><head><title>405 Not Allowed</title></head></html>",
            code=405,
            url="https://35.232.149.196/api/v3/app/installations/99999/access_tokens",
        )
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_proxied_token_mint_method_not_allowed_returns_configuration_error(self) -> None:
        exc = ProxiedApiAuthorizationError(
            "Unable to authorize the request to host: 35.232.149.196 (via integration proxy)",
            url="https://35.232.149.196/api/v3/repos/org/repo/contents/README.md",
            provider_status=405,
        )
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_proxied_token_mint_unprocessable_returns_authorization_failed(self) -> None:
        exc = ProxiedApiAuthorizationError(
            "Unable to authorize the request to host: 35.232.149.196 (via integration proxy)",
            url="https://35.232.149.196/api/v3/repos/org/repo/contents/README.md",
            provider_status=422,
        )
        assert self.installation.is_broken_integration_error(exc) == "authorization_failed"

    def test_html_login_page_returns_unsupported_response(self) -> None:
        exc = ValueError('Not a valid response type: <!doctype html><html lang="en-US">')
        assert self.installation.is_broken_integration_error(exc) == "unsupported_response"

    def test_base_class_cases_still_work(self) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiUnauthorized("bad token"))
            == "unauthorized"
        )
        assert self.installation.is_broken_integration_error(RuntimeError("boom")) is None


@control_silo_test
@patch("sentry.integrations.github.client.get_jwt", return_value="jwt_token_1")
class SyncReposForOrgNewErrorHandlingTestCase(IntegrationTestCase):
    """Tests that sync_repos_for_org halts correctly for newly-handled error types."""

    provider = GitHubIntegrationProvider
    base_url = "https://api.github.com"
    key = "github"

    def setUp(self) -> None:
        super().setUp()
        self.oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=self.integration
        )

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_api_host_error_halts(self, mock_get_repositories: MagicMock, _: MagicMock) -> None:
        mock_get_repositories.side_effect = ApiHostError.from_exception(
            Exception("Unable to reach host")
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_api_timeout_halts(self, mock_get_repositories: MagicMock, _: MagicMock) -> None:
        mock_get_repositories.side_effect = ApiTimeoutError("timed out")

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_too_many_redirects_halts(self, mock_get_repositories: MagicMock, _: MagicMock) -> None:
        mock_get_repositories.side_effect = TooManyRedirects("Exceeded 30 redirects")

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_integration_configuration_error_halts(
        self, mock_get_repositories: MagicMock, _: MagicMock
    ) -> None:
        mock_get_repositories.side_effect = IntegrationConfigurationError("Identity not found.")

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_identity_does_not_exist_halts(
        self, mock_get_repositories: MagicMock, _: MagicMock
    ) -> None:
        mock_get_repositories.side_effect = Identity.DoesNotExist()

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_generic_api_error_still_raises(
        self, mock_get_repositories: MagicMock, _: MagicMock
    ) -> None:
        mock_get_repositories.side_effect = ApiError("Internal Server Error", code=500)

        with self.tasks():
            with pytest.raises((ApiError, RetryTaskError)):
                sync_repos_for_org(self.oi.id)


@control_silo_test
class VstsIsBrokenIntegrationErrorTestCase(TestCase):
    """Tests for VstsIntegration.is_broken_integration_error override."""

    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_provider_integration(
            provider="vsts",
            external_id="vsts-test-id",
            name="test-vsts",
            metadata={"domain_name": "https://test.visualstudio.com/"},
        )
        self.integration.add_organization(self.organization, self.user)
        self.installation = self.integration.get_installation(organization_id=self.organization.id)

    def test_integration_error_wrapping_403(self) -> None:
        exc = IntegrationError("Error Communicating with Azure DevOps (HTTP 403): unknown error")
        exc.__context__ = ApiForbiddenError("Identity is Disabled")
        assert self.installation.is_broken_integration_error(exc) == "unauthorized"

    def test_integration_error_wrapping_404(self) -> None:
        exc = IntegrationError("Error Communicating with Azure DevOps (HTTP 404): unknown error")
        exc.__context__ = ApiError("Not Found", code=404)
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_integration_error_wrapping_401(self) -> None:
        exc = IntegrationError("wrapped")
        exc.__context__ = ApiUnauthorized("bad token")
        assert self.installation.is_broken_integration_error(exc) == "unauthorized"

    def test_integration_error_wrapping_500_not_terminal(self) -> None:
        exc = IntegrationError("Error Communicating with Azure DevOps (HTTP 500): unknown error")
        exc.__context__ = ApiError("Internal Server Error", code=500)
        assert self.installation.is_broken_integration_error(exc) is None

    def test_integration_error_wrapping_identity_not_valid_delegates_to_base(self) -> None:
        exc = IntegrationError("wrapped")
        exc.__context__ = IdentityNotValid()
        assert self.installation.is_broken_integration_error(exc) == "identity_not_valid"

    def test_non_integration_error_delegates_to_base(self) -> None:
        assert (
            self.installation.is_broken_integration_error(ApiUnauthorized("bad token"))
            == "unauthorized"
        )


@control_silo_test
class SyncReposForOrgPerforceTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        # Registers the Perforce repository provider binding used by the
        # create path.
        PerforceIntegrationProvider().setup()
        self.integration = self.create_integration(
            organization=self.organization,
            provider="perforce",
            name="Perforce",
            external_id="perforce-org-1-abcdef12",
            metadata={
                "p4port": "ssl:perforce.example.com:1666",
                "user": "sentry-bot",
                "password": "secret",
                "auth_type": "password",
            },
        )
        self.oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=self.integration
        )

    @patch("sentry.integrations.perforce.client.PerforceClient.get_depots")
    def test_creates_repos_for_depots(self, mock_get_depots: MagicMock) -> None:
        # external_id is derived from the depot path so the sync diff and the
        # manual-add path agree on the same Repository rows.
        mock_get_depots.return_value = [
            {"name": "depot", "type": "local", "description": ""},
            {"name": "shared", "type": "local", "description": ""},
        ]

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            repos = Repository.objects.filter(organization_id=self.organization.id).order_by(
                "external_id"
            )

        assert [r.external_id for r in repos] == ["//depot", "//shared"]
        assert all(r.provider == "integrations:perforce" for r in repos)
        assert all(r.integration_id == self.integration.id for r in repos)

    @patch("sentry.integrations.perforce.client.PerforceClient.get_depots")
    def test_disables_removed_depot(self, mock_get_depots: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            gone = Repository.objects.create(
                organization_id=self.organization.id,
                name="//gone",
                external_id="//gone",
                provider="integrations:perforce",
                integration_id=self.integration.id,
                status=ObjectStatus.ACTIVE,
                config={"depot_path": "//gone"},
            )

        mock_get_depots.return_value = [
            {"name": "depot", "type": "local", "description": ""},
        ]

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            gone.refresh_from_db()
            assert gone.status == ObjectStatus.DISABLED
            assert Repository.objects.filter(
                organization_id=self.organization.id, external_id="//depot"
            ).exists()

    @patch("sentry.integrations.perforce.client.PerforceClient.get_depots")
    def test_unreachable_server_is_retried(self, mock_get_depots: MagicMock) -> None:
        mock_get_depots.side_effect = _perforce_connect_error(TimeoutError("timed out"))

        with self.tasks(), pytest.raises(RetryTaskError):
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.count() == 0


def _perforce_connect_error(cause: Exception) -> ApiError:
    """The ApiError the Perforce client raises when it can't open a connection, with its chain."""
    try:
        try:
            raise cause
        except Exception as e:
            raise P4Exception(f"connect to server failed; check P4PORT. {e}")
    except P4Exception as e:
        try:
            raise ApiError(f"Failed to connect to Perforce: {e}")
        except ApiError as api_error:
            return api_error


def _perforce_command_error(message: str) -> IntegrationError:
    """The IntegrationError Perforce's get_repositories raises when the server rejects a command."""
    try:
        try:
            raise P4Exception(message)
        except P4Exception as e:
            raise IntegrationError(f"Failed to fetch repositories from Perforce: {e}")
    except IntegrationError as integration_error:
        return integration_error


@control_silo_test
class IsCustomerFixableTestCase(TestCase):
    """Tests for RepositoryIntegration.is_customer_fixable and is_customer_hosted."""

    def _installation(self, provider: str, **metadata: Any) -> RepositoryIntegration:
        integration = self.create_integration(
            organization=self.organization,
            provider=provider,
            external_id=f"{provider}:{uuid4().hex}",
            metadata=metadata,
        )
        installation = integration.get_installation(organization_id=self.organization.id)
        assert isinstance(installation, RepositoryIntegration)
        return installation

    def test_unreachable_saas_host_is_not_customer_fixable(self) -> None:
        github = self._installation("github")
        gitlab_cloud = self._installation("gitlab", base_url="https://gitlab.com")

        for installation in (github, gitlab_cloud):
            assert not installation.is_customer_hosted()
            assert not installation.is_customer_fixable("host_unreachable")
            assert not installation.is_customer_fixable("host_timeout")
            assert installation.is_customer_fixable("ip_allow_list")

    def test_unreachable_customer_host_is_customer_fixable(self) -> None:
        gitlab_self_managed = self._installation("gitlab", base_url="https://gitlab.example.com")
        perforce = self._installation(
            "perforce", p4port="ssl:perforce.example.com:1666", user="sentry-bot"
        )

        for installation in (gitlab_self_managed, perforce):
            assert installation.is_customer_hosted()
            assert installation.is_customer_fixable("host_unreachable")
            assert installation.is_customer_fixable("host_timeout")

    def test_github_enterprise_is_customer_hosted_only_on_its_own_server(self) -> None:
        server = self._installation("github_enterprise", domain_name="github.example.com/acme")
        cloud = self._installation("github_enterprise", domain_name="github.com/acme")
        data_residency = self._installation("github_enterprise", domain_name="acme.ghe.com/acme")

        assert server.is_customer_hosted()
        assert server.is_customer_fixable("host_unreachable")
        for installation in (cloud, data_residency):
            assert not installation.is_customer_hosted()
            assert not installation.is_customer_fixable("host_unreachable")
            assert installation.is_customer_fixable("ip_allow_list")

    def test_transient_reasons_are_not_customer_fixable(self) -> None:
        installation = self._installation("perforce", p4port="perforce.example.com:1666")

        assert not installation.is_customer_fixable("rate_limited")
        assert not installation.is_customer_fixable("connection_reset")


@control_silo_test
class PerforceIsBrokenIntegrationErrorTestCase(TestCase):
    """Tests for the PerforceIntegration.is_broken_integration_error override."""

    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization,
            provider="perforce",
            name="Perforce",
            external_id="perforce-org-1-abcdef12",
            metadata={"p4port": "ssl:perforce.example.com:1666", "user": "sentry-bot"},
        )
        self.installation = self.integration.get_installation(organization_id=self.organization.id)

    def test_timeout_returns_host_timeout(self) -> None:
        exc = _perforce_connect_error(TimeoutError("timed out"))
        assert self.installation.is_broken_integration_error(exc) == "host_timeout"

    def test_refused_connection_returns_host_unreachable(self) -> None:
        exc = _perforce_connect_error(ConnectionRefusedError("refused"))
        assert self.installation.is_broken_integration_error(exc) == "host_unreachable"

    def test_unknown_host_returns_host_unreachable(self) -> None:
        exc = _perforce_connect_error(socket.gaierror("Name or service not known"))
        assert self.installation.is_broken_integration_error(exc) == "host_unreachable"

    def test_disallowed_address_returns_configuration_error(self) -> None:
        exc = _perforce_connect_error(RestrictedIPAddress("10.0.0.1 is not allowed"))
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_settings_mismatch_returns_configuration_error(self) -> None:
        exc = PerforceConfigurationError(
            "Failed to connect to Perforce (SSL issue): The fingerprint for the server does "
            "not match the trusted fingerprint."
        )
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_expired_session_returns_identity_not_valid(self) -> None:
        exc = _perforce_command_error("Your session has expired, please login again.")
        assert self.installation.is_broken_integration_error(exc) == "identity_not_valid"

    def test_invalid_password_returns_identity_not_valid(self) -> None:
        exc = _perforce_command_error("Perforce password (P4PASSWD) invalid or unset.")
        assert self.installation.is_broken_integration_error(exc) == "identity_not_valid"

    def test_failed_login_returns_unauthorized(self) -> None:
        exc = ApiUnauthorized("Failed to authenticate with Perforce: bad password")
        assert self.installation.is_broken_integration_error(exc) == "unauthorized"

    def test_untrusted_certificate_returns_configuration_error(self) -> None:
        exc = _perforce_connect_error(ssl.SSLCertVerificationError("certificate verify failed"))
        assert self.installation.is_broken_integration_error(exc) == "configuration_error"

    def test_dropped_ssl_connection_not_terminal(self) -> None:
        exc = _perforce_connect_error(ssl.SSLEOFError("EOF occurred in violation of protocol"))
        assert self.installation.is_broken_integration_error(exc) is None

    def test_connection_closed_during_login(self) -> None:
        integration = self.create_integration(
            organization=self.organization,
            provider="perforce",
            name="Perforce",
            external_id="perforce-org-1-closed",
            metadata={
                "p4port": "perforce.example.com:1666",
                "user": "sentry-bot",
                "auth_type": "password",
                "password": "secret",
            },
        )
        installation = integration.get_installation(organization_id=self.organization.id)
        with (
            patch("sentry.integrations.perforce.client.validate_p4port_transport"),
            patch("sentry.integrations.perforce.client.P4.connect"),
            patch(
                "sentry.integrations.perforce.client.P4.run_login",
                side_effect=P4Exception("Perforce server closed the connection"),
            ),
            pytest.raises(ApiUnauthorized) as exc_info,
        ):
            installation.get_client().get_depots()
        assert installation.is_broken_integration_error(exc_info.value) == "connection_reset"

    def test_reset_connection_returns_connection_reset(self) -> None:
        exc = _perforce_connect_error(ConnectionResetError("reset by peer"))
        assert self.installation.is_broken_integration_error(exc) == "connection_reset"

    def test_local_os_error_not_terminal(self) -> None:
        exc = _perforce_connect_error(OSError(errno.ENOSPC, "No space left on device"))
        assert self.installation.is_broken_integration_error(exc) is None

    def test_unreachable_network_returns_host_unreachable(self) -> None:
        exc = _perforce_connect_error(OSError(errno.ENETUNREACH, "Network is unreachable"))
        assert self.installation.is_broken_integration_error(exc) == "host_unreachable"

    def test_ssl_message_without_trust_mismatch_not_terminal(self) -> None:
        client = self.installation.get_client()
        with pytest.raises(ApiError) as exc_info:
            client._raise_for_connection_error("SSL receive failed.")
        assert not isinstance(exc_info.value, PerforceConfigurationError)

    def test_fingerprint_mismatch_raises_configuration_error(self) -> None:
        client = self.installation.get_client()
        with pytest.raises(PerforceConfigurationError):
            client._raise_for_connection_error(
                "The fingerprint for the server does not match the trusted fingerprint."
            )

    def test_other_command_error_not_terminal(self) -> None:
        exc = _perforce_command_error("Request too large (over 500000)")
        assert self.installation.is_broken_integration_error(exc) is None

    def test_other_error_not_terminal(self) -> None:
        assert self.installation.is_broken_integration_error(RuntimeError("boom")) is None


@control_silo_test
class SyncReposForOrgUnreachableHostTestCase(TestCase):
    """Tests that a customer's server gets more than one chance before it counts as down."""

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options({"integrations.repo-sync.record-health": True}))
        self.integration = self.create_integration(
            organization=self.organization,
            provider="gitlab",
            external_id="gitlab.example.com:1",
            metadata={"instance": "gitlab.example.com", "base_url": "https://gitlab.example.com"},
        )
        self.oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=self.integration
        )

    def _reason(self) -> str | None:
        with assume_test_silo_mode(SiloMode.CELL):
            return (
                IntegrationHealth.objects.filter(integration_id=self.integration.id)
                .values_list("reason", flat=True)
                .first()
            )

    def _sync(self, *, retries_remaining: bool, error: Exception, track_status: bool) -> None:
        with (
            patch.object(GitlabIntegration, "get_repositories", side_effect=error),
            patch("taskbroker_client.retry.current_task") as mock_task,
        ):
            mock_task.return_value.retries_remaining = retries_remaining
            sync_repos_for_org(self.oi.id, track_status=track_status)

    def test_retries_before_recording(self) -> None:
        for track_status in (False, True):
            for error in (ApiError("Bad gateway", code=502), ApiTimeoutError("timed out")):
                with pytest.raises(RetryTaskError):
                    self._sync(retries_remaining=True, error=error, track_status=track_status)

        assert self._reason() is None

    def test_records_on_the_last_attempt(self) -> None:
        self._sync(
            retries_remaining=False, error=ApiError("Bad gateway", code=502), track_status=False
        )

        assert self._reason() == "host_unreachable"

    def test_does_not_retry_a_problem_that_is_not_the_host(self) -> None:
        self._sync(retries_remaining=True, error=ApiUnauthorized("bad token"), track_status=False)

        assert self._reason() == "unauthorized"


@patch("sentry.integrations.github.client.get_jwt", return_value="jwt_token_1")
@control_silo_test
class SyncReposForOrgRecordsHealthTestCase(IntegrationTestCase):
    """Tests that sync_repos_for_org records whether it could reach the provider."""

    provider = GitHubIntegrationProvider
    base_url = "https://api.github.com"
    key = "github"

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_options({"integrations.repo-sync.record-health": True}))
        self.oi = OrganizationIntegration.objects.get(
            organization_id=self.organization.id, integration=self.integration
        )

    def _health(self) -> IntegrationHealth | None:
        with assume_test_silo_mode(SiloMode.CELL):
            return IntegrationHealth.objects.filter(
                organization_id=self.organization.id, integration_id=self.integration.id
            ).first()

    @patch(
        "sentry.integrations.github.integration.GitHubIntegration.get_repositories",
        return_value=[],
    )
    def test_success_records_access(self, _: MagicMock, __: MagicMock) -> None:
        with self.tasks():
            sync_repos_for_org(self.oi.id)

        health = self._health()
        assert health is not None
        assert health.reason is None
        assert health.last_success_at is not None

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_customer_fixable_failure_records_reason(
        self, mock_get_repositories: MagicMock, _: MagicMock
    ) -> None:
        mock_get_repositories.side_effect = ApiForbiddenError(
            '{"message":"the `acme` organization has an IP allow list enabled"}'
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        health = self._health()
        assert health is not None
        assert health.reason == "ip_allow_list"
        assert health.first_failed_at is not None

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_provider_outage_records_nothing(
        self, mock_get_repositories: MagicMock, _: MagicMock
    ) -> None:
        mock_get_repositories.side_effect = ApiHostError.from_exception(
            Exception("Unable to reach host")
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        assert self._health() is None

    @patch("sentry.integrations.github.integration.GitHubIntegration.get_repositories")
    def test_rate_limit_records_nothing(
        self, mock_get_repositories: MagicMock, _: MagicMock
    ) -> None:
        mock_get_repositories.side_effect = ApiForbiddenError(
            '{"message":"API rate limit exceeded"}'
        )

        with self.tasks():
            sync_repos_for_org(self.oi.id)

        assert self._health() is None

    @patch(
        "sentry.integrations.github.integration.GitHubIntegration.get_repositories",
        return_value=[],
    )
    def test_records_nothing_with_option_off(self, _: MagicMock, __: MagicMock) -> None:
        with override_options({"integrations.repo-sync.record-health": False}), self.tasks():
            sync_repos_for_org(self.oi.id)

        assert self._health() is None

    @patch(
        "sentry.integrations.source_code_management.sync_repos.integration_health_service.record_access",
        side_effect=Exception("cell unavailable"),
    )
    @patch(
        "sentry.integrations.github.integration.GitHubIntegration.get_repositories",
        return_value=[{"name": "sentry", "identifier": "getsentry/sentry", "external_id": "1"}],
    )
    def test_recording_failure_does_not_fail_the_sync(
        self, _: MagicMock, __: MagicMock, ___: MagicMock
    ) -> None:
        with self.tasks():
            sync_repos_for_org(self.oi.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.filter(external_id="1").exists()
