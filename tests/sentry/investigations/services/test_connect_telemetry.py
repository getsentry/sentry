from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest import mock

import pytest
from cryptography.fernet import Fernet
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from sentry.api.serializers import serialize
from sentry.investigations.models import (
    InvestigationOrchestrationCommand,
    InvestigationOrchestrationCommandStatus,
    InvestigationOrchestrationRerun,
    WorkflowRun,
)
from sentry.investigations.services.action_kinds.connect_telemetry import telemetry_available
from sentry.notebooks.contracts import ActionRequestItem
from sentry.notebooks.endpoints.serializers.notebook import NotebookDetailsSerializer
from sentry.notebooks.models import (
    NotebookActionRequest,
    NotebookActionRequestState,
    NotebookStatus,
)
from sentry.notebooks.services.action_requests import upsert_action_request
from sentry.notebooks.services.workflow import content_revision, deliver_finalizer, link_writer_run
from sentry.seer.models.run import SeerRunMirrorStatus, SeerRunType
from sentry.signals import integration_added
from sentry.tasks.seer.investigation import (
    TelemetryNotConnectedYet,
    _mark_command_dispatch_failed,
    dispatch_investigation_orchestration_commands,
    mark_investigation_telemetry_connected,
)
from sentry.testutils.cases import APITestCase, TestCase
from sentry.testutils.helpers.features import with_feature
from sentry.utils import json
from tests.sentry.investigations.test_seer_contract import fixture

TEST_FERNET_KEY = Fernet.generate_key().decode("utf-8")
FEATURE = "organizations:seer-infra-telemetry"
USER_LEVEL_AUTH = "organizations:seer-infra-telemetry-user-level-auth"
CONNECT = {"kind": "connect_telemetry", "provider": "datadog"}


class TelemetryFixtures(TestCase):
    def create_datadog(self, **metadata: Any) -> None:
        self.create_integration(
            organization=self.organization,
            provider="datadog",
            external_id="dd-org",
            name="Datadog",
            metadata={"api_key": "key", "app_key": "app", "site": "datadoghq.com", **metadata},
        )

    def create_gcp(self, *project_statuses: str) -> None:
        config: dict[str, Any] = {
            "sentry_sa_email": "sentry@sentry-connectors.iam.gserviceaccount.com",
            "customer_sa_email": "reader@my-project.iam.gserviceaccount.com",
            "projects": [f"project-{i}" for i in range(max(len(project_statuses), 1))],
        }
        if project_statuses:
            config["connection_status"] = (
                "connected" if set(project_statuses) == {"connected"} else project_statuses[0]
            )
            config["project_statuses"] = [
                {
                    "gcp_project_id": f"project-{i}",
                    "connection_status": status,
                    "services": [],
                    "error_detail": None,
                }
                for i, status in enumerate(project_statuses)
            ]
        self.create_integration(
            organization=self.organization,
            provider="gcp",
            external_id=str(self.organization.id),
            name="Google Cloud Platform",
            metadata={},
            oi_params={"config": config},
        )

    def create_grafana(self, **config: Any) -> None:
        self.create_integration(
            organization=self.organization,
            provider="grafana",
            external_id="my-stack.grafana.net",
            name="Grafana (my-stack.grafana.net)",
            metadata={"token": "glsa_token"},
            oi_params={"config": {"url": "https://my-stack.grafana.net", **config}},
        )


@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY)
class TelemetryAvailableTest(TelemetryFixtures):
    @with_feature(FEATURE)
    def test_an_installed_grafana_integration_is_available(self) -> None:
        assert not telemetry_available(self.organization, "grafana")

        self.create_grafana()

        assert telemetry_available(self.organization, "grafana")
        assert not telemetry_available(self.organization, "datadog")

    @with_feature(FEATURE)
    def test_a_grafana_integration_without_a_url_is_not_available(self) -> None:
        self.create_grafana(url="")

        assert not telemetry_available(self.organization, "grafana")

    @with_feature(FEATURE)
    def test_an_installed_datadog_integration_is_available(self) -> None:
        assert not telemetry_available(self.organization, "datadog")

        self.create_datadog()

        assert telemetry_available(self.organization, "datadog")
        assert not telemetry_available(self.organization, "gcp")

    @with_feature(FEATURE)
    def test_an_unconfigured_datadog_integration_is_not_available(self) -> None:
        self.create_datadog(app_key=None)

        assert not telemetry_available(self.organization, "datadog")

    @with_feature(FEATURE)
    def test_gcp_counts_once_a_project_is_verified(self) -> None:
        for statuses in (("unverified",), ("error", "api_disabled")):
            with self.subTest(statuses=statuses):
                self.organization = self.create_organization()
                self.create_gcp(*statuses)

                assert not telemetry_available(self.organization, "gcp")

    @with_feature(FEATURE)
    def test_verified_gcp_is_available(self) -> None:
        for statuses in (("connected",), ("api_disabled", "connected")):
            with self.subTest(statuses=statuses):
                self.organization = self.create_organization()
                self.create_gcp(*statuses)

                assert telemetry_available(self.organization, "gcp")

    @with_feature(FEATURE)
    def test_gcp_installed_before_verification_is_available(self) -> None:
        self.create_gcp()

        assert telemetry_available(self.organization, "gcp")

    @with_feature({FEATURE: True, USER_LEVEL_AUTH: True})
    def test_a_personal_connection_does_not_make_the_org_connected(self) -> None:
        identity = self.create_identity(
            user=self.user,
            identity_provider=self.create_identity_provider(type="datadog", external_id=""),
            external_id="datadog-user",
            data={"access_token": "token", "site": "datadoghq.com"},
        )
        self.create_organization_identity(organization=self.organization, identity=identity)

        assert not telemetry_available(self.organization, "datadog")


@with_feature({"organizations:investigations": True, FEATURE: True})
@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY)
class ConnectTelemetryApplyTest(APITestCase, TelemetryFixtures):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.investigation = self.create_notebook(
            organization=self.organization, created_by=self.user
        )
        self.orchestration_run = self.create_investigation_orchestration_run(
            investigation=self.investigation,
            workflow_version=4,
            phase="completed",
            status="completed",
            projection={"workflowVersion": 4, "report": {"revision": 1, "status": "completed"}},
        )

    def suggest(self) -> None:
        # Suggest after connecting, so the install hook has nothing to apply.
        self.action_request = self.create_notebook_action_request(
            notebook=self.investigation,
            key="connect-telemetry-datadog-r1",
            producer_revision=1,
            action_kind="connect_telemetry",
            action_payload=CONNECT,
        )

    def apply(self, **data: Any) -> Any:
        url = reverse(
            "sentry-api-0-organization-notebook-action-request-apply",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": self.investigation.id,
                "action_request_id": self.action_request.id,
            },
        )
        return self.client.post(url, data=data, format="json")

    def reloaded(self) -> NotebookActionRequest:
        self.action_request.refresh_from_db()
        return self.action_request

    def retry_follow_up(self, **data: Any) -> Any:
        url = reverse(
            "sentry-api-0-organization-notebook-action-request-retry-follow-up",
            kwargs={
                "organization_id_or_slug": self.organization.slug,
                "notebook_id": self.investigation.id,
                "action_request_id": self.action_request.id,
            },
        )
        return self.client.post(url, data=data, format="json")

    def follow_up(self) -> InvestigationOrchestrationCommand:
        request_id = self.reloaded().followup_request_id
        assert request_id is not None
        return InvestigationOrchestrationCommand.objects.get(request_id=request_id)

    def applied_rerun(self) -> InvestigationOrchestrationCommand:
        self.create_datadog()
        self.suggest()
        assert self.apply().status_code == 200
        return self.follow_up()

    def test_applying_a_connected_provider_records_it(self) -> None:
        self.create_datadog()
        self.suggest()

        assert self.apply(dryRun=True).status_code == 200
        assert self.reloaded().state == NotebookActionRequestState.SUGGESTED
        response = self.apply()

        assert response.status_code == 200, response.data
        action_request = self.reloaded()
        assert action_request.state == NotebookActionRequestState.APPLIED
        assert action_request.applied_by_id == self.user.id
        assert action_request.applied_details == {"provider": "datadog"}
        outcome, rerun = InvestigationOrchestrationCommand.objects.filter(
            orchestration_run=self.orchestration_run
        ).order_by("id")
        assert outcome.type == "record_action_outcome"
        assert {"type": rerun.type, **rerun.payload} == fixture("command_rerun_after_connection")
        assert (rerun.expected_workflow_version, rerun.resulting_workflow_version) == (4, 5)
        assert action_request.followup_request_id == rerun.request_id

    def test_an_undelivered_re_run_can_be_tried_again(self) -> None:
        failed = self.applied_rerun()
        _mark_command_dispatch_failed(failed.id)

        response = self.retry_follow_up(action=CONNECT)

        assert response.status_code == 200, response.data
        read = response.data["actionRequest"]
        assert read["state"] == "applied"
        assert read["followUp"] == {
            "status": "accepted",
            "reason": None,
            "rerun": None,
            "retryable": False,
        }
        rerun = self.follow_up()
        assert rerun.id == failed.id
        assert rerun.status == InvestigationOrchestrationCommandStatus.ACCEPTED
        assert rerun.error is None
        assert {"type": rerun.type, **rerun.payload} == fixture("command_rerun_after_connection")

    @mock.patch("sentry.investigations.seer_client.make_signed_seer_api_request")
    def test_a_retried_re_run_goes_out_at_the_version_seer_is_at(self, seer: mock.Mock) -> None:
        # Accepting the re-run moved Sentry to version 5, but Seer never saw it and is at 4.
        failed = self.applied_rerun()
        _mark_command_dispatch_failed(failed.id)
        self.orchestration_run.refresh_from_db()
        assert self.orchestration_run.workflow_version == 5
        seer_run = self.create_seer_run(
            organization=self.organization,
            type=SeerRunType.INVESTIGATION,
            seer_run_state_id=4815,
            mirror_status=SeerRunMirrorStatus.LIVE,
        )
        self.orchestration_run.update(seer_run=seer_run)
        sent: list[dict[str, Any]] = []

        def respond(_pool: object, path: str, *, body: bytes, **_: object) -> mock.Mock:
            command = json.loads(body)
            sent.append(command)
            return mock.Mock(
                status=200,
                data=json.dumps(
                    {
                        "runId": 4815,
                        "requestId": command["requestId"],
                        "accepted": True,
                        "duplicate": False,
                        "workflowVersion": 5,
                        "projection": {
                            "runId": 4815,
                            "investigationId": str(self.investigation.id),
                            "sourceType": "manual",
                            "workflowVersion": 5,
                            "generation": 1,
                            "phase": "completed",
                            "status": "completed",
                            "broadScan": {"status": "completed"},
                            "hypotheses": [],
                            "report": {
                                "revision": 1,
                                "status": "completed",
                                "notebookRevision": 0,
                                "metadata": {"status": "completed"},
                            },
                            "pendingInput": None,
                            "errors": [],
                            "heartbeatAt": "2025-01-01T00:00:00+00:00",
                        },
                        **fixture("rerun_after_connection_started"),
                    }
                ).encode(),
            )

        seer.side_effect = respond

        assert self.retry_follow_up().status_code == 200
        dispatch_investigation_orchestration_commands(self.orchestration_run.id)

        rerun = self.follow_up()
        assert rerun.status == InvestigationOrchestrationCommandStatus.ACKNOWLEDGED, rerun.error
        assert rerun.rerun == InvestigationOrchestrationRerun.STARTED
        reruns = [
            command for command in sent if command["command"]["type"] == "rerun_after_connection"
        ]
        assert [
            (command["requestId"], command["expectedWorkflowVersion"]) for command in reruns
        ] == [(str(failed.request_id), 4)]

    def test_a_re_run_blocked_by_an_earlier_failure_goes_out_with_that_command(self) -> None:
        failed = self.applied_rerun()
        failed.update(
            status=InvestigationOrchestrationCommandStatus.FAILED,
            error={"code": "earlier_command_failed"},
        )

        response = self.retry_follow_up()

        assert response.status_code == 409
        assert response.data["code"] == "not_retryable"

    def test_a_re_run_blocked_by_an_earlier_conflict_goes_out_again(self) -> None:
        failed = self.applied_rerun()
        failed.update(
            status=InvestigationOrchestrationCommandStatus.FAILED,
            error={"code": "earlier_command_conflicted"},
        )

        response = self.retry_follow_up()

        assert response.status_code == 200, response.data
        failed.refresh_from_db()
        assert failed.status == InvestigationOrchestrationCommandStatus.ACCEPTED
        assert failed.error is None
        assert self.reloaded().followup_request_id == failed.request_id

    def test_a_re_run_seer_turned_down_is_not_sent_again(self) -> None:
        # Seer would turn it down again for the same reason.
        failed = self.applied_rerun()
        for error, rerun in (
            ({"code": "seer_command_rejected", "reason": "provider_already_used"}, None),
            (
                {"code": "seer_command_dispatch_failed", "reason": "workflow_version_conflict"},
                None,
            ),
            (
                {"code": "rerun_skipped", "reason": "run_cancelled"},
                InvestigationOrchestrationRerun.SKIPPED,
            ),
        ):
            failed.update(
                status=InvestigationOrchestrationCommandStatus.FAILED, error=error, rerun=rerun
            )

            response = self.retry_follow_up()

            assert response.status_code == 409
            assert response.data == {
                "detail": "There's nothing to send Seer again.",
                "code": "not_retryable",
            }
            assert self.reloaded().followup_request_id == failed.request_id

    def test_a_re_run_that_did_not_fail_is_not_sent_again(self) -> None:
        self.applied_rerun()

        response = self.retry_follow_up()

        assert response.status_code == 409
        assert response.data["code"] == "not_retryable"
        assert (
            InvestigationOrchestrationCommand.objects.filter(type="rerun_after_connection").count()
            == 1
        )

    def test_a_suggested_request_has_no_follow_up_to_retry(self) -> None:
        self.suggest()

        response = self.retry_follow_up()

        assert response.status_code == 409
        assert response.data["code"] == "not_retryable"

    def test_a_retry_goes_through_the_apply_guard(self) -> None:
        failed = self.applied_rerun()
        _mark_command_dispatch_failed(failed.id)
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)

        response = self.retry_follow_up()

        assert response.status_code == 403
        assert response.data["code"] == "permission_denied"
        with self.feature({FEATURE: False}):
            self.login_as(self.user)
            assert self.retry_follow_up().data["code"] == "unsupported_action"
        assert self.reloaded().followup_request_id == failed.request_id

    def test_a_provider_that_is_not_connected_cannot_be_applied(self) -> None:
        self.suggest()

        assert self.apply(dryRun=True).status_code == 400
        response = self.apply()

        assert response.status_code == 400
        assert response.data == {
            "detail": "The change wasn't valid.",
            "code": "validation_failed",
            "messages": ["This provider isn't connected yet."],
        }
        assert self.reloaded().state == NotebookActionRequestState.SUGGESTED

    def test_members_who_cannot_install_get_permission_denied_before_the_connection_check(
        self,
    ) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.login_as(member)
        self.suggest()

        response = self.apply()

        assert response.status_code == 403
        assert response.data["code"] == "permission_denied"

    def test_without_infra_telemetry_it_is_unsupported(self) -> None:
        self.suggest()

        with self.feature({FEATURE: False}):
            response = self.apply()

        assert response.status_code == 400
        assert response.data["code"] == "unsupported_action"


@with_feature(FEATURE)
@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY)
class ConnectionHookTest(TelemetryFixtures):
    def setUp(self) -> None:
        super().setUp()
        self.create_datadog()
        self.investigation = self.create_notebook(
            organization=self.organization, created_by=self.user
        )
        self.orchestration_run = self.create_investigation_orchestration_run(
            investigation=self.investigation,
            workflow_version=4,
            phase="completed",
            status="completed",
            projection={"workflowVersion": 4, "report": {"revision": 1, "status": "completed"}},
        )

    def connect_request(self, **values: Any) -> NotebookActionRequest:
        values.setdefault("key", "connect-telemetry-datadog-r1")
        values.setdefault("action_payload", CONNECT)
        return self.create_notebook_action_request(
            notebook=values.pop("investigation", self.investigation),
            producer_revision=1,
            action_kind="connect_telemetry",
            **values,
        )

    def commands(self) -> list[InvestigationOrchestrationCommand]:
        return list(
            InvestigationOrchestrationCommand.objects.filter(
                orchestration_run=self.orchestration_run
            ).order_by("id")
        )

    def connected(self, user_id: int | None) -> None:
        mark_investigation_telemetry_connected(self.organization.id, "datadog", user_id)

    def test_a_connection_applies_the_request_like_the_endpoint(self) -> None:
        request = self.connect_request()

        self.connected(self.user.id)

        request.refresh_from_db()
        assert request.state == NotebookActionRequestState.APPLIED
        assert request.applied_by_id == self.user.id
        assert request.applied_details == {"provider": "datadog"}
        outcome, rerun = self.commands()
        assert {"type": outcome.type, **outcome.payload} == {
            "type": "record_action_outcome",
            "key": "connect-telemetry-datadog-r1",
            "action": CONNECT,
            "reportRevision": 1,
            "outcome": "applied",
            "appliedBy": self.user.id,
        }
        assert {"type": rerun.type, **rerun.payload} == fixture("command_rerun_after_connection")
        assert request.followup_request_id == rerun.request_id

    @mock.patch("sentry.notebooks.telemetry.metrics.incr")
    def test_a_connection_counts_the_applied_request(self, incr: mock.MagicMock) -> None:
        self.connect_request()

        self.connected(self.user.id)

        incr.assert_any_call(
            "investigations.action_request.applied",
            tags={"kind": "connect_telemetry", "provider": "datadog"},
            sample_rate=1.0,
        )

    def test_requests_for_the_same_provider_share_one_re_run(self) -> None:
        first = self.connect_request()
        second = self.connect_request(key="connect-telemetry-datadog-r2")

        self.connected(self.user.id)

        reruns = [command for command in self.commands() if command.type != "record_action_outcome"]
        assert len(reruns) == 1
        for request in (first, second):
            request.refresh_from_db()
            assert request.followup_request_id == reruns[0].request_id

    def test_saving_a_suggestion_rechecks_only_that_request(self) -> None:
        first = self.connect_request()
        second = self.connect_request(key="another-request")
        mark_investigation_telemetry_connected(
            self.organization.id, "datadog", retry=False, action_request_id=second.id
        )
        first.refresh_from_db()
        second.refresh_from_db()
        assert first.state == NotebookActionRequestState.SUGGESTED
        assert second.state == NotebookActionRequestState.APPLIED

    def test_a_second_hook_for_the_same_connection_does_nothing(self) -> None:
        self.connect_request()
        self.connected(self.user.id)

        self.connected(None)

        assert len(self.commands()) == 2

    def test_only_suggested_requests_for_the_provider_are_applied(self) -> None:
        gcp = self.connect_request(
            key="connect-telemetry-gcp-r1", action_payload={**CONNECT, "provider": "gcp"}
        )
        withdrawn = self.connect_request(
            key="old-connect", state=NotebookActionRequestState.WITHDRAWN
        )
        other_org = self.create_notebook(
            organization=self.create_organization(), created_by=self.user
        )
        self.create_investigation_orchestration_run(investigation=other_org)
        foreign = self.connect_request(investigation=other_org)

        self.connected(self.user.id)

        for row in (gcp, withdrawn, foreign):
            state = row.state
            row.refresh_from_db()
            assert row.state == state
        assert self.commands() == []

    def test_an_automatic_apply_has_no_applier(self) -> None:
        request = self.connect_request()

        self.connected(None)

        request.refresh_from_db()
        assert request.applied_by_id is None
        outcome, rerun = self.commands()
        assert outcome.payload["appliedBy"] is None
        assert outcome.actor_id is None
        assert rerun.actor_id is None
        assert request.followup_request_id == rerun.request_id

    def test_the_installer_applies_it(self) -> None:
        installer = self.create_user()
        self.create_member(user=installer, organization=self.organization, role="manager")
        self.connect_request()

        self.connected(installer.id)

        outcome, rerun = self.commands()
        assert outcome.payload["appliedBy"] == installer.id
        assert outcome.actor_id == rerun.actor_id == installer.id

    def test_requests_older_than_a_day_are_left_for_the_user(self) -> None:
        old = self.connect_request()
        old.update(date_added=timezone.now() - timedelta(days=1, minutes=1))
        recent = self.connect_request(key="connect-telemetry-datadog-r2")

        self.connected(self.user.id)

        old.refresh_from_db()
        recent.refresh_from_db()
        assert old.state == NotebookActionRequestState.SUGGESTED
        assert recent.state == NotebookActionRequestState.APPLIED

    def test_archived_investigations_are_left_alone(self) -> None:
        request = self.connect_request()
        self.investigation.update(status=NotebookStatus.ARCHIVED)

        self.connected(self.user.id)

        request.refresh_from_db()
        assert request.state == NotebookActionRequestState.SUGGESTED


@with_feature(FEATURE)
@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY)
class WorkflowTelemetrySuggestionTest(TelemetryFixtures):
    def setUp(self) -> None:
        super().setUp()
        self.notebook = self.create_notebook(organization=self.organization)
        self.create_notebook_block(self.notebook, content="Missing proxy timing.")

    def publish_suggestions(self, writer_id: int) -> WorkflowRun:
        run = self.create_workflow_run(self.organization, self.user, status="succeeded")
        self.create_workflow_node_run(run, "notebook/write", {})
        binding = self.create_notebook_workflow_run(self.notebook, run)
        link_writer_run(self.organization, run.uuid, writer_id, self.user.id)
        suggestions = [
            {
                "key": f"connect-{provider}-{writer_id}",
                "title": f"Connect {provider}",
                "rationale": "Check proxy timing.",
                "primary": provider == "gcp",
                "anchor": None,
                "impact": None,
                "action": {"kind": "connect_telemetry", "provider": provider},
            }
            for provider in ("gcp", "datadog")
        ]
        deliver_finalizer(
            binding,
            writer_id,
            content_revision(self.notebook),
            "nextSteps",
            {"suggestions": suggestions},
        )
        return run

    def test_connected_suggestions_cannot_restart_the_next_workflow(self) -> None:
        self.create_gcp("connected")
        run = self.publish_suggestions(1)
        request = self.notebook.action_requests.get()
        assert request.action_payload == CONNECT
        assert request.primary
        assert request.state == NotebookActionRequestState.SUGGESTED
        run.refresh_from_db()
        assert not run.checkpoint.get("followups")

        # Read between the installation and delivery of its background task.
        with mock.patch("sentry.receivers.seer.mark_investigation_telemetry_connected.delay"):
            self.create_datadog()
        detail = serialize(self.notebook, self.user, NotebookDetailsSerializer())
        assert detail["actionRequests"] == []
        mark_investigation_telemetry_connected(self.organization.id, "datadog")
        mark_investigation_telemetry_connected(self.organization.id, "datadog")
        request.refresh_from_db()
        run.refresh_from_db()
        assert request.state == NotebookActionRequestState.APPLIED
        assert list(run.checkpoint["followups"]) == [str(request.followup_request_id)]

        # Same notebook, new workflow and suggestion keys, same verified connections.
        followup = self.publish_suggestions(2)
        assert list(self.notebook.action_requests.all()) == [request]
        detail = serialize(self.notebook, self.user, NotebookDetailsSerializer())
        assert [r["state"] for r in detail["actionRequests"]] == ["applied"]
        followup.refresh_from_db()
        assert not followup.checkpoint.get("followups")

    def test_two_new_connections_share_one_pending_workflow_rerun(self) -> None:
        run = self.publish_suggestions(1)
        with mock.patch("sentry.receivers.seer.mark_investigation_telemetry_connected.delay"):
            self.create_datadog()
            self.create_gcp("connected")
        mark_investigation_telemetry_connected(self.organization.id, "datadog")
        mark_investigation_telemetry_connected(self.organization.id, "gcp")

        run.refresh_from_db()
        (key,) = run.checkpoint["followups"]
        applied = self.notebook.action_requests.filter(state=NotebookActionRequestState.APPLIED)
        assert applied.count() == 2
        assert {str(row.followup_request_id) for row in applied} == {key}


@override_settings(SEER_GHE_ENCRYPT_KEY=TEST_FERNET_KEY)
class MarkInvestigationTelemetryConnectedTaskTest(TelemetryFixtures):
    def setUp(self) -> None:
        super().setUp()
        self.investigation = self.create_notebook(
            organization=self.organization, created_by=self.user
        )
        self.orchestration_run = self.create_investigation_orchestration_run(
            investigation=self.investigation,
            projection={"workflowVersion": 1, "report": {"revision": 0, "status": "completed"}},
        )
        self.create_notebook_action_request(
            notebook=self.investigation,
            key="connect-telemetry-datadog-r0",
            action_kind="connect_telemetry",
            action_payload=CONNECT,
        )

    def connect_request_state(self) -> str:
        return NotebookActionRequest.objects.get(notebook=self.investigation).state

    @with_feature(FEATURE)
    def test_applies_requests_once_connected(self) -> None:
        self.create_datadog()

        mark_investigation_telemetry_connected(self.organization.id, "datadog", self.user.id)

        assert self.connect_request_state() == NotebookActionRequestState.APPLIED

    @with_feature(FEATURE)
    def test_retries_until_the_settings_are_saved(self) -> None:
        with pytest.raises(TelemetryNotConnectedYet):
            mark_investigation_telemetry_connected(self.organization.id, "datadog", None)
        mark_investigation_telemetry_connected(self.organization.id, "datadog", None, retry=False)
        with mock.patch(
            "sentry.tasks.seer.investigation.current_task",
            return_value=mock.Mock(retries_remaining=False),
        ):
            mark_investigation_telemetry_connected(self.organization.id, "datadog", None)

        assert self.connect_request_state() == NotebookActionRequestState.SUGGESTED

    @with_feature(FEATURE)
    def test_skips_organizations_with_nothing_to_connect(self) -> None:
        # GCP isn't connected, so checking it would ask for a retry.
        mark_investigation_telemetry_connected(self.organization.id, "gcp", None)

    def test_does_nothing_without_infra_telemetry(self) -> None:
        self.create_datadog()

        mark_investigation_telemetry_connected(self.organization.id, "datadog", self.user.id)

        assert self.connect_request_state() == NotebookActionRequestState.SUGGESTED

    @mock.patch("sentry.receivers.seer.mark_investigation_telemetry_connected.delay")
    def test_an_installed_integration_triggers_the_check(self, delay: mock.MagicMock) -> None:
        datadog = self.create_integration(
            organization=self.organization, provider="datadog", external_id="dd"
        )
        slack = self.create_integration(
            organization=self.organization, provider="slack", external_id="sl"
        )
        delay.reset_mock()

        for integration in (datadog, slack):
            integration_added.send_robust(
                sender=None,
                integration_id=integration.id,
                organization_id=self.organization.id,
                user_id=self.user.id,
            )

        delay.assert_called_once_with(
            organization_id=self.organization.id, provider="datadog", user_id=self.user.id
        )

    @mock.patch("sentry.receivers.seer.mark_investigation_telemetry_connected.delay")
    def test_an_installed_grafana_integration_triggers_the_check(
        self, delay: mock.MagicMock
    ) -> None:
        grafana = self.create_integration(
            organization=self.organization, provider="grafana", external_id="my-stack"
        )
        delay.reset_mock()

        integration_added.send_robust(
            sender=None,
            integration_id=grafana.id,
            organization_id=self.organization.id,
            user_id=self.user.id,
        )

        delay.assert_called_once_with(
            organization_id=self.organization.id, provider="grafana", user_id=self.user.id
        )

    @mock.patch("sentry.tasks.seer.investigation.mark_investigation_telemetry_connected.delay")
    def test_a_new_connect_request_schedules_one_check(self, delay: mock.MagicMock) -> None:
        with self.capture_on_commit_callbacks(execute=True):
            row = upsert_action_request(
                self.investigation,
                {
                    "key": "connect-telemetry-gcp-r0",
                    "reportRevision": 0,
                    "title": "Connect Google Cloud",
                    "rationale": "Logs live there.",
                    "impact": None,
                    "primary": False,
                    "anchor": None,
                    "action": {"kind": "connect_telemetry", "provider": "gcp"},
                },
            )

        delay.assert_called_once_with(
            organization_id=self.organization.id,
            provider="gcp",
            retry=False,
            action_request_id=row.id,
        )

    @mock.patch("sentry.tasks.seer.investigation.mark_investigation_telemetry_connected.delay")
    @mock.patch("sentry.notebooks.telemetry.metrics.incr")
    def test_a_connect_request_is_counted_once_when_suggested(
        self, incr: mock.MagicMock, delay: mock.MagicMock
    ) -> None:
        item: ActionRequestItem = {
            "key": "connect-telemetry-gcp-r0",
            "reportRevision": 0,
            "title": "Connect Google Cloud",
            "rationale": "Logs live there.",
            "impact": None,
            "primary": False,
            "anchor": None,
            "action": {"kind": "connect_telemetry", "provider": "gcp"},
        }

        upsert_action_request(self.orchestration_run.investigation, item)
        upsert_action_request(
            self.orchestration_run.investigation, {**item, "title": "Connect GCP"}
        )

        suggested = [
            call
            for call in incr.call_args_list
            if call.args[0] == "investigations.action_request.suggested"
        ]
        assert suggested == [
            mock.call(
                "investigations.action_request.suggested",
                tags={"kind": "connect_telemetry", "provider": "gcp"},
                sample_rate=1.0,
            )
        ]
