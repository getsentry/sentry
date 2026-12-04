from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import orjson
import responses

from sentry.integrations.bitbucket.tasks import (
    update_repository_webhook,
)
from sentry.integrations.bitbucket.webhook_config import (
    PENDING_WEBHOOK_SECRET_KEY,
    WEBHOOK_SECRET_FINGERPRINT_KEY,
    webhook_secret_fingerprint,
)
from sentry.models.repository import Repository
from sentry.ratelimits.leaky_bucket import LeakyBucketLimitInfo
from sentry.testutils.cases import TestCase

HOOKS_URL = "https://api.bitbucket.org/2.0/repositories/sentryuser/newsdiffs/hooks"
SECRET = "pending-secret"


@patch(
    "sentry.integrations.bitbucket.tasks.consume_webhook_reconciliation_capacity",
    return_value=LeakyBucketLimitInfo(burst_limit=16, drip_rate=1),
)
class UpdateRepositoryWebhookTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.integration, _ = self.create_provider_integration_for(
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

    def run_task(self) -> None:
        update_repository_webhook(self.integration.id, self.organization.id, self.repo.id)

    @responses.activate
    def test_updates_hook_with_target_secret(self, _: MagicMock) -> None:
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
    def test_secret_not_set_leaves_repository_pending(self, _: MagicMock) -> None:
        responses.add(
            responses.PUT,
            f"{HOOKS_URL}/{{hook-uuid}}",
            json={"uuid": "{hook-uuid}", "secret_set": False},
        )

        self.run_task()

        self.repo.refresh_from_db()
        assert WEBHOOK_SECRET_FINGERPRINT_KEY not in self.repo.config

    @responses.activate
    def test_lost_access_leaves_repository_pending(self, _: MagicMock) -> None:
        responses.add(responses.PUT, f"{HOOKS_URL}/{{hook-uuid}}", status=403)

        self.run_task()

        self.repo.refresh_from_db()
        assert WEBHOOK_SECRET_FINGERPRINT_KEY not in self.repo.config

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
