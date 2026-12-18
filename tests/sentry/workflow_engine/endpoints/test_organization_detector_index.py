from collections.abc import Sequence
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.db.models import Q
from django.test import override_settings
from rest_framework.test import APIClient

from sentry import audit_log
from sentry.api.serializers import serialize
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.deletions.tasks.scheduled import run_scheduled_deletions
from sentry.grouping.grouptype import ErrorGroupType
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.models.alert_rule import AlertRule
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.models.environment import Environment
from sentry.models.project import Project
from sentry.monitors.grouptype import MonitorIncidentType
from sentry.monitors.models import Monitor
from sentry.monitors.utils import ensure_cron_detector
from sentry.quotas.base import SeatAssignmentResult
from sentry.search.utils import _HACKY_INVALID_USER
from sentry.seer import agent_token
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription, SnubaQuery
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.testutils.asserts import assert_org_audit_log_exists
from sentry.testutils.cases import APITestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.datetime import before_now
from sentry.testutils.helpers.features import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.silo import cell_silo_test
from sentry.testutils.skips import requires_kafka, requires_snuba
from sentry.uptime.grouptype import UptimeDomainCheckFailure
from sentry.uptime.models import UptimeSubscription, get_uptime_subscription
from sentry.uptime.subscriptions.subscriptions import disable_uptime_detector
from sentry.uptime.types import (
    DATA_SOURCE_UPTIME_SUBSCRIPTION,
)
from sentry.users.models.user import User
from sentry.utils.outcomes import Outcome
from sentry.workflow_engine.defaults.detectors import ensure_default_all_projects_detector
from sentry.workflow_engine.endpoints.organization_detector_index import convert_assignee_values
from sentry.workflow_engine.models import (
    AlertRuleDetector,
    DataConditionGroup,
    Detector,
)
from sentry.workflow_engine.models.detector_group import DetectorGroup
from sentry.workflow_engine.types import FeatureGate, WorkflowEngineAPIOperation
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType
from tests.sentry.workflow_engine.endpoints.test_helpers import (
    GATE_FEATURE,
    assert_querysets_unchanged,
    override_detector_api_availability,
)

pytestmark = pytest.mark.sentry_metrics

AGENT_TOKEN_SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"


class OrganizationDetectorIndexBaseTest(APITestCase):
    endpoint = "sentry-api-0-organization-detector-index"

    def create_agent_client(self, scopes: list[str]) -> APIClient:
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=scopes,
            session_id="detector-bulk-write",
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.environment = Environment.objects.create(
            organization_id=self.organization.id, name="production"
        )
        self.data_condition_group = self.create_data_condition_group(
            organization_id=self.organization.id,
            logic_type=DataConditionGroup.Type.ANY,
        )
        self.error_detector = self.create_detector(
            type=ErrorGroupType.slug, project=self.project, name="Error Monitor"
        )
        self.issue_stream_detector = self.create_detector(
            type=IssueStreamGroupType.slug, project=self.project, name="Issue Stream"
        )


@cell_silo_test
class OrganizationDetectorIndexGetTest(OrganizationDetectorIndexBaseTest):
    def test_discovery_exclusion_does_not_hide_existing_rows(self) -> None:
        with override_detector_api_availability(
            ErrorGroupType.slug, {WorkflowEngineAPIOperation.DISCOVER: False}
        ):
            response = self.get_success_response(
                self.organization.slug, qs_params={"id": [self.error_detector.id]}
            )
        assert [detector["id"] for detector in response.data] == [str(self.error_detector.id)]

    def test_simple(self) -> None:
        detector = self.create_detector(
            project=self.project, name="Test Detector", type=MetricIssue.slug
        )
        detector_2 = self.create_detector(
            project=self.project, name="Test Detector 2", type=MetricIssue.slug
        )
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id}
        )
        assert response.data == serialize(
            [self.error_detector, self.issue_stream_detector, detector, detector_2]
        )

        # Verify X-Hits header is present and correct
        assert "X-Hits" in response
        hits = int(response["X-Hits"])
        assert hits == 4

    def test_read_excluded_type_is_hidden_before_pagination(self) -> None:
        # per_page=1 catches exclusion applied after pagination, which returns an empty page
        self.create_detector(project=self.project, type=ErrorGroupType.slug)
        # LIST also requires GET, so denying either hides the type from the list
        for operation in (WorkflowEngineAPIOperation.LIST, WorkflowEngineAPIOperation.GET):
            with (
                self.subTest(operation=operation.value),
                override_detector_api_availability(ErrorGroupType.slug, {operation: False}),
            ):
                response = self.get_success_response(
                    self.organization.slug,
                    qs_params={"project": self.project.id, "per_page": 1},
                )
                assert [d["id"] for d in response.data] == [str(self.issue_stream_detector.id)]
                assert int(response["X-Hits"]) == 1

    def test_list_excluded_type_is_hidden_from_explicit_selections(self) -> None:
        type_slugs = [ErrorGroupType.slug, IssueStreamGroupType.slug]
        for qs_params in (
            {"project": self.project.id, "type": type_slugs},
            {"project": self.project.id, "query": f"type:[{','.join(type_slugs)}]"},
            {"id": [self.error_detector.id, self.issue_stream_detector.id]},
        ):
            with (
                self.subTest(qs_params=qs_params),
                override_detector_api_availability(
                    ErrorGroupType.slug, {WorkflowEngineAPIOperation.LIST: False}
                ),
            ):
                response = self.get_success_response(self.organization.slug, qs_params=qs_params)
                assert [d["id"] for d in response.data] == [str(self.issue_stream_detector.id)]
                assert int(response["X-Hits"]) == 1

    def test_get_feature_gate_controls_list_with_list_explicitly_allowed(self) -> None:
        with override_detector_api_availability(
            ErrorGroupType.slug,
            {
                WorkflowEngineAPIOperation.GET: FeatureGate(GATE_FEATURE),
                WorkflowEngineAPIOperation.LIST: True,
            },
        ):
            for enabled in (False, True):
                with self.subTest(feature_enabled=enabled), self.feature({GATE_FEATURE: enabled}):
                    response = self.get_success_response(
                        self.organization.slug, qs_params={"project": self.project.id}
                    )

                    expected_ids = {str(self.issue_stream_detector.id)}
                    if enabled:
                        expected_ids.add(str(self.error_detector.id))
                    assert {d["id"] for d in response.data} == expected_ids
                    assert int(response["X-Hits"]) == len(expected_ids)

    def test_write_exclusions_do_not_hide_detector_type_from_list(self) -> None:
        with override_detector_api_availability(
            ErrorGroupType.slug,
            {
                WorkflowEngineAPIOperation.POST: False,
                WorkflowEngineAPIOperation.PUT: False,
                WorkflowEngineAPIOperation.DELETE: False,
            },
        ):
            response = self.get_success_response(
                self.organization.slug, qs_params={"project": self.project.id}
            )

        assert [d["id"] for d in response.data] == [
            str(self.error_detector.id),
            str(self.issue_stream_detector.id),
        ]
        assert int(response["X-Hits"]) == 2

    def test_uptime_detector(self) -> None:
        subscription = self.create_uptime_subscription()
        data_source = self.create_data_source(
            organization_id=self.organization.id,
            source_id=subscription.id,
            type=DATA_SOURCE_UPTIME_SUBSCRIPTION,
        )
        detector = self.create_detector(
            project=self.project,
            name="Test Detector",
            type=UptimeDomainCheckFailure.slug,
            config={
                "mode": 1,
                "environment": "production",
                "recovery_threshold": 1,
                "downtime_threshold": 3,
            },
        )
        self.create_data_source_detector(
            data_source=data_source,
            detector=detector,
        )
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id}
        )
        assert response.data[2]["dataSources"][0]["queryObj"] == serialize(subscription)

    def test_hides_cron_and_uptime_detectors_without_data_source(self) -> None:
        uptime_detector = self.create_uptime_detector(project=self.project, name="Uptime")
        cron_detector = ensure_cron_detector(self.create_monitor(project=self.project, name="Cron"))
        assert cron_detector is not None
        metric_detector = self.create_detector(
            project=self.project, name="Metric", type=MetricIssue.slug
        )
        orphaned_uptime = self.create_detector(
            project=self.project,
            name="Orphaned Uptime",
            type=UptimeDomainCheckFailure.slug,
            config={
                "mode": 1,
                "environment": "production",
                "recovery_threshold": 1,
                "downtime_threshold": 3,
            },
        )
        orphaned_cron = self.create_detector(
            project=self.project, name="Orphaned Cron", type=MonitorIncidentType.slug
        )

        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id}
        )

        ids = {d["id"] for d in response.data}
        assert ids == {
            str(self.error_detector.id),
            str(self.issue_stream_detector.id),
            str(uptime_detector.id),
            str(cron_detector.id),
            str(metric_detector.id),
        }
        assert str(orphaned_uptime.id) not in ids
        assert str(orphaned_cron.id) not in ids
        assert int(response["X-Hits"]) == 5

    def test_default_detector_result(self) -> None:
        """
        Test that the only results are the default detectors for a project
        """
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id}
        )
        assert len(response.data) == 2
        assert response.data == serialize([self.error_detector, self.issue_stream_detector])

    def test_project_unspecified(self) -> None:
        d1 = self.create_detector(
            project=self.project, name="A Test Detector", type=MetricIssue.slug
        )
        d2 = self.create_detector(
            project=self.create_project(),
            name="B Test Detector 2",
            type=MetricIssue.slug,
        )
        response = self.get_success_response(
            self.organization.slug,
        )

        assert {d["name"] for d in response.data} == {
            d1.name,
            d2.name,
            self.error_detector.name,
            self.issue_stream_detector.name,
        }

    def test_invalid_project(self) -> None:
        self.create_detector(project=self.project, name="A Test Detector", type=MetricIssue.slug)

        # project might exist, but you're not allowed to know that.
        self.get_error_response(
            self.organization.slug,
            qs_params={"project": 512345},
            status_code=403,
        )

    def test_filter_by_ids(self) -> None:
        detector = self.create_detector(
            project=self.project, name="Test Detector", type=MetricIssue.slug
        )
        detector_2 = self.create_detector(
            project_id=self.project.id, name="Test Detector 2", type=MetricIssue.slug
        )
        self.create_detector(
            project_id=self.project.id, name="Test Detector 3", type=MetricIssue.slug
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params=[("id", str(detector.id)), ("id", str(detector_2.id))],
        )
        assert len(response.data) == 2
        assert {d["id"] for d in response.data} == {str(detector.id), str(detector_2.id)}

        # Test with non-existent ID
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": "999999"},
        )
        assert len(response.data) == 0

        # Test with invalid ID format
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": "not-an-id"},
            status_code=400,
        )
        assert "id" in response.data
        assert "not a valid integer id" in str(response.data["id"])

    def test_filter_by_type_and_enabled(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "project": self.project.id,
                "type": [ErrorGroupType.slug, IssueStreamGroupType.slug],
                "enabled": "true",
            },
        )
        assert {detector["id"] for detector in response.data} == {
            str(self.error_detector.id),
            str(self.issue_stream_detector.id),
        }

        self.issue_stream_detector.update(enabled=False)
        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "project": self.project.id,
                "type": IssueStreamGroupType.slug,
                "enabled": "false",
            },
        )
        assert [detector["id"] for detector in response.data] == [
            str(self.issue_stream_detector.id)
        ]

    def test_invalid_enabled_filter(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"enabled": "sometimes"},
            status_code=400,
        )
        assert "enabled" in response.data

    def test_invalid_sort_by(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "sortBy": "general_malaise"},
        )
        assert "sortBy" in response.data

    def test_sort_by_name(self) -> None:
        detector = self.create_detector(
            project=self.project, name="A Test Detector", type=MetricIssue.slug
        )
        detector_2 = self.create_detector(
            project=self.project, name="B Test Detector 2", type=MetricIssue.slug
        )
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "sortBy": "-name"}
        )
        assert [d["name"] for d in response.data] == [
            self.issue_stream_detector.name,
            self.error_detector.name,
            detector_2.name,
            detector.name,
        ]

    def test_sort_by_connected_workflows(self) -> None:
        # delete the project default detectors as they cause flaky sorting results
        self.error_detector.delete()
        self.issue_stream_detector.delete()

        workflow = self.create_workflow(
            organization_id=self.organization.id,
        )
        workflow_2 = self.create_workflow(
            organization_id=self.organization.id,
        )
        detector = self.create_detector(
            project=self.project, name="Test Detector", type=MetricIssue.slug
        )
        detector_2 = self.create_detector(
            project=self.project, name="Test Detector 2", type=MetricIssue.slug
        )
        self.create_detector_workflow(detector=detector, workflow=workflow)
        self.create_detector_workflow(detector=detector, workflow=workflow_2)
        response1 = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "sortBy": "-connectedWorkflows"},
        )
        assert [d["name"] for d in response1.data] == [
            detector.name,
            detector_2.name,
        ]
        response2 = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "sortBy": "connectedWorkflows"},
        )
        assert [d["name"] for d in response2.data] == [
            detector_2.name,
            detector.name,
        ]

    def test_sort_by_latest_group(self) -> None:
        # delete the project default detectors as they cause flaky sorting results
        self.error_detector.delete()
        self.issue_stream_detector.delete()

        detector_1 = self.create_detector(
            project=self.project, name="Detector 1", type=MetricIssue.slug
        )
        detector_2 = self.create_detector(
            project=self.project, name="Detector 2", type=MetricIssue.slug
        )
        detector_3 = self.create_detector(
            project=self.project, name="Detector 3", type=MetricIssue.slug
        )
        detector_4 = self.create_detector(
            project=self.project, name="Detector 4 No Groups", type=MetricIssue.slug
        )

        group_1 = self.create_group(project=self.project, last_seen=before_now(hours=1))
        group_2 = self.create_group(project=self.project, last_seen=before_now(hours=3))
        group_3 = self.create_group(project=self.project, last_seen=before_now(hours=2))

        # The issue creation order is intentionally the opposite of the occurrence order.
        detector_group_1 = DetectorGroup.objects.create(detector=detector_1, group=group_1)
        detector_group_1.date_added = before_now(hours=3)
        detector_group_1.save()

        detector_group_2 = DetectorGroup.objects.create(detector=detector_2, group=group_2)
        detector_group_2.date_added = before_now(hours=1)
        detector_group_2.save()

        detector_group_3 = DetectorGroup.objects.create(detector=detector_3, group=group_3)
        detector_group_3.date_added = before_now(hours=2)
        detector_group_3.save()

        # Test descending sort (latest occurrences first)
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "sortBy": "-latestGroup"}
        )
        assert [d["name"] for d in response.data] == [
            detector_1.name,
            detector_3.name,
            detector_2.name,
            detector_4.name,  # No groups, should be last
        ]

        # Test ascending sort (oldest occurrences first)
        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "sortBy": "latestGroup"}
        )
        assert [d["name"] for d in response2.data] == [
            detector_4.name,  # No groups, should be first
            detector_2.name,
            detector_3.name,
            detector_1.name,
        ]

    def test_sort_by_open_issues(self) -> None:
        # delete the project default detectors as they cause flaky sorting results
        self.error_detector.delete()
        self.issue_stream_detector.delete()

        detector_1 = self.create_detector(
            project=self.project, name="Detector 1", type=MetricIssue.slug
        )
        detector_2 = self.create_detector(
            project=self.project, name="Detector 2", type=MetricIssue.slug
        )
        detector_3 = self.create_detector(
            project=self.project, name="Detector 3", type=MetricIssue.slug
        )
        detector_4 = self.create_detector(
            project=self.project, name="Detector 4 No Groups", type=MetricIssue.slug
        )

        # Create groups with different statuses
        from sentry.models.group import GroupStatus

        # detector_1 has 2 open issues and 1 resolved
        open_group_1 = self.create_group(project=self.project, status=GroupStatus.UNRESOLVED)
        open_group_2 = self.create_group(project=self.project, status=GroupStatus.UNRESOLVED)
        resolved_group_1 = self.create_group(project=self.project, status=GroupStatus.RESOLVED)
        DetectorGroup.objects.create(detector=detector_1, group=open_group_1)
        DetectorGroup.objects.create(detector=detector_1, group=open_group_2)
        DetectorGroup.objects.create(detector=detector_1, group=resolved_group_1)

        # detector_2 has 1 open issue
        open_group_3 = self.create_group(project=self.project, status=GroupStatus.UNRESOLVED)
        DetectorGroup.objects.create(detector=detector_2, group=open_group_3)

        # detector_3 has 3 open issues
        open_group_4 = self.create_group(project=self.project, status=GroupStatus.UNRESOLVED)
        open_group_5 = self.create_group(project=self.project, status=GroupStatus.UNRESOLVED)
        open_group_6 = self.create_group(project=self.project, status=GroupStatus.UNRESOLVED)
        DetectorGroup.objects.create(detector=detector_3, group=open_group_4)
        DetectorGroup.objects.create(detector=detector_3, group=open_group_5)
        DetectorGroup.objects.create(detector=detector_3, group=open_group_6)

        # detector_4 has no groups

        # Test descending sort (most open issues first)
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "sortBy": "-openIssues"}
        )
        expected_order = [detector_3.name, detector_1.name, detector_2.name, detector_4.name]
        actual_order = [d["name"] for d in response.data]
        assert actual_order == expected_order

        # Test ascending sort (least open issues first)
        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "sortBy": "openIssues"}
        )
        expected_order_asc = [detector_4.name, detector_2.name, detector_1.name, detector_3.name]
        actual_order_asc = [d["name"] for d in response2.data]
        assert actual_order_asc == expected_order_asc

    def test_query_by_name(self) -> None:
        detector = self.create_detector(
            project=self.project, name="Apple Detector", type=MetricIssue.slug
        )
        detector2 = self.create_detector(
            project=self.project, name="Green Apple Detector", type=MetricIssue.slug
        )
        self.create_detector(project=self.project, name="Banana Detector", type=MetricIssue.slug)
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "query": "apple"}
        )
        assert {d["name"] for d in response.data} == {detector.name, detector2.name}

        # Exact insensitive match when explicitly by name
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": 'name:"Apple Detector"'},
        )
        assert {d["name"] for d in response.data} == {detector.name}

    def test_query_by_type(self) -> None:
        detector = self.create_detector(
            project=self.project, name="Detector 1", type=MetricIssue.slug
        )
        detector2 = self.create_detector(
            project=self.project,
            name="Detector 2",
            type=ErrorGroupType.slug,
        )
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "query": "type:error"}
        )
        assert {d["name"] for d in response.data} == {detector2.name}

        issue_stream_resp = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "type:issue_stream"},
        )
        assert {d["name"] for d in issue_stream_resp.data} == {self.issue_stream_detector.name}

        # Query for multiple types.
        response2 = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "type:[error, metric_issue]"},
        )
        assert {d["name"] for d in response2.data} == {detector.name, detector2.name}

        response3 = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "!type:metric_issue"},
        )
        assert {d["name"] for d in response3.data} == {
            detector2.name,
            self.issue_stream_detector.name,
        }

    def test_query_by_type_alias(self) -> None:
        """
        Users can query by simplfied aliases like "metric", "uptime" instead of the full type names.
        """
        metric_detector = self.create_detector(
            project=self.project, name="Metric Detector", type=MetricIssue.slug
        )
        uptime_detector = self.create_uptime_detector(project=self.project, name="Uptime Detector")
        cron_detector = ensure_cron_detector(
            self.create_monitor(project=self.project, name="Cron Detector")
        )
        assert cron_detector is not None

        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "query": "type:metric"}
        )
        assert {d["name"] for d in response.data} == {metric_detector.name}

        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "query": "type:uptime"}
        )
        assert {d["name"] for d in response.data} == {uptime_detector.name}

        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "query": "type:cron"}
        )
        assert {d["name"] for d in response.data} == {cron_detector.name}

    def test_general_query(self) -> None:
        detector = self.create_detector(
            project=self.project,
            name="Lookfor 1",
            type=MetricIssue.slug,
            description="Delicious",
        )
        detector2 = self.create_detector(
            project=self.project,
            name="Lookfor 2",
            type=ErrorGroupType.slug,
            description="Exciting",
        )
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "query": "delicious"}
        )
        assert {d["name"] for d in response.data} == {detector.name}

        response2 = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "query": "metric"}
        )
        assert {d["name"] for d in response2.data} == {detector.name}

        response3 = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id, "query": "lookfor"}
        )
        assert {d["name"] for d in response3.data} == {detector.name, detector2.name}

    def test_query_invalid_search_key(self) -> None:
        self.create_detector(project=self.project, name="Test Detector", type=MetricIssue.slug)
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "tpe:metric"},
            status_code=400,
        )
        assert "query" in response.data
        assert "Invalid key for this search: tpe" in str(response.data["query"])

    def test_query_by_workflow(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)
        workflow_2 = self.create_workflow(organization_id=self.organization.id)
        detector_a = self.create_detector(
            project=self.project, name="Detector A", type=MetricIssue.slug
        )
        detector_b = self.create_detector(
            project=self.project, name="Detector B", type=MetricIssue.slug
        )
        self.create_detector(project=self.project, name="Detector C", type=MetricIssue.slug)
        self.create_detector_workflow(detector=detector_a, workflow=workflow)
        self.create_detector_workflow(detector=detector_b, workflow=workflow)
        self.create_detector_workflow(detector=detector_b, workflow=workflow_2)

        # Filter by single workflow
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": f"workflow:{workflow.id}"},
        )
        assert {d["name"] for d in response.data} == {detector_a.name, detector_b.name}

        # Filter by a different workflow
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": f"workflow:{workflow_2.id}"},
        )
        assert {d["name"] for d in response.data} == {detector_b.name}

        # Filter by multiple workflows (IN)
        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "project": self.project.id,
                "query": f"workflow:[{workflow.id}, {workflow_2.id}]",
            },
        )
        assert [d["name"] for d in response.data].count(detector_b.name) == 1
        assert {d["name"] for d in response.data} == {detector_a.name, detector_b.name}

        # Negation
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": f"!workflow:{workflow.id}"},
        )
        returned_names = {d["name"] for d in response.data}
        assert detector_a.name not in returned_names
        assert detector_b.name not in returned_names

        # Negation with list (!IN)
        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "project": self.project.id,
                "query": f"!workflow:[{workflow.id}, {workflow_2.id}]",
            },
        )
        returned_names = {d["name"] for d in response.data}
        assert detector_a.name not in returned_names
        assert detector_b.name not in returned_names

    def test_query_by_classifier(self) -> None:
        config = {"detection_type": "static", "classifier_id": 1}
        detector = self.create_detector(project=self.project, type=MetricIssue.slug, config=config)
        self.create_detector(
            project=self.project, type=MetricIssue.slug, config={**config, "classifier_id": 2}
        )
        other_project = self.create_project(organization=self.create_organization())
        self.create_detector(project=other_project, type=MetricIssue.slug, config=config)

        response = self.get_success_response(
            self.organization.slug, qs_params={"project": -1, "query": "classifier:1"}
        )
        assert [d["id"] for d in response.data] == [str(detector.id)]

    def test_query_by_classifier_rejects_negation(self) -> None:
        for query in ("!classifier:1", "!classifier:[1,2]"):
            self.get_error_response(
                self.organization.slug, method="delete", qs_params={"query": query}, status_code=400
            )

    def test_query_by_workflow_invalid_value(self) -> None:
        self.get_error_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "workflow:abc"},
            status_code=400,
        )

    def test_query_by_assignee_user_email(self) -> None:
        user = self.create_user(email="assignee@example.com")
        self.create_member(organization=self.organization, user=user)

        assigned_detector = self.create_detector(
            project=self.project,
            name="Assigned Detector",
            type=MetricIssue.slug,
            owner_user_id=user.id,
        )
        self.create_detector(
            project=self.project,
            name="Unassigned Detector",
            type=MetricIssue.slug,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": f"assignee:{user.email}"},
        )
        assert {d["name"] for d in response.data} == {assigned_detector.name}

    def test_query_by_assignee_user_username(self) -> None:
        user = self.create_user(username="testuser")
        self.create_member(organization=self.organization, user=user)

        assigned_detector = self.create_detector(
            project=self.project,
            name="Assigned Detector",
            type=MetricIssue.slug,
            owner_user_id=user.id,
        )
        self.create_detector(
            project=self.project,
            name="Unassigned Detector",
            type=MetricIssue.slug,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": f"assignee:{user.username}"},
        )
        assert {d["name"] for d in response.data} == {assigned_detector.name}

    def test_query_by_assignee_team(self) -> None:
        team = self.create_team(organization=self.organization, slug="test-team")
        self.project.add_team(team)

        assigned_detector = self.create_detector(
            project=self.project,
            name="Team Detector",
            type=MetricIssue.slug,
            owner_team_id=team.id,
        )
        self.create_detector(
            project=self.project,
            name="Unassigned Detector",
            type=MetricIssue.slug,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": f"assignee:#{team.slug}"},
        )
        assert {d["name"] for d in response.data} == {assigned_detector.name}

    def test_query_by_assignee_me(self) -> None:
        self.login_as(user=self.user)

        assigned_detector = self.create_detector(
            project=self.project,
            name="My Detector",
            type=MetricIssue.slug,
            owner_user_id=self.user.id,
        )
        self.create_detector(
            project=self.project,
            name="Other Detector",
            type=MetricIssue.slug,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "assignee:me"},
        )
        assert {d["name"] for d in response.data} == {assigned_detector.name}

    def test_query_by_assignee_my_teams_without_teams(self) -> None:
        user = self.create_user()
        self.create_member(organization=self.organization, user=user, teams=[])
        self.login_as(user=user)
        self.create_detector(
            project=self.project,
            name="Team Detector",
            type=MetricIssue.slug,
            owner_team_id=self.team.id,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "assignee:my_teams"},
        )
        assert response.data == []

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "!assignee:my_teams"},
        )
        assert {d["name"] for d in response.data} == {
            "Error Monitor",
            "Issue Stream",
            "Team Detector",
        }

    def test_query_by_assignee_none(self) -> None:
        user = self.create_user()
        self.create_member(organization=self.organization, user=user)
        team = self.create_team(organization=self.organization)

        self.create_detector(
            project=self.project,
            name="User Assigned",
            type=MetricIssue.slug,
            owner_user_id=user.id,
        )
        self.create_detector(
            project=self.project,
            name="Team Assigned",
            type=MetricIssue.slug,
            owner_team_id=team.id,
        )
        unassigned_detector = self.create_detector(
            project=self.project,
            name="Unassigned Detector",
            type=MetricIssue.slug,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "assignee:none"},
        )
        assert {d["name"] for d in response.data} == {
            unassigned_detector.name,
            self.error_detector.name,
            self.issue_stream_detector.name,
        }

    def test_query_by_assignee_multiple_values(self) -> None:
        user = self.create_user(email="user1@example.com")
        self.create_member(organization=self.organization, user=user)
        team = self.create_team(organization=self.organization, slug="test-team")
        self.project.add_team(team)

        detector1 = self.create_detector(
            project=self.project,
            name="Detector 1",
            type=MetricIssue.slug,
            owner_user_id=user.id,
        )
        detector2 = self.create_detector(
            project=self.project,
            name="Detector 2",
            type=MetricIssue.slug,
            owner_team_id=team.id,
        )
        self.create_detector(
            project=self.project,
            name="Other Detector",
            type=MetricIssue.slug,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "project": self.project.id,
                "query": f"assignee:[{user.email}, #{team.slug}]",
            },
        )
        assert {d["name"] for d in response.data} == {detector1.name, detector2.name}

    def test_query_by_assignee_negation(self) -> None:
        user = self.create_user(email="exclude@example.com")
        self.create_member(organization=self.organization, user=user)

        self.create_detector(
            project=self.project,
            name="Excluded Detector",
            type=MetricIssue.slug,
            owner_user_id=user.id,
        )
        included_detector = self.create_detector(
            project=self.project,
            name="Included Detector",
            type=MetricIssue.slug,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": f"!assignee:{user.email}"},
        )
        assert {d["name"] for d in response.data} == {
            included_detector.name,
            self.error_detector.name,
            self.issue_stream_detector.name,
        }

    def test_query_by_assignee_negation_multiple_values(self) -> None:
        user = self.create_user(email="exclude@example.com")
        self.create_member(organization=self.organization, user=user)
        team = self.create_team(organization=self.organization, slug="exclude-team")
        self.project.add_team(team)

        self.create_detector(
            project=self.project,
            name="User Assigned",
            type=MetricIssue.slug,
            owner_user_id=user.id,
        )
        self.create_detector(
            project=self.project,
            name="Team Assigned",
            type=MetricIssue.slug,
            owner_team_id=team.id,
        )
        included_detector = self.create_detector(
            project=self.project,
            name="Included Detector",
            type=MetricIssue.slug,
        )

        response = self.get_success_response(
            self.organization.slug,
            qs_params={
                "project": self.project.id,
                "query": f"!assignee:[{user.email}, #{team.slug}]",
            },
        )
        assert {d["name"] for d in response.data} == {
            included_detector.name,
            self.error_detector.name,
            self.issue_stream_detector.name,
        }

    def test_query_by_assignee_invalid_user(self) -> None:
        self.create_detector(
            project=self.project,
            name="Valid Detector",
            type=MetricIssue.slug,
        )

        # Query with non-existent user should return no results
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id, "query": "assignee:nonexistent@example.com"},
        )
        assert len(response.data) == 0

    def test_query_by_project_owner_user(self) -> None:
        new_project = self.create_project(organization=self.organization)
        detector = self.create_detector(
            project_id=new_project.id, name="Test Detector", type=MetricIssue.slug
        )

        owner = self.create_user()
        self.create_member(
            user=owner,
            role="owner",
            organization=self.organization,
        )
        self.login_as(user=owner)

        # Verify that the owner can see detectors for projects that they are not a member of
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": new_project.id},
            status_code=200,
        )
        assert {d["name"] for d in response.data} == {
            detector.name,
            self.error_detector.name,
            self.issue_stream_detector.name,
        }

    def test_query_by_id_owner_user(self) -> None:
        self.detector = self.create_detector(
            project=self.project,
            name="Detector 1",
            type=MetricIssue.slug,
        )
        self.detector_2 = self.create_detector(
            project=self.project,
            name="Detector 2",
            type=MetricIssue.slug,
        )

        owner = self.create_user()
        self.create_member(
            user=owner,
            role="owner",
            organization=self.organization,
        )
        self.login_as(user=owner)

        # Verify that the owner can see detectors for projects that they are not a member of
        response = self.get_success_response(
            self.organization.slug,
            qs_params=[("id", str(self.detector.id)), ("id", str(self.detector_2.id))],
            status_code=200,
        )
        assert {d["name"] for d in response.data} == {self.detector.name, self.detector_2.name}


@cell_silo_test
class OrganizationDetectorIndexGetAllProjectsTest(OrganizationDetectorIndexBaseTest):
    """Tests listing and filtering the all-projects detector."""

    def setUp(self) -> None:
        super().setUp()
        self.all_projects_detector = ensure_default_all_projects_detector(self.organization.id)

    def test_all_projects_detector_excluded_with_specific_project(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id}
        )
        detector_ids = {d["id"] for d in response.data}
        assert str(self.all_projects_detector.id) not in detector_ids

    def test_all_projects_detector_included_with_all_projects_sentinel(self) -> None:
        response = self.get_success_response(self.organization.slug, qs_params={"project": "-1"})
        detector_ids = {d["id"] for d in response.data}
        assert str(self.all_projects_detector.id) in detector_ids

    def test_all_projects_detector_included_without_project_filter(self) -> None:
        response = self.get_success_response(self.organization.slug)
        detector_ids = {d["id"] for d in response.data}
        assert str(self.all_projects_detector.id) in detector_ids

    def test_all_projects_detector_has_null_project_id(self) -> None:
        response = self.get_success_response(self.organization.slug)
        all_proj = next(d for d in response.data if d["id"] == str(self.all_projects_detector.id))
        assert all_proj["projectId"] is None

    def test_all_projects_detector_included_in_id_filter(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            qs_params=[("id", str(self.all_projects_detector.id))],
        )
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.all_projects_detector.id)


@cell_silo_test
@pytest.mark.snuba_ci
class OrganizationDetectorIndexSubscriptionFilterTest(OrganizationDetectorIndexBaseTest):
    """Tests that detectors are included when their subscriptions are allowed."""

    @requires_snuba
    @requires_kafka
    def test_list_includes_transaction_metric_detectors(self) -> None:
        with self.tasks():
            snuba_query = create_snuba_query(
                query_type=SnubaQuery.Type.PERFORMANCE,
                dataset=Dataset.Transactions,
                query="test",
                aggregate="count()",
                time_window=timedelta(minutes=1),
                resolution=timedelta(minutes=1),
                environment=self.environment,
                event_types=(),
            )
            query_subscription = create_snuba_subscription(
                project=self.project,
                subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
                snuba_query=snuba_query,
            )
        data_source = self.create_data_source(
            organization=self.organization, source_id=query_subscription.id
        )
        metric_detector = self.create_detector(
            project=self.project, name="Metric Detector", type=MetricIssue.slug
        )
        self.create_data_source_detector(data_source=data_source, detector=metric_detector)

        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id}
        )
        detector_ids = {d["id"] for d in response.data}
        assert str(metric_detector.id) in detector_ids

    @requires_snuba
    @requires_kafka
    def test_non_metric_detectors_never_excluded(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id}
        )
        detector_ids = {d["id"] for d in response.data}
        assert str(self.error_detector.id) in detector_ids
        assert str(self.issue_stream_detector.id) in detector_ids

    @requires_snuba
    @requires_kafka
    def test_metric_detector_without_data_source_not_excluded(self) -> None:
        orphan = self.create_detector(
            project=self.project, name="No DataSource", type=MetricIssue.slug
        )
        response = self.get_success_response(
            self.organization.slug, qs_params={"project": self.project.id}
        )
        detector_ids = {d["id"] for d in response.data}
        assert str(orphan.id) in detector_ids


@cell_silo_test
class OrganizationDetectorIndexPutTest(OrganizationDetectorIndexBaseTest):
    method = "PUT"

    def setUp(self) -> None:
        super().setUp()
        self.detector = self.create_detector(
            project=self.project, name="Test Detector", type=MetricIssue.slug, enabled=True
        )
        self.detector_two = self.create_detector(
            project=self.project, name="Another Detector", type=MetricIssue.slug, enabled=True
        )
        self.detector_three = self.create_detector(
            project=self.project, name="Third Detector", type=MetricIssue.slug, enabled=True
        )

        self.error_detector = self.create_detector(
            project=self.project,
            name="Error Detector",
            type=ErrorGroupType.slug,
            enabled=True,
            created_by_id=None,
        )

        self.user_detector = self.create_detector(
            project=self.project,
            name="User Created Detector",
            type=MetricIssue.slug,
            enabled=True,
            created_by_id=self.user.id,
        )

        self.member_user = self.create_user()
        self.create_member(
            team_roles=[(self.team, "contributor")],
            user=self.member_user,
            role="member",
            organization=self.organization,
        )

        self.team_admin_user = self.create_user()
        self.create_member(
            team_roles=[(self.team, "admin")],
            user=self.team_admin_user,
            role="member",
            organization=self.organization,
        )

        self.org_manager_user = self.create_user()
        self.create_member(
            user=self.org_manager_user,
            role="manager",
            organization=self.organization,
        )

    def test_put_exclusion_rejects_mixed_ids_without_updates(self) -> None:
        allowed_detector = self.create_detector(
            project=self.project, type=MonitorIncidentType.slug, enabled=True
        )
        with (
            override_detector_api_availability(
                MetricIssue.slug, {WorkflowEngineAPIOperation.PUT: False}
            ),
            assert_querysets_unchanged(
                detectors=Detector.objects.filter(id__in=[allowed_detector.id, self.detector.id])
            ),
        ):
            self.get_error_response(
                self.organization.slug,
                qs_params={"id": [allowed_detector.id, self.detector.id]},
                enabled=False,
                status_code=400,
            )

    def test_put_feature_gate_by_ids(self) -> None:
        detector_ids = [self.detector.id, self.detector_two.id]
        # Read exclusions don't restrict writes
        with override_detector_api_availability(
            MetricIssue.slug,
            {
                WorkflowEngineAPIOperation.PUT: FeatureGate(GATE_FEATURE),
                WorkflowEngineAPIOperation.LIST: False,
                WorkflowEngineAPIOperation.GET: False,
            },
        ):
            with (
                self.feature({GATE_FEATURE: False}),
                assert_querysets_unchanged(detectors=Detector.objects.filter(id__in=detector_ids)),
            ):
                self.get_error_response(
                    self.organization.slug,
                    qs_params={"id": detector_ids},
                    enabled=False,
                    status_code=400,
                )

            with self.feature(GATE_FEATURE):
                response = self.get_success_response(
                    self.organization.slug, qs_params={"id": detector_ids}, enabled=False
                )

        assert {d["id"] for d in response.data} == {str(d_id) for d_id in detector_ids}
        assert not Detector.objects.filter(id__in=detector_ids, enabled=True).exists()

    def test_put_exclusion_skips_type_in_query_selection(self) -> None:
        allowed_detector = ensure_cron_detector(self.create_monitor(project=self.project))
        assert allowed_detector is not None
        with override_detector_api_availability(
            MetricIssue.slug, {WorkflowEngineAPIOperation.PUT: False}
        ):
            response = self.get_success_response(
                self.organization.slug,
                qs_params={
                    "project": self.project.id,
                    "query": f"type:[{MetricIssue.slug},{MonitorIncidentType.slug}]",
                },
                enabled=False,
            )

        allowed_detector.refresh_from_db()
        self.detector.refresh_from_db()
        assert allowed_detector.enabled is False
        assert self.detector.enabled is True
        assert [detector["id"] for detector in response.data] == [str(allowed_detector.id)]

    def test_update_detectors_by_ids_success(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            qs_params=[("id", str(self.detector.id)), ("id", str(self.detector_two.id))],
            enabled=False,
            status_code=200,
        )

        # Verify detectors were updated
        self.detector.refresh_from_db()
        self.detector_two.refresh_from_db()
        assert self.detector.enabled is False
        assert self.detector_two.enabled is False

        # Verify third detector was not affected
        self.detector_three.refresh_from_db()
        assert self.detector_three.enabled is True

        # Verify response data
        assert len(response.data) == 2
        detector_ids = {d["id"] for d in response.data}
        assert detector_ids == {str(self.detector.id), str(self.detector_two.id)}
        assert all(d["enabled"] is False for d in response.data)

    def test_update_detectors_by_query_success(self) -> None:
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"query": "test", "project": self.project.id},
            enabled=False,
            status_code=200,
        )

        # Verify detector matching query was updated
        self.detector.refresh_from_db()
        assert self.detector.enabled is False

        # Verify other detectors were not affected
        self.detector_two.refresh_from_db()
        self.detector_three.refresh_from_db()
        assert self.detector_two.enabled is True
        assert self.detector_three.enabled is True

        # Verify response
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.detector.id)
        assert response.data[0]["enabled"] is False

    def test_update_detectors_enable_success(self) -> None:
        self.detector.update(enabled=False)
        self.detector_two.update(enabled=False)
        self.detector_three.update(enabled=False)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.detector_three.id)},
            enabled=True,
            status_code=200,
        )

        # Verify detector was enabled
        self.detector_three.refresh_from_db()
        assert self.detector_three.enabled is True

        # Verify response
        assert len(response.data) == 1
        assert response.data[0]["id"] == str(self.detector_three.id)
        assert response.data[0]["enabled"] is True

    @patch("sentry.quotas.backend.get_metric_detector_limit", return_value=3)
    @with_feature("organizations:workflow-engine-metric-detector-limit")
    def test_update_detectors_enable_rejected_over_metric_limit(
        self, mock_get_limit: MagicMock
    ) -> None:
        self.detector_two.update(enabled=False)
        self.detector_three.update(enabled=False)

        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": [str(self.detector_two.id), str(self.detector_three.id)]},
            enabled=True,
            status_code=400,
        )

        assert (
            response.data["detail"] == "This would exceed your plan's limit of 3 metric monitors."
        )
        self.detector_two.refresh_from_db()
        self.detector_three.refresh_from_db()
        assert self.detector_two.enabled is False
        assert self.detector_three.enabled is False

    @patch("sentry.quotas.backend.get_metric_detector_limit", return_value=3)
    @with_feature("organizations:workflow-engine-metric-detector-limit")
    def test_update_detectors_enable_within_metric_limit(self, mock_get_limit: MagicMock) -> None:
        self.detector_two.update(enabled=False)
        self.detector_three.update(enabled=False)

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.detector_three.id)},
            enabled=True,
            status_code=200,
        )

        self.detector_three.refresh_from_db()
        assert self.detector_three.enabled is True

    def _metric_detector_with_subscription(
        self, enabled: bool, subscription_status: QuerySubscription.Status
    ) -> tuple[Detector, QuerySubscription]:
        snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            query="",
            aggregate="count()",
            time_window=timedelta(minutes=1),
            resolution=timedelta(minutes=1),
            environment=None,
        )
        subscription = create_snuba_subscription(
            project=self.project,
            subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query=snuba_query,
        )
        subscription.update(status=subscription_status.value)
        data_source = self.create_data_source(
            organization=self.organization, source_id=str(subscription.id)
        )
        detector = self.create_detector(
            project=self.project, type=MetricIssue.slug, enabled=enabled
        )
        self.create_data_source_detector(data_source=data_source, detector=detector)
        return detector, subscription

    def test_update_detectors_disable_pauses_metric_subscriptions(self) -> None:
        detector, subscription = self._metric_detector_with_subscription(
            enabled=True, subscription_status=QuerySubscription.Status.ACTIVE
        )

        self.get_success_response(
            self.organization.slug, qs_params={"id": str(detector.id)}, enabled=False
        )

        subscription.refresh_from_db()
        assert subscription.status == QuerySubscription.Status.DISABLED.value

    def test_update_detectors_enable_resumes_metric_subscriptions(self) -> None:
        detector, subscription = self._metric_detector_with_subscription(
            enabled=False, subscription_status=QuerySubscription.Status.DISABLED
        )

        self.get_success_response(
            self.organization.slug, qs_params={"id": str(detector.id)}, enabled=True
        )

        subscription.refresh_from_db()
        assert subscription.status == QuerySubscription.Status.CREATING.value

    def test_update_detectors_unchanged_detector_keeps_subscription(self) -> None:
        detector, subscription = self._metric_detector_with_subscription(
            enabled=True, subscription_status=QuerySubscription.Status.ACTIVE
        )

        self.get_success_response(
            self.organization.slug, qs_params={"id": str(detector.id)}, enabled=True
        )

        subscription.refresh_from_db()
        assert subscription.status == QuerySubscription.Status.ACTIVE.value

    def test_update_detectors_mixed_batch_only_toggles_changed_metric_subscriptions(
        self,
    ) -> None:
        cases = [
            (True, QuerySubscription.Status.DISABLED),
            (True, QuerySubscription.Status.DISABLED),
            (False, QuerySubscription.Status.ACTIVE),
        ]
        rows = []
        for detector_enabled, expected_status in cases:
            detector, subscription = self._metric_detector_with_subscription(
                enabled=detector_enabled, subscription_status=QuerySubscription.Status.ACTIVE
            )
            rows.append((detector, subscription, expected_status))
        detector_ids = [str(detector.id) for detector, _, _ in rows]

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": [*detector_ids, str(self.error_detector.id)]},
            enabled=False,
        )

        for detector, subscription, expected_status in rows:
            detector.refresh_from_db()
            subscription.refresh_from_db()
            assert detector.enabled is False
            assert subscription.status == expected_status.value
        self.error_detector.refresh_from_db()
        assert self.error_detector.enabled is False

    @patch("sentry.quotas.backend.get_metric_detector_limit", return_value=4)
    @with_feature("organizations:workflow-engine-metric-detector-limit")
    def test_update_detectors_enable_already_enabled_not_counted(
        self, mock_get_limit: MagicMock
    ) -> None:
        assert self.detector.enabled is True

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.detector.id)},
            enabled=True,
            status_code=200,
        )

    def test_update_detectors_no_parameters_error(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            enabled=False,
            status_code=400,
        )

        assert "At least one of 'id', 'query', 'project', or 'projectSlug' must be provided" in str(
            response.data["detail"]
        )

    def test_update_detectors_missing_enabled_field(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(self.detector.id)},
            status_code=400,
        )

        assert "This field is required." in str(response.data["enabled"])

    def test_update_detectors_invalid_id_format(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": "not-a-number"},
            enabled=False,
            status_code=400,
        )

        assert "id" in response.data
        assert "not a valid integer id" in str(response.data["id"])

    def test_update_detectors_no_matching_detectors(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": "999999"},
            enabled=False,
            status_code=400,
        )

        assert (
            response.data["detail"]
            == "Some detectors were not found or you do not have permission to update them."
        )

    def test_update_detectors_all_projects_detector_not_mutable(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(all_projects_detector.id)},
            enabled=False,
            status_code=400,
        )

        assert (
            response.data["detail"]
            == "Some detectors were not found or you do not have permission to update them."
        )

    def test_update_detectors_permission_denied_for_member_without_alerts_write(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.update_option("sentry:alerts_member_write", False)
        self.organization.save()

        self.login_as(user=self.member_user)

        self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(self.detector.id)},
            enabled=False,
            status_code=403,
        )

        # Verify detector was not modified
        self.detector.refresh_from_db()
        assert self.detector.enabled is True

    def test_update_detectors_permission_allowed_for_team_admin(self) -> None:
        self.organization.update_option("sentry:alerts_member_write", False)
        self.login_as(user=self.team_admin_user)

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.detector.id)},
            enabled=False,
            status_code=200,
        )

        # Verify detector was updated
        self.detector.refresh_from_db()
        assert self.detector.enabled is False

    def test_update_detectors_member_permission_allowed_for_user_created_detector(self) -> None:
        self.login_as(user=self.member_user)

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(self.user_detector.id)},
            enabled=False,
            status_code=200,
        )

        # Verify detector was updated
        self.user_detector.refresh_from_db()
        assert self.user_detector.enabled is False

    def test_update_detectors_member_permission_denied_for_non_user_created_detector(self) -> None:
        self.login_as(user=self.member_user)

        # Try to update a detector not created by a user
        self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(self.error_detector.id)},
            enabled=False,
            status_code=403,
        )

        # Verify detector was not modified
        self.error_detector.refresh_from_db()
        assert self.error_detector.enabled is True

    def test_update_detectors_org_manager_permission(self) -> None:
        """
        Test that an organization manager can update any type of detector, including error detectors.
        """
        self.login_as(user=self.org_manager_user)

        self.get_success_response(
            self.organization.slug,
            qs_params=[("id", str(self.detector.id)), ("id", str(self.error_detector.id))],
            enabled=False,
            status_code=200,
        )

        self.detector.refresh_from_db()
        self.error_detector.refresh_from_db()
        assert self.detector.enabled is False
        assert self.error_detector.enabled is False

    def test_update_owner_query_by_project(self) -> None:
        new_project = self.create_project(organization=self.organization)
        detector = self.create_detector(
            project=new_project, name="Test Detector", type=MetricIssue.slug, enabled=True
        )

        owner = self.create_user()
        self.create_member(
            user=owner,
            role="owner",
            organization=self.organization,
        )
        self.login_as(user=owner)

        self.get_success_response(
            self.organization.slug,
            qs_params={"project": new_project.id},
            enabled=False,
            status_code=200,
        )

        detector.refresh_from_db()
        assert detector.enabled is False

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_advertises_alerts_write_and_retries(self) -> None:
        url = f"/api/0/organizations/{self.organization.slug}/detectors/?id={self.detector.id}"

        with self.feature(agent_token.FEATURE_FLAG):
            response = self.create_agent_client(["org:read"]).put(
                url, data={"enabled": False}, format="json"
            )
            self.detector.refresh_from_db()
            assert self.detector.enabled is True

            retry_response = self.create_agent_client(["org:read", "alerts:write"]).put(
                url, data={"enabled": False}, format="json"
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"]
            == 'Bearer error="insufficient_scope", scope="alerts:write"'
        )
        assert retry_response.status_code == 200, retry_response.content
        self.detector.refresh_from_db()
        assert self.detector.enabled is False

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_does_not_advertise_scope_for_system_created_detector(self) -> None:
        with self.feature(agent_token.FEATURE_FLAG):
            response = self.create_agent_client(["org:read"]).put(
                f"/api/0/organizations/{self.organization.slug}/detectors/?id={self.error_detector.id}",
                data={"enabled": False},
                format="json",
            )

        assert response.status_code == 403, response.content
        assert "insufficient_scope" not in response.get("WWW-Authenticate", "")

    def test_update_detectors_mixed_permissions(self) -> None:
        self.login_as(user=self.member_user)

        # Try to update both detectors - should fail because of mixed permissions
        self.get_error_response(
            self.organization.slug,
            qs_params=[("id", str(self.user_detector.id)), ("id", str(self.error_detector.id))],
            enabled=False,
            status_code=403,
        )

        # Verify neither detector was modified
        self.user_detector.refresh_from_db()
        self.error_detector.refresh_from_db()
        assert self.user_detector.enabled is True
        assert self.error_detector.enabled is True

    def test_cannot_update_detectors_issue_stream(self) -> None:
        self.login_as(user=self.org_manager_user)

        self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(self.issue_stream_detector.id)},
            enabled=False,
            status_code=400,
        )

        self.issue_stream_detector.refresh_from_db()
        assert self.issue_stream_detector.enabled is True

    def test_update_detectors_issue_stream_skipped_in_mixed_batch(self) -> None:
        self.login_as(user=self.org_manager_user)

        self.get_error_response(
            self.organization.slug,
            qs_params=[
                ("id", str(self.issue_stream_detector.id)),
                ("id", str(self.detector.id)),
            ],
            enabled=False,
            status_code=400,
        )

        self.issue_stream_detector.refresh_from_db()
        self.detector.refresh_from_db()
        assert self.issue_stream_detector.enabled is True
        assert self.detector.enabled is True

    def test_update_detectors_project_filter_skips_issue_stream(self) -> None:
        self.login_as(user=self.org_manager_user)

        self.issue_stream_detector.update(enabled=False)
        self.detector.update(enabled=False)

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"project": self.project.id},
            enabled=True,
            status_code=200,
        )

        response_ids = {d["id"] for d in response.data}
        assert str(self.detector.id) in response_ids
        assert str(self.issue_stream_detector.id) not in response_ids

        self.issue_stream_detector.refresh_from_db()
        self.detector.refresh_from_db()
        assert self.issue_stream_detector.enabled is False
        assert self.detector.enabled is True

    @patch("sentry.quotas.backend.disable_seat")
    def test_update_detectors_disable_cron(self, mock_disable_seat: MagicMock) -> None:
        monitor = self.create_monitor(project=self.project)
        detector = ensure_cron_detector(monitor)
        assert detector is not None

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(detector.id)},
            enabled=False,
            status_code=200,
        )

        monitor.refresh_from_db()
        detector.refresh_from_db()
        assert monitor.status == ObjectStatus.DISABLED
        assert detector.enabled is False
        mock_disable_seat.assert_called_once_with(seat_object=monitor)

    @patch("sentry.quotas.backend.assign_seat", return_value=Outcome.ACCEPTED)
    @patch(
        "sentry.quotas.backend.check_assign_seat",
        return_value=SeatAssignmentResult(assignable=True),
    )
    @patch(
        "sentry.quotas.backend.check_assign_seats",
        return_value=SeatAssignmentResult(assignable=True),
    )
    def test_update_detectors_enable_cron(
        self,
        mock_check_assign_seats: MagicMock,
        mock_check_assign_seat: MagicMock,
        mock_assign_seat: MagicMock,
    ) -> None:
        monitor = self.create_monitor(project=self.project, status=ObjectStatus.DISABLED)
        detector = ensure_cron_detector(monitor)
        assert detector is not None
        detector.update(enabled=False)

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(detector.id)},
            enabled=True,
            status_code=200,
        )

        monitor.refresh_from_db()
        detector.refresh_from_db()
        assert monitor.status == ObjectStatus.ACTIVE
        assert detector.enabled is True
        mock_check_assign_seats.assert_called_once_with(seat_objects=[monitor])
        mock_assign_seat.assert_called_once_with(seat_object=monitor)

    @patch("sentry.quotas.backend.assign_seat")
    @patch(
        "sentry.quotas.backend.check_assign_seats",
        return_value=SeatAssignmentResult(assignable=False, reason="Over quota"),
    )
    def test_update_detectors_enable_cron_no_seats(
        self, mock_check_assign_seats: MagicMock, mock_assign_seat: MagicMock
    ) -> None:
        monitor = self.create_monitor(project=self.project, status=ObjectStatus.DISABLED)
        detector = ensure_cron_detector(monitor)
        assert detector is not None
        detector.update(enabled=False)
        self.detector.update(enabled=False)

        response = self.get_error_response(
            self.organization.slug,
            qs_params=[("id", str(detector.id)), ("id", str(self.detector.id))],
            enabled=True,
            status_code=400,
        )

        assert response.data["detail"] == "Over quota"
        monitor.refresh_from_db()
        detector.refresh_from_db()
        self.detector.refresh_from_db()
        assert monitor.status == ObjectStatus.DISABLED
        assert detector.enabled is False
        assert self.detector.enabled is False
        assert not mock_assign_seat.called

    @patch(
        "sentry.quotas.backend.check_assign_seat",
        return_value=SeatAssignmentResult(assignable=True),
    )
    @patch(
        "sentry.quotas.backend.check_assign_seats",
        return_value=SeatAssignmentResult(assignable=True),
    )
    def test_update_detectors_enable_cron_seat_fails_mid_batch(
        self, mock_check_assign_seats: MagicMock, mock_check_assign_seat: MagicMock
    ) -> None:
        ok_monitor = self.create_monitor(project=self.project, status=ObjectStatus.DISABLED)
        ok_detector = ensure_cron_detector(ok_monitor)
        assert ok_detector is not None
        failed_monitor = self.create_monitor(
            project=self.project, status=ObjectStatus.DISABLED, name="No seat"
        )
        failed_detector = ensure_cron_detector(failed_monitor)
        assert failed_detector is not None
        ok_detector.update(enabled=False)
        failed_detector.update(enabled=False)
        self.detector.update(enabled=False)

        def assign_seat(seat_object: Monitor) -> Outcome:
            return Outcome.RATE_LIMITED if seat_object.id == failed_monitor.id else Outcome.ACCEPTED

        with patch("sentry.quotas.backend.assign_seat", side_effect=assign_seat):
            response = self.get_error_response(
                self.organization.slug,
                qs_params=[
                    ("id", str(ok_detector.id)),
                    ("id", str(failed_detector.id)),
                    ("id", str(self.detector.id)),
                ],
                enabled=True,
                status_code=400,
            )

        assert response.data["detail"] == f"Failed to enable some monitors: {failed_detector.name}"
        ok_monitor.refresh_from_db()
        ok_detector.refresh_from_db()
        failed_monitor.refresh_from_db()
        failed_detector.refresh_from_db()
        self.detector.refresh_from_db()
        assert ok_monitor.status == ObjectStatus.ACTIVE
        assert ok_detector.enabled is True
        assert failed_monitor.status == ObjectStatus.DISABLED
        assert failed_detector.enabled is False
        assert self.detector.enabled is True

    @patch("sentry.quotas.backend.assign_seat", return_value=Outcome.RATE_LIMITED)
    @patch(
        "sentry.quotas.backend.check_assign_seat",
        side_effect=[
            SeatAssignmentResult(assignable=True),
            SeatAssignmentResult(assignable=False, reason="Over quota"),
        ],
    )
    @patch(
        "sentry.quotas.backend.check_assign_seats",
        return_value=SeatAssignmentResult(assignable=True),
    )
    def test_update_detectors_enable_uptime_seat_fails(
        self,
        mock_check_assign_seats: MagicMock,
        mock_check_assign_seat: MagicMock,
        mock_assign_seat: MagicMock,
    ) -> None:
        detector = self.create_uptime_detector()
        disable_uptime_detector(detector)

        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(detector.id)},
            enabled=True,
            status_code=400,
        )

        assert response.data["detail"] == f"Failed to enable some monitors: {detector.name}"
        detector.refresh_from_db()
        assert detector.enabled is False

    def test_update_detectors_disable_uptime(self) -> None:
        detector = self.create_uptime_detector()

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(detector.id)},
            enabled=False,
            status_code=200,
        )

        detector.refresh_from_db()
        assert detector.enabled is False
        assert get_uptime_subscription(detector).status == UptimeSubscription.Status.DISABLED.value

    def test_update_detectors_seat_detector_ignores_other_fields(self) -> None:
        detector = self.create_uptime_detector(name="Original")

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(detector.id)},
            enabled=False,
            name="Renamed",
            status_code=200,
        )

        detector.refresh_from_db()
        assert detector.enabled is False
        assert detector.name == "Original"

    def test_update_detectors_enable_uptime(self) -> None:
        detector = self.create_uptime_detector()
        disable_uptime_detector(detector)

        self.get_success_response(
            self.organization.slug,
            qs_params={"id": str(detector.id)},
            enabled=True,
            status_code=200,
        )

        detector.refresh_from_db()
        assert detector.enabled is True
        assert get_uptime_subscription(detector).status == UptimeSubscription.Status.CREATING.value


@cell_silo_test
class ConvertAssigneeValuesTest(APITestCase):
    """Test the convert_assignee_values function"""

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.team = self.create_team(organization=self.organization)
        self.other_user = self.create_user()
        self.create_member(organization=self.organization, user=self.other_user)
        self.projects = [self.project]

    def test_convert_assignee_values_user_email(self) -> None:
        result = convert_assignee_values([self.user.email], self.projects, self.user)
        expected = Q(owner_user_id=self.user.id)
        self.assertEqual(str(result), str(expected))

    def test_convert_assignee_values_user_username(self) -> None:
        result = convert_assignee_values([self.user.username], self.projects, self.user)
        expected = Q(owner_user_id=self.user.id)
        self.assertEqual(str(result), str(expected))

    def test_convert_assignee_values_team_slug(self) -> None:
        result = convert_assignee_values([f"#{self.team.slug}"], self.projects, self.user)
        expected = Q(owner_team_id=self.team.id)
        self.assertEqual(str(result), str(expected))

    def test_convert_assignee_values_me(self) -> None:
        result = convert_assignee_values(["me"], self.projects, self.user)
        expected = Q(owner_user_id=self.user.id)
        self.assertEqual(str(result), str(expected))

    def test_convert_assignee_values_none(self) -> None:
        result = convert_assignee_values(["none"], self.projects, self.user)
        expected = Q(owner_team_id__isnull=True, owner_user_id__isnull=True)
        self.assertEqual(str(result), str(expected))

    def test_convert_assignee_values_multiple(self) -> None:
        result = convert_assignee_values(
            [str(self.user.email), f"#{self.team.slug}"], self.projects, self.user
        )
        expected = Q(owner_user_id=self.user.id) | Q(owner_team_id=self.team.id)
        self.assertEqual(str(result), str(expected))

    def test_convert_assignee_values_mixed(self) -> None:
        result = convert_assignee_values(
            ["me", "none", f"#{self.team.slug}"], self.projects, self.user
        )
        expected = (
            Q(owner_user_id=self.user.id)
            | Q(owner_team_id__isnull=True, owner_user_id__isnull=True)
            | Q(owner_team_id=self.team.id)
        )
        self.assertEqual(str(result), str(expected))

    def test_convert_assignee_values_invalid(self) -> None:
        result = convert_assignee_values(["999999"], self.projects, self.user)
        expected = Q(owner_user_id=_HACKY_INVALID_USER.id)
        self.assertEqual(str(result), str(expected))

    def test_convert_assignee_values_empty(self) -> None:
        result = convert_assignee_values([], self.projects, self.user)
        expected = Q(pk__in=[])
        self.assertEqual(str(result), str(expected))


@cell_silo_test
class OrganizationDetectorDeleteTest(OrganizationDetectorIndexBaseTest):
    method = "DELETE"

    def assert_unaffected_detectors(self, detectors: Sequence[Detector]) -> None:
        for detector in detectors:
            detector.refresh_from_db()
            assert Detector.objects.get(id=detector.id).status != ObjectStatus.PENDING_DELETION

    def setUp(self) -> None:
        super().setUp()
        self.detector = self.create_detector(
            project=self.project, name="Test Detector", type=MetricIssue.slug
        )
        self.detector_two = self.create_detector(
            project=self.project, name="Another Detector", type=MetricIssue.slug
        )
        self.detector_three = self.create_detector(
            project=self.project, name="Third Detector", type=MetricIssue.slug
        )

    def test_delete_exclusion_rejects_mixed_ids_without_deletions(self) -> None:
        detector_ids = [self.detector.id, self.error_detector.id]
        with (
            override_detector_api_availability(
                ErrorGroupType.slug, {WorkflowEngineAPIOperation.DELETE: False}
            ),
            assert_querysets_unchanged(
                detectors=Detector.objects.filter(id__in=detector_ids),
                scheduled_deletions=CellScheduledDeletion.objects.filter(
                    model_name="Detector", object_id__in=detector_ids
                ),
            ),
        ):
            self.get_error_response(
                self.organization.slug,
                qs_params={"id": detector_ids},
                status_code=400,
            )

    def test_delete_feature_gate_by_ids(self) -> None:
        detector_ids = [self.detector.id, self.detector_two.id]
        # Read exclusions don't restrict writes
        with override_detector_api_availability(
            MetricIssue.slug,
            {
                WorkflowEngineAPIOperation.DELETE: FeatureGate(GATE_FEATURE),
                WorkflowEngineAPIOperation.LIST: False,
                WorkflowEngineAPIOperation.GET: False,
            },
        ):
            with (
                self.feature({GATE_FEATURE: False}),
                assert_querysets_unchanged(
                    detectors=Detector.objects.filter(id__in=detector_ids),
                    scheduled_deletions=CellScheduledDeletion.objects.filter(
                        model_name="Detector", object_id__in=detector_ids
                    ),
                ),
            ):
                self.get_error_response(
                    self.organization.slug, qs_params={"id": detector_ids}, status_code=400
                )

            with self.feature(GATE_FEATURE), outbox_runner():
                self.get_success_response(
                    self.organization.slug, qs_params={"id": detector_ids}, status_code=204
                )

        for detector in (self.detector, self.detector_two):
            detector.refresh_from_db()
            assert detector.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id__in=detector_ids
        ).count() == len(detector_ids)

    def test_delete_exclusion_skips_type_in_query_selection(self) -> None:
        with override_detector_api_availability(
            ErrorGroupType.slug, {WorkflowEngineAPIOperation.DELETE: False}
        ):
            self.get_success_response(
                self.organization.slug,
                qs_params={
                    "project": self.project.id,
                    "query": f"type:[{ErrorGroupType.slug},{MetricIssue.slug}]",
                },
                status_code=204,
            )

        self.detector.refresh_from_db()
        self.error_detector.refresh_from_db()
        assert self.detector.status == ObjectStatus.PENDING_DELETION
        assert self.error_detector.status == ObjectStatus.ACTIVE
        assert CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=self.detector.id
        ).exists()
        assert not CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=self.error_detector.id
        ).exists()

    def test_delete_detectors_by_ids_success(self) -> None:
        """Test successful deletion of detectors by specific IDs"""
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params=[("id", str(self.detector.id)), ("id", str(self.detector_two.id))],
                status_code=204,
            )

        # Ensure the detectors are scheduled for deletion
        self.detector.refresh_from_db()
        self.detector_two.refresh_from_db()
        assert self.detector.status == ObjectStatus.PENDING_DELETION
        assert self.detector_two.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Detector",
            object_id=self.detector.id,
        ).exists()
        assert CellScheduledDeletion.objects.filter(
            model_name="Detector",
            object_id=self.detector_two.id,
        ).exists()

        # Delete the detectors
        with self.tasks():
            run_scheduled_deletions()

        # Ensure detectors are removed
        assert not Detector.objects.filter(id=self.detector.id).exists()
        assert not Detector.objects.filter(id=self.detector_two.id).exists()

        # Verify third detector is unaffected
        self.assert_unaffected_detectors([self.detector_three])

    def test_delete_detectors_by_query_success(self) -> None:
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={"query": "test", "project": self.project.id},
                status_code=204,
            )

        # Ensure the detector is scheduled for deletion
        self.detector.refresh_from_db()
        assert self.detector.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Detector",
            object_id=self.detector.id,
        ).exists()

        # Delete the detectors
        with self.tasks():
            run_scheduled_deletions()

        # Ensure detector is removed
        assert not Detector.objects.filter(id=self.detector.id).exists()

        # Other detectors should be unaffected
        self.assert_unaffected_detectors([self.detector_two, self.detector_three])

    def test_cannot_delete_system_created_detector(self) -> None:
        self.get_error_response(
            self.organization.slug, qs_params={"project": str(self.project.id)}, status_code=403
        )

        assert self.error_detector.status != ObjectStatus.PENDING_DELETION
        assert not CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=self.error_detector.id
        ).exists()

    def test_delete_no_matching_detectors(self) -> None:
        # Test deleting detectors with non-existent ID
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": "999999"},
            status_code=400,
        )
        assert (
            response.data["detail"]
            == "Some detectors were not found or you do not have permission to delete them."
        )

        # Verify no detectors were affected
        self.assert_unaffected_detectors([self.detector, self.detector_two, self.detector_three])

        # Test deleting detectors with non-matching query
        response = self.get_success_response(
            self.organization.slug,
            qs_params={"query": "nonexistent-detector-name", "project": self.project.id},
            status_code=200,
        )
        assert response.data["detail"] == "No detectors found."

        # Verify no detectors were affected
        self.assert_unaffected_detectors([self.detector, self.detector_two, self.detector_three])

    def test_delete_detectors_invalid_id_format(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"id": "not-a-number"},
            status_code=400,
        )

        assert "id" in response.data
        assert "not a valid integer id" in str(response.data["id"])

    def test_delete_detectors_filtering_ignored_with_ids(self) -> None:
        # Other project detector
        other_project = self.create_project(organization=self.organization)
        detector_other_project = self.create_detector(
            project_id=other_project.id, name="Other Project Detector", type=MetricIssue.slug
        )

        # Other filters should be ignored when specific IDs are provided
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={
                    "id": str(self.detector_two.id),
                    "project": str(self.project.id),
                },
                status_code=204,
            )

        # Ensure the detector is scheduled for deletion
        self.detector_two.refresh_from_db()
        assert self.detector_two.status == ObjectStatus.PENDING_DELETION
        assert CellScheduledDeletion.objects.filter(
            model_name="Detector",
            object_id=self.detector_two.id,
        ).exists()

        # Delete the detectors
        with self.tasks():
            run_scheduled_deletions()

        # Ensure detector is removed
        assert not Detector.objects.filter(id=self.detector_two.id).exists()

        # Other detectors should be unaffected
        self.assert_unaffected_detectors(
            [self.detector, self.detector_three, detector_other_project]
        )

    def test_delete_detectors_no_parameters_error(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            status_code=400,
        )

        assert "At least one of 'id', 'query', 'project', or 'projectSlug' must be provided" in str(
            response.data["detail"]
        )

        # Verify no detectors were affected
        self.assert_unaffected_detectors([self.detector, self.detector_two, self.detector_three])

    def test_delete_detectors_audit_entry(self) -> None:
        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={"id": str(self.detector.id)},
                status_code=204,
            )

        assert_org_audit_log_exists(
            organization=self.organization,
            event=audit_log.get_event_id("DETECTOR_REMOVE"),
            target_object=self.detector.id,
            actor=self.user,
        )

    def test_delete_detectors_permission_denied(self) -> None:
        # Members can not delete detectors for projects they are not part of
        other_detector = self.create_detector(
            project=self.create_project(organization=self.organization, teams=[]),
            created_by_id=self.user.id,
        )

        self.organization.flags.allow_joinleave = False
        self.organization.save()
        member_user = self.create_user()
        self.create_member(
            team_roles=[(self.team, "contributor")],
            user=member_user,
            role="member",
            organization=self.organization,
        )
        self.login_as(user=member_user)

        # Returns a 400 because the user does not have visibility into the other projects
        self.get_error_response(
            self.organization.slug,
            qs_params=[("id", str(self.detector.id)), ("id", str(other_detector.id))],
            status_code=400,
        )

        # Verify detector was not affected
        self.assert_unaffected_detectors([self.detector, other_detector])

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_advertises_alerts_write(self) -> None:
        with self.feature(agent_token.FEATURE_FLAG):
            response = self.create_agent_client(["org:read"]).delete(
                f"/api/0/organizations/{self.organization.slug}/detectors/?id={self.detector.id}"
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"]
            == 'Bearer error="insufficient_scope", scope="alerts:write"'
        )
        self.assert_unaffected_detectors([self.detector])

    def test_delete_system_created_detector_by_id_prevented(self) -> None:
        # Test that system-created detectors cannot be deleted via bulk delete by ID
        error_detector = self.create_detector(
            project=self.project,
            name="Error Detector",
            type=ErrorGroupType.slug,
        )

        self.get_error_response(
            self.organization.slug,
            qs_params={"id": str(error_detector.id)},
            status_code=403,
        )

        self.assert_unaffected_detectors([error_detector])

    def test_delete_system_and_user_created(self) -> None:
        # Test that permission is denied when request includes system-created detectors
        error_detector = self.create_detector(
            project=self.project,
            name="Error Detector",
            type=ErrorGroupType.slug,
        )

        self.get_error_response(
            self.organization.slug,
            qs_params=[
                ("id", str(self.detector.id)),
                ("id", str(error_detector.id)),
            ],
            status_code=403,
        )

        self.assert_unaffected_detectors([self.detector, error_detector])

    def test_delete_system_and_user_created_with_query_filters(self) -> None:
        # Test that permission is denied when query filter request includes system-created detectors
        error_detector = self.create_detector(
            project=self.project,
            name="Test Error Detector",
            type=ErrorGroupType.slug,
        )

        self.get_error_response(
            self.organization.slug,
            qs_params={"query": "Test", "project": self.project.id},
            status_code=403,
        )

        self.assert_unaffected_detectors([self.detector, error_detector])

    def test_delete_dual_written_detector_cleans_up_alert_rule(self) -> None:
        alert_rule = self.create_alert_rule(
            organization=self.organization,
            projects=[self.project],
        )
        detector = self.create_detector(
            project=self.project,
            type=MetricIssue.slug,
            workflow_condition_group=self.create_data_condition_group(
                organization=self.organization
            ),
        )
        self.create_alert_rule_detector(alert_rule_id=alert_rule.id, detector=detector)
        workflow = self.create_workflow(organization=self.organization)
        self.create_alert_rule_workflow(alert_rule_id=alert_rule.id, workflow=workflow)
        self.create_detector_workflow(detector=detector, workflow=workflow)
        subscription = QuerySubscription.objects.get(snuba_query=alert_rule.snuba_query)
        source = self.create_data_source(
            organization=self.organization, source_id=str(subscription.id)
        )
        self.create_data_source_detector(data_source=source, detector=detector)

        detector = AlertRuleDetector.objects.get(alert_rule_id=alert_rule.id).detector
        snuba_query = alert_rule.snuba_query
        subscription = QuerySubscription.objects.get(snuba_query=snuba_query)

        with outbox_runner():
            self.get_success_response(
                self.organization.slug,
                qs_params={"id": str(detector.id)},
                status_code=204,
            )

        with self.tasks():
            run_scheduled_deletions()

        assert not Detector.objects.filter(id=detector.id).exists()
        assert not AlertRule.objects.filter(id=alert_rule.id).exists()
        assert not QuerySubscription.objects.filter(id=subscription.id).exists()
        assert not SnubaQuery.objects.filter(id=snuba_query.id).exists()


@django_db_all
@pytest.mark.parametrize(
    "detector_type",
    [
        "performance_slow_db_query",
        "performance_large_http_payload",
        "query_injection_vulnerability",
    ],
)
def test_performance_detector_api_compatibility(
    factories: Factories, default_project: Project, default_user: User, detector_type: str
) -> None:
    detector = factories.create_detector(
        project=default_project, type=detector_type, config={}, enabled=True
    )
    client = APIClient()
    client.force_authenticate(user=default_user)
    organization_url = f"/api/0/organizations/{default_project.organization.slug}"
    index_url = f"{organization_url}/detectors/"
    detail_url = f"{index_url}{detector.id}/"

    response = client.get(index_url, {"id": detector.id})
    assert response.status_code == 200
    assert [item["id"] for item in response.data] == [str(detector.id)]

    response = client.get(detail_url)
    assert response.status_code == 200
    assert response.data["type"] == detector_type

    response = client.put(f"{index_url}?id={detector.id}", {"enabled": False}, format="json")
    assert response.status_code == 200
    detector.refresh_from_db()
    assert detector.enabled is False

    response = client.get(f"{organization_url}/detector-types/")
    assert response.status_code == 200
    assert detector_type not in response.data

    response = client.post(
        f"{organization_url}/projects/{default_project.slug}/detectors/",
        {"type": detector_type, "name": "Performance Detector"},
        format="json",
    )
    assert response.status_code == 400
    assert "Detector type not compatible with detectors" in response.data["type"]

    response = client.put(detail_url, {"name": "Renamed Detector"}, format="json")
    assert response.status_code == 400
    assert "Detector type not compatible with detectors" in response.data["type"]

    response = client.delete(detail_url)
    assert response.status_code == 403

    response = client.delete(f"{index_url}?id={detector.id}")
    assert response.status_code == 403
    assert Detector.objects.filter(id=detector.id).exists()
