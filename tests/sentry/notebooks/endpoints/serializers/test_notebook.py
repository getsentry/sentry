from __future__ import annotations

from typing import Any, cast
from uuid import uuid4

from django.db import connection, connections, router
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from sentry.api.serializers import serialize
from sentry.auth.access import from_user
from sentry.constants import ObjectStatus
from sentry.incidents.grouptype import MetricIssue
from sentry.investigations.models import (
    InvestigationOrchestrationCommandStatus,
    InvestigationOrchestrationRerun,
)
from sentry.notebooks.endpoints.serializers import (
    NotebookDetailsSerializer,
    NotebookDetailsSerializerResponse,
    NotebookSerializer,
)
from sentry.notebooks.endpoints.serializers.trigger import NotebookUserTriggerResponse
from sentry.notebooks.models import (
    Notebook,
    NotebookActionRequest,
    NotebookActionRequestState,
    NotebookBlockExecutionStatus,
    NotebookSourceType,
    NotebookStatus,
)
from sentry.notebooks.services.action_kinds import ACTION_KINDS
from sentry.seer.models.workflow import SeerWorkflowStrategy
from sentry.seer.workflows.runs import SeerWorkflowRunLifecycle
from sentry.seer.workflows.workflow import SeerWorkflow
from sentry.testutils.cases import TestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.users.models.user import User
from sentry.workflow_engine.types import DetectorType
from tests.sentry.investigations.test_contracts import RecordingKind, fake_action, fake_action_kind


class NotebookSerializerTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.notebook = self.create_notebook(
            organization=self.organization, created_by=self.user, title="Latency spike"
        )

    def test_serializes_the_list_representation(self) -> None:
        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert result["trigger"] is not None
        assert result["trigger"]["type"] == "user"
        user_trigger = cast(NotebookUserTriggerResponse, result["trigger"])
        assert user_trigger["user"]["id"] == str(self.user.id)
        assert user_trigger["user"]["email"] == self.user.email
        assert result == {
            "id": str(self.notebook.id),
            "title": "Latency spike",
            "summary": None,
            "summaryDescription": None,
            "status": self.notebook.status,
            "sourceType": "manual",
            "createdBy": str(self.user.id),
            "creator": {"type": "user", "id": str(self.user.id)},
            "dateCreated": self.notebook.date_added,
            "dateUpdated": self.notebook.date_updated,
            "version": 1,
            "blockCount": 0,
            "isFavorited": False,
            "orchestration": None,
            "trigger": user_trigger,
        }

    def test_serializes_account_and_missing_creators(self) -> None:
        account = self.create_service_account(organization=self.organization, id=910001)
        self.notebook.update(created_by_id=None, created_by_service_account_id=account.id)

        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert result["createdBy"] is None
        assert result["creator"] == {"type": "service_account", "id": str(account.id)}

        self.notebook.update(created_by_service_account_id=None)
        result = serialize(self.notebook, self.user, NotebookSerializer())
        assert result["creator"] is None
        assert result["trigger"] is None

    def test_attributes_the_automation_run_that_started_it(self) -> None:
        account = self.create_service_account(organization=self.organization)
        self.notebook.update(created_by_id=None, created_by_service_account_id=account.id)
        config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            service_account_id=account.id,
        )
        assert config.backing_workflow is not None
        config.backing_workflow.update(name="Checkout latency")
        first_run = Factories.create_seer_workflow_run(self.organization, workflow_config=config)
        later_run = Factories.create_seer_workflow_run(self.organization, workflow_config=config)
        for run in (first_run, later_run):
            Factories.create_seer_workflow_output_link(
                Factories.create_seer_workflow_run_execution(run), notebook=self.notebook
            )

        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert result["trigger"] == {
            "type": "automation",
            "automation": {
                "id": str(config.id),
                "name": "Checkout latency",
                "strategy": SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
                "isDeleted": False,
            },
            "runId": str(first_run.id),
        }

    def test_keeps_the_automation_after_it_is_deleted(self) -> None:
        with outbox_runner():
            account = self.create_service_account(organization=self.organization)
        self.notebook.update(created_by_id=None, created_by_service_account_id=account.id)
        config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            service_account_id=account.id,
        )
        assert config.backing_workflow is not None
        config.backing_workflow.update(name="Weekly errors")
        run = Factories.create_seer_workflow_run(self.organization, workflow_config=config)
        SeerWorkflowRunLifecycle(run_id=run.id, organization_id=self.organization.id).link_output(
            execution_id=Factories.create_seer_workflow_run_execution(run).id,
            notebook_id=self.notebook.id,
            started_notebook=True,
        )
        config.backing_workflow.update(name="Daily errors")
        self.notebook.refresh_from_db()

        automation = {
            "id": str(config.id),
            "name": "Daily errors",
            "strategy": SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
            "isDeleted": False,
        }
        trigger = {"type": "automation", "automation": automation, "runId": str(run.id)}
        assert serialize(self.notebook, self.user, NotebookSerializer())["trigger"] == trigger

        with outbox_runner():
            SeerWorkflow(config_id=config.id, organization_id=self.organization.id).delete()

        assert serialize(self.notebook, self.user, NotebookSerializer())["trigger"] == {
            **trigger,
            "automation": {**automation, "name": "Weekly errors", "isDeleted": True},
        }

    def test_keeps_the_user_who_started_it_when_an_automation_reuses_it(self) -> None:
        self.link_to_automation_run(self.notebook)

        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert result["trigger"] is not None
        assert result["trigger"]["type"] == "user"

    def test_does_not_credit_an_automation_that_reuses_another_accounts_notebook(self) -> None:
        # For example, a run that a service account started through the workflow runs API.
        api_account = self.create_service_account(organization=self.organization, name="api")
        self.notebook.update(created_by_id=None, created_by_service_account_id=api_account.id)
        config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            service_account_id=self.create_service_account(organization=self.organization).id,
        )
        run = Factories.create_seer_workflow_run(self.organization, workflow_config=config)
        Factories.create_seer_workflow_output_link(
            Factories.create_seer_workflow_run_execution(run), notebook=self.notebook
        )

        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert result["trigger"] is None

    def test_ignores_runs_from_other_organizations_and_without_a_config(self) -> None:
        account = self.create_service_account(organization=self.organization)
        self.notebook.update(created_by_id=None, created_by_service_account_id=account.id)
        other_organization = self.create_organization()
        other_config = Factories.create_seer_workflow_config(
            other_organization,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            service_account_id=account.id,
        )
        for run in (
            Factories.create_seer_workflow_run(other_organization, workflow_config=other_config),
            Factories.create_seer_workflow_run(self.organization),
        ):
            Factories.create_seer_workflow_output_link(
                Factories.create_seer_workflow_run_execution(run), notebook=self.notebook
            )

        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert result["trigger"] is None

    def test_attributes_the_detector_that_started_it(self) -> None:
        detector = self.create_detector(
            project=self.project, name="Checkout latency", type=DetectorType.ANOMALY_DETECTION
        )
        notebook = self.create_detector_notebook(detector.id)

        result = serialize(notebook, self.user, NotebookSerializer())

        assert result["trigger"] == {
            "type": "detector",
            "detector": {
                "id": str(detector.id),
                "name": "Checkout latency",
                "type": DetectorType.ANOMALY_DETECTION,
            },
        }

    def test_keeps_the_detector_after_it_is_deleted(self) -> None:
        detector = self.create_detector(project=self.project, type=DetectorType.ANOMALY_DETECTION)
        detector_id = detector.id
        notebook = self.create_detector_notebook(detector_id)
        detector.delete()

        result = serialize(notebook, self.user, NotebookSerializer())

        assert result["trigger"] == {
            "type": "detector",
            "detector": {"id": str(detector_id), "name": None, "type": None},
        }

    def test_does_not_name_another_organizations_detector(self) -> None:
        other_project = self.create_project(organization=self.create_organization())
        detector = self.create_detector(project=other_project, type=DetectorType.ANOMALY_DETECTION)
        notebook = self.create_detector_notebook(detector.id)

        result = serialize(notebook, self.user, NotebookSerializer())

        assert result["trigger"] == {
            "type": "detector",
            "detector": {"id": str(detector.id), "name": None, "type": None},
        }

    def test_a_user_who_created_a_detector_notebook_started_it(self) -> None:
        detector = self.create_detector(project=self.project, type=DetectorType.ANOMALY_DETECTION)
        notebook = self.create_detector_notebook(detector.id, created_by=self.user)

        result = serialize(notebook, self.user, NotebookSerializer())

        assert result["trigger"] is not None
        assert result["trigger"]["type"] == "user"

    def test_serializes_compact_orchestration_state_without_a_mode(self) -> None:
        heartbeat = timezone.now()
        self.create_investigation_orchestration_run(
            investigation=self.notebook,
            phase="investigating",
            status="processing",
            notebook_revision=4,
            heartbeat_at=heartbeat,
        )

        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert "mode" not in result
        assert result["orchestration"] == {
            "phase": "investigating",
            "status": "processing",
            "heartbeatAt": heartbeat,
            "notebookRevision": 4,
        }

    def test_a_source_type_without_a_producer_has_no_orchestration_state(self) -> None:
        self.create_investigation_orchestration_run(investigation=self.notebook)

        Notebook.objects.filter(id=self.notebook.id).update(
            source_type="unregistered", source_key="unregistered:1", source_revision=1
        )
        self.notebook.refresh_from_db()

        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert result["orchestration"] is None

    def test_counts_only_active_blocks(self) -> None:
        self.create_notebook_block(notebook=self.notebook, position=0)
        deleted = self.create_notebook_block(notebook=self.notebook, position=1)
        deleted.update(deleted_at=self.notebook.date_added)

        result = serialize(self.notebook, self.user, NotebookSerializer())

        assert result["blockCount"] == 1

    def test_reports_the_viewers_own_favorite(self) -> None:
        other_user = self.create_user()
        self.create_notebook_favorite(notebook=self.notebook, user=other_user)

        assert not serialize(self.notebook, self.user, NotebookSerializer())["isFavorited"]
        assert serialize(self.notebook, other_user, NotebookSerializer())["isFavorited"]

    def test_is_registered_for_bare_serialize_calls(self) -> None:
        assert serialize(self.notebook, self.user) == serialize(
            self.notebook, self.user, NotebookSerializer()
        )

    def test_query_count_does_not_grow_with_the_number_of_notebooks(self) -> None:
        account = self.create_service_account(organization=self.organization)
        for index in range(3):
            self.create_listed_notebook(f"First {index}", created_by_service_account_id=account.id)
        self.create_listed_detector_notebook()

        first_batch = list(Notebook.objects.filter(organization=self.organization))
        serialize(
            first_batch,
            self.user,
            NotebookSerializer(),
        )
        with (
            CaptureQueriesContext(connections[router.db_for_read(Notebook)]) as first_queries,
            CaptureQueriesContext(connections[router.db_for_read(User)]) as first_user_queries,
        ):
            serialize(
                first_batch,
                self.user,
                NotebookSerializer(),
            )

        for index in range(3, 9):
            self.create_listed_notebook(f"Second {index}", created_by_service_account_id=account.id)
        # Each creator is a different user, so the creator lookup is batched too.
        for index in range(9, 12):
            self.create_listed_notebook(f"Second {index}", created_by=self.create_user())
        # And each detector notebook names a different detector.
        for _ in range(3):
            self.create_listed_detector_notebook()

        second_batch = list(Notebook.objects.filter(organization=self.organization))
        # Users are read from the control database, so count its queries too.
        with (
            CaptureQueriesContext(connections[router.db_for_read(Notebook)]) as second_queries,
            CaptureQueriesContext(connections[router.db_for_read(User)]) as second_user_queries,
        ):
            results = serialize(
                second_batch,
                self.user,
                NotebookSerializer(),
            )

        assert len(second_batch) > len(first_batch)
        assert len(second_queries.captured_queries) == len(first_queries.captured_queries)
        assert len(second_user_queries.captured_queries) == len(first_user_queries.captured_queries)
        counts = sorted(result["blockCount"] for result in results)
        # Only the setUp investigation has no blocks; every created one has exactly one.
        assert counts == [0] + [1] * (len(second_batch) - 1)
        assert (
            sum(result["orchestration"] is not None for result in results) == len(second_batch) - 1
        )
        assert (
            sorted(result["trigger"]["type"] for result in results)
            == ["automation"] * 9 + ["detector"] * 4 + ["user"] * 4
        )

    def create_listed_notebook(self, title: str, **kwargs: Any) -> None:
        notebook = self.create_notebook(organization=self.organization, title=title, **kwargs)
        self.create_notebook_block(notebook=notebook, position=0)
        self.create_notebook_favorite(notebook=notebook, user=self.user)
        self.create_investigation_orchestration_run(investigation=notebook)
        self.link_to_automation_run(notebook)

    def create_listed_detector_notebook(self) -> None:
        detector = self.create_detector(project=self.project, type=DetectorType.ANOMALY_DETECTION)
        notebook = self.create_detector_notebook(detector.id)
        self.create_notebook_block(notebook=notebook, position=0)
        self.create_notebook_favorite(notebook=notebook, user=self.user)
        self.create_investigation_orchestration_run(investigation=notebook)

    def create_detector_notebook(self, detector_id: int, **kwargs: Any) -> Notebook:
        occurrence_id = uuid4().hex
        return self.create_notebook(
            organization=self.organization,
            source_type=NotebookSourceType.DETECTOR,
            source_key=occurrence_id,
            source_revision=1,
            source={
                "type": NotebookSourceType.DETECTOR,
                "ref": {"detectorId": detector_id, "occurrenceId": occurrence_id},
            },
            **kwargs,
        )

    def link_to_automation_run(self, notebook: Notebook) -> None:
        # Automations create their notebooks as their config's service account.
        config = Factories.create_seer_workflow_config(
            self.organization,
            strategy=SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
            service_account_id=notebook.created_by_service_account_id,
        )
        run = Factories.create_seer_workflow_run(self.organization, workflow_config=config)
        Factories.create_seer_workflow_output_link(
            Factories.create_seer_workflow_run_execution(run), notebook=notebook
        )


class NotebookDetailsSerializerTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.notebook = self.create_notebook(
            organization=self.organization, created_by=self.user, title="Investigation"
        )
        self.create_notebook_project(notebook=self.notebook, project=self.project)
        self.block = self.create_notebook_block(notebook=self.notebook, position=0)

    def serialize_detail(self) -> NotebookDetailsSerializerResponse:
        return serialize(
            self.notebook,
            self.user,
            NotebookDetailsSerializer(),
        )

    def test_extends_the_list_representation(self) -> None:
        listed = serialize(self.notebook, self.user, NotebookSerializer())
        detail = self.serialize_detail()

        # cast to a plain dict: a TypedDict cannot be indexed by a variable key
        detail_items: dict[str, Any] = dict(detail)
        assert set(listed) < set(detail_items)
        for key, value in listed.items():
            assert detail_items[key] == value

    def test_serializes_nested_collections(self) -> None:
        self.notebook.update(
            summary="Errors crossed alert threshold",
            summary_description="Checkout failures increased.\nRoll back the latest release.",
        )
        detail = self.serialize_detail()

        assert detail["summary"] == "Errors crossed alert threshold"
        assert detail["summaryDescription"] == (
            "Checkout failures increased.\nRoll back the latest release."
        )
        assert detail["projectIds"] == [self.project.id]
        assert detail["parameters"] == []
        assert [block["id"] for block in detail["blocks"]] == [str(self.block.id)]

    def test_orders_blocks_by_position(self) -> None:
        second = self.create_notebook_block(notebook=self.notebook, position=1)
        third = self.create_notebook_block(notebook=self.notebook, position=2)

        detail = self.serialize_detail()

        assert [block["id"] for block in detail["blocks"]] == [
            str(self.block.id),
            str(second.id),
            str(third.id),
        ]

    def test_omits_soft_deleted_blocks(self) -> None:
        deleted = self.create_notebook_block(notebook=self.notebook, position=1)
        deleted.update(deleted_at=self.notebook.date_added)

        detail = self.serialize_detail()

        assert [block["id"] for block in detail["blocks"]] == [str(self.block.id)]

    def test_reports_no_template_for_a_manual_notebook(self) -> None:
        detail = self.serialize_detail()

        assert detail["template"] is None
        assert detail["source"]["type"] == "manual"

    def test_includes_block_output(self) -> None:
        execution = self.create_notebook_block_execution(
            block=self.block,
            executor="code_mode",
            block_version=1,
            input_fingerprint="f" * 64,
            status=NotebookBlockExecutionStatus.COMPLETED,
            result={"schemaVersion": 1},
        )
        self.create_notebook_block_execution_project(execution=execution, project=self.project)
        self.block.update(current_execution=execution, result_execution=execution)

        assert self.serialize_detail()["blocks"][0]["outputStatus"] == "available"
        assert self.serialize_detail()["blocks"][0]["output"] == {"schemaVersion": 1}

    def test_query_count_is_constant_for_a_bare_queryset(self) -> None:
        def build(index: int) -> Notebook:
            notebook = self.create_notebook(organization=self.organization, title=f"Extra {index}")
            self.create_notebook_project(notebook=notebook, project=self.project)
            block = self.create_notebook_block(notebook=notebook, position=0)
            execution = self.create_notebook_block_execution(
                block=block,
                executor="code_mode",
                block_version=1,
                input_fingerprint="f" * 64,
                status=NotebookBlockExecutionStatus.COMPLETED,
                result={"schemaVersion": 1},
            )
            self.create_notebook_block_execution_project(execution=execution, project=self.project)
            block.update(
                current_execution=execution,
                content_execution=execution,
                result_execution=execution,
            )
            return notebook

        serializer = NotebookDetailsSerializer()
        first = [build(0)]

        with CaptureQueriesContext(connection) as one:
            serialize(first, self.user, serializer)

        many_notebooks = first + [build(index) for index in range(1, 5)]

        with CaptureQueriesContext(connection) as many:
            results = serialize(many_notebooks, self.user, serializer)

        assert len(results) == 5
        assert len(many.captured_queries) == len(one.captured_queries)


class NotebookActionRequestSerializationTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        kind = fake_action_kind()
        kind.start()
        self.addCleanup(kind.stop)
        self.detector = self.create_detector(project=self.project, type=MetricIssue.slug)
        self.notebook = self.create_notebook(
            organization=self.organization, created_by=self.user, title="Investigation"
        )
        self.orchestration_run = self.create_investigation_orchestration_run(
            investigation=self.notebook,
            source={"type": "breached_metric", "detectorId": str(self.detector.id)},
        )

    def action(self, **values: Any) -> dict[str, Any]:
        return {
            "kind": "update_detector",
            "detectorId": str(self.detector.id),
            "before": {"timeWindowSeconds": 300},
            "changes": {"timeWindowSeconds": 900},
            **values,
        }

    def add_request(self, key: str = "widen-window", **values: Any) -> NotebookActionRequest:
        action = values.pop("action", self.action())
        return self.create_notebook_action_request(
            notebook=self.notebook,
            key=key,
            action_kind=action["kind"] if action else None,
            action_payload=action,
            **values,
        )

    def serialize_requests(self) -> list[dict[str, Any]]:
        access = from_user(self.user, self.organization)
        detail = serialize(
            self.notebook,
            self.user,
            NotebookDetailsSerializer(access=access),
        )
        return detail["actionRequests"]

    def test_serializes_an_action_request(self) -> None:
        action_request = self.add_request(
            impact="Fewer alerts.", primary=True, anchor_type="block", anchor_id="b-1"
        )

        assert self.serialize_requests() == [
            {
                "id": str(action_request.id),
                "key": "widen-window",
                "reportRevision": 0,
                "primary": True,
                "anchor": {"type": "block", "id": "b-1", "blockId": None},
                "title": "An action request",
                "rationale": "Because it helps.",
                "impact": "Fewer alerts.",
                "state": "suggested",
                "reason": None,
                "action": self.action(),
                "canApply": True,
                "cannotApplyReason": None,
                "appliedBy": None,
                "appliedDetails": None,
                "dateApplied": None,
                "error": None,
                "followUp": None,
                "dateCreated": action_request.date_added,
            }
        ]

    def add_followed_up_request(self, key: str = "widen-window", **command: Any) -> None:
        sent = self.create_investigation_orchestration_command(
            orchestration_run=self.orchestration_run,
            request_id=uuid4(),
            actor_id=self.user.id,
            expected_workflow_version=1,
            resulting_workflow_version=2,
            **{
                "type": "recheck_action_requests",
                "payload": {"reportRevision": 0, "source": {"type": "manual"}},
                **command,
            },
        )
        self.add_request(
            key,
            state=NotebookActionRequestState.SUPERSEDED,
            error={"code": "stale", "current": {"timeWindowSeconds": 600}},
            followup_request_id=sent.request_id,
        )

    def test_shows_the_follow_up_sentry_sent(self) -> None:
        self.add_followed_up_request()

        (serialized,) = self.serialize_requests()

        assert serialized["followUp"] == {
            "status": "accepted",
            "reason": None,
            "rerun": None,
            "retryable": False,
        }

    def test_a_source_type_without_a_producer_has_no_follow_up(self) -> None:
        self.add_followed_up_request()

        Notebook.objects.filter(id=self.notebook.id).update(
            source_type="unregistered", source_key="unregistered:1", source_revision=1
        )
        self.notebook.refresh_from_db()

        (serialized,) = self.serialize_requests()

        assert serialized["followUp"] is None

    def test_a_follow_up_seer_turned_down_has_seers_code(self) -> None:
        self.add_followed_up_request(
            status=InvestigationOrchestrationCommandStatus.FAILED,
            error={
                "code": "seer_command_dispatch_failed",
                "reason": "action_requests_report_changed",
                "retryable": False,
            },
        )

        (serialized,) = self.serialize_requests()

        assert serialized["followUp"] == {
            "status": "failed",
            "reason": "action_requests_report_changed",
            "rerun": None,
            "retryable": False,
        }

    def test_a_re_run_seer_dropped_says_so(self) -> None:
        self.add_followed_up_request(
            type="rerun_after_connection",
            payload={"provider": "datadog"},
            status=InvestigationOrchestrationCommandStatus.FAILED,
            rerun=InvestigationOrchestrationRerun.SKIPPED,
            error={"code": "rerun_skipped", "reason": "run_failed"},
        )

        (serialized,) = self.serialize_requests()

        assert serialized["followUp"] == {
            "status": "failed",
            "reason": "run_failed",
            "rerun": "skipped",
            "retryable": False,
        }

    def test_an_undelivered_old_engine_follow_up_cannot_be_retried(self) -> None:
        self.add_followed_up_request(
            status=InvestigationOrchestrationCommandStatus.FAILED,
            error={
                "code": "seer_command_dispatch_failed",
                "dispatchReason": "actor_access_denied",
                "retryable": True,
            },
        )

        (serialized,) = self.serialize_requests()

        assert serialized["followUp"] == {
            "status": "failed",
            "reason": None,
            "rerun": None,
            "retryable": False,
        }

    def test_a_re_check_behind_an_undelivered_command_cannot_be_tried_again(self) -> None:
        self.add_followed_up_request(
            status=InvestigationOrchestrationCommandStatus.FAILED,
            error={"code": "earlier_command_failed"},
        )

        (serialized,) = self.serialize_requests()

        assert serialized["followUp"]["retryable"] is False

    def test_block_anchors_point_at_the_live_block(self) -> None:
        live = self.create_notebook_block(notebook=self.notebook, position=0, producer_key="cause")
        self.create_notebook_block(
            notebook=self.notebook,
            position=1,
            producer_key="removed",
            deleted_at=timezone.now(),
        )
        for key, anchor_id in [("live", "cause"), ("gone", "removed")]:
            self.add_request(key, anchor_type="block", anchor_id=anchor_id)
        self.add_request("hypothesis", anchor_type="hypothesis", anchor_id="h-1")
        self.add_request("same-id", anchor_type="hypothesis", anchor_id="cause")

        assert [row["anchor"] for row in self.serialize_requests()] == [
            {"type": "block", "id": "cause", "blockId": str(live.id)},
            {"type": "block", "id": "removed", "blockId": None},
            {"type": "hypothesis", "id": "h-1", "blockId": None},
            {"type": "hypothesis", "id": "cause", "blockId": None},
        ]

    def test_serializes_requests_without_a_known_action(self) -> None:
        self.add_request(action=None, primary=True)
        self.add_request("task", action={"kind": "seer_task", "prompt": "Add spans"})

        assert [
            (row["action"], row["canApply"], row["cannotApplyReason"])
            for row in self.serialize_requests()
        ] == [
            (None, False, "unsupported_action"),
            ({"kind": "seer_task", "prompt": "Add spans"}, False, "unsupported_action"),
        ]

    def test_orders_the_newest_report_first_and_omits_superseded_requests(self) -> None:
        old_primary = self.add_request(
            "old-primary",
            producer_revision=0,
            primary=True,
            state=NotebookActionRequestState.WITHDRAWN,
        )
        older = self.add_request("older", producer_revision=0)
        self.add_request("superseded", state=NotebookActionRequestState.SUPERSEDED)
        stale = self.add_request(
            "stale",
            producer_revision=0,
            state=NotebookActionRequestState.SUPERSEDED,
            error={"code": "stale", "current": {"timeWindowSeconds": 600}},
            followup_request_id=uuid4(),
        )
        self.add_request(
            "dropped-stale",
            producer_revision=0,
            state=NotebookActionRequestState.SUPERSEDED,
            error={"code": "stale", "current": {"timeWindowSeconds": 600}},
        )
        newer = self.add_request("newer", producer_revision=1)
        primary = self.add_request("primary", producer_revision=1, primary=True)

        assert [row["id"] for row in self.serialize_requests()] == [
            str(primary.id),
            str(newer.id),
            str(old_primary.id),
            str(older.id),
            str(stale.id),
        ]

    def test_serializes_who_applied_it_failures_and_withdrawals(self) -> None:
        now = timezone.now()
        self.add_request(
            state=NotebookActionRequestState.APPLIED,
            applied_by_id=self.user.id,
            date_applied=now,
            applied_details={"provider": "datadog", "rerun": None},
        )
        self.add_request(
            "failed",
            state=NotebookActionRequestState.FAILED,
            error={"code": "validation_failed", "detail": {"dataSources": ["Bad window."]}},
        )
        self.add_request(
            "withdrawn",
            state=NotebookActionRequestState.WITHDRAWN,
            reason="The spikes are real.",
        )

        applied, failed, withdrawn = self.serialize_requests()

        assert applied["appliedBy"] is not None
        assert applied["appliedBy"]["id"] == str(self.user.id)
        assert applied["appliedDetails"] == {"provider": "datadog", "rerun": None}
        assert applied["dateApplied"] == now
        assert failed["state"] == "failed"
        assert failed["error"] == {
            "code": "validation_failed",
            "detail": {"dataSources": ["Bad window."]},
        }
        assert (withdrawn["state"], withdrawn["reason"]) == ("withdrawn", "The spikes are real.")
        assert withdrawn["cannotApplyReason"] == "not_suggested"

    def test_shows_no_applier_once_the_user_is_gone(self) -> None:
        self.add_request(
            state=NotebookActionRequestState.APPLIED,
            applied_by_id=None,
            applied_details={"provider": "datadog", "rerun": None},
        )

        (applied,) = self.serialize_requests()

        assert applied["appliedBy"] is None

    def test_query_count_does_not_grow_with_action_requests(self) -> None:
        self.add_request("first-suggestion")
        self.add_request(
            state=NotebookActionRequestState.APPLIED,
            applied_by_id=self.user.id,
            date_applied=timezone.now(),
            applied_details={"fields": ["highThreshold"]},
        )
        self.add_request("connect", action={"kind": "connect_telemetry", "provider": "datadog"})
        # Warm per-organization caches, such as organization options, so both captures
        # count only the queries that the serializer runs per request.
        self.serialize_requests()
        with CaptureQueriesContext(connection) as one:
            self.serialize_requests()

        other = self.create_user()
        self.add_request("second")
        self.add_request(
            "third",
            state=NotebookActionRequestState.APPLIED,
            applied_by_id=other.id,
            date_applied=timezone.now(),
            applied_details={"fields": ["highThreshold"]},
        )
        self.add_request("connect-gcp", action={"kind": "connect_telemetry", "provider": "gcp"})
        for index in range(3):
            self.add_request(f"older-{index}", producer_revision=1)
        with CaptureQueriesContext(connection) as many:
            assert len(self.serialize_requests()) == 9

        assert len(many.captured_queries) == len(one.captured_queries)

    def add_connect_request(self) -> None:
        self.add_request(
            "connect-datadog", action={"kind": "connect_telemetry", "provider": "datadog"}
        )

    @with_feature("organizations:seer-infra-telemetry")
    def test_a_manager_can_connect_a_provider_that_is_not_connected_yet(self) -> None:
        self.add_connect_request()

        (serialized,) = self.serialize_requests()

        assert (serialized["canApply"], serialized["cannotApplyReason"]) == (True, None)

    @with_feature("organizations:seer-infra-telemetry")
    def test_members_who_cannot_install_integrations_cannot_connect(self) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.add_connect_request()

        assert self.cannot_apply_reason(member) == "permission_denied"

    def test_providers_cannot_be_connected_without_infra_telemetry(self) -> None:
        self.add_connect_request()

        assert self.cannot_apply_reason() == "unsupported_action"

    def serialize_for(self, user: Any) -> list[dict[str, Any]]:
        access = from_user(user, self.organization)
        detail = serialize(
            self.notebook,
            user,
            NotebookDetailsSerializer(access=access),
        )
        return detail["actionRequests"]

    def cannot_apply_reason(self, user: Any = None) -> str | None:
        reason = self.serialize_for(user or self.user)[0]["cannotApplyReason"]
        return reason if isinstance(reason, str) else None

    def test_an_editor_can_apply_a_suggestion(self) -> None:
        self.add_request()

        (serialized,) = self.serialize_for(self.user)
        assert serialized["action"] == self.action()
        assert (serialized["canApply"], serialized["cannotApplyReason"]) == (True, None)

    def test_archived_notebooks_cannot_apply(self) -> None:
        self.add_request()
        self.notebook.update(status=NotebookStatus.ARCHIVED)

        assert self.cannot_apply_reason() == "investigation_archived"

    def test_requests_that_are_not_suggested_cannot_apply(self) -> None:
        self.add_request(state=NotebookActionRequestState.FAILED)

        assert self.cannot_apply_reason() == "not_suggested"

    def test_unknown_action_kinds_cannot_apply(self) -> None:
        self.add_request(action={"kind": "seer_task", "prompt": "Add retry spans"})

        (serialized,) = self.serialize_for(self.user)
        assert serialized["action"] == {"kind": "seer_task", "prompt": "Add retry spans"}
        assert (serialized["canApply"], serialized["cannotApplyReason"]) == (
            False,
            "unsupported_action",
        )

    def test_the_kind_decides_suggested_requests(self) -> None:
        action_request = self.add_request(action=fake_action())
        access = from_user(self.user, self.organization)
        kind = ACTION_KINDS["test_kind"]
        assert isinstance(kind, RecordingKind)

        (serialized,) = serialize(
            self.notebook, self.user, NotebookDetailsSerializer(access=access)
        )["actionRequests"]

        assert (serialized["canApply"], serialized["cannotApplyReason"]) == (True, None)
        assert kind.checked == [([action_request.id], [self.notebook.id], access, self.user)]

    def test_nothing_can_apply_without_access(self) -> None:
        action_request = self.add_request(action=fake_action())
        kind = ACTION_KINDS["test_kind"]
        assert isinstance(kind, RecordingKind)

        serialized = serialize(action_request, self.user)

        assert (serialized["canApply"], serialized["cannotApplyReason"]) == (False, "no_access")
        assert kind.checked == []

    def test_dynamic_monitors_cannot_apply(self) -> None:
        self.add_request()
        self.detector.update(config={"detection_type": "dynamic"})

        assert self.cannot_apply_reason() == "dynamic_detector"

    def test_each_suggestion_gets_the_reason_for_its_own_monitor(self) -> None:
        other = self.create_detector(project=self.project, type=MetricIssue.slug)
        self.add_request("own-monitor")
        self.add_request("other-monitor", action=self.action(detectorId=str(other.id)))

        reasons = {row["key"]: row["cannotApplyReason"] for row in self.serialize_for(self.user)}

        assert reasons == {"own-monitor": None, "other-monitor": "not_target_detector"}

    def test_only_the_source_detector_can_be_changed(self) -> None:
        other = self.create_detector(project=self.project, type=MetricIssue.slug)
        self.add_request(action=self.action(detectorId=str(other.id)))

        assert self.cannot_apply_reason() == "not_target_detector"

    def test_missing_detectors_cannot_apply(self) -> None:
        self.add_request()
        self.detector.update(status=ObjectStatus.PENDING_DELETION)

        assert self.cannot_apply_reason() == "detector_not_found"

    def test_detectors_in_other_organizations_cannot_apply(self) -> None:
        other_project = self.create_project(organization=self.create_organization())
        foreign = self.create_detector(project=other_project, type=MetricIssue.slug)
        self.notebook.orchestration_run.update(
            source={"type": "breached_metric", "detectorId": str(foreign.id)}
        )
        self.add_request(action=self.action(detectorId=str(foreign.id)))

        assert self.cannot_apply_reason() == "detector_not_found"

    def test_users_who_cannot_edit_the_detector_cannot_apply(self) -> None:
        self.organization.update_option("sentry:alerts_member_write", False)
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        self.add_request()

        assert self.cannot_apply_reason(member) == "permission_denied"

    @with_feature("organizations:team-roles")
    def test_query_count_does_not_grow_with_suggestions(self) -> None:
        self.organization.update_option("sentry:alerts_member_write", False)
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        team = self.create_team(organization=self.organization)
        self.project.add_team(team)
        self.create_team_membership(team=team, user=member, role="admin")
        self.add_request()
        self.add_followed_up_request("followed-up")
        with CaptureQueriesContext(connection) as one:
            serialized = {item["key"]: item for item in self.serialize_for(member)}
        assert serialized["widen-window"]["canApply"] is True

        self.add_followed_up_request("second-followed-up")
        self.add_request("second")
        self.add_request("third")
        for index in range(5):
            self.add_request(f"applied-{index}", state=NotebookActionRequestState.APPLIED)
        with CaptureQueriesContext(connection) as many:
            assert len(self.serialize_for(member)) == 10

        assert len(many.captured_queries) == len(one.captured_queries)
