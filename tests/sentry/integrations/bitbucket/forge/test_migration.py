from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
import responses

from sentry.constants import ObjectStatus
from sentry.integrations.bitbucket.forge.migration import (
    MOVED_FROM_INTEGRATION_KEY,
    MoveOutcome,
    find_connect_integrations_to_retire,
    find_connect_org_integration_for_organization,
    find_connect_org_integrations,
    find_unfinished_moves,
    finish_move_to_forge,
    move_org_integration_to_forge,
    retire_connect_integration,
)
from sentry.integrations.bitbucket.forge.pipeline import FORGE_LINK_ORGANIZATION_STATE_KEY
from sentry.integrations.bitbucket.integration import BitbucketIntegrationProvider
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.models.repository_project_path_config import RepositoryProjectPathConfig
from sentry.models.repository import Repository
from sentry.shared_integrations.exceptions import ApiError, IntegrationError
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.silo import assume_test_silo_mode, control_silo_test

WORKSPACE_UUID = "{b7ea02c9-0871-4858-a2a6-a190d7de977c}"
WEBHOOK_ID = "{aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee}"
WEBHOOK_URL = (
    "https://api.bitbucket.org/2.0/repositories/acme/repo/hooks/"
    "%7Baaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee%7D"
)
ADDON_URL = "https://api.bitbucket.org/2.0/addon"
OTHER_WEBHOOK_ID = "{ffffffff-bbbb-cccc-dddd-eeeeeeeeeeee}"
OTHER_WEBHOOK_URL = (
    "https://api.bitbucket.org/2.0/repositories/acme/other/hooks/"
    "%7Bffffffff-bbbb-cccc-dddd-eeeeeeeeeeee%7D"
)
OTHER_WORKSPACE_UUID = "{11111111-2222-3333-4444-555555555555}"
HOOKS_URL = (
    "https://api.bitbucket.org/2.0/workspaces/%7Bb7ea02c9-0871-4858-a2a6-a190d7de977c%7D/hooks"
)


MIGRATION_ENABLED = {
    "bitbucket.forge.connect-migration.enabled": True,
    "repository.repoint-integration-data.enabled-ops": ["bitbucket_connect_to_forge"],
}


class ForgeMigrationTestCase(TestCase):
    def setUp(self) -> None:
        super().setUp()
        options = override_options(MIGRATION_ENABLED)
        options.__enter__()
        self.addCleanup(options.__exit__, None, None, None)
        self.forge = self.create_provider_integration(
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            name="acme",
            metadata={"uuid": WORKSPACE_UUID, "forge": {"installation_id": "abc"}},
        )
        self.connect = self.create_connect_integration("connect:acme")
        org_integration = self.connect.add_organization(self.organization, self.user)
        assert org_integration is not None
        self.org_integration: OrganizationIntegration = org_integration

    def create_connect_integration(
        self, client_key: str, name: str = "acme", workspace_uuid: str = WORKSPACE_UUID
    ) -> Integration:
        return self.create_provider_integration(
            provider="bitbucket",
            external_id=client_key,
            name=name,
            metadata={"uuid": workspace_uuid, "shared_secret": "secret", "type": "team"},
        )


@control_silo_test
class FindConnectOrgIntegrationsTest(ForgeMigrationTestCase):
    def test_finds_every_org_linked_to_the_workspaces_connect_integration(self) -> None:
        other_org = self.create_organization()
        other_link = self.connect.add_organization(other_org, self.user)
        assert other_link is not None

        assert find_connect_org_integrations(self.forge) == [self.org_integration, other_link]

    def test_skips_other_workspaces_with_the_same_name(self) -> None:
        other = self.create_connect_integration(
            "connect:other", workspace_uuid=OTHER_WORKSPACE_UUID
        )
        other.add_organization(self.create_organization(), self.user)

        assert find_connect_org_integrations(self.forge) == [self.org_integration]

    def test_skips_links_being_removed(self) -> None:
        self.org_integration.update(status=ObjectStatus.PENDING_DELETION)

        assert find_connect_org_integrations(self.forge) == []

    def test_misses_a_workspace_renamed_since_the_connect_install(self) -> None:
        self.connect.update(name="old-acme")

        assert find_connect_org_integrations(self.forge) == []

    def test_finds_the_organizations_link_after_a_rename(self) -> None:
        self.connect.update(name="old-acme")

        assert (
            find_connect_org_integration_for_organization(self.forge, self.organization.id)
            == self.org_integration
        )
        assert (
            find_connect_org_integration_for_organization(self.forge, self.create_organization().id)
            is None
        )


@control_silo_test
class MoveOrgIntegrationToForgeTest(ForgeMigrationTestCase):
    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CELL):
            self.repo = self.create_repo(
                project=self.project,
                provider="integrations:bitbucket",
                integration_id=self.connect.id,
            )
            self.code_mapping = self.create_code_mapping(
                project=self.project, repo=self.repo, organization_integration=self.org_integration
            )
        self.org_integration.update(config={"setting": "kept"})

    @responses.activate
    def test_checks_the_connect_credentials_with_bitbucket(self) -> None:
        responses.get(HOOKS_URL, json={"values": []})

        assert (
            move_org_integration_to_forge(
                self.org_integration.id, self.forge.id, verify_connect=True
            )
            == MoveOutcome.MOVED
        )

        assert responses.calls[0].request.headers["Authorization"].startswith("JWT ")

    @responses.activate
    def test_leaves_a_connect_link_bitbucket_rejects_for_the_workspace(self) -> None:
        responses.get(HOOKS_URL, status=401)

        assert (
            move_org_integration_to_forge(
                self.org_integration.id, self.forge.id, verify_connect=True
            )
            == MoveOutcome.UNVERIFIED
        )

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.connect.id

    @responses.activate
    def test_raises_when_bitbucket_fails_the_credentials_check(self) -> None:
        responses.get(HOOKS_URL, status=503)

        with pytest.raises(ApiError):
            move_org_integration_to_forge(
                self.org_integration.id, self.forge.id, verify_connect=True
            )

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.connect.id

    def test_leaves_a_connect_link_without_credentials(self) -> None:
        self.connect.update(metadata={"uuid": WORKSPACE_UUID, "type": "team"})

        assert (
            move_org_integration_to_forge(
                self.org_integration.id, self.forge.id, verify_connect=True
            )
            == MoveOutcome.UNVERIFIED
        )

    def test_moves_the_link_in_place_then_the_cell_data(self) -> None:
        assert (
            move_org_integration_to_forge(
                self.org_integration.id, self.forge.id, verify_connect=False
            )
            == MoveOutcome.MOVED
        )

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.forge.id
        assert self.org_integration.config == {
            "setting": "kept",
            MOVED_FROM_INTEGRATION_KEY: self.connect.id,
        }
        assert find_unfinished_moves(self.forge) == [self.org_integration.id]

        assert finish_move_to_forge(self.org_integration.id)

        self.org_integration.refresh_from_db()
        assert self.org_integration.config == {"setting": "kept"}
        assert find_unfinished_moves(self.forge) == []
        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.get(id=self.repo.id).integration_id == self.forge.id
            code_mapping = RepositoryProjectPathConfig.objects.get(id=self.code_mapping.id)
            assert code_mapping.integration_id == self.forge.id
            assert code_mapping.organization_integration_id == self.org_integration.id

    def test_running_again_changes_nothing(self) -> None:
        move_org_integration_to_forge(self.org_integration.id, self.forge.id, verify_connect=False)
        finish_move_to_forge(self.org_integration.id)

        assert (
            move_org_integration_to_forge(
                self.org_integration.id, self.forge.id, verify_connect=False
            )
            == MoveOutcome.ALREADY_MOVED
        )
        assert not finish_move_to_forge(self.org_integration.id)

    def test_keeps_the_marker_until_the_cell_data_moves(self) -> None:
        move_org_integration_to_forge(self.org_integration.id, self.forge.id, verify_connect=False)

        with (
            patch(
                "sentry.integrations.bitbucket.forge.migration.repository_service.repoint_organization_integration_data",
                side_effect=Exception("cell unavailable"),
            ),
            pytest.raises(Exception),
        ):
            finish_move_to_forge(self.org_integration.id)

        assert find_unfinished_moves(self.forge) == [self.org_integration.id]

    def test_ignores_a_marker_for_another_workspaces_integration(self) -> None:
        other = self.create_connect_integration(
            "connect:other", name="other", workspace_uuid=OTHER_WORKSPACE_UUID
        )
        move_org_integration_to_forge(self.org_integration.id, self.forge.id, verify_connect=False)
        self.org_integration.update(config={MOVED_FROM_INTEGRATION_KEY: other.id})
        with assume_test_silo_mode(SiloMode.CELL):
            self.repo.update(integration_id=other.id)

        assert not finish_move_to_forge(self.org_integration.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.get(id=self.repo.id).integration_id == other.id

    def test_finishes_after_the_connect_integration_was_deleted(self) -> None:
        move_org_integration_to_forge(self.org_integration.id, self.forge.id, verify_connect=False)
        self.connect.delete()

        assert finish_move_to_forge(self.org_integration.id)

        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.get(id=self.repo.id).integration_id == self.forge.id

    def test_organization_settings_cannot_change_the_marker(self) -> None:
        installation = self.forge.get_installation(organization_id=self.organization.id)
        move_org_integration_to_forge(self.org_integration.id, self.forge.id, verify_connect=False)

        installation.update_organization_config({MOVED_FROM_INTEGRATION_KEY: 1, "setting": "new"})

        self.org_integration.refresh_from_db()
        assert self.org_integration.config == {
            "setting": "new",
            MOVED_FROM_INTEGRATION_KEY: self.connect.id,
        }

    def test_leaves_an_org_already_linked_to_the_forge_integration(self) -> None:
        self.forge.add_organization(self.organization, self.user)

        assert (
            move_org_integration_to_forge(
                self.org_integration.id, self.forge.id, verify_connect=False
            )
            == MoveOutcome.CONFLICT
        )

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.connect.id
        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.get(id=self.repo.id).integration_id == self.connect.id

    def test_skips_a_link_being_removed(self) -> None:
        self.org_integration.update(status=ObjectStatus.PENDING_DELETION)

        assert (
            move_org_integration_to_forge(
                self.org_integration.id, self.forge.id, verify_connect=False
            )
            == MoveOutcome.CONFLICT
        )

    def test_missing_link(self) -> None:
        assert (
            move_org_integration_to_forge(0, self.forge.id, verify_connect=False)
            == MoveOutcome.MISSING
        )

    def test_paused_moves_nothing(self) -> None:
        with override_options({"bitbucket.forge.connect-migration.enabled": False}):
            assert (
                move_org_integration_to_forge(
                    self.org_integration.id, self.forge.id, verify_connect=False
                )
                == MoveOutcome.PAUSED
            )

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.connect.id

    def test_finishes_a_started_move_while_paused(self) -> None:
        move_org_integration_to_forge(self.org_integration.id, self.forge.id, verify_connect=False)

        with override_options({"bitbucket.forge.connect-migration.enabled": False}):
            assert finish_move_to_forge(self.org_integration.id)

        assert find_unfinished_moves(self.forge) == []
        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.get(id=self.repo.id).integration_id == self.forge.id

    def test_leaves_the_link_when_the_cell_refuses_the_move(self) -> None:
        with override_options({"repository.repoint-integration-data.enabled-ops": []}):
            assert (
                move_org_integration_to_forge(
                    self.org_integration.id, self.forge.id, verify_connect=False
                )
                == MoveOutcome.PAUSED
            )

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.connect.id

    def test_keeps_the_move_unfinished_when_the_cell_refuses_it(self) -> None:
        move_org_integration_to_forge(self.org_integration.id, self.forge.id, verify_connect=False)

        with override_options({"repository.repoint-integration-data.enabled-ops": []}):
            assert not finish_move_to_forge(self.org_integration.id)

        assert find_unfinished_moves(self.forge) == [self.org_integration.id]
        with assume_test_silo_mode(SiloMode.CELL):
            assert Repository.objects.get(id=self.repo.id).integration_id == self.connect.id


@control_silo_test
class ConnectCleanupTest(ForgeMigrationTestCase):
    def setUp(self) -> None:
        super().setUp()
        with assume_test_silo_mode(SiloMode.CELL):
            self.repo = self.create_repo(
                project=self.project,
                provider="integrations:bitbucket",
                integration_id=self.connect.id,
            )
            self.repo.update(config={"name": "acme/repo", "webhook_id": WEBHOOK_ID})
        move_org_integration_to_forge(self.org_integration.id, self.forge.id, verify_connect=False)

    def webhook_id(self) -> object:
        with assume_test_silo_mode(SiloMode.CELL):
            return Repository.objects.get(id=self.repo.id).config.get("webhook_id")

    @responses.activate
    def test_deletes_the_connect_webhooks_with_the_connect_credentials(self) -> None:
        responses.delete(WEBHOOK_URL, status=204)

        assert finish_move_to_forge(self.org_integration.id) == (self.connect.id, self.forge.id)

        assert self.webhook_id() is None
        assert responses.calls[0].request.headers["Authorization"].startswith("JWT ")

    @responses.activate
    def test_a_webhook_already_gone_counts_as_deleted(self) -> None:
        responses.delete(WEBHOOK_URL, status=404)

        finish_move_to_forge(self.org_integration.id)

        assert self.webhook_id() is None
        assert find_unfinished_moves(self.forge) == []

    @responses.activate
    def test_keeps_the_move_unfinished_when_bitbucket_fails(self) -> None:
        responses.delete(WEBHOOK_URL, status=503)

        with pytest.raises(ApiError):
            finish_move_to_forge(self.org_integration.id)

        assert self.webhook_id() == WEBHOOK_ID
        assert find_unfinished_moves(self.forge) == [self.org_integration.id]

    def pending_retire(self) -> object:
        self.forge.refresh_from_db()
        return find_connect_integrations_to_retire(self.forge)

    def finish_move(self) -> None:
        responses.delete(WEBHOOK_URL, status=204)
        assert finish_move_to_forge(self.org_integration.id)
        responses.mock.calls.reset()

    @responses.activate
    def test_uninstalls_connect_once_no_organization_uses_it(self) -> None:
        self.finish_move()
        responses.delete(ADDON_URL, status=204)

        assert retire_connect_integration(self.connect.id, self.forge.id)

        self.connect.refresh_from_db()
        assert self.connect.status == ObjectStatus.DISABLED
        assert responses.calls[0].request.headers["Authorization"].startswith("JWT ")
        assert self.pending_retire() == []

    @responses.activate
    def test_retries_the_uninstall_until_bitbucket_confirms(self) -> None:
        self.finish_move()
        responses.delete(ADDON_URL, status=503)

        with pytest.raises(ApiError):
            retire_connect_integration(self.connect.id, self.forge.id)

        self.connect.refresh_from_db()
        # Nothing can link it meanwhile.
        assert self.connect.status == ObjectStatus.DISABLED
        assert self.pending_retire() == [self.connect.id]

        responses.replace(responses.DELETE, ADDON_URL, status=404)
        assert retire_connect_integration(self.connect.id, self.forge.id)
        assert self.pending_retire() == []

    @responses.activate
    def test_keeps_the_uninstall_queued_when_another_retire_disabled_connect(self) -> None:
        self.finish_move()
        loaded = Integration.objects.get(id=self.connect.id)
        # Another retire disables it after this one loaded it.
        self.connect.update(status=ObjectStatus.DISABLED)
        responses.delete(ADDON_URL, status=503)

        with (
            patch.object(Integration.objects, "get_or_none", return_value=loaded),
            pytest.raises(ApiError),
        ):
            retire_connect_integration(self.connect.id, self.forge.id)

        assert self.pending_retire() == [self.connect.id]

    @responses.activate
    def test_stops_retrying_when_the_app_was_already_uninstalled(self) -> None:
        self.finish_move()
        responses.delete(ADDON_URL, status=401)

        assert retire_connect_integration(self.connect.id, self.forge.id)

        assert self.pending_retire() == []

    @responses.activate
    def test_keeps_retrying_when_bitbucket_forbids_the_uninstall(self) -> None:
        self.finish_move()
        responses.delete(ADDON_URL, status=403)

        with pytest.raises(ApiError):
            retire_connect_integration(self.connect.id, self.forge.id)

        assert self.pending_retire() == [self.connect.id]

    @responses.activate
    def test_keeps_connect_while_paused(self) -> None:
        self.finish_move()
        with override_options({"bitbucket.forge.connect-migration.enabled": False}):
            assert not retire_connect_integration(self.connect.id, self.forge.id)

        self.connect.refresh_from_db()
        assert self.connect.status == ObjectStatus.ACTIVE
        assert not responses.calls
        # Queued for the hourly sync, which uninstalls it once moves resume.
        assert self.pending_retire() == [self.connect.id]

        responses.delete(ADDON_URL, status=204)
        assert retire_connect_integration(self.connect.id, self.forge.id)

        self.connect.refresh_from_db()
        assert self.connect.status == ObjectStatus.DISABLED
        assert self.pending_retire() == []

    @responses.activate
    def test_keeps_connect_while_an_organization_uses_it(self) -> None:
        self.finish_move()
        self.connect.add_organization(self.create_organization(), self.user)

        assert not retire_connect_integration(self.connect.id, self.forge.id)

        self.connect.refresh_from_db()
        assert self.connect.status == ObjectStatus.ACTIVE
        assert not responses.calls

    @responses.activate
    def test_keeps_connect_until_every_moved_organization_finishes(self) -> None:
        other_org = self.create_organization()
        other_org_integration = self.connect.add_organization(other_org, self.user)
        assert other_org_integration is not None
        with assume_test_silo_mode(SiloMode.CELL):
            other_repo = self.create_repo(
                project=self.create_project(organization=other_org),
                provider="integrations:bitbucket",
                integration_id=self.connect.id,
            )
            other_repo.update(config={"name": "acme/other", "webhook_id": OTHER_WEBHOOK_ID})
        # Both links moved off Connect; only the first organization's move finished.
        move_org_integration_to_forge(other_org_integration.id, self.forge.id, verify_connect=False)
        self.finish_move()

        assert not retire_connect_integration(self.connect.id, self.forge.id)

        self.connect.refresh_from_db()
        assert self.connect.status == ObjectStatus.ACTIVE
        assert not responses.calls
        assert self.pending_retire() == [self.connect.id]

        # The other organization's webhooks are still deleted with the Connect credentials.
        responses.delete(OTHER_WEBHOOK_URL, status=204)
        assert finish_move_to_forge(other_org_integration.id)
        assert responses.calls[0].request.url == OTHER_WEBHOOK_URL
        assert responses.calls[0].request.headers["Authorization"].startswith("JWT ")
        with assume_test_silo_mode(SiloMode.CELL):
            other_repo.refresh_from_db()
        assert other_repo.config.get("webhook_id") is None

        responses.delete(ADDON_URL, status=204)
        assert retire_connect_integration(self.connect.id, self.forge.id)

        self.connect.refresh_from_db()
        assert self.connect.status == ObjectStatus.DISABLED
        assert self.pending_retire() == []

    @responses.activate
    def test_queues_the_uninstall_before_the_move_finishes(self) -> None:
        responses.delete(WEBHOOK_URL, status=204)

        with (
            patch(
                "sentry.integrations.bitbucket.forge.migration.outbox_context",
                side_effect=Exception("worker died"),
            ),
            pytest.raises(Exception, match="worker died"),
        ):
            finish_move_to_forge(self.org_integration.id)

        self.forge.refresh_from_db()
        assert find_unfinished_moves(self.forge) == [self.org_integration.id]
        assert find_connect_integrations_to_retire(self.forge) == [self.connect.id]

    @responses.activate
    def test_another_workspaces_links_do_not_keep_connect(self) -> None:
        responses.delete(WEBHOOK_URL, status=204)
        responses.delete(ADDON_URL, status=204)
        finish_move_to_forge(self.org_integration.id)
        other_forge = self.create_provider_integration(
            provider="bitbucket",
            external_id=OTHER_WORKSPACE_UUID,
            name="other",
            metadata={"uuid": OTHER_WORKSPACE_UUID, "forge": {"installation_id": "def"}},
        )
        other_link = other_forge.add_organization(self.create_organization(), self.user)
        assert other_link is not None
        other_link.update(config={MOVED_FROM_INTEGRATION_KEY: self.connect.id})

        assert retire_connect_integration(self.connect.id, self.forge.id)

    @responses.activate
    def test_never_uninstalls_a_forge_integration(self) -> None:
        assert not retire_connect_integration(self.forge.id, self.forge.id)
        assert not responses.calls

    @responses.activate
    def test_finishes_without_bitbucket_once_connect_was_uninstalled(self) -> None:
        # The uninstalled hook disables the integration and keeps its credentials.
        self.connect.update(status=ObjectStatus.DISABLED)

        assert finish_move_to_forge(self.org_integration.id)

        assert not responses.calls
        assert self.webhook_id() is None
        assert find_unfinished_moves(self.forge) == []

    @responses.activate
    def test_a_rejected_delete_leaves_the_webhook_and_finishes(self) -> None:
        responses.delete(WEBHOOK_URL, status=403)

        assert finish_move_to_forge(self.org_integration.id)

        assert self.webhook_id() is None
        assert find_unfinished_moves(self.forge) == []

    @responses.activate
    def test_tries_every_repository_before_raising_for_bitbucket_failures(self) -> None:
        with assume_test_silo_mode(SiloMode.CELL):
            other_repo = self.create_repo(
                project=self.project,
                name="acme/other",
                provider="integrations:bitbucket",
                integration_id=self.forge.id,
            )
            other_repo.update(config={"name": "acme/other", "webhook_id": WEBHOOK_ID})
        responses.delete(WEBHOOK_URL, status=503)
        responses.delete(
            WEBHOOK_URL.replace("acme/repo", "acme/other"),
            status=204,
        )

        with pytest.raises(ApiError):
            finish_move_to_forge(self.org_integration.id)

        assert self.webhook_id() == WEBHOOK_ID
        with assume_test_silo_mode(SiloMode.CELL):
            assert "webhook_id" not in Repository.objects.get(id=other_repo.id).config
        assert find_unfinished_moves(self.forge) == [self.org_integration.id]


@control_silo_test
class LinkFromForgeAppTest(ForgeMigrationTestCase):
    def build(self) -> None:
        provider = BitbucketIntegrationProvider()
        # A link the workspace admin made for this organization.
        pipeline = MagicMock(organization=self.organization)
        pipeline.fetch_state.side_effect = lambda key: (
            self.organization.id if key == FORGE_LINK_ORGANIZATION_STATE_KEY else None
        )
        provider.set_pipeline(pipeline)
        data = provider.build_integration({"external_id": WORKSPACE_UUID, "forge_link": True})
        assert data["external_id"] == WORKSPACE_UUID

    @patch("sentry.integrations.bitbucket.integration.finish_move_to_forge_task.delay")
    def test_moves_the_organizations_connect_link_before_linking(
        self, mock_finish: MagicMock
    ) -> None:
        self.build()

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.forge.id
        mock_finish.assert_called_once_with(org_integration_id=self.org_integration.id)

    @patch("sentry.integrations.bitbucket.integration.finish_move_to_forge_task.delay")
    def test_leaves_other_organizations(self, mock_finish: MagicMock) -> None:
        other_link = self.connect.add_organization(self.create_organization(), self.user)
        assert other_link is not None

        self.build()

        other_link.refresh_from_db()
        assert other_link.integration_id == self.connect.id
        assert OrganizationIntegration.objects.filter(integration_id=self.forge.id).count() == 1

    def test_refuses_to_link_while_moves_are_paused(self) -> None:
        with (
            override_options({"bitbucket.forge.connect-migration.enabled": False}),
            pytest.raises(IntegrationError),
        ):
            self.build()

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.connect.id

    def test_refuses_to_link_when_the_move_fails(self) -> None:
        # Changed after it was read, so the move's check doesn't match.
        with patch(
            "sentry.integrations.bitbucket.forge.migration.OrganizationIntegration.objects.get_or_none",
            return_value=OrganizationIntegration(
                id=self.org_integration.id,
                organization_id=self.organization.id,
                integration_id=self.connect.id,
                config={"stale": True},
            ),
        ):
            with pytest.raises(IntegrationError):
                self.build()

        self.org_integration.refresh_from_db()
        assert self.org_integration.integration_id == self.connect.id

    @patch("sentry.integrations.bitbucket.integration.finish_move_to_forge_task.delay")
    def test_nothing_to_move(self, mock_finish: MagicMock) -> None:
        self.org_integration.delete()

        self.build()

        mock_finish.assert_not_called()
