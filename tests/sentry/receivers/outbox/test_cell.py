import json  # noqa: S003 - urllib3 raises stdlib JSONDecodeError, not simplejson's
from typing import Any
from unittest.mock import Mock, patch

import meteorjson as orjson
import pytest
from cryptography.fernet import Fernet
from django.test import override_settings
from urllib3.exceptions import TimeoutError
from urllib3.response import HTTPResponse

from sentry.constants import ObjectStatus
from sentry.hybridcloud.models.outbox import CellOutbox, OutboxFlushError
from sentry.hybridcloud.outbox.category import OutboxCategory, OutboxScope
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.receivers.outbox.cell import backfill_scm_integration_config, handle_seer_run_create
from sentry.seer.agent.conversation_runs import ConversationCreate, reserve_conversation_run
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    decode_viewer_context,
    get_viewer_context,
    viewer_context_scope,
)

TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")


class BackfillScmIntegrationConfigReceiverTest(TestCase):
    def _create_oi(
        self,
        provider: str,
        external_id: str,
        config: dict[str, Any] | None = None,
        status: int = ObjectStatus.ACTIVE,
    ) -> OrganizationIntegration:
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = Integration.objects.create(
                provider=provider,
                external_id=external_id,
                name=f"{provider}-{external_id}",
            )
            return OrganizationIntegration.objects.create(
                organization_id=self.organization.id,
                integration_id=integration.id,
                status=status,
                config=config or {},
            )

    def _read_config(self, oi: OrganizationIntegration) -> dict[str, Any]:
        with assume_test_silo_mode(SiloMode.CONTROL):
            return OrganizationIntegration.objects.get(id=oi.id).config

    def test_backfills_github_keys(self) -> None:
        oi = self._create_oi(provider="github", external_id="gh")

        backfill_scm_integration_config(
            shard_identifier=self.organization.id,
            payload={"keys": ["sentry:github_pr_bot", "sentry:github_nudge_invite"]},
        )

        assert self._read_config(oi) == {"pr_comments": True, "nudge_invite": True}

    def test_backfills_gitlab_key(self) -> None:
        oi = self._create_oi(provider="gitlab", external_id="gl")

        backfill_scm_integration_config(
            shard_identifier=self.organization.id,
            payload={"keys": ["sentry:gitlab_pr_bot"]},
        )

        assert self._read_config(oi) == {"pr_comments": True}

    def test_preserves_existing_config_keys(self) -> None:
        oi = self._create_oi(
            provider="github",
            external_id="gh",
            config={"pr_comments": False, "other": "kept"},
        )

        backfill_scm_integration_config(
            shard_identifier=self.organization.id,
            payload={"keys": ["sentry:github_pr_bot", "sentry:github_nudge_invite"]},
        )

        config = self._read_config(oi)
        assert config["pr_comments"] is False
        assert config["nudge_invite"] is True
        assert config["other"] == "kept"

    def test_skips_provider_with_no_matching_keys(self) -> None:
        gl = self._create_oi(provider="gitlab", external_id="gl")

        backfill_scm_integration_config(
            shard_identifier=self.organization.id,
            payload={"keys": ["sentry:github_pr_bot"]},
        )

        assert self._read_config(gl) == {}

    def test_skips_disabled_oi(self) -> None:
        oi = self._create_oi(provider="github", external_id="gh", status=ObjectStatus.DISABLED)

        backfill_scm_integration_config(
            shard_identifier=self.organization.id,
            payload={"keys": ["sentry:github_pr_bot"]},
        )

        assert self._read_config(oi) == {}

    def test_updates_multiple_active_ois_of_same_provider(self) -> None:
        gh1 = self._create_oi(provider="github", external_id="gh-1")
        gh2 = self._create_oi(provider="github", external_id="gh-2")

        backfill_scm_integration_config(
            shard_identifier=self.organization.id,
            payload={"keys": ["sentry:github_pr_bot"]},
        )

        assert self._read_config(gh1) == {"pr_comments": True}
        assert self._read_config(gh2) == {"pr_comments": True}

    def test_empty_payload_is_noop(self) -> None:
        oi = self._create_oi(provider="github", external_id="gh")

        backfill_scm_integration_config(shard_identifier=self.organization.id, payload={})

        assert self._read_config(oi) == {}

    def test_no_active_oi_for_provider_is_noop(self) -> None:
        # No OI created for the org.
        backfill_scm_integration_config(
            shard_identifier=self.organization.id,
            payload={"keys": ["sentry:github_pr_bot"]},
        )


@cell_silo_test
@override_settings(
    SEER_AUTOFIX_URL="http://seer", SEER_API_SHARED_SECRET="viewer-context-test-secret"
)
class HandleSeerConversationCreateTest(TestCase):
    def enqueue(
        self, agent: str = "chat", *, actor: Actor | None = None, key: str = "client-key"
    ) -> tuple[SeerRun, CellOutbox]:
        viewer = ViewerContext(
            actor=actor or Actor(type=ActorType.USER, actor_id=self.user.id),
            organization_id=self.organization.id,
            project_id=self.project.id,
        )
        request = ConversationCreate(
            agent=agent,
            body={"message": {"content": []}, "sentryRunId": "fake", "sentry_run_id": "fake"},
            query={},
            idempotency_key=key,
            viewer_context=viewer.serialize(),
        )
        run = reserve_conversation_run(request, flush=False)
        outbox = CellOutbox.objects.get(
            category=OutboxCategory.SEER_CONVERSATION_CREATE, object_identifier=run.id
        )
        assert outbox.shard_scope == OutboxScope.SEER_SCOPE
        assert outbox.shard_identifier == run.id
        return run, outbox

    @patch("sentry.seer.signed_seer_api.seer_autofix_default_connection_pool.urlopen")
    def test_signed_create_restores_viewer(self, urlopen: Mock) -> None:
        for agent, actor, ambient in (
            ("chat", Actor(type=ActorType.USER, actor_id=self.user.id), None),
            (
                "assisted_query",
                Actor(type=ActorType.AGENT, actor_id=7, delegated_user_id=self.user.id),
                ViewerContext(actor=Actor(type=ActorType.SYSTEM), organization_id=42),
            ),
        ):
            run, outbox = self.enqueue(agent, actor=actor)
            urlopen.return_value = HTTPResponse(
                orjson.dumps({"conversation": {"id": f"conv_{agent}"}}), status=201
            )
            with viewer_context_scope(ambient):
                outbox.drain_shard()
                assert get_viewer_context() == ambient

            assert urlopen.call_args.args == ("POST", f"/v1/agents/{agent}/conversations/")
            headers = urlopen.call_args.kwargs["headers"]
            assert headers["Idempotency-Key"] == "client-key"
            viewer = decode_viewer_context(headers["X-Viewer-Context"])
            assert viewer.actor == actor
            assert viewer.organization_id == self.organization.id
            assert viewer.project_id == self.project.id
            assert orjson.loads(urlopen.call_args.kwargs["body"]) == {
                "message": {"content": []},
                "sentry_run_id": str(run.uuid),
            }
            run.refresh_from_db()
            assert run.mirror_status == SeerRunMirrorStatus.LIVE
            assert run.conversation_id == f"conv_{agent}"
            assert run.seer_run_state_id is None
            assert not CellOutbox.objects.filter(id=outbox.id).exists()

    @patch("sentry.seer.signed_seer_api.make_agent_conversations_request")
    def test_missing_creator_cannot_fall_back_to_worker(self, send: Mock) -> None:
        run, outbox = self.enqueue()
        run.update(user_id=None)
        outbox.drain_shard()
        send.assert_not_called()
        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert not CellOutbox.objects.filter(id=outbox.id).exists()

    @patch("sentry.seer.signed_seer_api.make_agent_conversations_request")
    def test_permanent_failure_acknowledges_delivery(self, send: Mock) -> None:
        self.create_seer_run(conversation_id="claimed")
        for status, data in (
            (402, {"detail": "Denied"}),
            (422, {"detail": "Invalid"}),
            (201, {"conversation": {"id": "bad/id"}}),
            (201, {"conversation": {"id": "claimed"}}),
        ):
            run, outbox = self.enqueue()
            send.return_value = HTTPResponse(orjson.dumps(data), status=status)
            outbox.drain_shard()
            run.refresh_from_db()
            assert run.conversation_id is None
            assert run.mirror_status == SeerRunMirrorStatus.FAILED
            assert not CellOutbox.objects.filter(id=outbox.id).exists()

    @patch("sentry.seer.signed_seer_api.make_agent_conversations_request")
    def test_transient_errors_preserve_delivery(self, send: Mock) -> None:
        run, outbox = self.enqueue()
        send.side_effect = [
            HTTPResponse(b"{}", status=429),
            HTTPResponse(b"{}", status=503),
            TimeoutError(),
            HTTPResponse(b'{"conversation":{"id":"conv_ok"}}', status=201),
        ]
        for _ in range(3):
            with pytest.raises(OutboxFlushError):
                outbox.drain_shard()
            run.refresh_from_db()
            assert run.mirror_status == SeerRunMirrorStatus.PENDING
            assert CellOutbox.objects.filter(id=outbox.id).exists()
        outbox.drain_shard()
        run.refresh_from_db()
        assert run.conversation_id == "conv_ok"
        assert not CellOutbox.objects.filter(id=outbox.id).exists()

    @patch("sentry.seer.signed_seer_api.make_agent_conversations_request")
    def test_stale_deliveries_do_not_start_a_conversation(self, send: Mock) -> None:
        live, live_outbox = self.enqueue()
        live.update(mirror_status=SeerRunMirrorStatus.LIVE, conversation_id="conv_existing")
        deleted, deleted_outbox = self.enqueue(key="deleted")
        deleted.delete()
        live_outbox.drain_shard()
        deleted_outbox.drain_shard()
        send.assert_not_called()
        live.refresh_from_db()
        assert live.conversation_id == "conv_existing"
        assert not CellOutbox.objects.filter(
            category=OutboxCategory.SEER_CONVERSATION_CREATE
        ).exists()


class HandleSeerRunCreateTest(TestCase):
    def _make_payload(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "body": body or {"some": "data"},
            "viewer_context": {"organization_id": self.organization.id},
        }

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_happy_path_explorer(self, mock_request: Mock) -> None:
        observed_contexts: list[ViewerContext | None] = []

        def make_request(*args: Any, **kwargs: Any) -> Mock:
            observed_contexts.append(get_viewer_context())
            return Mock(status=200, json=Mock(return_value={"run_id": 99}))

        mock_request.side_effect = make_request
        run = self.create_seer_run(type=SeerRunType.EXPLORER)

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.seer_run_state_id == 99
        assert run.mirror_status == SeerRunMirrorStatus.LIVE
        assert observed_contexts == [
            ViewerContext(actor=Actor(type=ActorType.SYSTEM), organization_id=run.organization_id)
        ]

    @override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY)
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_explorer_serializes_monitoring_providers_as_dicts(self, mock_request: Mock) -> None:
        mock_request.return_value = Mock(status=200, json=Mock(return_value={"run_id": 1}))
        self._create_datadog_integration()
        run = self.create_seer_run(type=SeerRunType.EXPLORER)

        with self.feature("organizations:seer-infra-telemetry"):
            handle_seer_run_create(
                object_identifier=run.id,
                payload=self._make_payload(),
                shard_identifier=run.id,
            )

        body = mock_request.call_args.args[0]
        providers = body["monitoring_providers"]
        assert providers, "expected an org monitoring connection in the body"
        assert all(isinstance(provider, dict) for provider in providers)
        assert providers[0]["provider_key"] == "datadog"

    @override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY)
    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_feature_run_sends_org_monitoring_providers(self, mock_request: Mock) -> None:
        mock_request.return_value = Mock(status=200, json=Mock(return_value={"run_id": 1}))
        self._create_datadog_integration()
        run = self.create_seer_run(type=SeerRunType.FEATURE_RUN)

        with self.feature("organizations:seer-infra-telemetry"):
            handle_seer_run_create(
                object_identifier=run.id,
                payload=self._make_payload(
                    {"feature_id": "autofix", "payload": {}, "referrer": "autofix"}
                ),
                shard_identifier=run.id,
            )

        providers = mock_request.call_args.args[0]["monitoring_providers"]
        assert [provider["provider_key"] for provider in providers] == ["datadog"]

    def _create_datadog_integration(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = Integration.objects.create(
                provider="datadog",
                external_id="dd-org-uuid",
                name="Datadog",
                metadata={
                    "api_key": "org-api-key",
                    "app_key": "org-app-key",
                    "site": "datadoghq.com",
                },
            )
            org_integration = integration.add_organization(self.organization.id)
            assert org_integration is not None

    @override_settings(SEER_API_SHARED_SECRET="viewer-context-test-secret")
    @patch("sentry.seer.signed_seer_api.seer_autofix_default_connection_pool.urlopen")
    def test_happy_path_assisted_query(self, mock_urlopen: Mock) -> None:
        mock_urlopen.return_value = HTTPResponse(orjson.dumps({"run_id": 7}), status=200)
        run = self.create_seer_run(type=SeerRunType.ASSISTED_QUERY)

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.seer_run_state_id == 7
        assert run.mirror_status == SeerRunMirrorStatus.LIVE

        viewer_context = decode_viewer_context(
            mock_urlopen.call_args.kwargs["headers"]["X-Viewer-Context"],
            key="viewer-context-test-secret",
        )
        assert isinstance(viewer_context, ViewerContext)
        assert viewer_context.organization_id == run.organization_id
        assert viewer_context.actor.actor_id is None
        assert viewer_context.actor.type == ActorType.SYSTEM

    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_happy_path_feature_run(self, mock_request: Mock) -> None:
        observed_contexts: list[ViewerContext | None] = []

        def make_request(*args: Any, **kwargs: Any) -> Mock:
            observed_contexts.append(get_viewer_context())
            return Mock(status=200, json=Mock(return_value={"run_id": 55}))

        mock_request.side_effect = make_request
        run = self.create_seer_run(type=SeerRunType.FEATURE_RUN)

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(
                {"feature_id": "night_shift", "payload": {}, "referrer": "night_shift"}
            ),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.seer_run_state_id == 55
        assert run.mirror_status == SeerRunMirrorStatus.LIVE

        # The handler stamps the SeerRun uuid as both ref and idempotency key.
        sent_body = mock_request.call_args.args[0]
        assert sent_body["feature_id"] == "night_shift"
        assert sent_body["ref"] == str(run.uuid)
        assert sent_body["external_idempotency_key"] == str(run.uuid)
        assert sent_body["referrer"] == "night_shift"
        assert "monitoring_providers" not in sent_body
        assert observed_contexts == [
            ViewerContext(actor=Actor(type=ActorType.SYSTEM), organization_id=run.organization_id)
        ]

    @patch("sentry.receivers.outbox.cell.make_feature_run_request")
    def test_feature_run_referrer_absent_when_body_carries_none(self, mock_request: Mock) -> None:
        """The handler invents no referrer. A body without one — an outbox row
        enqueued before callers started sending it — dispatches without the field."""
        mock_request.return_value = Mock(status=200, json=Mock(return_value={"run_id": 56}))
        run = self.create_seer_run(type=SeerRunType.FEATURE_RUN, referrer="smart_assignment")

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload({"feature_id": "smart_assignment", "payload": {}}),
            shard_identifier=run.id,
        )

        assert "referrer" not in mock_request.call_args.args[0]

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_idempotent_retry_already_set(self, mock_request: Mock) -> None:
        run = self.create_seer_run(seer_run_state_id=123)

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        mock_request.assert_not_called()
        run.refresh_from_db()
        assert run.seer_run_state_id == 123

    def test_missing_run_returns_early(self) -> None:
        handle_seer_run_create(
            object_identifier=999999,
            payload=self._make_payload(),
            shard_identifier=999999,
        )

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_4xx_marks_failed(self, mock_request: Mock) -> None:
        mock_request.return_value = Mock(status=400)
        run = self.create_seer_run()

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert run.seer_run_state_id is None

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_5xx_raises_for_retry(self, mock_request: Mock) -> None:
        mock_request.return_value = Mock(status=502)
        run = self.create_seer_run()

        with pytest.raises(RuntimeError, match="transient error"):
            handle_seer_run_create(
                object_identifier=run.id,
                payload=self._make_payload(),
                shard_identifier=run.id,
            )

        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.PENDING

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_2xx_with_malformed_json_marks_failed(self, mock_request: Mock) -> None:
        response = Mock(status=200)
        response.json.side_effect = json.JSONDecodeError("Expecting value", "", 0)
        mock_request.return_value = response
        run = self.create_seer_run()

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert run.seer_run_state_id is None

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_invalid_payload_marks_failed_without_dispatch(self, mock_request: Mock) -> None:
        run = self.create_seer_run()

        handle_seer_run_create(
            object_identifier=run.id,
            payload={"viewer_context": {}},  # missing "body"
            shard_identifier=run.id,
        )

        mock_request.assert_not_called()
        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert run.seer_run_state_id is None

    def test_pr_review_marks_failed_instead_of_raising(self) -> None:
        run = self.create_seer_run(type=SeerRunType.PR_REVIEW)

        # Must not raise — raising stalls the outbox shard indefinitely.
        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert run.seer_run_state_id is None

    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_2xx_without_run_id_marks_failed(self, mock_request: Mock) -> None:
        mock_request.return_value = Mock(status=200, json=Mock(return_value={}))
        run = self.create_seer_run()

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert run.seer_run_state_id is None

    @patch("sentry.receivers.outbox.cell._trigger_explorer_indexes_if_needed")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_explorer_calls_index_trigger_with_response_flags(
        self, mock_request: Mock, mock_trigger: Mock
    ) -> None:
        mock_request.return_value = Mock(
            status=200,
            json=Mock(
                return_value={
                    "run_id": 99,
                    "has_explorer_index": False,
                    "has_org_project_context": False,
                }
            ),
        )
        run = self.create_seer_run(type=SeerRunType.EXPLORER)

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.seer_run_state_id == 99
        assert run.mirror_status == SeerRunMirrorStatus.LIVE
        mock_trigger.assert_called_once_with(run.organization_id, False, False)

    @patch("sentry.receivers.outbox.cell._trigger_explorer_indexes_if_needed")
    @patch("sentry.receivers.outbox.cell.make_agent_chat_request")
    def test_explorer_index_trigger_exception_does_not_fail_run(
        self, mock_request: Mock, mock_trigger: Mock
    ) -> None:
        mock_request.return_value = Mock(status=200, json=Mock(return_value={"run_id": 99}))
        mock_trigger.side_effect = RuntimeError("boom")
        run = self.create_seer_run(type=SeerRunType.EXPLORER)

        handle_seer_run_create(
            object_identifier=run.id,
            payload=self._make_payload(),
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.seer_run_state_id == 99
        assert run.mirror_status == SeerRunMirrorStatus.LIVE
