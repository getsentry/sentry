from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import orjson
import responses

from sentry.constants import ObjectStatus
from sentry.integrations.bitbucket.tasks import (
    _promote_pending_secret,
    _repository_webhook_lock,
    refresh_repository_webhook,
    update_all_repository_webhooks,
    update_repository_webhook,
)
from sentry.integrations.bitbucket.webhook_config import (
    PENDING_WEBHOOK_SECRET_KEY,
    WEBHOOK_SECRET_FINGERPRINT_KEY,
    WEBHOOK_SECRET_KEY,
    webhook_secret_fingerprint,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.models.repository import Repository
from sentry.ratelimits.leaky_bucket import LeakyBucketLimitInfo
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import assume_test_silo_mode

HOOKS_URL = "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks"
SECRET = "pending-secret"


@patch(
    "sentry.integrations.bitbucket.tasks.consume_webhook_reconciliation_capacity",
    return_value=LeakyBucketLimitInfo(burst_limit=16, drip_rate=1),
)
class UpdateRepositoryWebhookTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration, self.org_integration = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="bitbucket",
            external_id="connect:1234567",
            name="MyBitBucket",
            metadata={
                "base_url": "https://api.bitbucket.org",
                "shared_secret": "234567890",
                "subject": "connect:1234567",
                PENDING_WEBHOOK_SECRET_KEY: SECRET,
            },
        )
        self.repo = self.create_bitbucket_repo("sentryuser/newsdiffs", webhook_id="{hook-uuid}")

    def create_bitbucket_repo(self, name: str, **config: Any) -> Repository:
        repo = self.create_repo(
            name=name, provider="integrations:bitbucket", integration_id=self.integration.id
        )
        repo.update(config={"name": name, **config})
        return repo

    def refresh_integration(self) -> Integration:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return Integration.objects.get(id=self.integration.id)

    def run_task(self) -> None:
        update_repository_webhook(self.integration.id, self.organization.id, self.repo.id)

    @responses.activate
    def test_updates_hook_and_promotes_secret(self, _: MagicMock) -> None:
        responses.add(
            responses.PUT,
            f"{HOOKS_URL}/{{hook-uuid}}",
            json={"uuid": "{hook-uuid}", "secret_set": True},
        )

        self.run_task()

        assert orjson.loads(responses.calls[0].request.body)["secret"] == SECRET
        self.repo.refresh_from_db()
        assert self.repo.config[WEBHOOK_SECRET_FINGERPRINT_KEY] == webhook_secret_fingerprint(
            SECRET
        )
        metadata = self.refresh_integration().metadata
        assert metadata[WEBHOOK_SECRET_KEY] == SECRET
        assert PENDING_WEBHOOK_SECRET_KEY not in metadata

    @responses.activate
    def test_recreates_missing_hook(self, _: MagicMock) -> None:
        responses.add(responses.PUT, f"{HOOKS_URL}/{{hook-uuid}}", status=404)
        responses.add(responses.POST, HOOKS_URL, json={"uuid": "{new-uuid}", "secret_set": True})

        self.run_task()

        self.repo.refresh_from_db()
        assert self.repo.config["webhook_id"] == "{new-uuid}"
        assert self.repo.config[WEBHOOK_SECRET_FINGERPRINT_KEY] == webhook_secret_fingerprint(
            SECRET
        )

    @responses.activate
    def test_waits_for_other_repositories(self, _: MagicMock) -> None:
        self.create_bitbucket_repo("sentryuser/other", webhook_id="{other-uuid}")
        responses.add(
            responses.PUT,
            f"{HOOKS_URL}/{{hook-uuid}}",
            json={"uuid": "{hook-uuid}", "secret_set": True},
        )

        self.run_task()

        metadata = self.refresh_integration().metadata
        assert metadata[PENDING_WEBHOOK_SECRET_KEY] == SECRET
        assert WEBHOOK_SECRET_KEY not in metadata
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert WEBHOOK_SECRET_FINGERPRINT_KEY not in (
                OrganizationIntegration.objects.get(id=self.org_integration.id).config
            )

    @responses.activate
    def test_waits_for_other_organizations(self, _: MagicMock) -> None:
        other_org = self.create_organization()
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.add_organization(other_org)
        responses.add(
            responses.PUT,
            f"{HOOKS_URL}/{{hook-uuid}}",
            json={"uuid": "{hook-uuid}", "secret_set": True},
        )

        self.run_task()

        with assume_test_silo_mode(SiloMode.CONTROL):
            assert OrganizationIntegration.objects.get(id=self.org_integration.id).config[
                WEBHOOK_SECRET_FINGERPRINT_KEY
            ] == webhook_secret_fingerprint(SECRET)
        assert WEBHOOK_SECRET_KEY not in self.refresh_integration().metadata

    @responses.activate
    def test_secret_not_set_leaves_repository_pending(self, _: MagicMock) -> None:
        responses.add(
            responses.PUT,
            f"{HOOKS_URL}/{{hook-uuid}}",
            json={"uuid": "{hook-uuid}", "secret_set": False},
        )

        self.run_task()

        self.repo.refresh_from_db()
        assert WEBHOOK_SECRET_FINGERPRINT_KEY not in self.repo.config
        assert WEBHOOK_SECRET_KEY not in self.refresh_integration().metadata

    @responses.activate
    def test_lost_access_leaves_repository_pending(self, _: MagicMock) -> None:
        responses.add(responses.PUT, f"{HOOKS_URL}/{{hook-uuid}}", status=403)

        self.run_task()

        self.repo.refresh_from_db()
        assert WEBHOOK_SECRET_FINGERPRINT_KEY not in self.repo.config

    @responses.activate
    def test_disabled_repository_does_not_block_promotion(self, _: MagicMock) -> None:
        other = self.create_bitbucket_repo("sentryuser/other", webhook_id="{other-uuid}")
        other.update(status=ObjectStatus.DISABLED)
        responses.add(
            responses.PUT,
            f"{HOOKS_URL}/{{hook-uuid}}",
            json={"uuid": "{hook-uuid}", "secret_set": True},
        )

        self.run_task()

        assert self.refresh_integration().metadata[WEBHOOK_SECRET_KEY] == SECRET

    @responses.activate
    def test_up_to_date_repository_finishes_promotion(self, _: MagicMock) -> None:
        self.repo.update(
            config={
                **self.repo.config,
                WEBHOOK_SECRET_FINGERPRINT_KEY: webhook_secret_fingerprint(SECRET),
            }
        )

        self.run_task()

        assert len(responses.calls) == 0
        assert self.refresh_integration().metadata[WEBHOOK_SECRET_KEY] == SECRET

    @responses.activate
    def test_inactive_organization_integration_still_promotes(self, _: MagicMock) -> None:
        self.repo.update(
            config={
                **self.repo.config,
                WEBHOOK_SECRET_FINGERPRINT_KEY: webhook_secret_fingerprint(SECRET),
            }
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org_integration.update(status=ObjectStatus.PENDING_DELETION)

        self.run_task()

        assert len(responses.calls) == 0
        assert self.refresh_integration().metadata[WEBHOOK_SECRET_KEY] == SECRET
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert WEBHOOK_SECRET_FINGERPRINT_KEY not in (
                OrganizationIntegration.objects.get(id=self.org_integration.id).config
            )

    def test_does_not_promote_a_replaced_pending_secret(self, _: MagicMock) -> None:
        fingerprint = webhook_secret_fingerprint(SECRET)
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(
                metadata={**self.integration.metadata, PENDING_WEBHOOK_SECRET_KEY: "newer"}
            )
            self.org_integration.update(config={WEBHOOK_SECRET_FINGERPRINT_KEY: fingerprint})

        _promote_pending_secret(self.integration.id, fingerprint)

        metadata = self.refresh_integration().metadata
        assert metadata[PENDING_WEBHOOK_SECRET_KEY] == "newer"
        assert WEBHOOK_SECRET_KEY not in metadata

    @responses.activate
    def test_discards_created_hook_when_repository_changes(self, _: MagicMock) -> None:
        responses.add(responses.PUT, f"{HOOKS_URL}/{{hook-uuid}}", status=404)

        def create(request: Any) -> tuple[int, dict[str, str], str]:
            Repository.objects.filter(id=self.repo.id).update(
                config={"name": "sentryuser/newsdiffs", "webhook_id": "{someone-else}"}
            )
            return 201, {}, '{"uuid": "{new-uuid}", "secret_set": true}'

        responses.add_callback(responses.POST, HOOKS_URL, callback=create)
        responses.add(responses.DELETE, f"{HOOKS_URL}/{{new-uuid}}", status=500)

        self.run_task()

        assert [call.request.method for call in responses.calls] == ["PUT", "POST", "DELETE"]
        self.repo.refresh_from_db()
        assert self.repo.config["webhook_id"] == "{someone-else}"
        assert WEBHOOK_SECRET_FINGERPRINT_KEY not in self.repo.config

    @patch("sentry.integrations.bitbucket.tasks.update_repository_webhook.apply_async")
    def test_defers_when_bucket_is_full(self, apply_async: MagicMock, consume: MagicMock) -> None:
        consume.return_value = LeakyBucketLimitInfo(burst_limit=16, drip_rate=1, wait_time=30)

        self.run_task()

        assert apply_async.call_args.kwargs["kwargs"]["rate_limit_deferrals"] == 1
        assert apply_async.call_args.kwargs["countdown"] >= 60


class RefreshRepositoryWebhookTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration, self.org_integration = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="bitbucket",
            external_id="connect:1234567",
            name="MyBitBucket",
            metadata={
                "base_url": "https://api.bitbucket.org",
                "shared_secret": "234567890",
                "subject": "connect:1234567",
                PENDING_WEBHOOK_SECRET_KEY: SECRET,
            },
        )
        self.repo = self.create_repo(
            name="sentryuser/newsdiffs",
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
        )
        self.repo.update(config={"name": "sentryuser/newsdiffs", "webhook_id": "{hook-uuid}"})

    def refresh(self) -> None:
        # Restoring repositories during sync runs in the control silo.
        with assume_test_silo_mode(SiloMode.CONTROL):
            refresh_repository_webhook(self.integration, self.organization.id, self.repo.id)

    @responses.activate
    def test_updates_hook_and_promotes_secret_from_control(self) -> None:
        responses.add(
            responses.PUT,
            f"{HOOKS_URL}/{{hook-uuid}}",
            json={"uuid": "{hook-uuid}", "secret_set": True},
        )

        self.refresh()

        assert orjson.loads(responses.calls[0].request.body)["secret"] == SECRET
        self.repo.refresh_from_db()
        assert self.repo.config[WEBHOOK_SECRET_FINGERPRINT_KEY] == webhook_secret_fingerprint(
            SECRET
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            metadata = Integration.objects.get(id=self.integration.id).metadata
        assert metadata[WEBHOOK_SECRET_KEY] == SECRET

    @responses.activate
    def test_api_error_leaves_repository_pending(self) -> None:
        responses.add(responses.PUT, f"{HOOKS_URL}/{{hook-uuid}}", status=500)

        self.refresh()

        self.repo.refresh_from_db()
        assert WEBHOOK_SECRET_FINGERPRINT_KEY not in self.repo.config

    @responses.activate
    def test_recreates_missing_hook(self) -> None:
        responses.add(responses.PUT, f"{HOOKS_URL}/{{hook-uuid}}", status=404)
        responses.add(responses.POST, HOOKS_URL, json={"uuid": "{new-uuid}", "secret_set": True})

        self.refresh()

        self.repo.refresh_from_db()
        assert self.repo.config["webhook_id"] == "{new-uuid}"
        assert self.repo.config[WEBHOOK_SECRET_FINGERPRINT_KEY] == webhook_secret_fingerprint(
            SECRET
        )

    @patch(
        "sentry.integrations.bitbucket.tasks.repository_service.get_repository",
        side_effect=RuntimeError("cell unavailable"),
    )
    def test_unexpected_error_is_not_raised(self, _: MagicMock) -> None:
        self.refresh()

        self.repo.refresh_from_db()
        assert WEBHOOK_SECRET_FINGERPRINT_KEY not in self.repo.config

    @responses.activate
    def test_skips_repository_being_reconciled(self) -> None:
        with _repository_webhook_lock(self.repo.id).acquire():
            self.refresh()

        assert len(responses.calls) == 0


class UpdateAllRepositoryWebhooksTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration, _ = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="bitbucket",
            external_id="connect:1234567",
            name="MyBitBucket",
            metadata={"base_url": "https://api.bitbucket.org", "shared_secret": "234567890"},
        )
        self.repo = self.create_repo(
            name="sentryuser/newsdiffs",
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
        )

    def metadata(self) -> dict[str, Any]:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return Integration.objects.get(id=self.integration.id).metadata

    @patch("sentry.integrations.bitbucket.tasks.update_repository_webhook.delay")
    def test_stores_pending_secret_and_fans_out(self, delay: MagicMock) -> None:
        update_all_repository_webhooks(self.integration.id, self.organization.id)

        assert self.metadata()[PENDING_WEBHOOK_SECRET_KEY]
        assert WEBHOOK_SECRET_KEY not in self.metadata()
        delay.assert_called_once_with(self.integration.id, self.organization.id, self.repo.id)

    @patch("sentry.integrations.bitbucket.tasks.update_repository_webhook.delay")
    def test_reuses_pending_secret(self, delay: MagicMock) -> None:
        update_all_repository_webhooks(self.integration.id, self.organization.id)
        secret = self.metadata()[PENDING_WEBHOOK_SECRET_KEY]

        update_all_repository_webhooks(self.integration.id, self.organization.id)

        assert self.metadata()[PENDING_WEBHOOK_SECRET_KEY] == secret

    @patch("sentry.integrations.bitbucket.tasks.update_repository_webhook.apply_async")
    def test_forced_runs_are_spread_out(self, apply_async: MagicMock) -> None:
        update_all_repository_webhooks(self.integration.id, self.organization.id, force=True)

        assert apply_async.call_args.kwargs["countdown"] >= 11

    @patch("sentry.integrations.bitbucket.tasks.update_repository_webhook.delay")
    def test_promotes_when_no_repository_is_pending(self, delay: MagicMock) -> None:
        self.repo.delete()

        update_all_repository_webhooks(self.integration.id, self.organization.id)

        assert self.metadata()[WEBHOOK_SECRET_KEY]
        assert PENDING_WEBHOOK_SECRET_KEY not in self.metadata()
        delay.assert_not_called()
