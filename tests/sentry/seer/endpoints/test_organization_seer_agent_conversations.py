import threading
from contextvars import Context
from unittest.mock import MagicMock, patch
from uuid import uuid4

import meteorjson as orjson
import pytest
from django.db import DatabaseError, connections, router, transaction
from django.test import override_settings
from urllib3 import HTTPResponse
from urllib3.exceptions import TimeoutError

from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.seer.agent import agent_registry, conversation_runs
from sentry.seer.agent.conversation_runs import (
    ConversationCreate,
    create_conversation,
    finish_conversation_run,
    reserve_conversation_run,
)
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.testutils.cases import APITestCase, TransactionTestCase
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.silo import cell_silo_test
from sentry.utils.concurrent import ContextPropagatingThreadPoolExecutor
from sentry.viewer_context import (
    Actor,
    ActorType,
    ViewerContext,
    get_viewer_context,
    viewer_context_scope,
)

AGENT = "chat"
CONVERSATION_ID = "conv_abc123"
NO_CAPABILITIES = {"crossEvent": False, "transformationCapabilities": {"datasets": []}}
REQUEST_PATH = "sentry.seer.signed_seer_api.make_agent_conversations_request"
DETAILS_REQUEST_PATH = (
    "sentry.seer.endpoints.organization_seer_agent_conversations.make_agent_details_request"
)


def seer_response(data: object, status: int = 200) -> HTTPResponse:
    return HTTPResponse(body=orjson.dumps(data), status=status, preload_content=True)


@with_feature(["organizations:seer-explorer", "organizations:enable-harness-v2"])
@override_settings(SENTRY_SELF_HOSTED=False, SEER_AUTOFIX_URL="http://seer")
class OrganizationSeerAgentConversationsTestBase(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.login_as(user=self.user)

    def assert_viewer_context(self, mock_request: MagicMock) -> None:
        assert mock_request.call_args.kwargs["viewer_context"] == {
            "organization_id": self.organization.id,
            "user_id": self.user.id,
        }


class OrganizationSeerAgentDetailsEndpointTest(OrganizationSeerAgentConversationsTestBase):
    endpoint = "sentry-api-0-organization-seer-agent-details"

    @patch(DETAILS_REQUEST_PATH)
    def test_get(self, mock_request: MagicMock) -> None:
        details = {"name": AGENT, "billingFeature": "chat"}
        mock_request.return_value = seer_response(details)

        response = self.get_success_response(self.organization.slug, AGENT)

        assert response.data == details
        assert mock_request.call_args.args == (AGENT,)
        self.assert_viewer_context(mock_request)

    @patch(DETAILS_REQUEST_PATH)
    def test_unregistered_agent_is_not_forwarded(self, mock_request: MagicMock) -> None:
        self.get_error_response(self.organization.slug, "unregistered", status_code=404)
        mock_request.assert_not_called()

    @with_feature({"organizations:enable-harness-v2": False})
    @patch(DETAILS_REQUEST_PATH)
    def test_flag_off_is_not_found(self, mock_request: MagicMock) -> None:
        self.get_error_response(self.organization.slug, AGENT, status_code=404)
        assert not mock_request.called

    @with_feature({"organizations:seer-explorer": False})
    @patch(DETAILS_REQUEST_PATH)
    def test_no_seer_agent_access_is_forbidden(self, mock_request: MagicMock) -> None:
        self.get_error_response(self.organization.slug, AGENT, status_code=403)
        assert not mock_request.called

    @patch(DETAILS_REQUEST_PATH)
    def test_seer_unreachable_is_bad_gateway(self, mock_request: MagicMock) -> None:
        mock_request.side_effect = TimeoutError()

        self.get_error_response(self.organization.slug, AGENT, status_code=502)


class OrganizationSeerAgentConversationsEndpointTest(OrganizationSeerAgentConversationsTestBase):
    endpoint = "sentry-api-0-organization-seer-agent-conversations"

    @patch.dict(agent_registry.AGENT_ACCESS_RULES)
    @patch(REQUEST_PATH)
    def test_registration_defaults_to_base_access(self, mock_request: MagicMock) -> None:
        agent_registry.register_agent("example")
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        mock_request.return_value = seer_response({}, status=201)
        headers = {"HTTP_IDEMPOTENCY_KEY": "example-1"}
        self.get_success_response(
            self.organization.slug, "example", method="post", status_code=201, extra_headers=headers
        )
        assert mock_request.call_args.kwargs["body"] == {}
        self.organization.update_option("sentry:hide_ai_features", True)
        self.get_error_response(
            self.organization.slug, "example", method="post", status_code=403, extra_headers=headers
        )
        mock_request.assert_called_once()

    @patch(REQUEST_PATH)
    def test_chat_requires_open_membership(self, mock_request: MagicMock) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        self.get_error_response(self.organization.slug, AGENT, status_code=403)
        mock_request.assert_not_called()

    @patch(REQUEST_PATH)
    def test_list_forwards_query_params(self, mock_request: MagicMock) -> None:
        page = {
            "conversations": [],
            "pageInfo": {
                "startCursor": None,
                "endCursor": None,
                "hasPreviousPage": True,
                "hasNextPage": False,
            },
        }
        mock_request.return_value = seer_response(page)

        response = self.get_success_response(
            self.organization.slug,
            AGENT,
            qs_params={"mine": "true", "before": "c1", "limit": "5", "other": "x"},
        )

        assert response.data == page
        assert mock_request.call_args.args == ("GET", AGENT, None)
        assert mock_request.call_args.kwargs["query"] == {
            "mine": "true",
            "before": "c1",
            "limit": "5",
            "other": "x",
        }
        assert mock_request.call_args.kwargs["body"] is None
        self.assert_viewer_context(mock_request)

    @patch(REQUEST_PATH)
    def test_create_passes_run_uuid_separately_from_idempotency_key(
        self, mock_request: MagicMock
    ) -> None:
        created = {"conversation": {"id": CONVERSATION_ID}, "message": {"status": "queued"}}
        message = {"content": [{"type": "text", "text": "hello"}]}

        def accept(*args: object, **kwargs: object) -> HTTPResponse:
            pending = SeerRun.objects.get(organization=self.organization)
            assert pending.mirror_status == SeerRunMirrorStatus.PENDING
            assert pending.conversation_id is None
            assert pending.uuid.version == 4
            assert kwargs["body"] == {"message": message, "sentry_run_id": str(pending.uuid)}
            return seer_response(created, status=201)

        mock_request.side_effect = accept
        client_id = str(uuid4())

        response = self.get_success_response(
            self.organization.slug,
            AGENT,
            method="post",
            status_code=201,
            message=message,
            sentryRunId=client_id,
            sentry_run_id=client_id,
            extra_headers={"HTTP_IDEMPOTENCY_KEY": "key-1"},
        )

        run = SeerRun.objects.get(organization=self.organization)
        assert str(run.uuid) != client_id
        assert response.data == created
        mock_request.assert_called_once()
        assert not CellOutbox.objects.filter(
            category=OutboxCategory.SEER_CONVERSATION_CREATE
        ).exists()
        assert mock_request.call_args.args == ("POST", AGENT, None)
        assert mock_request.call_args.kwargs["body"]["sentry_run_id"] == str(run.uuid)
        assert mock_request.call_args.kwargs["idempotency_key"] == "key-1"

        assert run.conversation_id == CONVERSATION_ID
        assert run.seer_run_state_id is None
        assert run.type == SeerRunType.EXPLORER
        assert run.user_id == self.user.id
        assert run.mirror_status == SeerRunMirrorStatus.LIVE

    @patch(REQUEST_PATH)
    def test_create_retries_reuse_run_within_organization(self, mock_request: MagicMock) -> None:
        self.create_seer_run(
            organization=self.create_organization(), conversation_id=CONVERSATION_ID
        )
        mock_request.return_value = seer_response({"conversation": {"id": CONVERSATION_ID}}, 201)

        def create() -> SeerRun:
            self.get_success_response(
                self.organization.slug,
                AGENT,
                method="post",
                status_code=201,
                extra_headers={"HTTP_IDEMPOTENCY_KEY": "retry"},
            )
            return SeerRun.objects.get(organization=self.organization)

        original = create()
        replay = create()
        assert replay.uuid == original.uuid
        assert replay.last_triggered_at == original.last_triggered_at

    @patch(REQUEST_PATH)
    def test_mismatched_replay_cannot_change_the_link(self, mock_request: MagicMock) -> None:
        mock_request.side_effect = [
            seer_response({"conversation": {"id": CONVERSATION_ID}}, 201),
            seer_response({"conversation": {"id": "different"}}, 201),
        ]
        headers = {"HTTP_IDEMPOTENCY_KEY": "retry"}
        self.get_success_response(
            self.organization.slug, AGENT, method="post", status_code=201, extra_headers=headers
        )
        self.get_error_response(
            self.organization.slug, AGENT, method="post", status_code=503, extra_headers=headers
        )
        run = SeerRun.objects.get(organization=self.organization)
        assert run.conversation_id == CONVERSATION_ID

    @patch(REQUEST_PATH)
    def test_same_key_is_scoped_to_the_creator_and_agent(self, mock_request: MagicMock) -> None:
        def create(conversation_id: str, agent: str, **data: object) -> str:
            mock_request.return_value = seer_response(
                {"conversation": {"id": conversation_id}}, 201
            )
            self.get_success_response(
                self.organization.slug,
                agent,
                method="post",
                status_code=201,
                extra_headers={"HTTP_IDEMPOTENCY_KEY": "shared"},
                **data,
            )
            run = SeerRun.objects.get(
                organization=self.organization, conversation_id=conversation_id
            )
            assert mock_request.call_args.kwargs["body"]["sentry_run_id"] == str(run.uuid)
            return str(run.uuid)

        chat_id = create("conv_chat", AGENT)
        query_id = create(
            "conv_query", "assisted_query", parameters={"projectIds": [self.project.id]}
        )
        member = self.create_user()
        self.create_member(organization=self.organization, user=member)
        self.login_as(member)
        other_chat_id = create("conv_other_chat", AGENT)
        assert len({chat_id, query_id, other_chat_id}) == 3

    @patch(REQUEST_PATH)
    def test_retry_after_timeout_sends_the_original_run_uuid(self, mock_request: MagicMock) -> None:
        mock_request.side_effect = [
            TimeoutError(),
            seer_response({"conversation": {"id": CONVERSATION_ID}}, 201),
        ]
        headers = {"HTTP_IDEMPOTENCY_KEY": "retry"}
        self.get_error_response(
            self.organization.slug,
            AGENT,
            method="post",
            status_code=502,
            extra_headers=headers,
            qs_params={"unused": "do-not-store"},
        )
        pending = SeerRun.objects.get(organization=self.organization)
        assert pending.mirror_status == SeerRunMirrorStatus.PENDING
        assert pending.conversation_id is None
        delivery = CellOutbox.objects.get(
            category=OutboxCategory.SEER_CONVERSATION_CREATE, object_identifier=pending.id
        )
        assert b"do-not-store" not in orjson.dumps(delivery.payload)
        assert not mock_request.call_args.kwargs.get("query")
        self.get_success_response(
            self.organization.slug, AGENT, method="post", status_code=201, extra_headers=headers
        )

        run = SeerRun.objects.get(organization=self.organization)
        assert run.id == pending.id
        assert run.mirror_status == SeerRunMirrorStatus.LIVE
        assert run.conversation_id == CONVERSATION_ID
        first, retry = mock_request.call_args_list
        assert first.kwargs["body"]["sentry_run_id"] == str(run.uuid)
        assert retry.kwargs["body"]["sentry_run_id"] == str(run.uuid)

    @patch(REQUEST_PATH)
    def test_only_valid_create_responses_go_live(self, mock_request: MagicMock) -> None:
        for status, data in (
            (402, {"detail": "Denied", "denialReason": "not_enough_credits"}),
            (422, {"detail": "Invalid message"}),
            (409, {"conversation": {"id": CONVERSATION_ID}}),
            (201, {}),
            (201, {"conversation": {"id": 42}}),
            (201, {"conversation": {"id": "bad/id"}}),
            (201, {"conversation": {"id": "a" * 256}}),
        ):
            mock_request.return_value = seer_response(data, status)
            response = self.get_response(
                self.organization.slug,
                AGENT,
                method="post",
                conversation={"id": "from_client"},
                extra_headers={"HTTP_IDEMPOTENCY_KEY": "key-1"},
            )
            assert response.status_code == status
            assert response.data == data
            assert not CellOutbox.objects.filter(
                category=OutboxCategory.SEER_CONVERSATION_CREATE
            ).exists()
        run = SeerRun.objects.get(organization=self.organization)
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert run.conversation_id is None

    @patch(REQUEST_PATH)
    def test_invalid_success_body_is_terminal_but_upstream_error_is_retryable(
        self, mock_request: MagicMock
    ) -> None:
        unavailable = {"detail": "Try again"}
        mock_request.side_effect = [
            seer_response(unavailable, 503),
            HTTPResponse(body=b"invalid", status=201, preload_content=True),
        ]
        headers = {"HTTP_IDEMPOTENCY_KEY": "retry"}
        response = self.get_error_response(
            self.organization.slug, AGENT, method="post", status_code=503, extra_headers=headers
        )
        assert response.data == unavailable
        run = SeerRun.objects.get(organization=self.organization)
        assert run.mirror_status == SeerRunMirrorStatus.PENDING
        response = self.get_error_response(
            self.organization.slug, AGENT, method="post", status_code=502, extra_headers=headers
        )
        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        assert not CellOutbox.objects.filter(
            category=OutboxCategory.SEER_CONVERSATION_CREATE
        ).exists()

    @patch(REQUEST_PATH)
    def test_cannot_start_without_a_run(self, mock_request: MagicMock) -> None:
        with patch.object(SeerRun.objects, "get_or_create", side_effect=DatabaseError):
            self.get_error_response(
                self.organization.slug,
                AGENT,
                method="post",
                status_code=503,
                extra_headers={"HTTP_IDEMPOTENCY_KEY": "key-1"},
            )
        mock_request.assert_not_called()

    @patch(REQUEST_PATH)
    def test_mirror_failure_preserves_created_conversation(self, mock_request: MagicMock) -> None:
        created = {"conversation": {"id": CONVERSATION_ID}, "message": {"status": "queued"}}
        mock_request.return_value = seer_response(created, 201)

        with patch(
            "sentry.seer.agent.conversation_runs.finish_conversation_run",
            side_effect=DatabaseError,
        ) as mirror:
            response = self.get_success_response(
                self.organization.slug,
                AGENT,
                method="post",
                status_code=201,
                extra_headers={"HTTP_IDEMPOTENCY_KEY": "key-1"},
            )

        mirror.assert_called_once()
        assert response.data == created
        assert CellOutbox.objects.filter(category=OutboxCategory.SEER_CONVERSATION_CREATE).exists()
        assert conversation_runs._inline_result.get() is None

    @with_feature({"organizations:enable-harness-v2": False})
    @patch(REQUEST_PATH)
    def test_create_requires_harness_v2(self, mock_request: MagicMock) -> None:
        for agent in ("chat", "assisted_query"):
            self.get_error_response(
                self.organization.slug,
                agent,
                method="post",
                status_code=404,
                extra_headers={"HTTP_IDEMPOTENCY_KEY": "key-1"},
            )
        mock_request.assert_not_called()

    @patch(REQUEST_PATH)
    def test_create_requires_idempotency_key(self, mock_request: MagicMock) -> None:
        response = self.get_error_response(
            self.organization.slug, AGENT, method="post", status_code=400, message={}
        )

        assert response.data == {"detail": "The Idempotency-Key header is required."}
        assert not mock_request.called
        assert not SeerRun.objects.filter(organization=self.organization).exists()
        assert not CellOutbox.objects.filter(
            category=OutboxCategory.SEER_CONVERSATION_CREATE
        ).exists()

    @patch(REQUEST_PATH)
    def test_unregistered_agent_is_not_forwarded(self, mock_request: MagicMock) -> None:
        self.get_error_response(self.organization.slug, "unregistered", status_code=404)
        mock_request.assert_not_called()

    @with_feature({"organizations:enable-harness-v2": False})
    @patch(REQUEST_PATH)
    def test_flag_off_is_not_found(self, mock_request: MagicMock) -> None:
        self.get_error_response(self.organization.slug, AGENT, status_code=404)
        assert not mock_request.called

    @with_feature({"organizations:seer-explorer": False})
    @patch(REQUEST_PATH)
    def test_no_seer_agent_access_is_forbidden(self, mock_request: MagicMock) -> None:
        self.get_error_response(self.organization.slug, AGENT, status_code=403)
        assert not mock_request.called

    @patch(REQUEST_PATH)
    def test_seer_client_error_passes_through(self, mock_request: MagicMock) -> None:
        mock_request.return_value = seer_response({"detail": "Unknown cursor"}, status=422)

        response = self.get_error_response(
            self.organization.slug, AGENT, status_code=422, qs_params={"after": "bad"}
        )

        assert response.data == {"detail": "Unknown cursor"}

    @patch(REQUEST_PATH)
    def test_seer_out_of_credits_passes_through(self, mock_request: MagicMock) -> None:
        body = {"detail": "Out of credits", "code": "seer_out_of_credits"}
        mock_request.return_value = seer_response(body, status=402)

        response = self.get_error_response(self.organization.slug, AGENT, status_code=402)

        assert response.data == body

    @patch(REQUEST_PATH)
    def test_seer_server_error_passes_through(self, mock_request: MagicMock) -> None:
        body = {"code": "unavailable", "detail": "Try again"}
        mock_request.return_value = seer_response(body, status=503)

        response = self.get_error_response(self.organization.slug, AGENT, status_code=503)

        assert response.data == body

    @patch(REQUEST_PATH)
    def test_seer_non_json_error_keeps_status(self, mock_request: MagicMock) -> None:
        mock_request.return_value = HTTPResponse(body=b"<html>", status=500, preload_content=True)

        response = self.get_error_response(self.organization.slug, AGENT, status_code=500)

        assert response.data == {"detail": "Seer returned an error."}

    @patch(REQUEST_PATH)
    def test_seer_non_json_success_is_bad_gateway(self, mock_request: MagicMock) -> None:
        mock_request.return_value = HTTPResponse(body=b"<html>", status=200, preload_content=True)

        response = self.get_error_response(self.organization.slug, AGENT, status_code=502)

        assert response.data == {"detail": "Seer is unavailable."}

    @patch(REQUEST_PATH)
    def test_seer_unreachable_is_bad_gateway(self, mock_request: MagicMock) -> None:
        mock_request.side_effect = TimeoutError()

        self.get_error_response(self.organization.slug, AGENT, status_code=502)


@cell_silo_test
@override_settings(SEER_AUTOFIX_URL="http://seer")
class ConcurrentConversationCreateTest(TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.viewer = ViewerContext(
            actor=Actor(type=ActorType.USER, actor_id=self.user.id),
            organization_id=self.organization.id,
        )
        self.create = ConversationCreate(
            agent=AGENT,
            body={"message": {"content": [{"type": "text", "text": "first"}]}},
            viewer_context=self.viewer.serialize(),
            idempotency_key="client-retry-key",
        )
        self.deliveries = CellOutbox.objects.filter(
            category=OutboxCategory.SEER_CONVERSATION_CREATE
        )
        self.receipts: dict[
            tuple[int | None, str, ActorType, int | None, str], dict[str, object]
        ] = {}

    def accept_create(
        self,
        method: str,
        agent: str,
        conversation_id: str | None,
        *,
        body: dict[str, object],
        idempotency_key: str,
        **kwargs: object,
    ) -> HTTPResponse:
        # Match Seer's unique create constraint and replay the original first receipt.
        viewer = get_viewer_context()
        assert viewer is not None
        assert method == "POST" and conversation_id is None
        receipt = self.receipts.setdefault(
            (
                viewer.organization_id,
                agent,
                viewer.actor.type,
                viewer.actor.actor_id,
                idempotency_key,
            ),
            {
                "conversation": {"id": f"conv_{uuid4().hex}"},
                "message": {"id": str(uuid4()), "status": "queued", "input": body["message"]},
            },
        )
        return seer_response(receipt, 201)

    def recover(self, send: MagicMock) -> None:
        pending = SeerRun.objects.get(organization=self.organization)
        assert pending.mirror_status == SeerRunMirrorStatus.PENDING
        delivery = self.deliveries.get(object_identifier=pending.id)
        with viewer_context_scope(None):
            delivery.drain_shard(flush_all=True)
        live = SeerRun.objects.get(organization=self.organization)
        assert live.uuid == pending.uuid
        assert live.mirror_status == SeerRunMirrorStatus.LIVE
        assert len(self.receipts) == 1
        receipt = self.receipts[
            (self.organization.id, AGENT, ActorType.USER, self.user.id, "retry")
        ]
        assert receipt["conversation"] == {"id": live.conversation_id}
        assert send.call_args.kwargs["body"]["sentry_run_id"] == str(live.uuid)
        assert not self.deliveries.exists()

    def start(self, key: str) -> conversation_runs.ConversationResponse:
        with viewer_context_scope(self.viewer):
            return create_conversation(
                organization=self.organization,
                user_id=self.user.id,
                agent=AGENT,
                body=self.create.body,
                idempotency_key=key,
            )

    @patch(REQUEST_PATH)
    def test_concurrent_responses_are_isolated(self, send: MagicMock) -> None:
        both_posted = threading.Barrier(2, timeout=10)

        def accept(*args: object, **kwargs: str) -> HTTPResponse:
            both_posted.wait()
            return seer_response({"conversation": {"id": kwargs["idempotency_key"]}}, 201)

        def start(key: str) -> str | None:
            try:
                response = self.start(key)
                assert conversation_runs._inline_result.get() is None
                return response.conversation_id
            finally:
                connections.close_all()

        send.side_effect = accept
        with ContextPropagatingThreadPoolExecutor(max_workers=2) as pool:
            first, second = [pool.submit(start, key) for key in ("conv_a", "conv_b")]
            assert first.result() == "conv_a"
            assert second.result() == "conv_b"
        assert send.call_count == 2

    @patch(REQUEST_PATH)
    def test_worker_recovers_after_commit_before_dispatch(self, send: MagicMock) -> None:
        send.side_effect = self.accept_create
        with patch.object(CellOutbox, "_drain_shard_with_metrics"):
            response = self.start("retry")
        assert response.status == 503
        assert self.deliveries.count() == 1
        assert conversation_runs._inline_result.get() is None
        send.assert_not_called()
        self.recover(send)
        send.assert_called_once()

    @patch(REQUEST_PATH)
    def test_worker_recovers_after_acceptance_before_link(self, send: MagicMock) -> None:
        send.side_effect = self.accept_create
        with patch.object(conversation_runs, "finish_conversation_run", side_effect=DatabaseError):
            response = self.start("retry")
        assert response.status == 201
        send.assert_called_once()
        self.recover(send)
        assert send.call_count == 2
        assert send.call_args_list[0] == send.call_args_list[1]
        assert response.data == next(iter(self.receipts.values()))

    @patch(REQUEST_PATH)
    def test_worker_wins_before_inline_drain(self, send: MagicMock) -> None:
        def worker(outbox: CellOutbox) -> None:
            Context().run(outbox.drain_shard, flush_all=True)

        send.side_effect = self.accept_create
        with patch.object(CellOutbox, "_drain_shard_with_metrics", worker):
            response = self.start("retry")
        assert response.status == 201
        assert len(self.receipts) == 1
        assert response.data == next(iter(self.receipts.values()))
        assert send.call_count == 2
        assert send.call_args_list[0] == send.call_args_list[1]
        assert not self.deliveries.exists()

    @patch(REQUEST_PATH)
    def test_enqueues_only_on_commit(self, send: MagicMock) -> None:
        send.return_value = seer_response({"conversation": {"id": CONVERSATION_ID}}, 201)
        with transaction.atomic(using=router.db_for_write(SeerRun)):
            run = reserve_conversation_run(self.create)
            delivery = self.deliveries.get(object_identifier=run.id)
            assert delivery.shard_identifier == run.id
            assert delivery.payload == self.create.dict()
            assert delivery.payload["viewer_context"] == self.viewer.serialize()
            assert set(run.extras) == {"harness_create_key"}
            assert self.create.idempotency_key not in orjson.dumps(run.extras).decode()
            assert run.mirror_status == SeerRunMirrorStatus.PENDING
            send.assert_not_called()
        send.assert_called_once()
        assert not self.deliveries.exists()
        run.refresh_from_db()
        assert run.conversation_id == CONVERSATION_ID

    @patch(REQUEST_PATH)
    def test_outbox_write_rollback(self, send: MagicMock) -> None:
        with (
            patch.object(CellOutbox, "save", side_effect=DatabaseError),
            pytest.raises(DatabaseError),
        ):
            reserve_conversation_run(self.create)
        assert not SeerRun.objects.filter(organization=self.organization).exists()
        assert not self.deliveries.exists()
        send.assert_not_called()

    @patch(REQUEST_PATH)
    def test_retries_share_one_run_and_a_late_failure_cannot_overwrite_success(
        self, send: MagicMock
    ) -> None:
        start = threading.Barrier(2, timeout=10)
        other = self.create.copy(update={"body": {"message": {"content": ["second"]}}})

        def reserve(request: ConversationCreate) -> SeerRun:
            try:
                start.wait()
                return reserve_conversation_run(request, flush=False)
            finally:
                connections.close_all()

        with ContextPropagatingThreadPoolExecutor(max_workers=2) as pool:
            first, retry = [pool.submit(reserve, request) for request in (self.create, other)]
            original, duplicate = first.result(), retry.result()

        assert original.uuid == duplicate.uuid
        delivery = self.deliveries.get()
        assert delivery.object_identifier == original.id
        assert delivery.payload is not None
        first_body = delivery.payload["body"]
        assert first_body in (self.create.body, other.body)
        send.return_value = seer_response({"conversation": {"id": CONVERSATION_ID}}, 201)
        pending = reserve_conversation_run(self.create.copy(update={"body": {"message": "third"}}))
        assert pending.uuid == original.uuid
        send.assert_called_once()
        assert send.call_args.kwargs["body"] == {**first_body, "sentry_run_id": str(original.uuid)}
        assert not self.deliveries.exists()
        finish_conversation_run(duplicate, None)
        run = SeerRun.objects.get(organization=self.organization)
        assert run.conversation_id == CONVERSATION_ID
        assert run.mirror_status == SeerRunMirrorStatus.LIVE

    def test_reservation_scope(self) -> None:
        other_org = ViewerContext(
            actor=self.viewer.actor, organization_id=self.create_organization().id
        )
        other_actor = ViewerContext(
            actor=Actor(type=ActorType.AGENT, actor_id=7, delegated_user_id=self.user.id),
            organization_id=self.organization.id,
        )
        requests = [
            self.create,
            self.create.copy(update={"viewer_context": other_org.serialize()}),
            self.create.copy(update={"viewer_context": other_actor.serialize()}),
            self.create.copy(update={"agent": "assisted_query"}),
            self.create.copy(update={"idempotency_key": "another-key"}),
        ]
        runs = [reserve_conversation_run(request, flush=False) for request in requests]
        assert len({run.uuid for run in runs}) == len(requests)
        assert self.deliveries.count() == len(requests)

    @patch(REQUEST_PATH)
    def test_explicit_retry_reopens_a_failed_run_only(self, send: MagicMock) -> None:
        send.side_effect = [
            seer_response({"detail": "Rejected"}, 422),
            seer_response({"conversation": {"id": CONVERSATION_ID}}, 201),
        ]
        failed = reserve_conversation_run(self.create)
        failed.refresh_from_db()
        assert failed.mirror_status == SeerRunMirrorStatus.FAILED
        assert not self.deliveries.exists()
        retry = reserve_conversation_run(self.create)
        live = reserve_conversation_run(self.create)
        assert failed.uuid == retry.uuid == live.uuid
        assert live.mirror_status == SeerRunMirrorStatus.LIVE
        assert send.call_count == 2
        assert not self.deliveries.exists()


class AssistedQueryCreateTest(OrganizationSeerAgentConversationsTestBase):
    endpoint = "sentry-api-0-organization-seer-agent-conversations"

    def create_query(self, parameters: object, status_code: int) -> None:
        response = self.get_response(
            self.organization.slug,
            "assisted_query",
            method="post",
            parameters=parameters,
            message={"content": [{"type": "text", "text": "slow spans"}]},
            extra_headers={"HTTP_IDEMPOTENCY_KEY": "query-1"},
        )
        assert response.status_code == status_code, response.data

    @patch(REQUEST_PATH)
    def test_mirrors_assisted_query(self, mock_request: MagicMock) -> None:
        mock_request.return_value = seer_response({"conversation": {"id": CONVERSATION_ID}}, 201)
        self.create_query({"projectIds": [self.project.id]}, 201)

        run = SeerRun.objects.get(organization=self.organization, conversation_id=CONVERSATION_ID)
        assert mock_request.call_args.kwargs["body"]["sentry_run_id"] == str(run.uuid)
        assert mock_request.call_args.kwargs["idempotency_key"] == "query-1"
        assert run.type == SeerRunType.ASSISTED_QUERY
        assert run.user_id == self.user.id
        assert run.mirror_status == SeerRunMirrorStatus.LIVE

    @patch(REQUEST_PATH)
    def test_create_forwards_scope_unchanged(self, mock_request: MagicMock) -> None:
        mock_request.return_value = seer_response({}, status=201)
        for key in ("projectIds", "project_ids"):
            parameters = {key: [self.project.id, self.project.id], "strategy": "Traces"}
            self.create_query(parameters, 201)
            assert mock_request.call_args.kwargs["body"]["parameters"] == {
                **parameters,
                **NO_CAPABILITIES,
            }
            self.assert_viewer_context(mock_request)

    @patch(REQUEST_PATH)
    def test_all_projects_resolves_only_accessible_projects(self, mock_request: MagicMock) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        projects = [
            self.project,
            self.create_project(organization=self.organization, teams=[self.team]),
        ]
        self.create_project(
            organization=self.organization, teams=[self.create_team(organization=self.organization)]
        )
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        self.login_as(member)
        mock_request.return_value = seer_response({}, status=201)
        for key in ("projectIds", "project_ids"):
            self.create_query({key: [-1], "strategy": "Traces"}, 201)
            assert mock_request.call_args.kwargs["body"]["parameters"] == {
                key: sorted(project.id for project in projects),
                "strategy": "Traces",
                **NO_CAPABILITIES,
            }

    @patch(REQUEST_PATH)
    def test_client_cannot_grant_capabilities(self, mock_request: MagicMock) -> None:
        mock_request.return_value = seer_response({}, status=201)
        self.create_query(
            {
                "projectIds": [self.project.id],
                "crossEvent": True,
                "cross_event": True,
                "transformationCapabilities": {"datasets": ["spans"]},
                "transformation_capabilities": {"datasets": ["spans"]},
            },
            201,
        )
        assert mock_request.call_args.kwargs["body"]["parameters"] == {
            "projectIds": [self.project.id],
            **NO_CAPABILITIES,
        }

    @with_feature(
        [
            "organizations:seer-assisted-query-cross-event-explorer",
            "organizations:visibility-explore-view",
            "organizations:ourlogs-enabled",
        ]
    )
    @patch(REQUEST_PATH)
    def test_capabilities_follow_feature_flags(self, mock_request: MagicMock) -> None:
        mock_request.return_value = seer_response({}, status=201)
        self.create_query({"projectIds": [self.project.id], "crossEvent": False}, 201)
        assert mock_request.call_args.kwargs["body"]["parameters"] == {
            "projectIds": [self.project.id],
            "crossEvent": True,
            "transformationCapabilities": {"datasets": ["spans", "logs"]},
        }

    @patch(REQUEST_PATH)
    def test_all_projects_without_access(self, mock_request: MagicMock) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        self.login_as(member)
        self.create_query({"projectIds": [-1]}, 403)
        mock_request.assert_not_called()

    @patch(REQUEST_PATH)
    def test_invalid_scope(self, mock_request: MagicMock) -> None:
        invalid_parameters: tuple[object, ...] = (
            None,
            {},
            {"projectIds": []},
            {"projectIds": [-1, self.project.id]},
            {"projectIds": [-1.0]},
            {"projectIds": [-2]},
            {"projectIds": [True]},
            {"projectIds": ["1"]},
            {"projectIds": 1},
            {"projectIds": [self.project.id], "project_ids": [self.project.id]},
        )
        for parameters in invalid_parameters:
            self.create_query(parameters, 400)
        mock_request.assert_not_called()
        assert not SeerRun.objects.filter(organization=self.organization).exists()

    @patch(REQUEST_PATH)
    def test_foreign_project_rejects_entire_request(self, mock_request: MagicMock) -> None:
        foreign = self.create_project(organization=self.create_organization())
        self.create_query({"projectIds": [self.project.id, foreign.id]}, 403)
        mock_request.assert_not_called()

    @with_feature({"organizations:seer-explorer": False})
    @patch(REQUEST_PATH)
    def test_closed_teams_require_project_access(self, mock_request: MagicMock) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        project = self.project
        private = self.create_project(
            organization=self.organization, teams=[self.create_team(organization=self.organization)]
        )
        member = self.create_user()
        self.create_member(
            organization=self.organization, user=member, role="member", teams=[self.team]
        )
        self.login_as(member)
        self.create_query({"projectIds": [project.id, private.id]}, 403)
        mock_request.assert_not_called()
        mock_request.return_value = seer_response({}, status=201)
        self.create_query({"projectIds": [project.id]}, 201)
        mock_request.assert_called_once()

    @patch(REQUEST_PATH)
    def test_disabled_ai_features_deny_assisted_query(self, mock_request: MagicMock) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)
        self.create_query({"projectIds": [self.project.id]}, 403)
        mock_request.assert_not_called()

    @patch(REQUEST_PATH)
    def test_issues_requires_feature(self, mock_request: MagicMock) -> None:
        self.create_query({"projectIds": [self.project.id], "strategy": "Issues"}, 403)
        mock_request.assert_not_called()


class OrganizationSeerAgentConversationDetailsEndpointTest(
    OrganizationSeerAgentConversationsTestBase
):
    endpoint = "sentry-api-0-organization-seer-agent-conversation-details"

    @patch(REQUEST_PATH)
    def test_load(self, mock_request: MagicMock) -> None:
        conversation = {"id": CONVERSATION_ID, "agent": AGENT, "title": None}
        mock_request.return_value = seer_response(conversation)

        response = self.get_success_response(
            self.organization.slug, AGENT, CONVERSATION_ID, qs_params={"limit": "10"}
        )

        assert response.data == conversation
        assert mock_request.call_args.args == ("GET", AGENT, CONVERSATION_ID)
        assert mock_request.call_args.kwargs["query"] == {"limit": "10"}
        self.assert_viewer_context(mock_request)

    @patch(REQUEST_PATH)
    def test_missing_conversation_is_not_found(self, mock_request: MagicMock) -> None:
        mock_request.return_value = seer_response({"detail": "Not found"}, status=404)

        self.get_error_response(self.organization.slug, AGENT, CONVERSATION_ID, status_code=404)

    @patch(REQUEST_PATH)
    def test_malformed_conversation_id_is_not_found(self, mock_request: MagicMock) -> None:
        for conversation_id in ("..", "conv.1", "conv%20x"):
            self.get_error_response(self.organization.slug, AGENT, conversation_id, status_code=404)
        mock_request.assert_not_called()


class OrganizationSeerAgentConversationMessagesEndpointTest(
    OrganizationSeerAgentConversationsTestBase
):
    endpoint = "sentry-api-0-organization-seer-agent-conversation-messages"

    @with_feature({"organizations:seer-explorer": False})
    @patch(REQUEST_PATH)
    def test_assisted_query_read_without_chat_access(self, mock_request: MagicMock) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        mock_request.return_value = seer_response({"messages": []})
        self.get_success_response(self.organization.slug, "assisted_query", CONVERSATION_ID)
        self.assert_viewer_context(mock_request)

    @patch(REQUEST_PATH)
    def test_read(self, mock_request: MagicMock) -> None:
        page = {
            "messages": [],
            "pageInfo": {
                "startCursor": None,
                "endCursor": None,
                "hasPreviousPage": True,
                "hasNextPage": False,
            },
            "queuedMessages": [],
        }
        mock_request.return_value = seer_response(page)

        response = self.get_success_response(
            self.organization.slug, AGENT, CONVERSATION_ID, qs_params={"after": "m3"}
        )

        assert response.data == page
        assert mock_request.call_args.args == ("GET", AGENT, CONVERSATION_ID)
        assert mock_request.call_args.kwargs["suffix"] == "messages"
        assert mock_request.call_args.kwargs["query"] == {"after": "m3"}

    @patch(REQUEST_PATH)
    def test_send(self, mock_request: MagicMock) -> None:
        queued = {"message": {"status": "queued"}}
        mock_request.return_value = seer_response(queued, status=202)
        content = [{"type": "text", "text": "and then?"}]

        response = self.get_success_response(
            self.organization.slug,
            AGENT,
            CONVERSATION_ID,
            method="post",
            status_code=202,
            content=content,
            sentryRunId=str(uuid4()),
            sentry_run_id=str(uuid4()),
            extra_headers={"HTTP_IDEMPOTENCY_KEY": "key-2"},
        )

        assert response.data == queued
        assert mock_request.call_args.args == ("POST", AGENT, CONVERSATION_ID)
        assert mock_request.call_args.kwargs["suffix"] == "messages"
        assert mock_request.call_args.kwargs["body"] == {
            "content": content,
        }
        assert mock_request.call_args.kwargs["idempotency_key"] == "key-2"
        assert not SeerRun.objects.filter(organization=self.organization).exists()


class OrganizationSeerAgentConversationCancelEndpointTest(
    OrganizationSeerAgentConversationsTestBase
):
    endpoint = "sentry-api-0-organization-seer-agent-conversation-cancel"

    @patch(REQUEST_PATH)
    def test_cancel_forwards_key_and_viewer(self, mock_request: MagicMock) -> None:
        mock_request.return_value = seer_response({}, status=202)

        response = self.get_success_response(
            self.organization.slug,
            AGENT,
            CONVERSATION_ID,
            method="post",
            status_code=202,
            extra_headers={"HTTP_IDEMPOTENCY_KEY": "stop-1"},
        )

        assert response.data == {}
        assert mock_request.call_args.args == ("POST", AGENT, CONVERSATION_ID)
        assert mock_request.call_args.kwargs["suffix"] == "cancel"
        assert mock_request.call_args.kwargs["body"] == {}
        assert mock_request.call_args.kwargs["idempotency_key"] == "stop-1"
        self.assert_viewer_context(mock_request)

    @patch(REQUEST_PATH)
    def test_cancel_requires_idempotency_key(self, mock_request: MagicMock) -> None:
        response = self.get_error_response(
            self.organization.slug, AGENT, CONVERSATION_ID, method="post", status_code=400
        )

        assert response.data == {"detail": "The Idempotency-Key header is required."}
        mock_request.assert_not_called()

    @with_feature({"organizations:enable-harness-v2": False})
    @patch(REQUEST_PATH)
    def test_flag_off_is_not_found(self, mock_request: MagicMock) -> None:
        self.get_error_response(
            self.organization.slug,
            AGENT,
            CONVERSATION_ID,
            method="post",
            status_code=404,
            extra_headers={"HTTP_IDEMPOTENCY_KEY": "stop-1"},
        )
        mock_request.assert_not_called()

    @with_feature({"organizations:seer-explorer": False})
    @patch(REQUEST_PATH)
    def test_no_seer_agent_access_is_forbidden(self, mock_request: MagicMock) -> None:
        self.get_error_response(
            self.organization.slug,
            AGENT,
            CONVERSATION_ID,
            method="post",
            status_code=403,
            extra_headers={"HTTP_IDEMPOTENCY_KEY": "stop-1"},
        )
        mock_request.assert_not_called()

    @patch(REQUEST_PATH)
    def test_missing_conversation_passes_through(self, mock_request: MagicMock) -> None:
        error = {"code": "not_found", "detail": "Not found"}
        mock_request.return_value = seer_response(error, status=404)

        response = self.get_error_response(
            self.organization.slug,
            AGENT,
            CONVERSATION_ID,
            method="post",
            status_code=404,
            extra_headers={"HTTP_IDEMPOTENCY_KEY": "stop-1"},
        )

        assert response.data == error
