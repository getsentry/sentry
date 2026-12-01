import itertools
import json  # noqa: S003 - urllib3 raises stdlib JSONDecodeError, not simplejson's
import time
from typing import Any
from unittest.mock import Mock, patch

import orjson
import pytest
from cryptography.fernet import Fernet
from django.test import override_settings
from taskbroker_client.worker.workerchild import ProcessingDeadlineExceeded
from urllib3.response import HTTPResponse

from sentry.constants import ObjectStatus
from sentry.hybridcloud.models.outbox import CellOutbox
from sentry.hybridcloud.outbox.category import OutboxCategory
from sentry.hybridcloud.tasks.deliver_from_outbox import process_outbox_batch
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.receivers.outbox.cell import backfill_scm_integration_config, handle_seer_run_create
from sentry.seer.agent.client_utils import enqueue_seer_run
from sentry.seer.models.run import SeerRun, SeerRunMirrorStatus, SeerRunType
from sentry.seer.signed_seer_api import SeerViewerContext
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers import with_feature
from sentry.testutils.silo import assume_test_silo_mode
from sentry.viewer_context import (
    Actor,
    ActorType,
    SuperuserAccess,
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

    @override_settings(
        SEER_API_SHARED_SECRET="viewer-context-test-secret",
        SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY,
    )
    @patch("sentry.seer.agent.client_utils.agent_connection_pool.urlopen")
    def test_explorer_sends_personal_connections_only_as_their_owner(
        self, mock_urlopen: Mock
    ) -> None:
        self._create_datadog_integration()
        identity = self.create_identity(
            user=self.user,
            identity_provider=self.create_identity_provider(
                type="datadog", external_id="dd-org-uuid"
            ),
            external_id="dd-user",
            data={"access_token": "access-token", "site": "datadoghq.com"},
        )
        self.create_organization_identity(organization=self.organization, identity=identity)

        for actor, signed_user_id, identity_id in (
            (Actor(type=ActorType.SYSTEM), self.user.id, identity.id),
            (Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=910001), None, None),
        ):
            with self.subTest(actor=actor.type):
                run = self.create_seer_run(type=SeerRunType.EXPLORER, user_id=self.user.id)
                mock_urlopen.return_value = HTTPResponse(
                    orjson.dumps({"run_id": run.id}), status=200
                )
                payload = self._make_payload()
                payload["viewer_context"]["user_id"] = self.user.id

                with (
                    self.feature(
                        [
                            "organizations:seer-infra-telemetry",
                            "organizations:seer-infra-telemetry-user-level-auth",
                        ]
                    ),
                    viewer_context_scope(
                        ViewerContext(actor=actor, organization_id=self.organization.id)
                    ),
                ):
                    handle_seer_run_create(
                        object_identifier=run.id, payload=payload, shard_identifier=run.id
                    )

                request = mock_urlopen.call_args
                viewer = decode_viewer_context(
                    request.kwargs["headers"]["X-Viewer-Context"], key="viewer-context-test-secret"
                )
                assert viewer.actor.user_id == signed_user_id
                body = orjson.loads(request.kwargs["body"])
                assert [
                    (provider["provider_key"], provider["identity_id"])
                    for provider in body["monitoring_providers"]
                ] == [("datadog", identity_id)]
                assert ("available_monitoring_providers" in body) == (signed_user_id is not None)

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


@override_settings(
    SEER_API_SHARED_SECRET="viewer-context-test-secret",
    SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY,
)
@with_feature("organizations:seer-infra-telemetry")
@with_feature("organizations:seer-infra-telemetry-user-level-auth")
class SeerRunCreateActorTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.identity = self.create_identity(
            user=self.user,
            identity_provider=self.create_identity_provider(
                type="datadog", external_id="dd-org-uuid"
            ),
            external_id="dd-user",
            data={"access_token": "access-token", "site": "datadoghq.com"},
        )
        self.create_organization_identity(organization=self.organization, identity=self.identity)
        self.service_account = ViewerContext(
            actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=910001),
            organization_id=self.organization.id,
        )
        self.owner = ViewerContext(
            actor=Actor(type=ActorType.USER, actor_id=self.user.id),
            organization_id=self.organization.id,
        )

        run_ids = itertools.count(1)
        urlopen = patch(
            "sentry.seer.agent.client_utils.agent_connection_pool.urlopen",
            side_effect=lambda *args, **kwargs: HTTPResponse(
                orjson.dumps({"run_id": next(run_ids)}), status=200
            ),
        )
        self.urlopen = urlopen.start()
        self.addCleanup(urlopen.stop)

    def _start(
        self, viewer: ViewerContext | None, *, user_id: int | None = None, flush: bool = True
    ) -> SeerRun:
        with viewer_context_scope(viewer):
            return enqueue_seer_run(
                organization=self.organization,
                run_type=SeerRunType.EXPLORER,
                body={},
                viewer_context=SeerViewerContext(
                    organization_id=self.organization.id, user_id=user_id
                ),
                user_id=user_id,
                flush=flush,
            )

    def _drain(self, viewer: ViewerContext | None) -> None:
        row = CellOutbox.objects.get(category=OutboxCategory.SEER_RUN_CREATE)
        with viewer_context_scope(viewer):
            process_outbox_batch(row.id + 1, row.id, CellOutbox)

    def _start_with_background_drain_first(
        self, viewer: ViewerContext | None, *, drain_viewer: ViewerContext | None
    ) -> None:
        inline_drain = CellOutbox._drain_shard_with_metrics

        def background_drain_first(row: CellOutbox) -> None:
            self._drain(drain_viewer)
            inline_drain(row)

        with patch.object(CellOutbox, "_drain_shard_with_metrics", new=background_drain_first):
            self._start(viewer, user_id=self.user.id)

    def _requests(self) -> list[tuple[Actor, list[int | None]]]:
        requests = []
        for call in self.urlopen.call_args_list:
            viewer = decode_viewer_context(
                call.kwargs["headers"]["X-Viewer-Context"], key="viewer-context-test-secret"
            )
            providers = orjson.loads(call.kwargs["body"]).get("monitoring_providers", [])
            requests.append((viewer.actor, [p["identity_id"] for p in providers]))
        return requests

    def test_background_drain_sends_as_starting_actor(self) -> None:
        system = ViewerContext(actor=Actor(type=ActorType.SYSTEM))
        other_user = ViewerContext(
            actor=Actor(type=ActorType.USER, actor_id=self.create_user().id),
            organization_id=self.organization.id,
        )
        for drain_viewer in (None, system, other_user):
            with self.subTest(drain_viewer=drain_viewer):
                self.urlopen.reset_mock()
                self._start_with_background_drain_first(
                    self.service_account, drain_viewer=drain_viewer
                )
                assert self._requests() == [(self.service_account.actor, [])]

    def test_resend_after_deadline_keeps_starting_actor(self) -> None:
        respond = self.urlopen.side_effect
        self.urlopen.side_effect = ProcessingDeadlineExceeded("deadline")
        with pytest.raises(ProcessingDeadlineExceeded):
            self._start(self.service_account, user_id=self.user.id)

        self.urlopen.side_effect = respond
        self._drain(None)

        assert self._requests() == [(self.service_account.actor, [])] * 2

    def test_null_context_ignores_drain_actor(self) -> None:
        self._start_with_background_drain_first(None, drain_viewer=self.service_account)

        assert self._requests() == [(self.owner.actor, [self.identity.id])]

    def test_background_only_run_does_not_save_starting_actor(self) -> None:
        self._start(self.service_account, flush=False)
        self._drain(self.owner)

        assert self._requests() == [(Actor(type=ActorType.SYSTEM), [])]

    def test_malformed_saved_context_marks_failed_without_dispatch(self) -> None:
        run = self.create_seer_run(type=SeerRunType.EXPLORER, user_id=self.user.id)

        handle_seer_run_create(
            object_identifier=run.id,
            payload={"body": {}, "ambient_viewer_context": {}},
            shard_identifier=run.id,
        )

        run.refresh_from_db()
        assert run.mirror_status == SeerRunMirrorStatus.FAILED
        self.urlopen.assert_not_called()

    def test_expired_superuser_access_is_dropped(self) -> None:
        run = self.create_seer_run(type=SeerRunType.EXPLORER)
        saved = ViewerContext(
            actor=Actor(
                type=ActorType.USER,
                actor_id=self.user.id,
                superuser=SuperuserAccess(expires_at=int(time.time()) - 60),
            ),
            organization_id=self.organization.id,
        )

        handle_seer_run_create(
            object_identifier=run.id,
            payload={"body": {}, "ambient_viewer_context": saved.serialize()},
            shard_identifier=run.id,
        )

        assert self._requests() == [(self.owner.actor, [])]
