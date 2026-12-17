from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest import mock
from uuid import UUID, uuid4, uuid5

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.investigations.models import InvestigationOrchestrationRun
from sentry.investigations.services.orchestration import breached_metric_orchestration_source
from sentry.investigations.services.workflow_runtime import create_run
from sentry.issues.action_log.types import GroupActionActor, InvestigationStartedAction
from sentry.models.groupopenperiod import GroupOpenPeriod
from sentry.notebooks.models import Notebook, NotebookSourceType, NotebookWorkflowRun
from sentry.notebooks.services.workflow import open_workflow_notebook
from sentry.seer.anomaly_detection.types import (
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import SnubaQuery
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.action_log import capture_action_log
from sentry.testutils.helpers.features import with_feature
from sentry.viewer_context import Actor, ActorType, ViewerContext, encode_viewer_context
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.types import DetectorPriorityLevel

FEATURE = "organizations:investigations"
SECRET = "candidates-service-test-key-for-signed-requests"


@with_feature(FEATURE)
class OrganizationInvestigationCandidatesTest(APITestCase):
    start_route = "sentry-api-0-organization-investigations"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.candidates_url = reverse(
            "sentry-api-0-organization-investigation-candidates",
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        self.start_url = reverse(
            self.start_route,
            kwargs={"organization_id_or_slug": self.organization.slug},
        )
        seer = mock.patch(
            "sentry.investigations.services.workflow_client.forward_workflow_request",
            return_value=Response({}, status=202),
        )
        seer.start()
        self.addCleanup(seer.stop)

    def create_metric_open_period(
        self,
        *,
        detection_type: AlertRuleDetectionType = AlertRuleDetectionType.STATIC,
        condition_type: Condition = Condition.GREATER,
        condition_comparison: Any = 100,
        comparison_delta: int | None = None,
    ) -> tuple[Any, GroupOpenPeriod]:
        group = self.create_group(
            project=self.project,
            type=MetricIssue.type_id,
            message="Checkout error spike",
        )
        open_period = GroupOpenPeriod.objects.get(group=group, date_ended__isnull=True)
        query = create_snuba_query(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            query="is:unresolved",
            aggregate="count()",
            time_window=timedelta(minutes=5),
            resolution=timedelta(minutes=1),
            environment=None,
        )
        subscription = create_snuba_subscription(
            project=self.project, subscription_type="incidents", snuba_query=query
        )
        data_source = self.create_data_source(
            organization=self.organization,
            source_id=str(subscription.id),
            type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION,
        )
        condition_group = self.create_data_condition_group(organization=self.organization)
        self.create_data_condition(
            condition_group=condition_group,
            type=condition_type,
            comparison=condition_comparison,
            condition_result=DetectorPriorityLevel.HIGH,
        )
        if condition_type != Condition.ANOMALY_DETECTION:
            resolve_condition_type = (
                Condition.LESS_OR_EQUAL
                if condition_type in {Condition.GREATER, Condition.GREATER_OR_EQUAL}
                else Condition.GREATER_OR_EQUAL
            )
            self.create_data_condition(
                condition_group=condition_group,
                type=resolve_condition_type,
                comparison=condition_comparison,
                condition_result=DetectorPriorityLevel.OK,
            )
        detector = self.create_detector(
            project=self.project,
            type=MetricIssue.slug,
            config={
                "detection_type": detection_type.value,
                **({"comparison_delta": comparison_delta} if comparison_delta is not None else {}),
            },
            workflow_condition_group=condition_group,
            name="Checkout errors",
        )
        self.create_data_source_detector(data_source=data_source, detector=detector)
        self.create_detector_group(detector=detector, group=group)
        return group, open_period

    def test_closed_membership_organizations_cannot_check_or_launch_candidates(self) -> None:
        group, open_period = self.create_metric_open_period()
        self.organization.flags.allow_joinleave = False
        self.organization.save()
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }

        candidate = self.client.post(
            self.candidates_url,
            {"sources": [source]},
            format="json",
        )
        assert candidate.status_code == 404

        launched = self.client.post(
            self.start_url,
            {"source": source},
            format="json",
        )
        assert launched.status_code == 404
        assert not Notebook.objects.filter(organization=self.organization).exists()

    def test_candidate_launches_the_exact_open_period(self) -> None:
        group, open_period = self.create_metric_open_period()
        ended_at = timezone.now() - timedelta(hours=1)
        open_period.update(
            date_started=ended_at - timedelta(hours=2),
            date_ended=ended_at,
        )
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        self.login_as(member)
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }
        candidate_payload = {"sources": [source]}

        response = self.client.post(self.candidates_url, candidate_payload, format="json")
        assert response.status_code == 200
        assert response.data == {"items": [{"status": "investigate"}]}

        launch_payload = {"source": source}
        launched = self.client.post(self.start_url, launch_payload, format="json")
        assert launched.status_code == 201, launched.data
        assert launched.data["source"]["ref"] == source["ref"]
        assert launched.data["source"]["snapshot"]["analysisWindow"]["end"] == ended_at.isoformat()
        assert launched.data["source"]["snapshot"]["monitor"]["detectionType"] == "static"
        assert launched.data["filters"] == {}
        investigation = Notebook.objects.get(id=launched.data["id"])
        assert investigation.source_type == NotebookSourceType.METRIC_OPEN_PERIOD
        assert investigation.source_key == f"v2:metric_open_period:{group.id}:{open_period.id}"
        assert investigation.filters == {}

        duplicate = self.client.post(self.start_url, launch_payload, format="json")
        assert duplicate.status_code == 200
        assert duplicate.data["id"] == launched.data["id"]
        assert Notebook.objects.count() == 1

        response = self.client.post(self.candidates_url, candidate_payload, format="json")
        assert response.data == {
            "items": [{"status": "investigate", "workflowInvestigationId": launched.data["id"]}]
        }

    def test_an_old_engine_notebook_does_not_block_a_new_investigation(self) -> None:
        group, open_period = self.create_metric_open_period()
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }
        notebook = self.create_notebook(
            organization=self.organization,
            source_type=NotebookSourceType.METRIC_OPEN_PERIOD,
            source=source,
            source_key=f"metric_open_period:{group.id}:{open_period.id}",
            source_revision=1,
        )
        self.create_investigation_orchestration_run(investigation=notebook)

        response = self.client.post(self.candidates_url, {"sources": [source]}, format="json")

        assert response.status_code == 200
        assert response.data == {"items": [{"status": "investigate"}]}

    def test_workflow_start_reopens_its_own_notebook(self) -> None:
        group, period = self.create_metric_open_period()
        end = timezone.now() - timedelta(minutes=1)
        period.update(date_started=end - timedelta(hours=1), date_ended=end)
        payload = {
            "source": {
                "type": "metric_open_period",
                "ref": {"groupId": str(group.id), "openPeriodId": str(period.id)},
            }
        }
        url = self.start_url + "?version=2"
        with self.feature({FEATURE: False}):
            assert self.client.post(url, payload, format="json").status_code == 404

        def accept(method: str, path: str, *, operation: str, data: dict[str, Any]) -> Response:
            assert (method, path, operation) == ("POST", "/runs", "runs")
            assert data["workflow"] == "breached_metrics"
            notebook_id = data["input"]["notebookId"]
            source = breached_metric_orchestration_source(
                Notebook.objects.get(id=notebook_id).source
            )
            assert data["input"] == {**source, "notebookId": notebook_id}
            run_id = str(uuid5(UUID(data["requestId"]), str(self.organization.id)))
            create_run(
                self.organization,
                {
                    "id": run_id,
                    "request_id": data["requestId"],
                    "workflow_id": run_id,
                    "organization_id": self.organization.id,
                    "max_attempts": 1,
                    "execution_identity": {
                        "actor_type": "user",
                        "actor_id": self.user.id,
                        "organization_id": self.organization.id,
                    },
                    "input": data["input"],
                    "status": "running",
                },
                {"name": "breached_metrics", "notebook": True},
                [],
                {"notebookId": notebook_id, "projectIds": [self.project.id]},
            )
            # Seer committed the run, but its HTTP acknowledgement was lost.
            return Response(status=502)

        with mock.patch(
            "sentry.investigations.services.workflow_client.forward_workflow_request",
            side_effect=accept,
        ) as start:
            beta = self.client.post(url, payload, format="json")
            assert beta.status_code == 201, beta.data
            assert "workflowLaunch" not in beta.data
            lookup = self.client.post(
                self.candidates_url, {"sources": [payload["source"]]}, format="json"
            )
            assert lookup.data["items"][0]["workflowInvestigationId"] == beta.data["id"]
            notebook = Notebook.objects.get(id=beta.data["id"])
            related_project = self.create_project(organization=self.organization)
            open_workflow_notebook(
                self.organization,
                NotebookWorkflowRun.objects.get(notebook=notebook).run_id,
                destination=notebook,
                creator={
                    "created_by_id": self.user.id,
                    "created_by_service_account_id": None,
                    "created_by_org_auth_token_id": None,
                },
                title=notebook.title,
                project_ids=[self.project.id, related_project.id],
            )
            second = self.client.post(url, payload, format="json")
            assert second.status_code == 200
            assert second.data["id"] == beta.data["id"]
            start.assert_called_once()
            detail = self.client.get(
                f"/api/0/organizations/{self.organization.slug}/notebooks/{beta.data['id']}/"
            )
            assert detail.data["workflowReport"]["active"]

    def test_direct_workflow_and_monitor_reuse_the_same_open_period_notebook(self) -> None:
        group, period = self.create_metric_open_period()
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(period.id)},
        }
        detector_id = group.detectorgroup_set.get().detector_id
        for seed in (
            {"metricIssueId": group.id, "openPeriodId": period.id},
            {"sentrySource": {**source, "snapshot": {"groupTitle": "untrusted"}}},
        ):
            run_id = str(uuid4())
            previous = NotebookWorkflowRun.objects.filter(organization=self.organization).first()
            destination: dict[str, Any] = {"projectIds": [self.project.id]}
            if previous:
                destination.update(
                    notebookId=previous.notebook_id, previousRunId=str(previous.run_id)
                )
            run, _ = create_run(
                self.organization,
                {
                    "id": run_id,
                    "request_id": str(uuid4()),
                    "workflow_id": str(uuid4()),
                    "organization_id": self.organization.id,
                    "execution_identity": {
                        "actor_type": "user",
                        "actor_id": self.user.id,
                        "organization_id": self.organization.id,
                    },
                    "input": {
                        "detector_id": detector_id,
                        "project_ids": [self.project.id],
                        "seed": seed,
                    },
                    "max_attempts": 1,
                    "status": "running",
                },
                {"name": "breached_metrics", "notebook": True},
                [],
                destination,
            )
            notebook = Notebook.objects.get(
                source_key=f"v2:metric_open_period:{group.id}:{period.id}"
            )
            assert run.checkpoint["notebook_id"] == notebook.id
            assert not NotebookWorkflowRun.objects.get(run_id=run.uuid).preserve_title
            assert notebook.source["snapshot"]["groupTitle"] == group.title
        with mock.patch(
            "sentry.investigations.services.workflow_client.forward_workflow_request"
        ) as start:
            response = self.client.post(
                self.start_url + "?version=2", {"source": source}, format="json"
            )
        assert response.status_code == 200, response.data
        assert response.data["id"] == str(notebook.id)
        start.assert_not_called()
        assert not InvestigationOrchestrationRun.objects.filter(investigation=notebook).exists()

    def test_retry_keeps_the_prepared_notebook_and_request_id(self) -> None:
        group, period = self.create_metric_open_period()
        payload = {
            "source": {
                "type": "metric_open_period",
                "ref": {"groupId": str(group.id), "openPeriodId": str(period.id)},
            }
        }
        url = self.start_url + "?version=2"
        with mock.patch(
            "sentry.investigations.services.workflow_client.forward_workflow_request",
            side_effect=[
                Response(status=502),
                Response({"detail": "Notebook access disabled."}, status=403),
            ],
        ) as start:
            first_response = self.client.post(url, payload, format="json")
            assert first_response.status_code == 201
            assert first_response.data["workflowLaunch"]["status"] == "unconfirmed"
            retry = self.client.post(url, payload, format="json")
            assert retry.status_code == 200
            assert retry.data["id"] == first_response.data["id"]
            detail = self.client.get(
                f"/api/0/organizations/{self.organization.slug}/notebooks/{retry.data['id']}/"
            )
            assert detail.data["workflowLaunch"] == {
                "status": "failed",
                "detail": "Notebook access disabled.",
            }
        first, second = (call.kwargs["data"] for call in start.call_args_list)
        assert first == second
        assert Notebook.objects.filter(organization=self.organization).count() == 1

    def test_metric_launch_rejects_an_inaccessible_extra_project(self) -> None:
        group, open_period = self.create_metric_open_period()
        foreign_project = self.create_project(organization=self.create_organization())
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }

        launched = self.client.post(
            self.start_url,
            {"source": source, "projectIds": [foreign_project.id]},
            format="json",
        )

        assert launched.status_code == 400
        assert launched.data == {"detail": "One or more projects are inaccessible."}
        assert not Notebook.objects.filter(organization=self.organization).exists()

    @mock.patch("sentry.notebooks.telemetry.sentry_sdk.metrics.count")
    def test_reusing_an_investigation_does_not_record_a_start(
        self, metrics_count: mock.MagicMock
    ) -> None:
        group, open_period = self.create_metric_open_period()
        launch_payload = {
            "source": {
                "type": "metric_open_period",
                "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
            }
        }
        launched = self.client.post(self.start_url, launch_payload, format="json")
        assert launched.status_code == 201, launched.data
        metrics_count.reset_mock()

        reused = self.client.post(self.start_url, launch_payload, format="json")

        assert reused.status_code == 200, reused.data
        assert (
            mock.call("investigations.started", 1, attributes=mock.ANY)
            not in metrics_count.mock_calls
        )

    @with_feature("organizations:investigations-issue-links")
    def test_launching_records_the_start_on_the_metric_issue(self) -> None:
        group, open_period = self.create_metric_open_period()
        launch_payload = {
            "source": {
                "type": "metric_open_period",
                "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
            }
        }

        with capture_action_log() as action_log:
            launched = self.client.post(self.start_url, launch_payload, format="json")
            reused = self.client.post(self.start_url, launch_payload, format="json")

        assert launched.status_code == 201, launched.data
        assert reused.status_code == 200, reused.data
        action_log.assert_logged(
            InvestigationStartedAction,
            group_id=group.id,
            actor=GroupActionActor.user(self.user.id),
            notebook_id=int(launched.data["id"]),
        )

    def test_metric_open_period_launches_a_workflow_notebook(self) -> None:
        group, open_period = self.create_metric_open_period()
        member = self.create_user()
        self.create_member(organization=self.organization, user=member, role="member", teams=[])
        self.login_as(member)
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }
        launched = self.client.post(
            self.start_url,
            {"source": source},
            format="json",
        )

        assert launched.status_code == 201, launched.data
        highlight = launched.data["source"]["highlightQuery"]
        assert highlight["projectId"] == str(group.project_id)
        assert (
            highlight["snubaQuery"]["aggregate"]
            == launched.data["source"]["snapshot"]["monitor"]["aggregate"]
        )
        assert launched.data["template"] is None
        assert launched.data["source"]["ref"] == source["ref"]
        investigation = Notebook.objects.get(id=launched.data["id"])
        assert investigation.source_type == NotebookSourceType.METRIC_OPEN_PERIOD
        assert not InvestigationOrchestrationRun.objects.filter(
            investigation=investigation
        ).exists()

        duplicate = self.client.post(self.start_url, {"source": source}, format="json")
        assert duplicate.status_code == 200, duplicate.data
        assert duplicate.data["id"] == launched.data["id"]

    def test_percent_detector_is_available(self) -> None:
        group, open_period = self.create_metric_open_period(
            detection_type=AlertRuleDetectionType.PERCENT,
            condition_comparison=150,
            comparison_delta=86_400,
        )
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }

        candidate = self.client.post(
            self.candidates_url,
            {"sources": [source]},
            format="json",
        )
        assert candidate.status_code == 200
        assert candidate.data == {"items": [{"status": "investigate"}]}

        launched = self.client.post(
            self.start_url,
            {"source": source},
            format="json",
        )
        assert launched.status_code == 201
        monitor = launched.data["source"]["snapshot"]["monitor"]
        assert monitor["detectionType"] == "percent"
        assert monitor["comparisonDeltaSeconds"] == 86_400
        assert monitor["direction"] == "above"
        assert monitor["conditions"] == [
            {
                "type": Condition.GREATER,
                "comparison": 150,
                "result": DetectorPriorityLevel.HIGH,
                "thresholdChangePercent": 50.0,
            },
            {
                "type": Condition.LESS_OR_EQUAL,
                "comparison": 150,
                "result": DetectorPriorityLevel.OK,
                "thresholdChangePercent": 50.0,
            },
        ]

    def test_below_percent_detector_snapshot(self) -> None:
        group, open_period = self.create_metric_open_period(
            detection_type=AlertRuleDetectionType.PERCENT,
            condition_type=Condition.LESS,
            condition_comparison=60,
            comparison_delta=86_400,
        )
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }

        launched = self.client.post(
            self.start_url,
            {"source": source},
            format="json",
        )

        assert launched.status_code == 201
        monitor = launched.data["source"]["snapshot"]["monitor"]
        assert monitor["detectionType"] == "percent"
        assert monitor["direction"] == "below"
        assert monitor["conditions"] == [
            {
                "type": Condition.LESS,
                "comparison": 60,
                "result": DetectorPriorityLevel.HIGH,
                "thresholdChangePercent": 40.0,
            },
            {
                "type": Condition.GREATER_OR_EQUAL,
                "comparison": 60,
                "result": DetectorPriorityLevel.OK,
                "thresholdChangePercent": 40.0,
            },
        ]

    def test_dynamic_detector_is_available(self) -> None:
        comparison = {
            "sensitivity": AnomalyDetectionSensitivity.HIGH,
            "seasonality": AnomalyDetectionSeasonality.AUTO,
            "threshold_type": AnomalyDetectionThresholdType.ABOVE_AND_BELOW,
        }
        group, open_period = self.create_metric_open_period(
            detection_type=AlertRuleDetectionType.DYNAMIC,
            condition_type=Condition.ANOMALY_DETECTION,
            condition_comparison=comparison,
        )
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }

        candidate = self.client.post(
            self.candidates_url,
            {"sources": [source]},
            format="json",
        )
        assert candidate.status_code == 200
        assert candidate.data == {"items": [{"status": "investigate"}]}

        launched = self.client.post(
            self.start_url,
            {"source": source},
            format="json",
        )
        assert launched.status_code == 201
        monitor = launched.data["source"]["snapshot"]["monitor"]
        assert monitor["detectionType"] == "dynamic"
        assert monitor["comparisonDeltaSeconds"] is None
        assert monitor["direction"] == "both"
        assert monitor["conditions"] == [
            {
                "type": Condition.ANOMALY_DETECTION,
                "comparison": comparison,
                "result": DetectorPriorityLevel.HIGH,
            }
        ]

    def test_inaccessible_source_is_unavailable(self) -> None:
        other_organization = self.create_organization()
        other_project = self.create_project(organization=other_organization)
        group = self.create_group(project=other_project, type=MetricIssue.type_id)
        open_period = GroupOpenPeriod.objects.get(group=group, date_ended__isnull=True)
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }

        response = self.client.post(
            self.candidates_url,
            {"sources": [source]},
            format="json",
        )
        assert response.status_code == 200
        assert response.data == {"items": [{"status": "unavailable"}]}

        response = self.client.post(
            self.start_url,
            {"source": source},
            format="json",
        )
        assert response.status_code == 404

    @override_settings(SEER_API_SHARED_SECRET=SECRET)
    def test_service_accounts_see_workflow_investigations(self) -> None:
        group, open_period = self.create_metric_open_period()
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }
        launched = self.client.post(self.start_url, {"source": source}, format="json")
        assert launched.status_code == 201, launched.data
        account = self.create_service_account(
            organization=self.organization, scope_list=["org:read"], all_projects=True
        )
        client = APIClient()
        client.credentials(
            HTTP_X_VIEWER_CONTEXT=encode_viewer_context(
                ViewerContext(
                    actor=Actor(type=ActorType.SERVICE_ACCOUNT, actor_id=account.id),
                    organization_id=self.organization.id,
                ),
                key=SECRET,
            )
        )

        response = client.post(self.candidates_url, {"sources": [source]}, format="json")

        assert response.status_code == 200, response.data
        [item] = response.data["items"]
        assert item["workflowInvestigationId"] == launched.data["id"]

    def test_members_without_project_membership_can_reuse_existing_investigations(self) -> None:
        group, open_period = self.create_metric_open_period()
        source = {
            "type": "metric_open_period",
            "ref": {"groupId": str(group.id), "openPeriodId": str(open_period.id)},
        }
        launch_payload = {"source": source}
        launched = self.client.post(self.start_url, launch_payload, format="json")
        assert launched.status_code == 201
        investigation = Notebook.objects.get(id=launched.data["id"])
        restricted_team = self.create_team(organization=self.organization)
        restricted_project = self.create_project(
            organization=self.organization, teams=[restricted_team]
        )
        self.create_notebook_project(notebook=investigation, project=restricted_project)
        viewer = self.create_user()
        self.create_member(organization=self.organization, user=viewer, role="member", teams=[])
        self.login_as(viewer)

        duplicate = self.client.post(self.start_url, launch_payload, format="json")
        assert duplicate.status_code == 200
        assert duplicate.data["id"] == str(investigation.id)
        assert Notebook.objects.count() == 1

        candidate = self.client.post(
            self.candidates_url,
            {"sources": [source]},
            format="json",
        )
        assert candidate.status_code == 200
        [item] = candidate.data["items"]
        assert item["workflowInvestigationId"] == str(investigation.id)
