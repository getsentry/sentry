from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from unittest.mock import MagicMock, patch

from django.test import override_settings
from django.urls import reverse

from sentry.silo.util import WEBHOOK_DELIVERY_SIGNATURE_HEADER, encode_webhook_delivery_signature
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import cell_silo_test
from sentry.utils import json, jwt

WORKSPACE_UUID = "{11111111-2222-3333-4444-555555555555}"
REPOSITORY_UUID = "{66666666-7777-8888-9999-000000000000}"
INSTALLATION_ID = "ari:cloud:ecosystem::installation/test"

BEFORE = "a" * 40
AFTER = "b" * 40

# The shape Forge sends for `avi:bitbucket:push:repository`, which leaves the braces off.
PUSH_EVENT: dict[str, Any] = {
    "eventType": "avi:bitbucket:push:repository",
    "workspace": {"uuid": WORKSPACE_UUID.strip("{}")},
    "repository": {"uuid": REPOSITORY_UUID.strip("{}"), "slug": "test-repo"},
    "push": {
        "ref": "main",
        "mainbranch": True,
        "before": BEFORE,
        "after": AFTER,
        "created": False,
        "closed": False,
        "forced": False,
        "truncated": False,
        "commits": [
            {
                "hash": AFTER,
                "message": {"value": "Fix things", "truncated": False},
                "date": "2026-12-10T12:00:00.000000Z",
                "author": {"user": {"type": "user", "accountId": "account-id"}},
            }
        ],
    },
}
# An annotated tag push carries no commits.
TAG_PUSH_EVENT = {
    **PUSH_EVENT,
    "push": {"ref": "v1.0", "after": AFTER, "created": True, "closed": False, "forced": False},
}


@cell_silo_test
@override_settings(SENTRY_SUBNET_SECRET="secret")
@patch("sentry.integrations.bitbucket.forge.push_endpoint.store_forge_push_commits")
@patch("sentry.integrations.bitbucket.forge.push_endpoint._record")
class BitbucketForgePushEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.url = reverse("sentry-extensions-bitbucket-forge-push")
        self.integration, _ = self.create_provider_integration_for(
            organization=self.organization,
            user=self.user,
            provider="bitbucket",
            external_id=WORKSPACE_UUID,
            metadata={"forge": {"installation_id": INSTALLATION_ID}},
        )
        # Expired by the time it's delivered, which is fine: control already verified it.
        self.set_token()

    def set_token(
        self, installation_id: str = INSTALLATION_ID, workspace_uuid: str = WORKSPACE_UUID
    ) -> None:
        installation = {"contexts": [{"workspaceId": workspace_uuid.strip("{}")}]}
        app = {"installationId": installation_id, "installation": installation}
        token = jwt.encode({"app": app, "exp": 1}, "unused")
        self.authorization = f"Bearer {token}"

    def deliver(self, event: Mapping[str, Any], signed: bool = True) -> int:
        body = json.dumps(event).encode()
        headers = {"Authorization": self.authorization}
        if signed:
            signature = encode_webhook_delivery_signature(self.url, self.authorization, body)
            assert signature
            headers[WEBHOOK_DELIVERY_SIGNATURE_HEADER] = signature
        response = self.client.post(
            self.url, data=body, content_type="application/json", headers=headers
        )
        return response.status_code

    def outcome(self, mock_record: MagicMock) -> str:
        return mock_record.call_args.args[0]

    def test_rejects_unsigned_delivery(self, mock_record: MagicMock, mock_task: MagicMock) -> None:
        assert self.deliver(PUSH_EVENT, signed=False) == 401
        mock_record.assert_not_called()

    def test_queues_push_to_linked_repository(
        self, mock_record: MagicMock, mock_task: MagicMock
    ) -> None:
        repo = self.create_repo(
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
            external_id=REPOSITORY_UUID,
        )

        assert self.deliver(PUSH_EVENT) == 202
        assert self.outcome(mock_record) == "queued"
        mock_task.delay.assert_called_once_with(
            integration_id=self.integration.id,
            repository_ids=[repo.id],
            workspace_uuid=WORKSPACE_UUID,
            repository_uuid=REPOSITORY_UUID,
            after=AFTER,
            before=BEFORE,
            commit_hashes=[AFTER],
            truncated=False,
        )

    def test_caps_large_pushes_and_marks_them_truncated(
        self, mock_record: MagicMock, mock_task: MagicMock
    ) -> None:
        self.create_repo(
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
            external_id=REPOSITORY_UUID,
        )
        hashes = [f"{i:040x}" for i in range(101)]
        push = {**PUSH_EVENT["push"], "commits": [{"hash": h} for h in hashes]}

        assert self.deliver({**PUSH_EVENT, "push": push}) == 202
        kwargs = mock_task.delay.call_args.kwargs
        assert kwargs["commit_hashes"] == hashes[:100]
        assert kwargs["truncated"] is True

    def test_ignores_deleted_branch(self, mock_record: MagicMock, mock_task: MagicMock) -> None:
        self.create_repo(
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
            external_id=REPOSITORY_UUID,
        )
        push = {**PUSH_EVENT["push"], "after": None, "closed": True, "commits": []}

        assert self.deliver({**PUSH_EVENT, "push": push}) == 202
        assert self.outcome(mock_record) == "no_commits"
        mock_task.delay.assert_not_called()

    def test_ignores_push_without_commits(
        self, mock_record: MagicMock, mock_task: MagicMock
    ) -> None:
        self.create_repo(
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
            external_id=REPOSITORY_UUID,
        )

        assert self.deliver(TAG_PUSH_EVENT) == 202
        assert self.outcome(mock_record) == "no_commits"
        mock_task.delay.assert_not_called()

    def test_drops_push_to_unlinked_repository(
        self, mock_record: MagicMock, mock_task: MagicMock
    ) -> None:
        assert self.deliver(PUSH_EVENT) == 202
        assert self.outcome(mock_record) == "unlinked_repository"

    def test_drops_push_from_another_installation(
        self, mock_record: MagicMock, mock_task: MagicMock
    ) -> None:
        self.create_repo(
            provider="integrations:bitbucket",
            integration_id=self.integration.id,
            external_id=REPOSITORY_UUID,
        )
        self.set_token(installation_id="other")

        assert self.deliver(PUSH_EVENT) == 202
        assert self.outcome(mock_record) == "unknown_installation"

    def test_drops_malformed_push(self, mock_record: MagicMock, mock_task: MagicMock) -> None:
        assert self.deliver({**PUSH_EVENT, "repository": {}}) == 202
        assert self.outcome(mock_record) == "invalid_payload"

        bad_hash = {**PUSH_EVENT["push"], "after": "../../hooks"}
        assert self.deliver({**PUSH_EVENT, "push": bad_hash}) == 202
        assert self.outcome(mock_record) == "invalid_payload"

        self.set_token(workspace_uuid="not-a-uuid")
        assert self.deliver(PUSH_EVENT) == 202
        assert self.outcome(mock_record) == "invalid_payload"
        mock_task.delay.assert_not_called()

    def test_ignores_the_workspace_in_the_body(
        self, mock_record: MagicMock, mock_task: MagicMock
    ) -> None:
        self.set_token(workspace_uuid="{99999999-2222-3333-4444-555555555555}")

        assert self.deliver(PUSH_EVENT) == 202
        assert self.outcome(mock_record) == "unknown_installation"
