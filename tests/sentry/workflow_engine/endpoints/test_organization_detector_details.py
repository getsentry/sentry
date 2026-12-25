from datetime import timedelta
from typing import Any
from unittest import mock

import meteorjson as orjson
import pytest
from django.db.models import QuerySet
from django.test import override_settings
from django.utils import timezone
from jsonschema import ValidationError as JSONSchemaValidationError
from rest_framework.exceptions import ErrorDetail
from rest_framework.test import APIClient
from urllib3.response import HTTPResponse

from sentry import audit_log, features
from sentry.api.serializers import serialize
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.grouping.grouptype import ErrorGroupType
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.incidents.utils.subscription_limits import METRIC_SUBSCRIPTION_FEATURE_FLAGS
from sentry.models.auditlogentry import AuditLogEntry
from sentry.monitors.grouptype import MonitorIncidentType
from sentry.monitors.types import DATA_SOURCE_CRON_MONITOR
from sentry.seer import agent_token
from sentry.seer.anomaly_detection.types import (
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
    StoreDataResponse,
)
from sentry.silo.base import SiloMode
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import QuerySubscription, SnubaQuery, SnubaQueryEventType
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.testutils.asserts import assert_status_code
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers import with_feature
from sentry.testutils.outbox import outbox_runner
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test
from sentry.testutils.skips import requires_kafka, requires_snuba
from sentry.workflow_engine.defaults.detectors import (
    ensure_default_all_projects_detector,
    ensure_default_detectors,
)
from sentry.workflow_engine.models import (
    AlertRuleDetector,
    DataCondition,
    DataConditionGroup,
    DataSource,
    DataSourceDetector,
    Detector,
)
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.models.detector_workflow import DetectorWorkflow
from sentry.workflow_engine.registry import condition_handler_registry
from sentry.workflow_engine.types import (
    DetectorPriorityLevel,
    FeatureGate,
    WorkflowEngineAPIOperation,
    WorkflowSettings,
    WorkflowType,
)
from sentry.workflow_engine.typings.grouptype import IssueStreamGroupType
from tests.sentry.workflow_engine.endpoints.test_helpers import (
    GATE_FEATURE,
    GET_AND_PUT_ONLY_AVAILABILITY,
    assert_querysets_unchanged,
    override_detector_api_availability,
    override_workflow_api_availability,
)
from tests.sentry.workflow_engine.test_base import ProjectAccessTestMixin

pytestmark = [pytest.mark.sentry_metrics, requires_snuba, requires_kafka]

AGENT_TOKEN_SECRET = "test-seer-api-shared-secret-thirty-two-bytes!"


@cell_silo_test
class OrganizationDetectorWorkflowAccessTest(APITestCase, ProjectAccessTestMixin):
    endpoint = "sentry-api-0-organization-detector-details"
    method = "PUT"

    def setUp(self) -> None:
        super().setUp()
        self.setup_project_access_test_data()
        self.organization.update_option("sentry:alerts_member_write", True)
        self.login_as(self.limited_user)
        self.detector = self.create_detector(
            project=self.user_project, type=MonitorIncidentType.slug
        )
        self.connection = self.create_detector_workflow(
            detector=self.detector, workflow=self.user_workflow
        )

    def test_workflow_attachment_permissions(self) -> None:
        workflow_url = (
            f"/api/0/organizations/{self.organization.slug}/workflows/{self.other_workflow.id}/"
        )
        assert self.client.get(workflow_url).status_code == 403
        original_name = self.detector.name

        self.get_error_response(
            self.organization.slug,
            self.detector.id,
            name="Unauthorized change",
            workflowIds=[self.unattached_workflow.id, self.other_workflow.id],
            status_code=403,
        )

        self.detector.refresh_from_db()
        assert self.detector.name == original_name
        assert list(
            DetectorWorkflow.objects.filter(detector=self.detector).values_list("id", flat=True)
        ) == [self.connection.id]
        assert self.client.get(workflow_url).status_code == 403

        # An authorized replacement still succeeds after the rejected update.
        self.get_success_response(
            self.organization.slug,
            self.detector.id,
            workflowIds=[self.unattached_workflow.id],
        )

        assert list(
            DetectorWorkflow.objects.filter(detector=self.detector).values_list(
                "workflow_id", flat=True
            )
        ) == [self.unattached_workflow.id]


@pytest.mark.snuba_ci
@with_feature(METRIC_SUBSCRIPTION_FEATURE_FLAGS)
class OrganizationDetectorDetailsBaseTest(APITestCase):
    endpoint = "sentry-api-0-organization-detector-details"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.environment = self.create_environment(
            organization_id=self.organization.id, name="production"
        )
        with self.tasks():
            self.snuba_query = create_snuba_query(
                query_type=SnubaQuery.Type.ERROR,
                dataset=Dataset.Events,
                query="hello",
                aggregate="count()",
                time_window=timedelta(minutes=1),
                resolution=timedelta(minutes=1),
                environment=self.environment,
                event_types=[SnubaQueryEventType.EventType.ERROR],
            )
            self.query_subscription = create_snuba_subscription(
                project=self.project,
                subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
                snuba_query=self.snuba_query,
            )
        self.data_source = self.create_data_source(
            organization=self.organization, source_id=self.query_subscription.id
        )
        self.data_condition_group = self.create_data_condition_group(
            organization_id=self.organization.id,
            logic_type=DataConditionGroup.Type.ANY,
        )
        self.condition = self.create_data_condition(
            condition_group=self.data_condition_group,
            type=Condition.LESS,
            comparison=50,
            condition_result=DetectorPriorityLevel.LOW,
        )
        self.resolve_condition = self.create_data_condition(
            condition_group=self.data_condition_group,
            type=Condition.GREATER_OR_EQUAL,
            comparison=50,
            condition_result=DetectorPriorityLevel.OK,
        )
        self.detector = self.create_detector(
            project=self.project,
            name="Test Detector",
            type=MetricIssue.slug,
            workflow_condition_group=self.data_condition_group,
        )
        self.data_source_detector = self.create_data_source_detector(
            data_source=self.data_source, detector=self.detector
        )
        assert self.detector.data_sources is not None

    def detector_querysets(self) -> dict[str, QuerySet[Any]]:
        return {
            "detectors": Detector.objects.filter(id=self.detector.id),
            "data_sources": DataSource.objects.filter(organization=self.organization),
            "data_source_detectors": DataSourceDetector.objects.filter(detector=self.detector),
            "subscriptions": QuerySubscription.objects.filter(project=self.project),
            "snuba_queries": SnubaQuery.objects.filter(id=self.snuba_query.id),
            "condition_groups": DataConditionGroup.objects.filter(id=self.data_condition_group.id),
            "conditions": DataCondition.objects.filter(condition_group=self.data_condition_group),
            "detector_workflows": DetectorWorkflow.objects.filter(detector=self.detector),
            "scheduled_deletions": CellScheduledDeletion.objects.filter(
                model_name="Detector", object_id=self.detector.id
            ),
        }


@cell_silo_test
class OrganizationDetectorDetailsGetTest(OrganizationDetectorDetailsBaseTest):
    def test_discovery_exclusion_does_not_block_detail(self) -> None:
        with override_detector_api_availability(
            MetricIssue.slug, {WorkflowEngineAPIOperation.DISCOVER: False}
        ):
            response = self.get_success_response(self.organization.slug, self.detector.id)
        assert response.data == serialize(self.detector)

    def test_simple(self) -> None:
        response = self.get_success_response(self.organization.slug, self.detector.id)
        assert response.data == serialize(self.detector)

    def test_get_feature_gate(self) -> None:
        with override_detector_api_availability(
            MetricIssue.slug, {WorkflowEngineAPIOperation.GET: FeatureGate(GATE_FEATURE)}
        ):
            with self.feature({GATE_FEATURE: False}):
                self.get_error_response(self.organization.slug, self.detector.id, status_code=404)

            with self.feature(GATE_FEATURE):
                response = self.get_success_response(self.organization.slug, self.detector.id)
        assert response.data == serialize(self.detector)

    def test_list_exclusion_does_not_affect_detail(self) -> None:
        with override_detector_api_availability(
            MetricIssue.slug, {WorkflowEngineAPIOperation.LIST: False}
        ):
            response = self.get_success_response(self.organization.slug, self.detector.id)
        assert response.data == serialize(self.detector)

    def test_get_feature_gate_uses_authorized_actor(self) -> None:
        allowed_user = self.create_user(is_superuser=False)
        denied_user = self.create_user(is_superuser=False)
        for user in (allowed_user, denied_user):
            self.create_member(
                user=user, organization=self.organization, role="member", teams=[self.team]
            )
        allowed_user_id = allowed_user.id

        class ActorFeatureHandler(features.BatchFeatureHandler):
            features = {GATE_FEATURE}

            def _check_for_batch(self, feature_name: str, entity: Any, actor: Any) -> bool:
                return actor is not None and actor.id == allowed_user_id

            def batch_has(self, *args: Any, **kwargs: Any) -> None:
                raise NotImplementedError

        with (
            mock.patch.dict(
                features.default_manager._handler_registry, {GATE_FEATURE: [ActorFeatureHandler()]}
            ),
            override_detector_api_availability(
                MetricIssue.slug, {WorkflowEngineAPIOperation.GET: FeatureGate(GATE_FEATURE)}
            ),
        ):
            self.login_as(allowed_user)
            response = self.get_success_response(self.organization.slug, self.detector.id)
            assert response.data == serialize(self.detector)

            self.login_as(denied_user)
            self.get_error_response(self.organization.slug, self.detector.id, status_code=404)

    def test_does_not_exist(self) -> None:
        self.get_error_response(self.organization.slug, 999999999, status_code=404)

    def test_permission_denied_when_open_membership_disabled(self) -> None:
        """
        Test that members cannot access detectors for projects they don't have team access to
        when Open Membership is disabled. This is a regression test for an IDOR vulnerability.
        """
        # Disable Open Membership
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        # Create a user who is a member of the org but NOT a member of any team
        user_no_team = self.create_user(is_superuser=False)
        self.create_member(
            user=user_no_team, organization=self.organization, role="member", teams=[]
        )
        self.login_as(user_no_team)

        # Should get 403 Forbidden since user has no access to the project
        self.get_error_response(self.organization.slug, self.detector.id, status_code=403)

    def test_permission_allowed_when_open_membership_enabled(self) -> None:
        """
        Test that members CAN access detectors for any project when Open Membership is enabled.
        """
        # Enable Open Membership (default)
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        # Create a user who is a member of the org but NOT a member of any team
        user_no_team = self.create_user(is_superuser=False)
        self.create_member(
            user=user_no_team, organization=self.organization, role="member", teams=[]
        )
        self.login_as(user_no_team)

        # Should succeed since Open Membership allows access to all projects
        response = self.get_success_response(self.organization.slug, self.detector.id)
        assert response.data == serialize(self.detector)

    def test_permission_allowed_when_user_has_team_membership(self) -> None:
        """
        Test that members CAN access detectors for projects they have team access to
        even when Open Membership is disabled.
        """
        # Disable Open Membership
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        # Create a user who is a member of the project's team
        user_with_team = self.create_user(is_superuser=False)
        self.create_member(
            user=user_with_team,
            organization=self.organization,
            role="member",
            teams=[self.team],
        )
        self.login_as(user_with_team)

        # Should succeed since user has team access to the project
        response = self.get_success_response(self.organization.slug, self.detector.id)
        assert response.data == serialize(self.detector)

    def test_malformed_id(self) -> None:
        from django.urls import reverse

        # get_error_response can't generate an invalid URL, so we have to
        # generate a correct one and replace the valid ID with an invalid one.
        good_url = reverse(self.endpoint, args=[self.organization.slug, 7654])
        bad_url = good_url.replace("7654", "not-an-id")
        assert_status_code(self.client.get(bad_url), 404)

    def test_pending_deletion(self) -> None:
        detector = self.create_detector()
        detector.status = ObjectStatus.PENDING_DELETION
        detector.save()
        self.get_error_response(self.organization.slug, detector.id, status_code=404)

    def test_with_alert_rule_mapping(self) -> None:
        # Create a metric alert rule mapping
        metric_alert_id = 12345
        AlertRuleDetector.objects.create(alert_rule_id=metric_alert_id, detector=self.detector)

        response = self.get_success_response(self.organization.slug, self.detector.id)

        assert response.data["alertRuleId"] == metric_alert_id
        assert response.data["ruleId"] is None

    def test_with_issue_rule_mapping(self) -> None:
        # Create an issue alert rule mapping
        issue_rule_id = 67890
        AlertRuleDetector.objects.create(rule_id=issue_rule_id, detector=self.detector)

        response = self.get_success_response(self.organization.slug, self.detector.id)

        assert response.data["ruleId"] == issue_rule_id
        assert response.data["alertRuleId"] is None

    def test_without_alert_rule_mapping(self) -> None:
        """Test that alertRuleId and ruleId are null when no mapping exists"""
        response = self.get_success_response(self.organization.slug, self.detector.id)

        # Verify the mapping fields are null when no mapping exists
        assert response.data["alertRuleId"] is None
        assert response.data["ruleId"] is None

    def test_all_projects_detector_get_success(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        response = self.get_success_response(self.organization.slug, all_projects_detector.id)
        assert response.data["id"] == str(all_projects_detector.id)
        assert response.data["projectId"] is None


@cell_silo_test
class OrganizationDetectorDetailsPutTest(OrganizationDetectorDetailsBaseTest):
    method = "PUT"

    def setUp(self) -> None:
        super().setUp()
        self.valid_data = {
            "id": self.detector.id,
            "projectId": self.project.id,
            "name": "Updated Detector",
            "type": MetricIssue.slug,
            "dateCreated": self.detector.date_added,
            "dateUpdated": timezone.now(),
            "dataSources": [
                {
                    "queryType": self.snuba_query.type,
                    "dataset": self.snuba_query.dataset,
                    "query": "updated query",
                    "aggregate": self.snuba_query.aggregate,
                    "timeWindow": 300,
                    "environment": self.environment.name,
                    "eventTypes": [event_type.name for event_type in self.snuba_query.event_types],
                }
            ],
            "conditionGroup": {
                "id": self.data_condition_group.id,
                "organizationId": self.organization.id,
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "id": self.condition.id,
                        "comparison": 100,
                        "type": Condition.GREATER,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.condition.condition_group.id,
                    },
                    {
                        "id": self.resolve_condition.id,
                        "comparison": 100,
                        "type": Condition.LESS_OR_EQUAL,
                        "conditionResult": DetectorPriorityLevel.OK,
                        "conditionGroupId": self.condition.condition_group.id,
                    },
                ],
            },
            "config": self.detector.config,
        }
        assert SnubaQuery.objects.get(id=self.snuba_query.id)

    def assert_detector_updated(self, detector: Detector) -> None:
        assert detector.name == "Updated Detector"
        assert detector.type == MetricIssue.slug
        assert detector.project_id == self.project.id

    def assert_condition_group_updated(self, condition_group: DataConditionGroup | None) -> None:
        assert condition_group
        assert condition_group.logic_type == DataConditionGroup.Type.ANY
        assert condition_group.organization_id == self.organization.id

    def assert_data_condition_updated(self, condition: DataCondition) -> None:
        assert condition.type == Condition.GREATER.value
        assert condition.comparison == 100
        assert condition.condition_result == DetectorPriorityLevel.HIGH

    def assert_snuba_query_updated(self, snuba_query: SnubaQuery) -> None:
        assert snuba_query.query == "updated query"
        assert snuba_query.time_window == 300

    def test_put_feature_gate(self) -> None:
        # LIST alone doesn't restrict updates
        with override_detector_api_availability(
            MetricIssue.slug,
            {
                WorkflowEngineAPIOperation.PUT: FeatureGate(GATE_FEATURE),
                WorkflowEngineAPIOperation.LIST: False,
            },
        ):
            with (
                self.feature({GATE_FEATURE: False}),
                assert_querysets_unchanged(**self.detector_querysets()),
            ):
                self.get_error_response(
                    self.organization.slug, self.detector.id, **self.valid_data, status_code=404
                )

            with self.feature(GATE_FEATURE), self.tasks():
                self.get_success_response(
                    self.organization.slug, self.detector.id, **self.valid_data
                )

        self.detector.refresh_from_db()
        self.assert_detector_updated(self.detector)

    def test_put_excluded_target_type_is_rejected(self) -> None:
        with (
            override_detector_api_availability(
                MonitorIncidentType.slug, {WorkflowEngineAPIOperation.PUT: False}
            ),
            assert_querysets_unchanged(**self.detector_querysets()),
        ):
            response = self.get_error_response(
                self.organization.slug,
                self.detector.id,
                name="Unauthorized change",
                type=MonitorIncidentType.slug,
                status_code=400,
            )
        assert "type" in response.data

    def test_update(self) -> None:
        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **self.valid_data,
                status_code=200,
            )

        detector = Detector.objects.get(id=response.data["id"])
        assert response.data == serialize([detector])[0]
        self.assert_detector_updated(detector)

        condition_group = detector.workflow_condition_group
        self.assert_condition_group_updated(condition_group)

        conditions = list(DataCondition.objects.filter(condition_group=condition_group))
        assert len(conditions) == 2
        condition = DataCondition.objects.get(
            condition_group=condition_group, type=Condition.GREATER.value
        )
        self.assert_data_condition_updated(condition)

        data_source_detector = DataSourceDetector.objects.get(detector=detector)
        data_source = DataSource.objects.get(id=data_source_detector.data_source.id)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query.id)
        self.assert_snuba_query_updated(snuba_query)

    def test_update_cannot_remove_internal_condition_without_group_id(self) -> None:
        condition = self.create_data_condition(
            condition_group=self.data_condition_group,
            type=Condition.FIRST_SEEN_EVENT,
            comparison=True,
        )
        del self.valid_data["conditionGroup"]["id"]
        handler = condition_handler_registry.get(Condition.FIRST_SEEN_EVENT)
        with mock.patch.object(handler, "is_internal", True):
            response = self.get_error_response(
                self.organization.slug,
                self.detector.id,
                raw_data={"conditionGroup": self.valid_data["conditionGroup"]},
                status_code=400,
            )
        assert "Internal condition groups" in str(response.data)
        condition.refresh_from_db()
        assert condition.type == Condition.FIRST_SEEN_EVENT

    def test_update_description(self) -> None:
        assert self.detector.description is None

        data = {
            "description": "New description for the detector",
        }

        with self.tasks():
            self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        self.detector.refresh_from_db()
        assert self.detector.description == "New description for the detector"

    def test_update_eap_invalid_time_window_rejected(self) -> None:
        data = {**self.valid_data}
        data["dataSources"] = [
            {
                "queryType": SnubaQuery.Type.PERFORMANCE.value,
                "dataset": Dataset.EventsAnalyticsPlatform.value,
                "query": "span.op:http.client",
                "aggregate": "count()",
                "timeWindow": 60,  # below the 300-second EAP floor
                "environment": self.environment.name,
                "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN.name.lower()],
            }
        ]
        response = self.get_error_response(
            self.organization.slug,
            self.detector.id,
            **data,
            status_code=400,
        )
        assert "Invalid Time Window" in str(response.data)

        # 450 seconds is above the floor but not a valid granularity
        data["dataSources"][0]["timeWindow"] = 450
        response = self.get_error_response(
            self.organization.slug,
            self.detector.id,
            **data,
            status_code=400,
        )
        assert "Invalid Time Window" in str(response.data)

        # 300 seconds (5 minutes) is the smallest valid EAP window
        data["dataSources"][0]["timeWindow"] = 300
        with self.tasks():
            self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

    def test_update_comparison_delta_invalid(self) -> None:
        data = {**self.valid_data}
        data["config"] = {
            "detectionType": AlertRuleDetectionType.PERCENT.value,
            "comparisonDelta": 0,
        }

        response = self.get_error_response(
            self.organization.slug,
            self.detector.id,
            **data,
            status_code=400,
        )
        assert response.data["config"][0] == ErrorDetail(
            string="Invalid config: 0 is not one of [300, 900, 3600, 86400, 604800, 2592000]",
            code="invalid",
        )

        data["config"]["comparisonDelta"] = 2592001

        response = self.get_error_response(
            self.organization.slug,
            self.detector.id,
            **data,
            status_code=400,
        )
        assert response.data["config"][0] == ErrorDetail(
            string="Invalid config: 2592001 is not one of [300, 900, 3600, 86400, 604800, 2592000]",
            code="invalid",
        )

        data["config"]["comparisonDelta"] = 300
        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )
        assert response.data["config"]["comparisonDelta"] == 300

    def test_update_comparison_delta_with_non_percent_detection_type(self) -> None:
        data = {
            **self.valid_data,
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
                "comparisonDelta": 3600,
            },
        }

        response = self.get_error_response(
            self.organization.slug,
            self.detector.id,
            **data,
            status_code=400,
        )
        assert response.data["config"] == [
            ErrorDetail(
                string="`comparisonDelta` can only be set when `detectionType` is 'percent', not 'static'.",
                code="invalid",
            )
        ]

    def test_update_add_data_condition(self) -> None:
        """
        Test that we can add an additional data condition
        """
        data = {**self.valid_data}
        condition_group_data = {
            "comparison": 50,
            "type": Condition.GREATER,
            "conditionResult": DetectorPriorityLevel.MEDIUM,
            "conditionGroupId": self.condition.condition_group.id,
        }
        data["conditionGroup"]["conditions"].append(condition_group_data)
        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        detector = Detector.objects.get(id=response.data["id"])
        condition_group = detector.workflow_condition_group
        assert condition_group
        conditions = list(DataCondition.objects.filter(condition_group=condition_group))
        assert len(conditions) == 3

    def test_update_bad_schema(self) -> None:
        """
        Test when we encounter bad data in the payload
        """
        data = {**self.valid_data}
        condition_group_data = {
            "comparison": "betterThan",
            "type": Condition.GREATER,
            "conditionResult": DetectorPriorityLevel.MEDIUM,
            "conditionGroupId": self.condition.condition_group.id,
        }
        data["conditionGroup"]["conditions"].append(condition_group_data)
        with self.tasks():
            self.get_error_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=400,
            )

    def test_update_owner_to_user(self) -> None:
        # Initially no owner
        assert self.detector.owner_user_id is None
        assert self.detector.owner_team_id is None

        data = {
            "owner": self.user.get_actor_identifier(),
        }

        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        detector = Detector.objects.get(id=response.data["id"])

        # Verify owner is set correctly
        assert detector.owner_user_id == self.user.id
        assert detector.owner_team_id is None
        assert detector.owner is not None
        assert detector.owner.identifier == self.user.get_actor_identifier()

        # Verify serialized response includes owner
        assert response.data["owner"] == {
            "email": self.user.email,
            "id": str(self.user.id),
            "name": self.user.get_username(),
            "type": "user",
        }

    def test_update_owner_to_team(self) -> None:
        # Set initial user owner
        self.detector.owner_user_id = self.user.id
        self.detector.save()

        # Create a team
        team = self.create_team(organization=self.organization)

        data = {
            "owner": f"team:{team.id}",
        }

        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        detector = Detector.objects.get(id=response.data["id"])

        # Verify owner changed to team
        assert detector.owner_user_id is None
        assert detector.owner_team_id == team.id
        assert detector.owner is not None
        assert detector.owner.identifier == f"team:{team.id}"

        # Verify serialized response includes team owner
        assert response.data["owner"] == {
            "id": str(team.id),
            "name": team.slug,
            "type": "team",
        }

    def test_update_clear_owner(self) -> None:
        # Set initial owner
        self.detector.owner_user_id = self.user.id
        self.detector.save()

        data = {
            "owner": None,
        }

        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        detector = Detector.objects.get(id=response.data["id"])

        # Verify owner is cleared
        assert detector.owner_user_id is None
        assert detector.owner_team_id is None
        assert detector.owner is None

        # Verify serialized response shows no owner
        assert response.data["owner"] is None

    def test_disable_detector(self) -> None:
        assert self.detector.enabled is True
        assert self.detector.status == ObjectStatus.ACTIVE

        data = {
            "enabled": False,
        }
        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        detector = Detector.objects.get(id=response.data["id"])
        assert detector.enabled is False
        assert detector.status == ObjectStatus.ACTIVE

    def test_enable_detector(self) -> None:
        self.detector.update(enabled=False)

        data = {
            "enabled": True,
        }
        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        detector = Detector.objects.get(id=response.data["id"])
        assert detector.enabled is True
        assert detector.status == ObjectStatus.ACTIVE

    def test_update_workflows_add_workflow(self) -> None:
        workflow1 = self.create_workflow(organization_id=self.organization.id)
        workflow2 = self.create_workflow(organization_id=self.organization.id)

        assert DetectorWorkflow.objects.filter(detector=self.detector).count() == 0

        data = {
            "workflowIds": [workflow1.id, workflow2.id],
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        assert sorted(response.data["workflowIds"]) == sorted(
            [str(workflow1.id), str(workflow2.id)]
        )

        detector_workflows = DetectorWorkflow.objects.filter(detector=self.detector)
        assert detector_workflows.count() == 2
        workflow_ids = {dw.workflow_id for dw in detector_workflows}
        assert workflow_ids == {workflow1.id, workflow2.id}

        with assume_test_silo_mode(SiloMode.CONTROL):
            audit_entries = AuditLogEntry.objects.filter(
                event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
                actor=self.user,
            )
            assert audit_entries.count() == 2
            assert {entry.target_object for entry in audit_entries} == {
                dw.id for dw in detector_workflows
            }

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_advertises_org_write_for_all_projects_workflow(self) -> None:
        workflow = self.create_workflow(organization_id=self.organization.id)
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        self.create_detector_workflow(detector=all_projects_detector, workflow=workflow)

        def create_agent_client(scopes: list[str]) -> APIClient:
            token, _ = agent_token.encode_agent_token(
                user_id=self.user.id,
                organization_id=self.organization.id,
                scopes=scopes,
                session_id="detector-workflow-update",
            )
            client = APIClient()
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
            return client

        with self.feature(agent_token.FEATURE_FLAG):
            response = create_agent_client(["alerts:write"]).put(
                f"/api/0/organizations/{self.organization.slug}/detectors/{self.detector.id}/",
                data={"workflowIds": [workflow.id]},
                format="json",
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="org:write"'
        )
        assert not DetectorWorkflow.objects.filter(
            detector=self.detector, workflow=workflow
        ).exists()

        with self.feature(agent_token.FEATURE_FLAG), outbox_runner():
            retry_response = create_agent_client(["org:write"]).put(
                f"/api/0/organizations/{self.organization.slug}/detectors/{self.detector.id}/",
                data={"workflowIds": [workflow.id]},
                format="json",
            )

        assert retry_response.status_code == 200, retry_response.content
        assert DetectorWorkflow.objects.filter(detector=self.detector, workflow=workflow).exists()

    def test_update_workflows_replace_workflows(self) -> None:
        """Test replacing existing workflows with new ones"""
        existing_workflow = self.create_workflow(organization_id=self.organization.id)
        new_workflow = self.create_workflow(organization_id=self.organization.id)

        existing_detector_workflow = DetectorWorkflow.objects.create(
            detector=self.detector, workflow=existing_workflow
        )
        assert DetectorWorkflow.objects.filter(detector=self.detector).count() == 1

        data = {
            "workflowIds": [new_workflow.id],
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        assert response.data["workflowIds"] == [str(new_workflow.id)]

        # Verify old workflow was removed and new one added
        detector_workflows = DetectorWorkflow.objects.filter(detector=self.detector)
        assert detector_workflows.count() == 1
        detector_workflow = detector_workflows.first()
        assert detector_workflow is not None
        assert detector_workflow.workflow_id == new_workflow.id

        # Verify audit log entries for both adding new workflow and removing old workflow
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
                    actor=self.user,
                    target_object=detector_workflow.id,
                ).count()
                == 1
            )

            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
                    actor=self.user,
                    target_object=existing_detector_workflow.id,
                ).count()
                == 1
            )

    def test_update_workflows_remove_all_workflows(self) -> None:
        """Test removing all workflows by passing empty list"""
        # Create and connect a workflow initially
        workflow = self.create_workflow(organization_id=self.organization.id)
        detector_workflow = DetectorWorkflow.objects.create(
            detector=self.detector, workflow=workflow
        )
        assert DetectorWorkflow.objects.filter(detector=self.detector).count() == 1

        data = {
            **self.valid_data,
            "workflowIds": [],
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        assert response.data["workflowIds"] == []

        # Verify all workflows were removed
        assert DetectorWorkflow.objects.filter(detector=self.detector).count() == 0

        # Verify audit log entry for removing workflow
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
                    actor=self.user,
                    target_object=detector_workflow.id,
                ).count()
                == 1
            )

    def test_update_workflows_cannot_attach_readable_workflow_type_closed_for_list(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, type=WorkflowType.INBOX
        )

        with override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY):
            response = self.get_error_response(
                self.organization.slug,
                self.detector.id,
                **{**self.valid_data, "workflowIds": [inbox_workflow.id]},
                status_code=400,
            )

        assert "Some workflows do not exist" in str(response.data)

        assert not DetectorWorkflow.objects.filter(detector=self.detector).exists()

    def test_update_workflows_keeps_connection_to_readable_workflow_type_closed_for_list(
        self,
    ) -> None:
        alert_workflow = self.create_workflow(organization_id=self.organization.id)

        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, type=WorkflowType.INBOX
        )

        self.create_detector_workflow(detector=self.detector, workflow=inbox_workflow)

        with (
            override_workflow_api_availability(WorkflowType.INBOX, GET_AND_PUT_ONLY_AVAILABILITY),
            outbox_runner(),
        ):
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                workflowIds=[alert_workflow.id],
                status_code=200,
            )

        assert response.data["workflowIds"] == [str(alert_workflow.id)]

        connected_workflow_ids = set(
            DetectorWorkflow.objects.filter(detector=self.detector).values_list(
                "workflow_id", flat=True
            )
        )

        assert connected_workflow_ids == {alert_workflow.id, inbox_workflow.id}

    def test_update_workflows_can_attach_workflow_type_open_for_list(self) -> None:
        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, type=WorkflowType.INBOX
        )

        with (
            override_workflow_api_availability(
                WorkflowType.INBOX, WorkflowSettings.DEFAULT_API_AVAILABILITY
            ),
            outbox_runner(),
        ):
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **{**self.valid_data, "workflowIds": [inbox_workflow.id]},
                status_code=200,
            )

        assert response.data["workflowIds"] == [str(inbox_workflow.id)]

    def test_update_workflows_removes_omitted_connection_to_workflow_type_open_for_list(
        self,
    ) -> None:
        alert_workflow = self.create_workflow(organization_id=self.organization.id)

        inbox_workflow = self.create_workflow(
            organization_id=self.organization.id, type=WorkflowType.INBOX
        )

        self.create_detector_workflow(detector=self.detector, workflow=inbox_workflow)

        with (
            override_workflow_api_availability(
                WorkflowType.INBOX, WorkflowSettings.DEFAULT_API_AVAILABILITY
            ),
            outbox_runner(),
        ):
            self.get_success_response(
                self.organization.slug,
                self.detector.id,
                workflowIds=[alert_workflow.id],
                status_code=200,
            )

        connected_workflow_ids = set(
            DetectorWorkflow.objects.filter(detector=self.detector).values_list(
                "workflow_id", flat=True
            )
        )

        assert connected_workflow_ids == {alert_workflow.id}

    def test_update_workflows_invalid_workflow_ids(self) -> None:
        """Test validation failure with non-existent workflow IDs"""
        data = {
            **self.valid_data,
            "workflowIds": [999999],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.detector.id,
            **data,
            status_code=400,
        )

        assert "Some workflows do not exist" in str(response.data)

    def test_update_workflows_from_different_organization(self) -> None:
        """Test validation failure when workflows belong to different organization"""
        other_org = self.create_organization()
        other_workflow = self.create_workflow(organization_id=other_org.id)

        data = {
            **self.valid_data,
            "workflowIds": [other_workflow.id],
        }

        response = self.get_error_response(
            self.organization.slug,
            self.detector.id,
            **data,
            status_code=400,
        )

        assert "Some workflows do not exist" in str(response.data)

    def test_update_workflows_transaction_rollback_on_validation_failure(self) -> None:
        """Test that detector updates are rolled back when workflow validation fails"""
        existing_workflow = self.create_workflow(organization_id=self.organization.id)
        DetectorWorkflow.objects.create(detector=self.detector, workflow=existing_workflow)

        initial_detector_name = self.detector.name
        initial_workflow_count = DetectorWorkflow.objects.filter(detector=self.detector).count()

        data = {
            **self.valid_data,
            "name": "Should Not Be Updated",
            "workflowIds": [999999],
        }

        with outbox_runner():
            response = self.get_error_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=400,
            )

        self.detector.refresh_from_db()
        assert self.detector.name == initial_detector_name
        assert (
            DetectorWorkflow.objects.filter(detector=self.detector).count()
            == initial_workflow_count
        )
        assert "Some workflows do not exist" in str(response.data)

        # Verify no workflow-related audit entries were created
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
                    actor=self.user,
                ).count()
                == 0
            )
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
                    actor=self.user,
                ).count()
                == 0
            )

    def test_update_without_workflow_ids(self) -> None:
        """Test that omitting workflowIds doesn't affect existing workflow connections"""
        workflow = self.create_workflow(organization_id=self.organization.id)
        DetectorWorkflow.objects.create(detector=self.detector, workflow=workflow)
        assert DetectorWorkflow.objects.filter(detector=self.detector).count() == 1

        data = {
            **self.valid_data,
            "name": "Updated Without Workflows",
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        assert response.data["workflowIds"] == [str(workflow.id)]

        self.detector.refresh_from_db()
        assert self.detector.name == "Updated Without Workflows"
        assert DetectorWorkflow.objects.filter(detector=self.detector).count() == 1

    def test_update_workflows_no_changes(self) -> None:
        """Test that passing the same workflow IDs doesn't change anything"""
        workflow = self.create_workflow(organization_id=self.organization.id)
        DetectorWorkflow.objects.create(detector=self.detector, workflow=workflow)
        assert DetectorWorkflow.objects.filter(detector=self.detector).count() == 1

        data = {
            **self.valid_data,
            "workflowIds": [workflow.id],  # Same workflow ID that's already connected
        }

        with outbox_runner():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        assert response.data["workflowIds"] == [str(workflow.id)]
        assert DetectorWorkflow.objects.filter(detector=self.detector).count() == 1

        # Verify no workflow-related audit entries were created since no changes were made
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_ADD"),
                    actor=self.user,
                ).count()
                == 0
            )
            assert (
                AuditLogEntry.objects.filter(
                    event=audit_log.get_event_id("DETECTOR_WORKFLOW_REMOVE"),
                    actor=self.user,
                ).count()
                == 0
            )

    def test_update_config_valid(self) -> None:
        """Test updating detector config with valid schema data"""
        # Initial config
        initial_config = {"detection_type": "static"}
        self.detector.config = initial_config
        self.detector.save()

        # Update with valid new config
        updated_config = {"detection_type": "percent", "comparison_delta": 3600}
        data = {
            "config": updated_config,
        }

        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        self.detector.refresh_from_db()
        # Verify config was updated in database (snake_case)
        assert self.detector.config == updated_config
        # API returns camelCase
        assert response.data["config"] == {
            "detectionType": "percent",
            "comparisonDelta": 3600,
        }

    def test_update_config_invalid_schema(self) -> None:
        """Test updating detector config with invalid schema data fails validation"""
        # Config missing required field 'detection_type'
        invalid_config: dict[str, Any] = {}
        data = {
            "config": invalid_config,
        }

        with self.tasks():
            response = self.get_error_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=400,
            )

        assert "config" in response.data
        assert "`detectionType` is required" in str(response.data["config"])

        # Verify config was not updated
        self.detector.refresh_from_db()
        assert self.detector.config != invalid_config

    def test_update_rejects_cross_organization_condition_id(self) -> None:
        """
        Test that the PUT endpoint rejects condition IDs from other organizations, an IDOR test.
        """
        # Create another organization with its own detector and condition
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        other_dcg = self.create_data_condition_group(organization_id=other_org.id)
        other_condition = self.create_data_condition(
            condition_group=other_dcg,
            type=Condition.GREATER,
            comparison=100,
            condition_result=DetectorPriorityLevel.HIGH,
        )
        self.create_detector(
            project=other_project,
            name="Victim Detector",
            type=MetricIssue.slug,
            workflow_condition_group=other_dcg,
        )

        # Verify initial state: other org's condition exists and is attached
        assert other_condition.condition_group_id == other_dcg.id
        assert other_dcg.conditions.count() == 1

        # Attempt to update our detector with the other org's condition ID
        data = {
            "name": self.detector.name,
            "type": MetricIssue.slug,
            "conditionGroup": {
                "id": self.data_condition_group.id,
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "id": other_condition.id,  # Cross-org condition ID
                        "type": Condition.GREATER,
                        "comparison": 999,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                    },
                    {
                        "id": self.resolve_condition.id,
                        "type": Condition.LESS_OR_EQUAL,
                        "comparison": 999,
                        "conditionResult": DetectorPriorityLevel.OK,
                    },
                ],
            },
        }

        with self.tasks():
            response = self.get_error_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=400,
            )

        # Verify the request was rejected
        assert f"Condition with id {other_condition.id} not found" in str(response.data)

        # Verify the other org's condition was NOT modified or stolen
        other_condition.refresh_from_db()
        assert other_condition.comparison == 100  # Original value
        assert other_condition.condition_group_id == other_dcg.id  # Still attached to victim
        assert other_dcg.conditions.count() == 1  # Victim still has their condition

    @with_feature("organizations:anomaly-detection-alerts")
    @mock.patch("sentry.seer.anomaly_detection.delete_rule.delete_rule_in_seer")
    def test_anomaly_detection_to_static(self, mock_seer_request: mock.MagicMock) -> None:
        self.detector.config = {"detection_type": AlertRuleDetectionType.DYNAMIC}
        self.detector.save()

        updated_config = {"detection_type": AlertRuleDetectionType.STATIC}
        data = {"config": updated_config}
        mock_seer_request.return_value = True

        with self.tasks():
            response = self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )
        self.detector.refresh_from_db()
        # Verify config was updated in database (snake_case)
        assert self.detector.config == updated_config
        # API returns camelCase
        assert response.data["config"] == {"detectionType": "static"}
        mock_seer_request.assert_called_once_with(
            source_id=int(self.data_source.source_id), organization=self.organization
        )

    @with_feature("organizations:anomaly-detection-alerts")
    @mock.patch("sentry.seer.anomaly_detection.delete_rule.delete_rule_in_seer")
    def test_update_from_dynamic_failing_schema_check_keeps_seer_data(
        self, mock_seer_request: mock.MagicMock
    ) -> None:
        self.detector.config = {"detection_type": AlertRuleDetectionType.DYNAMIC}
        self.detector.save()

        data = {"config": {"detectionType": AlertRuleDetectionType.STATIC.value}}

        # Force the schema check to fail, rather than relying on a config which happens to get past
        # the validator's own checks
        with (
            mock.patch.object(
                Detector,
                "enforce_config_schema",
                side_effect=JSONSchemaValidationError("Invalid config: schema check failed"),
            ),
            self.tasks(),
        ):
            response = self.get_error_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=400,
            )

            assert response.data["config"][0] == ErrorDetail(
                string="Invalid config: schema check failed", code="invalid"
            )
            # The update was rejected before Seer was told to delete the detector's data
            self.detector.refresh_from_db()
            assert self.detector.config == {"detection_type": AlertRuleDetectionType.DYNAMIC}
            mock_seer_request.assert_not_called()

    @with_feature("organizations:anomaly-detection-alerts")
    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    def test_update_to_dynamic_failing_schema_check_sends_no_seer_data(
        self, mock_seer_request: mock.MagicMock
    ) -> None:
        self.detector.config = {"detection_type": AlertRuleDetectionType.STATIC}
        self.detector.save()

        # Have Seer accept the data, so that if it were sent, the update would still fail on the
        # schema check, rather than on Seer's response
        seer_response: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_response), status=200)

        data = {
            "config": {"detectionType": AlertRuleDetectionType.DYNAMIC.value},
            "conditionGroup": {
                "logicType": DataConditionGroup.Type.ANY,
                "conditions": [
                    {
                        "type": Condition.ANOMALY_DETECTION,
                        "comparison": {
                            "sensitivity": AnomalyDetectionSensitivity.HIGH,
                            "seasonality": AnomalyDetectionSeasonality.AUTO,
                            "threshold_type": AnomalyDetectionThresholdType.ABOVE_AND_BELOW,
                        },
                        "conditionResult": DetectorPriorityLevel.HIGH,
                    },
                ],
            },
        }

        # Force the schema check to fail, rather than relying on a config which happens to get past
        # the validator's own checks
        with (
            mock.patch.object(
                Detector,
                "enforce_config_schema",
                side_effect=JSONSchemaValidationError("Invalid config: schema check failed"),
            ),
            self.tasks(),
        ):
            response = self.get_error_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=400,
            )

            assert response.data["config"][0] == ErrorDetail(
                string="Invalid config: schema check failed", code="invalid"
            )
            # The update was rejected before any data was sent to Seer
            self.detector.refresh_from_db()
            assert self.detector.config == {"detection_type": AlertRuleDetectionType.STATIC}
            mock_seer_request.assert_not_called()

    def test_update_data_source_marks_user_updated_when_snapshot_exists(self) -> None:
        data_source_detector = DataSourceDetector.objects.get(detector=self.detector)
        data_source = DataSource.objects.get(id=data_source_detector.data_source.id)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query.id)

        snuba_query.query_snapshot = {
            "type": snuba_query.type,
            "dataset": snuba_query.dataset,
            "query": snuba_query.query,
            "aggregate": snuba_query.aggregate,
        }
        snuba_query.save()

        data = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": self.snuba_query.type,
                    "dataset": self.snuba_query.dataset,
                    "query": "user modified query",
                    "aggregate": self.snuba_query.aggregate,
                    "timeWindow": 300,
                    "environment": self.environment.name,
                    "eventTypes": [event_type.name for event_type in self.snuba_query.event_types],
                }
            ],
        }

        with self.tasks():
            self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **data,
                status_code=200,
            )

        snuba_query.refresh_from_db()
        assert snuba_query.query_snapshot is not None
        assert snuba_query.query_snapshot.get("user_updated") is True

    def test_cannot_update_issue_stream_detector(self) -> None:
        issue_stream_detector = ensure_default_detectors(self.project)[IssueStreamGroupType.slug]
        self.get_error_response(
            self.organization.slug,
            issue_stream_detector.id,
            **self.valid_data,
            status_code=403,
        )

    def test_all_projects_detector_put_forbidden(self) -> None:
        all_projects_detector = ensure_default_all_projects_detector(self.organization.id)
        self.get_error_response(
            self.organization.slug,
            all_projects_detector.id,
            name="Updated Name",
            status_code=403,
        )

    def test_update_rejects_type_change(self) -> None:
        other_org = self.create_organization()
        other_project = self.create_project(organization=other_org)
        other_subscription = create_snuba_subscription(
            project=other_project,
            subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query=self.snuba_query,
        )
        original_status = other_subscription.status

        cron_detector = self.create_detector(
            project=self.project, type=MonitorIncidentType.slug, enabled=True
        )
        cron_data_source = self.create_data_source(
            organization=self.organization,
            source_id=str(other_subscription.id),
            type=DATA_SOURCE_CRON_MONITOR,
        )
        self.create_data_source_detector(data_source=cron_data_source, detector=cron_detector)

        response = self.get_error_response(
            self.organization.slug,
            cron_detector.id,
            type=MetricIssue.slug,
            enabled=False,
            status_code=400,
        )
        assert response.data == {"type": ["The type of a monitor cannot be changed."]}

        cron_detector.refresh_from_db()
        assert cron_detector.type == MonitorIncidentType.slug
        assert cron_detector.enabled is True
        other_subscription.refresh_from_db()
        assert other_subscription.status == original_status

    def test_update_with_matching_type_succeeds(self) -> None:
        self.get_success_response(
            self.organization.slug,
            self.detector.id,
            type=MetricIssue.slug,
            name="Renamed",
        )
        self.detector.refresh_from_db()
        assert self.detector.name == "Renamed"


@cell_silo_test
class OrganizationDetectorDetailsDeleteTest(OrganizationDetectorDetailsBaseTest):
    method = "DELETE"

    @override_settings(SEER_API_SHARED_SECRET=AGENT_TOKEN_SECRET)
    def test_agent_token_advertises_alerts_write(self) -> None:
        token, _ = agent_token.encode_agent_token(
            user_id=self.user.id,
            organization_id=self.organization.id,
            scopes=["org:read"],
            session_id="detector-delete",
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        with self.feature(agent_token.FEATURE_FLAG):
            response = client.delete(
                f"/api/0/organizations/{self.organization.slug}/detectors/{self.detector.id}/"
            )

        assert response.status_code == 403, response.content
        assert (
            response["WWW-Authenticate"]
            == 'Bearer error="insufficient_scope", scope="alerts:write"'
        )
        self.detector.refresh_from_db()
        assert self.detector.status == ObjectStatus.ACTIVE

    def test_delete_feature_gate(self) -> None:
        # LIST alone doesn't restrict deletion
        with override_detector_api_availability(
            MetricIssue.slug,
            {
                WorkflowEngineAPIOperation.DELETE: FeatureGate(GATE_FEATURE),
                WorkflowEngineAPIOperation.LIST: False,
            },
        ):
            with (
                self.feature({GATE_FEATURE: False}),
                assert_querysets_unchanged(**self.detector_querysets()),
            ):
                self.get_error_response(self.organization.slug, self.detector.id, status_code=404)

            with self.feature(GATE_FEATURE), outbox_runner():
                self.get_success_response(self.organization.slug, self.detector.id)

        self.detector.refresh_from_db()
        assert self.detector.status == ObjectStatus.PENDING_DELETION

    def test_simple(self) -> None:
        with outbox_runner():
            self.get_success_response(self.organization.slug, self.detector.id)

        assert CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=self.detector.id
        ).exists()
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                target_object=self.detector.id,
                event=audit_log.get_event_id("DETECTOR_REMOVE"),
                actor=self.user,
            ).exists()
        self.detector.refresh_from_db()
        assert self.detector.status == ObjectStatus.PENDING_DELETION

    def test_delete_denied_without_alert_write_access(self) -> None:
        self.organization.update_option("sentry:alerts_member_write", False)
        member = self.create_user()
        self.create_member(
            user=member, organization=self.organization, role="member", teams=[self.team]
        )
        self.login_as(member)

        self.get_error_response(self.organization.slug, self.detector.id, status_code=403)

        self.detector.refresh_from_db()
        assert self.detector.status != ObjectStatus.PENDING_DELETION
        assert not CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=self.detector.id
        ).exists()

    def test_delete_allowed_without_metric_subscription_feature(self) -> None:
        with outbox_runner():
            self.get_success_response(self.organization.slug, self.detector.id)

        assert CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=self.detector.id
        ).exists()

    def test_error_group_type(self) -> None:
        """
        Test that we do not delete the required error detector
        """
        data_condition_group = self.create_data_condition_group()
        error_detector = self.create_detector(
            project=self.project,
            name="Error Monitor",
            type=ErrorGroupType.slug,
            workflow_condition_group=data_condition_group,
        )
        with outbox_runner():
            self.get_error_response(self.organization.slug, error_detector.id, status_code=403)

        assert not CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=error_detector.id
        ).exists()
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert not AuditLogEntry.objects.filter(
                target_object=error_detector.id,
                event=audit_log.get_event_id("DETECTOR_REMOVE"),
                actor=self.user,
            ).exists()

    @with_feature("organizations:anomaly-detection-alerts")
    @mock.patch("sentry.seer.anomaly_detection.delete_rule.delete_rule_in_seer")
    def test_anomaly_detection(self, mock_seer_request: mock.MagicMock) -> None:
        self.detector.config = {"detection_type": AlertRuleDetectionType.DYNAMIC}
        self.detector.save()

        mock_seer_request.return_value = True

        with outbox_runner():
            self.get_success_response(self.organization.slug, self.detector.id)

        assert CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=self.detector.id
        ).exists()
        with assume_test_silo_mode(SiloMode.CONTROL):
            assert AuditLogEntry.objects.filter(
                target_object=self.detector.id,
                event=audit_log.get_event_id("DETECTOR_REMOVE"),
                actor=self.user,
            ).exists()
        self.detector.refresh_from_db()
        assert self.detector.status == ObjectStatus.PENDING_DELETION
        mock_seer_request.assert_called_once_with(
            source_id=int(self.data_source.source_id), organization=self.organization
        )

    def test_cannot_delete_system_created_detector(self) -> None:
        error_detector = self.create_detector(
            project=self.project,
            name="Error Detector",
            type=ErrorGroupType.slug,
        )

        self.get_error_response(self.organization.slug, error_detector.id, status_code=403)

        # Verify detector was not deleted
        error_detector.refresh_from_db()
        assert error_detector.status != ObjectStatus.PENDING_DELETION
        assert not CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=error_detector.id
        ).exists()


@cell_silo_test
class OrganizationDetectorDetailsPutCacheInvalidationTest(OrganizationDetectorDetailsBaseTest):
    """Tests that PUT requests correctly invalidate the detector cache."""

    method = "PUT"

    def test_put_invalidates_cache(self) -> None:
        from sentry.workflow_engine.processors.data_source import bulk_fetch_enabled_detectors

        data_source = self.detector.data_sources.first()
        assert data_source is not None

        # Warm the cache
        cached_detectors = bulk_fetch_enabled_detectors(data_source.source_id, data_source.type)
        assert len(cached_detectors) == 1
        assert cached_detectors[0].id == self.detector.id

        valid_data = {
            "id": self.detector.id,
            "projectId": self.project.id,
            "name": "Updated Detector Name",
            "type": MetricIssue.slug,
            "dateCreated": self.detector.date_added,
            "dateUpdated": timezone.now(),
            "conditionGroup": {
                "id": self.data_condition_group.id,
                "organizationId": self.organization.id,
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "id": self.condition.id,
                        "comparison": 100,
                        "type": Condition.GREATER,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                    {
                        "id": self.resolve_condition.id,
                        "comparison": 100,
                        "type": Condition.LESS_OR_EQUAL,
                        "conditionResult": DetectorPriorityLevel.OK,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                ],
            },
            "config": self.detector.config,
        }

        with self.tasks():
            self.get_success_response(
                self.organization.slug,
                self.detector.id,
                **valid_data,
                status_code=200,
            )

        # Cache should have been invalidated and refreshed with new data
        cached_detectors = bulk_fetch_enabled_detectors(data_source.source_id, data_source.type)
        assert len(cached_detectors) == 1
        assert cached_detectors[0].name == "Updated Detector Name"
