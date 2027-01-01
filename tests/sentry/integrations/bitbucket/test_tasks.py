from __future__ import annotations

from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
import responses
from cryptography.fernet import Fernet
from django.core.cache import cache
from requests.exceptions import ReadTimeout
from responses import matchers
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded

from sentry.constants import ObjectStatus
from sentry.integrations.atlassian_forge.installation import (
    FORGE_SYSTEM_TOKEN_MIN_TTL,
    uninstalled_cache_key,
)
from sentry.integrations.bitbucket.forge.migration import (
    MOVED_FROM_INTEGRATION_KEY,
)
from sentry.integrations.bitbucket.tasks import (
    BACKFILL_CURSOR_KEY,
    CONNECT_ORGS_SEARCH_INTERVAL_SECONDS,
    backfill_repository_webhooks,
    move_connect_link_to_forge,
    store_forge_push_commits,
    sync_forge_installation,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.models.commit import Commit
from sentry.models.commitauthor import CommitAuthor
from sentry.models.repository import Repository
from sentry.shared_integrations.exceptions import ApiError, ApiTimeoutError, ApiUnauthorized
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import (
    assume_test_silo_mode,
    assume_test_silo_mode_of,
    cell_silo_test,
    control_silo_test,
)
from sentry.utils import redis

WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"
MIGRATION_ENABLED = {
    "bitbucket.forge.connect-migration.enabled": True,
    "repository.repoint-integration-data.enabled-ops": ["bitbucket_connect_to_forge"],
}
INSTALLATION_ID = "ari:cloud:ecosystem::installation/test"
API_BASE_URL = "https://api.bitbucket.org"
SYSTEM_TOKEN = "opaque-system-token"
SYSTEM_TOKEN_EXPIRES_AT = 1900000000
WORKSPACE_URL = f"{API_BASE_URL}/2.0/workspaces/{WORKSPACE_UUID}"
CONNECT_HOOKS_URL = f"https://api.bitbucket.org/2.0/workspaces/{WORKSPACE_UUID}/hooks"


@control_silo_test
class SyncForgeInstallationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.fernet = Fernet(Fernet.generate_key())

    def sync(self, system_token_expires_at: int = SYSTEM_TOKEN_EXPIRES_AT) -> None:
        payload = {
            "app_id": "ari:cloud:ecosystem::app/test",
            "installation_id": INSTALLATION_ID,
            "workspace_uuid": WORKSPACE_UUID,
            "api_base_url": API_BASE_URL,
            "system_token": SYSTEM_TOKEN,
            "system_token_expires_at": system_token_expires_at,
        }
        with patch(
            "sentry.integrations.atlassian_forge.installation.FernetKeyStore.get_fernet_for_key_id",
            return_value=self.fernet,
        ):
            sync_forge_installation("key", self.fernet.encrypt(orjson.dumps(payload)).decode())

    def forge_metadata(
        self, system_token_expires_at: int = SYSTEM_TOKEN_EXPIRES_AT
    ) -> dict[str, object]:
        return {
            "workspace_uuid": WORKSPACE_UUID,
            "installation_id": INSTALLATION_ID,
            "api_base_url": API_BASE_URL,
            "system_token": SYSTEM_TOKEN,
            "system_token_expires_at": system_token_expires_at,
        }

    @responses.activate
    def test_creates_integration_keyed_by_workspace_uuid(self) -> None:
        responses.get(
            WORKSPACE_URL,
            json={
                "uuid": WORKSPACE_UUID,
                "slug": "acme",
                "links": {"avatar": {"href": "https://bitbucket.org/acme/avatar"}},
            },
        )

        self.sync()

        integration = Integration.objects.get(provider="bitbucket", external_id=WORKSPACE_UUID)
        assert integration.name == "acme"
        assert integration.metadata == {
            "domain_name": "bitbucket.org/acme",
            "icon": "https://bitbucket.org/acme/avatar",
            "uuid": WORKSPACE_UUID,
            "type": "team",
            "forge": self.forge_metadata(),
        }
        assert not integration.organizationintegration_set.exists()
        assert responses.calls[0].request.headers["Authorization"] == f"Bearer {SYSTEM_TOKEN}"

    @responses.activate
    def test_refreshes_token_on_existing_integration(self) -> None:
        integration = self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            name="acme",
            metadata={"domain_name": "bitbucket.org/acme", "forge": self.forge_metadata()},
        )

        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 3600)
        # A delayed retry with an older token doesn't replace the newer one.
        self.sync()

        integration.refresh_from_db()
        assert integration.metadata["forge"] == self.forge_metadata(SYSTEM_TOKEN_EXPIRES_AT + 3600)
        assert not responses.calls

    def test_ignores_sync_queued_before_uninstall(self) -> None:
        integration = self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            status=ObjectStatus.DISABLED,
            metadata={"domain_name": "bitbucket.org/acme"},
        )
        cache.set(
            uninstalled_cache_key("bitbucket", INSTALLATION_ID),
            SYSTEM_TOKEN_EXPIRES_AT - FORGE_SYSTEM_TOKEN_MIN_TTL,
            60,
        )

        self.sync()

        integration.refresh_from_db()
        assert integration.status == ObjectStatus.DISABLED
        assert "forge" not in integration.metadata

    @override_options(MIGRATION_ENABLED)
    @responses.activate
    @patch("sentry.integrations.bitbucket.tasks.finish_move_to_forge_task.delay")
    def test_first_install_moves_orgs_linked_through_connect(self, mock_finish: MagicMock) -> None:
        responses.get(WORKSPACE_URL, json={"uuid": WORKSPACE_UUID, "slug": "acme"})
        responses.get(CONNECT_HOOKS_URL, json={"values": []})
        connect = self.create_provider_integration(
            provider="bitbucket",
            external_id="connect:acme",
            name="acme",
            metadata={"uuid": WORKSPACE_UUID, "shared_secret": "secret"},
        )
        org_integration = connect.add_organization(self.organization, self.user)
        assert org_integration is not None

        with self.tasks():
            self.sync()

        forge = Integration.objects.get(provider="bitbucket", external_id=WORKSPACE_UUID)
        org_integration.refresh_from_db()
        assert org_integration.integration_id == forge.id
        mock_finish.assert_called_with(org_integration_id=org_integration.id)

    @responses.activate
    @patch("sentry.integrations.bitbucket.tasks.move_connect_link_to_forge.delay")
    def test_queues_no_moves_while_paused(self, mock_move: MagicMock) -> None:
        responses.get(WORKSPACE_URL, json={"uuid": WORKSPACE_UUID, "slug": "acme"})
        connect = self.create_provider_integration(
            provider="bitbucket",
            external_id="connect:acme",
            name="acme",
            metadata={"uuid": WORKSPACE_UUID, "shared_secret": "secret"},
        )
        connect.add_organization(self.organization, self.user)

        self.sync()

        mock_move.assert_not_called()

        with override_options(MIGRATION_ENABLED):
            self.sync()

        mock_move.assert_called_once()

    @override_options(MIGRATION_ENABLED)
    @responses.activate
    @patch("sentry.integrations.bitbucket.tasks.move_connect_link_to_forge.delay")
    def test_queues_the_moves_on_a_retry_after_the_integration_was_created(
        self, mock_move: MagicMock
    ) -> None:
        responses.get(WORKSPACE_URL, json={"uuid": WORKSPACE_UUID, "slug": "acme"})
        connect = self.create_provider_integration(
            provider="bitbucket",
            external_id="connect:acme",
            name="acme",
            metadata={"uuid": WORKSPACE_UUID, "shared_secret": "secret"},
        )
        org_integration = connect.add_organization(self.organization, self.user)
        assert org_integration is not None
        with (
            patch(
                "sentry.integrations.bitbucket.tasks.store_forge_installation",
                side_effect=ApiError("boom"),
            ),
            pytest.raises(ApiError),
        ):
            self.sync()

        self.sync()
        self.sync()

        forge = Integration.objects.get(provider="bitbucket", external_id=WORKSPACE_UUID)
        mock_move.assert_called_once_with(
            org_integration_id=org_integration.id, forge_integration_id=forge.id
        )

    @override_options(MIGRATION_ENABLED)
    @patch("sentry.integrations.bitbucket.tasks.move_connect_link_to_forge.delay")
    def test_looks_again_later_for_organizations_that_did_not_move(
        self, mock_move: MagicMock
    ) -> None:
        self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            name="acme",
            metadata={"forge": self.forge_metadata()},
        )
        connect = self.create_provider_integration(
            provider="bitbucket",
            external_id="connect:acme",
            name="acme",
            metadata={"uuid": WORKSPACE_UUID, "shared_secret": "secret"},
        )
        connect.add_organization(self.organization, self.user)

        with freeze_time() as frozen_time:
            self.sync()
            frozen_time.shift(CONNECT_ORGS_SEARCH_INTERVAL_SECONDS - 60)
            self.sync()
            assert mock_move.call_count == 1

            frozen_time.shift(120)
            self.sync()
            assert mock_move.call_count == 2

    @override_options(MIGRATION_ENABLED)
    @patch("sentry.integrations.bitbucket.tasks.move_connect_link_to_forge.delay")
    def test_looks_again_right_away_when_queuing_the_moves_failed(
        self, mock_move: MagicMock
    ) -> None:
        self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            name="acme",
            metadata={"forge": self.forge_metadata()},
        )
        connect = self.create_provider_integration(
            provider="bitbucket",
            external_id="connect:acme",
            name="acme",
            metadata={"uuid": WORKSPACE_UUID, "shared_secret": "secret"},
        )
        connect.add_organization(self.organization, self.user)
        mock_move.side_effect = [ProcessingDeadlineExceeded(), None]

        with pytest.raises(ProcessingDeadlineExceeded):
            self.sync()
        self.sync()

        assert mock_move.call_count == 2

    def test_a_move_that_runs_out_of_time_is_retried(self) -> None:
        retry = move_connect_link_to_forge.retry
        assert retry is not None
        assert retry.should_retry(retry.initial_state(), ProcessingDeadlineExceeded())

    @override_options(MIGRATION_ENABLED)
    @patch("sentry.integrations.bitbucket.tasks.move_connect_link_to_forge.delay")
    @patch("sentry.integrations.bitbucket.tasks.finish_move_to_forge_task.delay")
    def test_later_runs_only_retry_unfinished_moves(
        self, mock_finish: MagicMock, mock_move: MagicMock
    ) -> None:
        forge = self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            name="acme",
            metadata={"domain_name": "bitbucket.org/acme", "forge": self.forge_metadata()},
        )
        unfinished = forge.add_organization(self.organization, self.user)
        assert unfinished is not None
        unfinished.update(config={MOVED_FROM_INTEGRATION_KEY: 1})
        forge.add_organization(self.create_organization(), self.user)

        self.sync(system_token_expires_at=SYSTEM_TOKEN_EXPIRES_AT + 3600)

        mock_move.assert_not_called()
        mock_finish.assert_called_once_with(org_integration_id=unfinished.id)


FORGE_API_BASE_URL = "https://api.atlassian.com/ex/bitbucket/cloud-id"
REPOSITORY_UUID = "{66666666-7777-8888-9999-000000000000}"
# Braces are percent-encoded in request paths.
REPOSITORY_PATH = (
    f"{FORGE_API_BASE_URL}/2.0/repositories/"
    f"%7B{WORKSPACE_UUID.strip('{}')}%7D/%7B{REPOSITORY_UUID.strip('{}')}%7D"
)
BEFORE = "0" * 40
OLD = "a" * 40
NEW = "b" * 40
UNRELATED = "c" * 40
COMPARE_URL = f"{REPOSITORY_PATH}/commits"


def api_commit(sha: str, message: str, author: str) -> dict[str, object]:
    return {
        "hash": sha,
        "message": message,
        "date": "2026-12-10T12:00:00+00:00",
        "author": {"raw": author},
        "repository": {"full_name": "my-workspace/renamed-repo"},
    }


@cell_silo_test
class StoreForgePushCommitsTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration, _ = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            metadata={
                "forge": {
                    "installation_id": INSTALLATION_ID,
                    "api_base_url": FORGE_API_BASE_URL,
                    "system_token": SYSTEM_TOKEN,
                }
            },
        )
        self.repo = self.create_repo(
            project=self.project,
            name="my-workspace/test-repo",
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
            external_id=REPOSITORY_UUID,
        )
        self.repo.update(config={"name": "my-workspace/test-repo"})

    def store(
        self,
        commit_hashes: list[str],
        before: str | None = BEFORE,
        repository_ids: list[int] | None = None,
    ) -> None:
        store_forge_push_commits(
            integration_id=self.integration.id,
            repository_ids=repository_ids or [self.repo.id],
            workspace_uuid=WORKSPACE_UUID,
            repository_uuid=REPOSITORY_UUID,
            after=NEW,
            before=before,
            commit_hashes=commit_hashes,
        )

    def stored_keys(self, repo_id: int) -> set[str]:
        return set(Commit.objects.filter(repository_id=repo_id).values_list("key", flat=True))

    @responses.activate
    def test_stores_pushed_commits_from_the_api(self) -> None:
        responses.add(
            responses.GET,
            COMPARE_URL,
            match=[
                matchers.query_param_matcher({"include": NEW, "exclude": BEFORE, "pagelen": "100"})
            ],
            json={
                "values": [
                    api_commit(NEW, "Second", "Jane Doe <jane@example.com>"),
                    api_commit(OLD, "First", "Jane Doe <jane@example.com>"),
                ]
            },
        )

        self.store([NEW, OLD])

        assert len(responses.calls) == 1
        assert responses.calls[0].request.headers["Authorization"] == f"Bearer {SYSTEM_TOKEN}"
        commits = Commit.objects.filter(repository_id=self.repo.id)
        assert {(c.key, c.message) for c in commits} == {(NEW, "Second"), (OLD, "First")}
        author = CommitAuthor.objects.get(organization_id=self.organization.id)
        assert (author.name, author.email) == ("Jane Doe", "jane@example.com")
        assert {c.author_id for c in commits} == {author.id}
        self.repo.refresh_from_db()
        assert self.repo.name == "my-workspace/renamed-repo"
        assert self.repo.config["name"] == "my-workspace/renamed-repo"

    @responses.activate
    def test_stores_the_commits_the_push_event_left_out(self) -> None:
        responses.add(
            responses.GET,
            COMPARE_URL,
            json={
                "values": [
                    api_commit(NEW, "Second", "Jane Doe <jane@example.com>"),
                    api_commit(OLD, "First", "Jane Doe <jane@example.com>"),
                ]
            },
        )

        self.store([NEW])

        assert self.stored_keys(self.repo.id) == {NEW, OLD}

    @responses.activate
    def test_reads_the_pushed_hashes_when_before_is_gone(self) -> None:
        # Such as after a force push.
        responses.add(responses.GET, COMPARE_URL, status=404, json={})
        responses.add(
            responses.GET,
            f"{REPOSITORY_PATH}/commits/{NEW}",
            match=[matchers.query_param_matcher({"pagelen": "1"})],
            json={"values": [api_commit(NEW, "Second", "Jane Doe <jane@example.com>")]},
        )

        self.store([NEW])

        assert self.stored_keys(self.repo.id) == {NEW}

    @responses.activate
    def test_stores_a_new_branch(self) -> None:
        responses.add(
            responses.GET,
            f"{REPOSITORY_PATH}/commits/{NEW}",
            match=[matchers.query_param_matcher({"pagelen": "2"})],
            json={
                "values": [
                    api_commit(NEW, "Second", "Jane Doe <jane@example.com>"),
                    api_commit(OLD, "First", "Jane Doe <jane@example.com>"),
                    api_commit(UNRELATED, "Not pushed", "Jane Doe <jane@example.com>"),
                ]
            },
        )

        self.store([NEW, OLD], before=None)

        assert len(responses.calls) == 1
        assert self.stored_keys(self.repo.id) == {NEW, OLD}

    @responses.activate
    def test_reads_new_branch_commits_the_listing_misses_one_by_one(self) -> None:
        # A merge: the page fills up with the other parent's history.
        responses.add(
            responses.GET,
            f"{REPOSITORY_PATH}/commits/{NEW}",
            match=[matchers.query_param_matcher({"pagelen": "3"})],
            json={
                "values": [
                    api_commit(NEW, "Merge", "Jane Doe <jane@example.com>"),
                    api_commit(UNRELATED, "Not pushed", "Jane Doe <jane@example.com>"),
                ]
            },
        )
        responses.add(
            responses.GET,
            f"{REPOSITORY_PATH}/commits/{OLD}",
            match=[matchers.query_param_matcher({"pagelen": "1"})],
            json={"values": [api_commit(OLD, "First", "Jane Doe <jane@example.com>")]},
        )
        # Gone since the push.
        gone = "d" * 40
        responses.add(responses.GET, f"{REPOSITORY_PATH}/commits/{gone}", status=404, json={})

        self.store([NEW, OLD, gone], before=None)

        assert self.stored_keys(self.repo.id) == {NEW, OLD}

    @responses.activate
    def test_skips_repositories_no_longer_linked(self) -> None:
        self.repo.update(status=ObjectStatus.DISABLED)

        self.store([NEW])

        assert len(responses.calls) == 0
        assert not Commit.objects.filter(repository_id=self.repo.id).exists()

    @responses.activate
    def test_stores_commits_in_every_linked_organization(self) -> None:
        other_org = self.create_organization(owner=self.user)
        self.create_organization_integration(
            organization_id=other_org.id, integration=self.integration
        )
        other_repo = self.create_repo(
            project=self.create_project(organization=other_org),
            name="my-workspace/test-repo",
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
            external_id=REPOSITORY_UUID,
        )
        responses.add(
            responses.GET,
            COMPARE_URL,
            json={"values": [api_commit(NEW, "Second", "Jane Doe <jane@example.com>")]},
        )

        self.store([NEW], repository_ids=[self.repo.id, other_repo.id])

        assert self.stored_keys(self.repo.id) == {NEW}
        assert self.stored_keys(other_repo.id) == {NEW}
        assert CommitAuthor.objects.filter(email="jane@example.com").count() == 2
        other_repo.refresh_from_db()
        assert other_repo.name == "my-workspace/renamed-repo"

    @responses.activate
    def test_truncates_long_author_names(self) -> None:
        responses.add(
            responses.GET,
            COMPARE_URL,
            json={
                "values": [
                    api_commit(NEW, "Second", f"{'J' * 200} <long@example.com>"),
                    api_commit(OLD, "First", "Jane Doe <jane@example.com>"),
                ]
            },
        )

        self.store([NEW, OLD])

        assert self.stored_keys(self.repo.id) == {NEW, OLD}
        assert CommitAuthor.objects.get(email="long@example.com").name == "J" * 128

    @responses.activate
    def test_gives_up_when_access_is_gone(self) -> None:
        responses.add(responses.GET, COMPARE_URL, status=403, json={})

        self.store([NEW])

        assert not Commit.objects.filter(repository_id=self.repo.id).exists()

    @responses.activate
    def test_gives_up_when_the_organization_was_unlinked(self) -> None:
        with assume_test_silo_mode_of(OrganizationIntegration):
            OrganizationIntegration.objects.filter(integration_id=self.integration.id).delete()

        self.store([NEW])

        assert len(responses.calls) == 0
        assert not Commit.objects.filter(repository_id=self.repo.id).exists()

    @responses.activate
    def test_raises_for_a_retry_when_bitbucket_fails(self) -> None:
        responses.add(responses.GET, COMPARE_URL, status=500, json={})

        with pytest.raises(ApiError):
            self.store([NEW])

    @responses.activate
    def test_raises_for_a_retry_when_bitbucket_times_out(self) -> None:
        responses.add(responses.GET, COMPARE_URL, body=ReadTimeout())

        with pytest.raises(ApiTimeoutError):
            self.store([NEW])

    @responses.activate
    def test_raises_for_a_retry_when_the_token_is_rejected(self) -> None:
        responses.add(responses.GET, COMPARE_URL, status=401, json={})

        with pytest.raises(ApiUnauthorized):
            self.store([NEW])


@cell_silo_test
class BackfillRepositoryWebhooksTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        redis.redis_clusters.get("default").delete(BACKFILL_CURSOR_KEY)
        self.integration, _ = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="bitbucket",
            external_id="connect:1234567",
            name="acme",
            metadata={
                "base_url": "https://api.bitbucket.org",
                "shared_secret": "234567890",
                "subject": "connect:1234567",
            },
        )
        self.first = self.create_bitbucket_repo("acme/first")
        self.second = self.create_bitbucket_repo("acme/second")
        self.hooked = self.create_bitbucket_repo("acme/hooked", webhook_id="{existing}")

    def create_bitbucket_repo(self, name: str, webhook_id: str | None = None) -> Repository:
        repo = self.create_repo(
            name=name, provider="integrations:bitbucket", integration_id=self.integration.id
        )
        config: dict[str, str] = {"name": name}
        if webhook_id:
            config["webhook_id"] = webhook_id
        repo.update(config=config)
        return repo

    def add_hook_response(self, repo: Repository, status: int = 201) -> None:
        responses.post(
            f"https://api.bitbucket.org/2.0/repositories/{repo.name}/hooks",
            status=status,
            json={
                "uuid": f"{{{repo.name}}}",
                "url": f"http://testserver/extensions/bitbucket/organizations/{self.organization.id}/webhook/",
                "events": ["pullrequest:fulfilled", "repo:push"],
                "active": True,
            },
        )

    def config(self, repo: Repository) -> dict[str, object]:
        repo.refresh_from_db()
        return repo.config

    def cursor(self) -> str | None:
        return redis.redis_clusters.get("default").get(BACKFILL_CURSOR_KEY)

    @responses.activate
    def test_does_nothing_while_off(self) -> None:
        backfill_repository_webhooks()

        assert not responses.calls
        assert self.cursor() is None

    @responses.activate
    def test_creates_missing_webhooks_and_starts_over(self) -> None:
        self.add_hook_response(self.first)
        self.add_hook_response(self.second)

        with override_options({"bitbucket.webhook-backfill.hourly-limit": 10}):
            backfill_repository_webhooks()

        assert self.config(self.first)["webhook_id"] == "{acme/first}"
        assert self.config(self.second)["webhook_id"] == "{acme/second}"
        assert self.config(self.hooked)["webhook_id"] == "{existing}"
        assert len(responses.calls) == 2
        assert self.cursor() is None

    @responses.activate
    def test_stops_at_the_hourly_limit(self) -> None:
        self.add_hook_response(self.first)

        with override_options({"bitbucket.webhook-backfill.hourly-limit": 1}):
            backfill_repository_webhooks()

        assert len(responses.calls) == 1
        assert "webhook_id" not in self.config(self.second)
        assert self.cursor() == str(self.first.id)

    @responses.activate
    def test_continues_from_the_cursor_until_it_wraps(self) -> None:
        self.add_hook_response(self.first)
        self.add_hook_response(self.second)

        with override_options({"bitbucket.webhook-backfill.hourly-limit": 1}):
            backfill_repository_webhooks()
            backfill_repository_webhooks()
            backfill_repository_webhooks()

        assert self.config(self.second)["webhook_id"] == "{acme/second}"
        assert len(responses.calls) == 2
        assert self.cursor() is None

    @responses.activate
    def test_stops_when_rate_limited(self) -> None:
        self.add_hook_response(self.first, status=429)

        with override_options({"bitbucket.webhook-backfill.hourly-limit": 10}):
            backfill_repository_webhooks()

        assert len(responses.calls) == 1
        assert "webhook_id" not in self.config(self.first)
        assert self.cursor() == str(self.first.id - 1)

    @responses.activate
    def test_skips_repos_it_cannot_reach(self) -> None:
        self.add_hook_response(self.first, status=404)
        self.add_hook_response(self.second)

        with override_options({"bitbucket.webhook-backfill.hourly-limit": 10}):
            backfill_repository_webhooks()
            backfill_repository_webhooks()

        assert self.config(self.first)["webhook_backfill_skipped"] == 404
        assert self.config(self.second)["webhook_id"] == "{acme/second}"
        assert len(responses.calls) == 2

    @responses.activate
    def test_skips_repos_of_disabled_integrations(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(status=ObjectStatus.DISABLED)

        with override_options({"bitbucket.webhook-backfill.hourly-limit": 10}):
            backfill_repository_webhooks()

        assert not responses.calls
