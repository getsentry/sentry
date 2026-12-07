from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock, patch

import orjson
from rest_framework.response import Response

from fixtures.bitbucket import PUSH_EVENT_EXAMPLE
from sentry.integrations.bitbucket.webhook import PROVIDER_NAME, is_valid_signature
from sentry.models.commit import Commit
from sentry.models.commitauthor import CommitAuthor
from sentry.models.repository import Repository
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_failure_metric, assert_success_metric
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import assume_test_silo_mode

BAD_IP = "109.111.111.10"
BITBUCKET_IP_IN_RANGE = "104.192.143.10"
BITBUCKET_IP = "34.198.178.64"


class WebhookBaseTest(APITestCase):
    endpoint = "sentry-extensions-bitbucket-webhook"

    def setUp(self) -> None:
        super().setUp()
        project = self.project  # force creation
        self.organization_id = project.organization.id

        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration = self.create_provider_integration(
                provider="bitbucket",
                external_id="bitbucket_linked_external_id",
                name="Linked integration",
            )
            self.integration.add_organization(self.organization)

    def send_webhook(self) -> None:
        self.get_success_response(
            self.organization_id,
            raw_data=PUSH_EVENT_EXAMPLE,
            extra_headers=dict(
                HTTP_X_EVENT_KEY="repo:push",
                REMOTE_ADDR=BITBUCKET_IP,
            ),
            status_code=204,
        )

    def assert_commit(self) -> None:
        commit_list = list(
            Commit.objects.filter(organization_id=self.organization_id)
            .select_related("author")
            .order_by("-date_added")
        )

        assert len(commit_list) == 1

        commit = commit_list[0]

        assert commit.key == "e0e377d186e4f0e937bdb487a23384fe002df649"
        assert commit.message == "README.md edited online with Bitbucket"
        assert commit.author is not None
        assert commit.author.name == "Max Bittker"
        assert commit.author.email == "max@getsentry.com"
        assert commit.author.external_id is None
        assert commit.date_added == datetime(2017, 5, 24, 1, 5, 47, tzinfo=timezone.utc)

    def create_repository(self, **kwargs: Any) -> Repository:
        return Repository.objects.create(
            **{
                **dict(
                    organization_id=self.organization_id,
                    external_id="{c78dfb25-7882-4550-97b1-4e0d38f32859}",
                    provider=PROVIDER_NAME,
                    name="maxbittker/newsdiffs",
                    integration_id=self.integration.id,
                ),
                **kwargs,
            }
        )


class WebhookGetTest(WebhookBaseTest):
    def test_get_request_fails(self) -> None:
        self.get_error_response(self.organization_id, status_code=405)


class WebhookTest(WebhookBaseTest):
    method = "post"

    def test_unregistered_event(self) -> None:
        self.get_success_response(
            self.organization_id,
            raw_data=PUSH_EVENT_EXAMPLE,
            extra_headers=dict(
                HTTP_X_EVENT_KEY="UnregisteredEvent",
                REMOTE_ADDR=BITBUCKET_IP,
            ),
            status_code=204,
        )
        self.get_success_response(
            self.organization_id,
            raw_data=PUSH_EVENT_EXAMPLE,
            extra_headers=dict(
                HTTP_X_EVENT_KEY="UnregisteredEvent",
                REMOTE_ADDR=BITBUCKET_IP_IN_RANGE,
            ),
            status_code=204,
        )

    def test_invalid_signature_ip(self) -> None:
        self.get_error_response(
            self.organization_id,
            raw_data=PUSH_EVENT_EXAMPLE,
            extra_headers=dict(
                HTTP_X_EVENT_KEY="repo:push",
                REMOTE_ADDR=BAD_IP,
            ),
            status_code=401,
        )


class PushEventWebhookTest(WebhookBaseTest):
    method = "post"

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_simple(self, mock_record: MagicMock) -> None:
        self.create_repository()

        self.send_webhook()
        self.assert_commit()

        assert_success_metric(mock_record)

    @patch("sentry.integrations.bitbucket.webhook.logger")
    def test_logs_integration_without_secret(self, mock_logger: MagicMock) -> None:
        self.create_repository()

        self.send_webhook()

        mock_logger.info.assert_any_call(
            "integrations:bitbucket.webhook.no-secret",
            extra={
                "organization_id": self.organization_id,
                "integration_id": self.integration.id,
                "has_pending_secret": False,
                "signed": False,
            },
        )

    @patch("sentry.integrations.bitbucket.webhook.PushEventWebhook.__call__")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_webhook_error_metric(self, mock_record: MagicMock, mock_event: MagicMock) -> None:
        self.create_repository()

        error = Exception("error")
        mock_event.side_effect = error

        self.get_error_response(
            self.organization_id,
            raw_data=PUSH_EVENT_EXAMPLE,
            extra_headers=dict(
                HTTP_X_EVENT_KEY="repo:push",
                REMOTE_ADDR=BITBUCKET_IP,
            ),
            status_code=500,
        )

        assert_failure_metric(mock_record, error)

    def test_anonymous_lookup(self) -> None:
        self.create_repository()

        CommitAuthor.objects.create(
            external_id="bitbucket:baxterthehacker",
            organization_id=self.project.organization_id,
            email="baxterthehacker@example.com",
            name="baxterthehacker",
        )

        self.send_webhook()
        # should be skipping the #skipsentry commit
        self.assert_commit()

    def test_unlinked_repository_not_processed(self) -> None:
        self.create_repository(integration_id=None)

        self.get_error_response(
            self.organization_id,
            raw_data=PUSH_EVENT_EXAMPLE,
            extra_headers=dict(
                HTTP_X_EVENT_KEY="repo:push",
                REMOTE_ADDR=BITBUCKET_IP,
            ),
            status_code=404,
        )

        assert not Commit.objects.filter(organization_id=self.organization_id).exists()

    def test_missing_integration_not_processed(self) -> None:
        integration_id = self.integration.id
        self.create_repository(integration_id=integration_id)
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.delete()

        self.get_error_response(
            self.organization_id,
            raw_data=PUSH_EVENT_EXAMPLE,
            extra_headers=dict(
                HTTP_X_EVENT_KEY="repo:push",
                REMOTE_ADDR=BITBUCKET_IP,
            ),
            status_code=404,
        )

        assert not Commit.objects.filter(organization_id=self.organization_id).exists()

    def test_update_repo_name(self) -> None:
        repo_out_of_date_name = self.create_repository(
            name="maxbittker/newssames",  # out of date
            url="https://bitbucket.org/maxbittker/newsdiffs",
            config={"name": "maxbittker/newsdiffs"},
        )

        self.send_webhook()

        # name has been updated
        repo_out_of_date_name.refresh_from_db()
        assert repo_out_of_date_name.name == "maxbittker/newsdiffs"

    def test_update_repo_config_name(self) -> None:
        repo_out_of_date_config_name = self.create_repository(
            name="maxbittker/newsdiffs",
            url="https://bitbucket.org/maxbittker/newsdiffs",
            config={"name": "maxbittker/newssames"},  # out of date
        )
        self.send_webhook()

        # config name has been updated
        repo_out_of_date_config_name.refresh_from_db()
        assert repo_out_of_date_config_name.config["name"] == "maxbittker/newsdiffs"

    def test_update_repo_url(self) -> None:
        repo_out_of_date_url = self.create_repository(
            name="maxbittker/newsdiffs",
            url="https://bitbucket.org/maxbittker/newssames",  # out of date
            config={"name": "maxbittker/newsdiffs"},
        )

        self.send_webhook()

        # url has been updated
        repo_out_of_date_url.refresh_from_db()
        assert repo_out_of_date_url.url == "https://bitbucket.org/maxbittker/newsdiffs"


def sign(secret: str) -> str:
    # The test client re-encodes raw_data as compact JSON, so sign that body.
    body = orjson.dumps(orjson.loads(PUSH_EVENT_EXAMPLE))
    digest = hmac.new(secret.encode("utf-8"), msg=body, digestmod=hashlib.sha256)
    return f"sha256={digest.hexdigest()}"


class WebhookSignatureTest(WebhookBaseTest):
    method = "post"
    metadata: dict[str, Any] = {"webhook_secret": "test_secret"}

    def setUp(self) -> None:
        super().setUp()

        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self.create_provider_integration(
                provider="bitbucket",
                external_id="bitbucket_external_id",
                name="Hello world",
                metadata=self.metadata,
            )
            integration.add_organization(self.organization)

        self.create_repository(integration_id=integration.id)

    def send_signed_webhook(self) -> Response:
        return self.get_response(
            self.organization_id,
            raw_data=PUSH_EVENT_EXAMPLE,
            extra_headers=dict(
                HTTP_X_EVENT_KEY="repo:push",
                HTTP_X_HUB_SIGNATURE=self.signature,
                REMOTE_ADDR=BITBUCKET_IP,
            ),
        )

    def test_is_valid_signature(self) -> None:
        # https://support.atlassian.com/bitbucket-cloud/docs/manage-webhooks/#Examples
        assert is_valid_signature(
            b"Hello World!",
            "It's a Secret to Everybody",
            "a4771c39fbe90f317c7824e83ddef3caae9cb3d976c214ace1f2937e133263c9",
        )

    def test_success(self) -> None:
        self.signature = "sha256=ee07bac3b2fa849cf4346113dc5f6b9738660673aca6fa8f07ce459e7543f980"
        response = self.send_signed_webhook()
        assert response.status_code == 204

    def test_missing_signature(self) -> None:
        self.signature = ""
        response = self.send_signed_webhook()
        assert response.status_code == 400
        assert response.data["detail"]["message"] == "Missing webhook signature"

    def test_invalid_signature(self) -> None:
        self.signature = "sha256=definitely-invalid"
        response = self.send_signed_webhook()
        assert response.status_code == 400
        assert response.data["detail"]["message"] == "Webhook signature is invalid"

    def test_invalid_method(self) -> None:
        self.signature = "sha1=b842d7b7d535c446133bcf18cf085fb9472175c7"
        response = self.send_signed_webhook()
        assert response.status_code == 400
        assert response.data["detail"]["message"] == "Signature method is not supported"


class WebhookPendingSecretSignatureTest(WebhookSignatureTest):
    metadata = {"webhook_secret": "test_secret", "pending_webhook_secret": "pending_secret"}

    def test_accepts_pending_secret(self) -> None:
        self.signature = sign("pending_secret")
        assert self.send_signed_webhook().status_code == 204


class WebhookOnlyPendingSecretSignatureTest(WebhookBaseTest):
    method = "post"

    def setUp(self) -> None:
        super().setUp()

        with assume_test_silo_mode(SiloMode.CONTROL):
            self.pending_integration = self.create_provider_integration(
                provider="bitbucket",
                external_id="bitbucket_external_id",
                name="Hello world",
                metadata={"pending_webhook_secret": "pending_secret"},
            )
            self.pending_integration.add_organization(self.organization)

        self.create_repository(integration_id=self.pending_integration.id)

    def send_webhook_with_signature(self, signature: str | None) -> Response:
        headers = dict(HTTP_X_EVENT_KEY="repo:push", REMOTE_ADDR=BITBUCKET_IP)
        if signature is not None:
            headers["HTTP_X_HUB_SIGNATURE"] = signature
        return self.get_response(
            self.organization_id, raw_data=PUSH_EVENT_EXAMPLE, extra_headers=headers
        )

    @patch("sentry.integrations.bitbucket.webhook.logger")
    def test_accepts_pending_secret(self, mock_logger: MagicMock) -> None:
        assert self.send_webhook_with_signature(sign("pending_secret")).status_code == 204
        assert "integrations:bitbucket.webhook.no-secret" not in [
            call.args[0] for call in mock_logger.info.call_args_list
        ]

    @patch("sentry.integrations.bitbucket.webhook.logger")
    def test_accepts_other_secret_unverified(self, mock_logger: MagicMock) -> None:
        assert self.send_webhook_with_signature(sign("other_secret")).status_code == 204
        mock_logger.info.assert_any_call(
            "integrations:bitbucket.webhook.no-secret",
            extra={
                "organization_id": self.organization_id,
                "integration_id": self.pending_integration.id,
                "has_pending_secret": True,
                "signed": True,
            },
        )

    @patch("sentry.integrations.bitbucket.webhook.logger")
    def test_accepts_unsigned_delivery(self, mock_logger: MagicMock) -> None:
        assert self.send_webhook_with_signature(None).status_code == 204
        mock_logger.info.assert_any_call(
            "integrations:bitbucket.webhook.no-secret",
            extra={
                "organization_id": self.organization_id,
                "integration_id": self.pending_integration.id,
                "has_pending_secret": True,
                "signed": False,
            },
        )
