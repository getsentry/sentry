from datetime import timedelta
from typing import Any
from unittest import mock
from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
from django.utils import timezone
from rest_framework.exceptions import ErrorDetail, ValidationError
from urllib3.exceptions import MaxRetryError, TimeoutError
from urllib3.response import HTTPResponse

from sentry import audit_log
from sentry.apidocs.examples.workflow_engine_examples import WorkflowEngineExamples
from sentry.conf.server import SEER_ANOMALY_DETECTION_STORE_DATA_URL
from sentry.constants import ObjectStatus
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.logic import (
    DEFAULT_CMP_ALERT_RULE_RESOLUTION_MULTIPLIER,
    get_alert_resolution,
)
from sentry.incidents.metric_detector_quota import get_metric_detector_quota
from sentry.incidents.metric_issue_detector import (
    MetricIssueComparisonConditionValidator,
    MetricIssueDetectorValidator,
    fetch_snuba_query,
)
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.constants import INCIDENTS_SNUBA_SUBSCRIPTION_TYPE
from sentry.incidents.utils.subscription_limits import METRIC_SUBSCRIPTION_FEATURE_FLAGS
from sentry.models.environment import Environment
from sentry.seer.anomaly_detection.store_data import seer_anomaly_detection_connection_pool
from sentry.seer.anomaly_detection.types import (
    AnomalyDetectionSeasonality,
    AnomalyDetectionSensitivity,
    AnomalyDetectionThresholdType,
    StoreDataResponse,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import (
    ExtrapolationMode,
    QuerySubscription,
    QuerySubscriptionDataSourceHandler,
    SnubaQuery,
    SnubaQueryEventType,
)
from sentry.snuba.subscriptions import create_snuba_query, create_snuba_subscription
from sentry.testutils.helpers.features import with_feature
from sentry.workflow_engine.endpoints.validators.utils import get_unknown_detector_type_error
from sentry.workflow_engine.models import DataCondition, DataConditionGroup, DataSource, Detector
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.registry import data_source_type_registry
from sentry.workflow_engine.types import DetectorPriorityLevel
from tests.sentry.workflow_engine.endpoints.test_validators import BaseValidatorTest

pytestmark = pytest.mark.sentry_metrics


class MetricIssueComparisonConditionValidatorTest(BaseValidatorTest):
    def setUp(self) -> None:
        super().setUp()
        self.valid_data = {
            "type": Condition.GREATER,
            "comparison": 100,
            "conditionResult": DetectorPriorityLevel.HIGH,
        }

    def test(self) -> None:
        validator = MetricIssueComparisonConditionValidator(data=self.valid_data)
        assert validator.is_valid()
        assert validator.validated_data == {
            "comparison": 100.0,
            "condition_result": DetectorPriorityLevel.HIGH,
            "type": Condition.GREATER,
        }

    def test_invalid_condition(self) -> None:
        unsupported_condition = Condition.EQUAL
        data = {
            **self.valid_data,
            "type": unsupported_condition,
        }
        validator = MetricIssueComparisonConditionValidator(data=data)
        assert not validator.is_valid()
        assert validator.errors.get("type") == [
            ErrorDetail(string=f"Unsupported type {unsupported_condition}", code="invalid")
        ]

    def test_unregistered_condition(self) -> None:
        validator = MetricIssueComparisonConditionValidator(
            data={**self.valid_data, "type": "invalid"}
        )
        assert not validator.is_valid()
        assert validator.errors.get("type") == [
            ErrorDetail(string='"invalid" is not a valid choice.', code="invalid_choice")
        ]

    def test_invalid_comparison(self) -> None:
        validator = MetricIssueComparisonConditionValidator(
            data={
                **self.valid_data,
                "comparison": "not_a_number",
            }
        )
        assert not validator.is_valid()
        assert validator.errors.get("comparison") == [
            ErrorDetail(string="A valid number or dict is required.", code="invalid")
        ]

    def test_invalid_comparison_dict(self) -> None:
        comparison = {"foo": "bar"}
        validator = MetricIssueComparisonConditionValidator(
            data={
                **self.valid_data,
                "comparison": comparison,
            }
        )
        assert not validator.is_valid()
        assert validator.errors.get("comparison") == [
            ErrorDetail(
                string=f"Invalid json primitive value: {comparison}. Must be a string, number, or boolean.",
                code="invalid",
            )
        ]

    def test_invalid_result(self) -> None:
        validator = MetricIssueComparisonConditionValidator(
            data={
                **self.valid_data,
                "conditionResult": 25,
            }
        )
        assert not validator.is_valid()
        assert validator.errors.get("conditionResult") == [
            ErrorDetail(string="Unsupported condition result", code="invalid")
        ]


@with_feature(METRIC_SUBSCRIPTION_FEATURE_FLAGS)
class TestMetricAlertsDetectorValidator(BaseValidatorTest):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project()
        self.environment = Environment.objects.create(
            organization_id=self.project.organization_id, name="production"
        )
        request = self.make_request(user=self.user)
        self.context = {
            "organization": self.project.organization,
            "project": self.project,
            "request": request,
            "user": request.user,
        }
        self.valid_data = {
            "name": "Test Detector",
            "type": MetricIssue.slug,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.ERROR.value,
                    "dataset": Dataset.Events.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                }
            ],
            "conditionGroup": {
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.GREATER,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                    },
                    {
                        "type": Condition.LESS_OR_EQUAL,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.OK,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                ],
            },
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
            },
        }
        self.valid_percent_detector_data = {
            **self.valid_data,
            "conditionGroup": {
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.GREATER,
                        "comparison": 150,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                    },
                    {
                        "type": Condition.LESS_OR_EQUAL,
                        "comparison": 150,
                        "conditionResult": DetectorPriorityLevel.OK,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                ],
            },
            "config": {
                "detectionType": AlertRuleDetectionType.PERCENT.value,
                "comparisonDelta": 3600,
            },
        }
        self.valid_anomaly_detection_data = {
            **self.valid_data,
            "conditionGroup": {
                "logicType": self.data_condition_group.logic_type,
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
            "config": {
                "detectionType": AlertRuleDetectionType.DYNAMIC.value,
            },
        }

    def _assert_documented_create_request_is_valid(self, example_index: int) -> None:
        example = WorkflowEngineExamples.CREATE_DETECTOR[example_index]
        validator = MetricIssueDetectorValidator(data=example.value, context=self.context)

        assert validator.is_valid(), validator.errors

    def test_documented_static_create_request_is_valid(self, *mocks: Any) -> None:
        self._assert_documented_create_request_is_valid(0)

    def test_documented_percent_create_request_is_valid(self, *mocks: Any) -> None:
        self._assert_documented_create_request_is_valid(1)

    def test_documented_dynamic_create_request_is_valid(self, *mocks: Any) -> None:
        self._assert_documented_create_request_is_valid(2)

    def create_static_detector(self) -> Detector:
        validator = MetricIssueDetectorValidator(
            data=self.valid_data,
            context=self.context,
        )
        assert validator.is_valid(), validator.errors

        with self.tasks():
            static_detector = validator.save()

        # Verify detector in DB
        self.assert_validated(static_detector)

        # Verify condition group in DB
        condition_group = DataConditionGroup.objects.get(
            id=static_detector.workflow_condition_group_id
        )
        assert condition_group.logic_type == DataConditionGroup.Type.ANY
        assert condition_group.organization_id == self.project.organization_id

        # Verify conditions in DB
        conditions = list(DataCondition.objects.filter(condition_group=condition_group))
        assert len(conditions) == 2
        condition = conditions[0]
        assert condition.type == Condition.GREATER
        assert condition.comparison == 100
        assert condition.condition_result == DetectorPriorityLevel.HIGH

        return static_detector

    def create_percent_detector(self) -> Detector:
        validator = MetricIssueDetectorValidator(
            data=self.valid_percent_detector_data,
            context=self.context,
        )
        assert validator.is_valid(), validator.errors

        with self.tasks():
            percent_detector = validator.save()

        # Verify detector in DB
        self.assert_validated(percent_detector)
        percent_detector.refresh_from_db()
        assert percent_detector.config["detection_type"] == AlertRuleDetectionType.PERCENT.value
        assert percent_detector.config["comparison_delta"] == 3600

        # Verify condition group in DB
        condition_group = DataConditionGroup.objects.get(
            id=percent_detector.workflow_condition_group_id
        )
        assert condition_group.logic_type == DataConditionGroup.Type.ANY
        assert condition_group.organization_id == self.project.organization_id

        # Verify conditions in DB
        conditions = list(DataCondition.objects.filter(condition_group=condition_group))
        assert len(conditions) == 2
        condition = conditions[0]
        assert condition.type == Condition.GREATER
        assert condition.comparison == 150
        assert condition.condition_result == DetectorPriorityLevel.HIGH

        return percent_detector

    def create_dynamic_detector(self) -> Detector:
        validator = MetricIssueDetectorValidator(
            data=self.valid_anomaly_detection_data,
            context=self.context,
        )
        assert validator.is_valid(), validator.errors

        with self.tasks():
            detector = validator.save()

        # Verify condition group in DB
        condition_group = DataConditionGroup.objects.get(id=detector.workflow_condition_group_id)
        assert condition_group.logic_type == DataConditionGroup.Type.ANY
        assert condition_group.organization_id == self.project.organization_id

        # Verify conditions in DB
        conditions = list(DataCondition.objects.filter(condition_group=condition_group))
        assert len(conditions) == 1

        condition = conditions[0]
        assert condition.type == Condition.ANOMALY_DETECTION
        assert condition.comparison == {
            "sensitivity": AnomalyDetectionSensitivity.HIGH,
            "seasonality": AnomalyDetectionSeasonality.AUTO,
            "threshold_type": AnomalyDetectionThresholdType.ABOVE_AND_BELOW,
        }
        assert condition.condition_result == DetectorPriorityLevel.HIGH

        return detector

    def get_snuba_query(self, detector: Detector) -> SnubaQuery:
        data_source = DataSource.objects.get(detector=detector)
        query_sub = QuerySubscription.objects.get(id=data_source.source_id)
        return query_sub.snuba_query

    def assert_validated(self, detector: Detector) -> None:
        detector = Detector.objects.get(id=detector.id)
        assert detector.name == "Test Detector"
        assert detector.type == MetricIssue.slug
        assert detector.project_id == self.project.id

        # Verify data source and query subscription in DB
        data_source = DataSource.objects.get(detector=detector)
        assert data_source.type == data_source_type_registry.get_key(
            QuerySubscriptionDataSourceHandler
        )
        assert data_source.organization_id == self.project.organization_id

        query_sub = QuerySubscription.objects.get(id=data_source.source_id)
        assert query_sub.project == self.project
        assert query_sub.type == INCIDENTS_SNUBA_SUBSCRIPTION_TYPE

        # Verify the Snuba query
        snuba_query = query_sub.snuba_query
        assert snuba_query
        assert snuba_query.type == SnubaQuery.Type.ERROR.value
        assert snuba_query.dataset == Dataset.Events.value
        assert snuba_query.query == "test query"
        assert snuba_query.aggregate == "count()"
        assert snuba_query.time_window == 3600
        assert snuba_query.environment == self.environment
        assert snuba_query.event_types == [SnubaQueryEventType.EventType.ERROR]


class TestMetricAlertsCreateDetectorValidator(TestMetricAlertsDetectorValidator):
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_create_with_valid_data(self, mock_audit: mock.MagicMock) -> None:
        detector = self.create_static_detector()

        # Verify audit log
        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=detector.id,
            event=audit_log.get_event_id("DETECTOR_ADD"),
            data=detector.get_audit_log_data(),
        )

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_anomaly_detection(
        self, mock_audit: mock.MagicMock, mock_seer_request: mock.MagicMock
    ) -> None:
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        detector = self.create_dynamic_detector()

        # Verify detector in DB
        self.assert_validated(detector)

        assert mock_seer_request.call_count == 1

        # Verify audit log
        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=detector.id,
            event=audit_log.get_event_id("DETECTOR_ADD"),
            data=detector.get_audit_log_data(),
        )

    def test_anomaly_detection__invalid_comparison(self) -> None:
        data = {
            **self.valid_data,
            "conditionGroup": {
                "id": self.data_condition_group.id,
                "organizationId": self.organization.id,
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.ANOMALY_DETECTION,
                        "comparison": {
                            "sensitivity": "super sensitive",
                            "seasonality": AnomalyDetectionSeasonality.AUTO,
                            "threshold_type": AnomalyDetectionThresholdType.ABOVE_AND_BELOW,
                        },
                        "conditionResult": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                ],
            },
            "config": {
                "detection_type": AlertRuleDetectionType.DYNAMIC.value,
            },
        }
        validator = MetricIssueDetectorValidator(
            data=data,
            context=self.context,
        )
        assert not validator.is_valid()

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    def test_anomaly_detection__send_historical_data_fails(
        self, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that if the call to Seer fails that we do not create the detector, dcg, and data condition
        """
        from django.core.exceptions import ValidationError

        mock_seer_request.side_effect = TimeoutError

        assert not DataCondition.objects.filter(type=Condition.ANOMALY_DETECTION).exists()
        DataConditionGroup.objects.all().delete()

        validator = MetricIssueDetectorValidator(
            data=self.valid_anomaly_detection_data,
            context=self.context,
        )
        assert validator.is_valid(), validator.errors

        detector = None
        with self.tasks(), pytest.raises(ValidationError):
            detector = validator.save()

        assert not detector
        assert not DataCondition.objects.filter(type=Condition.ANOMALY_DETECTION).exists()
        assert DataConditionGroup.objects.all().count() == 0

        mock_seer_request.side_effect = MaxRetryError(
            seer_anomaly_detection_connection_pool, SEER_ANOMALY_DETECTION_STORE_DATA_URL
        )
        validator = MetricIssueDetectorValidator(
            data=self.valid_anomaly_detection_data,
            context=self.context,
        )
        assert validator.is_valid(), validator.errors

        with self.tasks(), pytest.raises(ValidationError):
            detector = validator.save()

        assert not detector
        assert not DataCondition.objects.filter(type=Condition.ANOMALY_DETECTION).exists()
        assert DataConditionGroup.objects.all().count() == 0

    def test_invalid_detector_type(self) -> None:
        data = {**self.valid_data, "type": "invalid_type"}
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert not validator.is_valid()
        assert validator.errors.get("type") == [
            ErrorDetail(
                string=get_unknown_detector_type_error("invalid_type", self.organization),
                code="invalid",
            )
        ]

    def test_no_resolution_condition(self) -> None:
        data = {
            **self.valid_data,
            "conditionGroup": {
                "id": self.data_condition_group.id,
                "organizationId": self.organization.id,
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.GREATER,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                ],
            },
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert not validator.is_valid()
        assert validator.errors.get("conditionGroup", {}).get("conditions") == [
            ErrorDetail(
                string="Resolution condition required for metric issue detector.", code="invalid"
            )
        ]

    def test_anomaly_detection_mixed_with_static_condition(self) -> None:
        data = {
            **self.valid_data,
            "conditionGroup": {
                "id": self.data_condition_group.id,
                "organizationId": self.organization.id,
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.ANOMALY_DETECTION,
                        "comparison": {
                            "sensitivity": AnomalyDetectionSensitivity.HIGH,
                            "seasonality": AnomalyDetectionSeasonality.AUTO,
                            "threshold_type": AnomalyDetectionThresholdType.ABOVE_AND_BELOW,
                        },
                        "conditionResult": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                    {
                        "type": Condition.LESS_OR_EQUAL,
                        "comparison": 0,
                        "conditionResult": DetectorPriorityLevel.OK,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                ],
            },
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert not validator.is_valid()
        assert validator.errors.get("conditionGroup", {}).get("conditions") == [
            ErrorDetail(
                string="Cannot combine anomaly detection conditions with other condition types.",
                code="invalid",
            )
        ]

    def test_too_many_conditions(self) -> None:
        data = {
            **self.valid_data,
            "conditionGroup": {
                "id": self.data_condition_group.id,
                "organizationId": self.organization.id,
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.GREATER,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                    {
                        "type": Condition.GREATER,
                        "comparison": 200,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                    {
                        "type": Condition.GREATER,
                        "comparison": 300,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                    {
                        "type": Condition.LESS_OR_EQUAL,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.OK,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                ],
            },
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert not validator.is_valid()
        assert validator.errors.get("nonFieldErrors") == [
            ErrorDetail(string="Too many conditions", code="invalid")
        ]

    @mock.patch("sentry.quotas.backend.get_metric_detector_limit")
    def test_enforce_quota_feature_disabled(self, mock_get_limit: mock.MagicMock) -> None:
        mock_get_limit.return_value = 0
        validator = MetricIssueDetectorValidator(data=self.valid_data, context=self.context)

        assert validator.is_valid()
        assert validator.save()

    @mock.patch("sentry.quotas.backend.get_metric_detector_limit")
    @with_feature("organizations:workflow-engine-metric-detector-limit")
    def test_enforce_quota_within_limit(self, mock_get_limit: mock.MagicMock) -> None:
        mock_get_limit.return_value = 2

        # Create a not-metric detector
        self.create_detector(
            project=self.project,
            name="Error Detector",
            status=ObjectStatus.ACTIVE,
        )
        # Create 3 inactive detectors
        for status in [
            ObjectStatus.DISABLED,
            ObjectStatus.PENDING_DELETION,
            ObjectStatus.DELETION_IN_PROGRESS,
        ]:
            self.create_detector(
                project_id=self.project.id,
                name=f"Inactive Detector {status}",
                type=MetricIssue.slug,
                status=status,
            )
        # Create a disabled detector, which shouldn't count towards the limit
        self.create_detector(
            project_id=self.project.id,
            name="Disabled Detector",
            type=MetricIssue.slug,
            status=ObjectStatus.ACTIVE,
            enabled=False,
        )

        # none of the detectors above count
        assert get_metric_detector_quota(self.organization).count == 0

        self.create_detector(
            project_id=self.project.id,
            name="Enabled Detector",
            type=MetricIssue.slug,
            status=ObjectStatus.ACTIVE,
            enabled=True,
        )

        validator = MetricIssueDetectorValidator(data=self.valid_data, context=self.context)
        assert validator.is_valid()
        assert validator.save()
        mock_get_limit.assert_called_with(self.project.organization.id)

        validator = MetricIssueDetectorValidator(data=self.valid_data, context=self.context)
        validator.is_valid()
        with self.assertRaisesMessage(
            ValidationError,
            expected_message="This would exceed your plan's limit of 2 metric monitors.",
        ):
            validator.save()

    @mock.patch("sentry.quotas.backend.get_metric_detector_limit")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.log_alerting_quota_hit")
    @with_feature("organizations:workflow-engine-metric-detector-limit")
    def test_enforce_quota_calls_log(
        self, mock_log: mock.MagicMock, mock_get_limit: mock.MagicMock
    ) -> None:
        mock_get_limit.return_value = 0
        validator = MetricIssueDetectorValidator(data=self.valid_data, context=self.context)
        validator.is_valid()
        with pytest.raises(ValidationError):
            validator.save()
        mock_log.assert_called_once()

    def test_transaction_dataset_deprecation_transactions(self) -> None:
        data = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.Transactions.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRANSACTION.name.lower()],
                }
            ],
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors
        with self.assertRaisesMessage(
            ValidationError,
            expected_message="Creation of transaction-based alerts is disabled, as we migrate to the span dataset. Create span-based alerts (dataset: events_analytics_platform) with the is_transaction:true filter instead.",
        ):
            validator.save()

    def test_transaction_dataset_deprecation_multiple_data_sources(self) -> None:
        data = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.Transactions.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRANSACTION.name.lower()],
                },
            ],
        }

        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors
        with self.assertRaisesMessage(
            ValidationError,
            expected_message="Creation of transaction-based alerts is disabled, as we migrate to the span dataset. Create span-based alerts (dataset: events_analytics_platform) with the is_transaction:true filter instead.",
        ):
            validator.save()

    def test_validate_comparison_delta(self) -> None:
        static_type = AlertRuleDetectionType.STATIC.value
        percent_type = AlertRuleDetectionType.PERCENT.value
        anomaly_detection_type = AlertRuleDetectionType.DYNAMIC.value
        non_obj_config_error = "`config` must be an object."
        missing_comparison_delta_error = (
            "`comparisonDelta` is required when `detectionType` is 'percent'."
        )
        extraneous_comparison_delta_error = (
            "`comparisonDelta` can only be set when `detectionType` is 'percent', not '%s'."
        )

        valid_configs = [
            {"detectionType": static_type},
            {"detectionType": anomaly_detection_type},
            {"detectionType": percent_type, "comparisonDelta": 3600},
        ]
        for config in valid_configs:
            data = {**self.valid_data, "config": config}
            validator = MetricIssueDetectorValidator(data=data, context=self.context)
            assert validator.is_valid(), (config, validator.errors)

        invalid_configs = [
            (
                {"detectionType": percent_type},
                missing_comparison_delta_error,
            ),
            (
                {"detectionType": static_type, "comparisonDelta": 3600},
                extraneous_comparison_delta_error % static_type,
            ),
            (
                {"detectionType": anomaly_detection_type, "comparisonDelta": 3600},
                extraneous_comparison_delta_error % anomaly_detection_type,
            ),
            ([], non_obj_config_error),
            (static_type, non_obj_config_error),
            (3600, non_obj_config_error),
        ]
        for config, error_message in invalid_configs:
            data = {**self.valid_data, "config": config}
            validator = MetricIssueDetectorValidator(data=data, context=self.context)
            assert not validator.is_valid()
            assert validator.errors == {
                "config": [ErrorDetail(string=error_message, code="invalid")]
            }

    def test_null_comparison_delta_is_not_stored(self) -> None:
        data = {
            **self.valid_data,
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
                "comparisonDelta": None,
            },
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors

        with self.tasks():
            detector = validator.save()

        detector.refresh_from_db()
        assert detector.config == {"detection_type": AlertRuleDetectionType.STATIC.value}

    def test_unknown_config_keys_are_not_stored(self) -> None:
        data = {
            **self.valid_data,
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
                "thresholdPeriod": 1,
                "sensitivity": "medium",
            },
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors

        with self.tasks():
            detector = validator.save()

        detector.refresh_from_db()
        # Only the valid key is kept
        assert detector.config == {"detection_type": AlertRuleDetectionType.STATIC.value}


class TestMetricAlertsTraceMetricsValidator(TestMetricAlertsDetectorValidator):
    def setUp(self) -> None:
        super().setUp()
        self.trace_metrics_data = {
            "name": "Trace Metrics Detector",
            "type": MetricIssue.slug,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "",
                    "aggregate": "per_second(value,metric_name_one,counter,-)",
                    "timeWindow": 300,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_METRIC.name.lower()],
                }
            ],
            "conditionGroup": {
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.GREATER,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                    },
                    {
                        "type": Condition.LESS_OR_EQUAL,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.OK,
                    },
                ],
            },
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
            },
        }

    @with_feature({"organizations:tracemetrics-enabled": False})
    def test_create_detector_trace_metrics_feature_flag_disabled(self) -> None:
        validator = MetricIssueDetectorValidator(
            data=self.trace_metrics_data,
            context=self.context,
        )
        assert not validator.is_valid()
        data_sources_errors = validator.errors.get("dataSources")
        assert data_sources_errors is not None
        assert "You do not have access to the metrics alerts feature." in str(data_sources_errors)

    @with_feature(["organizations:tracemetrics-enabled"])
    def test_create_detector_trace_metrics_invalid_aggregate(self) -> None:
        data = {
            **self.trace_metrics_data,
            "dataSources": [
                {
                    **self.trace_metrics_data["dataSources"][0],  # type: ignore[index]
                    "aggregate": "count(trace.duration)",
                }
            ],
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert not validator.is_valid()
        assert "Invalid trace metrics aggregate" in str(validator.errors)

    @with_feature(["organizations:tracemetrics-enabled"])
    def test_create_detector_trace_metrics_valid_aggregates(self) -> None:
        data_per_second = {
            **self.trace_metrics_data,
            "name": "Trace Metrics Per Second Detector",
            "dataSources": [
                {
                    **self.trace_metrics_data["dataSources"][0],  # type: ignore[index]
                    "aggregate": "per_second(value,metric_name_one,counter,-)",
                }
            ],
        }
        validator_per_second = MetricIssueDetectorValidator(
            data=data_per_second, context=self.context
        )
        assert validator_per_second.is_valid(), validator_per_second.errors

        with self.tasks():
            detector_per_second = validator_per_second.save()

        assert detector_per_second.name == "Trace Metrics Per Second Detector"
        data_source_per_second = DataSource.objects.get(detector=detector_per_second)
        query_sub_per_second = QuerySubscription.objects.get(id=data_source_per_second.source_id)
        assert (
            query_sub_per_second.snuba_query.aggregate
            == "per_second(value,metric_name_one,counter,-)"
        )

        data_count = {
            **self.trace_metrics_data,
            "name": "Trace Metrics Count Detector",
            "dataSources": [
                {
                    **self.trace_metrics_data["dataSources"][0],  # type: ignore[index]
                    "aggregate": "count(metric.name,metric_name_two,distribution,-)",
                }
            ],
        }
        validator_count = MetricIssueDetectorValidator(data=data_count, context=self.context)
        assert validator_count.is_valid(), validator_count.errors

        with self.tasks():
            detector_count = validator_count.save()

        assert detector_count.name == "Trace Metrics Count Detector"
        data_source_count = DataSource.objects.get(detector=detector_count)
        query_sub_count = QuerySubscription.objects.get(id=data_source_count.source_id)
        assert (
            query_sub_count.snuba_query.aggregate
            == "count(metric.name,metric_name_two,distribution,-)"
        )


# No-op Seer interactions because these tests only verify resolution values.
@mock.patch("sentry.incidents.metric_issue_detector.delete_data_in_seer_for_detector")
@mock.patch("sentry.incidents.metric_issue_detector.send_new_detector_data")
@mock.patch("sentry.incidents.metric_issue_detector.update_detector_data")
class TestMetricAlertsResolution(TestMetricAlertsDetectorValidator):
    def _make_data_source(self, **overrides: Any) -> dict[str, Any]:
        return {
            "queryType": SnubaQuery.Type.ERROR.value,
            "dataset": Dataset.Events.value,
            "query": "test query",
            "aggregate": "count()",
            "timeWindow": 3600,
            "environment": self.environment.name,
            "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
            **overrides,
        }

    def test_create_static_small_window_uses_default_resolution(self, *mocks: Any) -> None:
        data = {
            **self.valid_data,
            "dataSources": [self._make_data_source(timeWindow=600)],
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors
        with self.tasks():
            detector = validator.save()

        snuba_query = self.get_snuba_query(detector)
        expected = get_alert_resolution(10, self.project.organization).total_seconds()
        assert snuba_query.resolution == expected

    def test_create_static_large_window_uses_scaled_resolution(self, *mocks: Any) -> None:
        data = {
            **self.valid_data,
            "dataSources": [self._make_data_source(timeWindow=3600)],
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors
        with self.tasks():
            detector = validator.save()

        snuba_query = self.get_snuba_query(detector)
        expected = get_alert_resolution(60, self.project.organization).total_seconds()
        assert snuba_query.resolution == expected
        assert snuba_query.resolution == 180  # 3 minutes in seconds

    def test_create_dynamic_resolution_equals_time_window(self, *mocks: Any) -> None:
        detector = self.create_dynamic_detector()

        snuba_query = self.get_snuba_query(detector)
        assert snuba_query.resolution == snuba_query.time_window

    def test_create_percent_resolution_doubled(self, *mocks: Any) -> None:
        data = {
            **self.valid_data,
            "dataSources": [self._make_data_source(timeWindow=3600)],
            "config": {
                "detectionType": AlertRuleDetectionType.PERCENT.value,
                "comparisonDelta": 86400,
            },
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors
        with self.tasks():
            detector = validator.save()

        snuba_query = self.get_snuba_query(detector)
        base_resolution = get_alert_resolution(60, self.project.organization)
        expected = (base_resolution * DEFAULT_CMP_ALERT_RULE_RESOLUTION_MULTIPLIER).total_seconds()
        assert snuba_query.resolution == expected
        assert snuba_query.resolution == 360  # 3 min * 2 = 6 minutes in seconds

    def test_update_time_window_recalculates_resolution(self, *mocks: Any) -> None:
        detector = self.create_static_detector()
        snuba_query = self.get_snuba_query(detector)

        update_data = {
            **self.valid_data,
            "dataSources": [self._make_data_source(timeWindow=86400)],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        update_validator.save()

        snuba_query.refresh_from_db()
        expected = get_alert_resolution(1440, self.project.organization).total_seconds()
        assert snuba_query.resolution == expected
        assert snuba_query.resolution == 900  # 15 minutes in seconds

    def test_update_detection_type_change_recalculates_resolution(self, *mocks: Any) -> None:
        detector = self.create_dynamic_detector()
        snuba_query = self.get_snuba_query(detector)
        assert snuba_query.resolution == snuba_query.time_window

        update_data = {
            **self.valid_data,
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
            },
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        update_validator.save()

        snuba_query.refresh_from_db()
        time_window_minutes = snuba_query.time_window // 60
        expected = get_alert_resolution(
            time_window_minutes, self.project.organization
        ).total_seconds()
        assert snuba_query.resolution == expected


class TestMetricAlertsUpdateDetectorValidator(TestMetricAlertsDetectorValidator):
    def test_update_with_valid_data(self) -> None:
        """
        Test a simple update
        """
        detector = self.create_static_detector()

        # the front end passes _all_ of the data, not just what changed
        new_name = "Testing My Cool Detector"
        update_data = {
            **self.valid_data,
            "id": detector.id,
            "projectId": self.project.id,
            "dateCreated": detector.date_added,
            "dateUpdated": timezone.now(),
            "conditionGroup": {
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.GREATER,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                    },
                    {
                        "type": Condition.LESS_OR_EQUAL,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.OK,
                        "conditionGroupId": self.data_condition_group.id,
                    },
                ],
            },
            "name": new_name,  # change the name
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        updated_detector = update_validator.save()
        assert updated_detector.name == new_name

    def test_update_with_empty_data_sources(self) -> None:
        detector = self.create_static_detector()

        update_validator = MetricIssueDetectorValidator(
            instance=detector, data={"dataSources": []}, context=self.context, partial=True
        )

        assert not update_validator.is_valid()
        assert update_validator.errors == {
            "dataSources": [ErrorDetail(string="This list may not be empty.", code="empty")]
        }

    def test_update_enabled_ignores_subscription_outside_detector_project(self) -> None:
        detector = self.create_static_detector()
        other_project = self.create_project(organization=self.create_organization())
        other_snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            query="",
            aggregate="count()",
            time_window=timedelta(minutes=1),
            resolution=timedelta(minutes=1),
            environment=None,
            event_types=[SnubaQueryEventType.EventType.ERROR],
        )
        other_subscription = create_snuba_subscription(
            project=other_project,
            subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query=other_snuba_query,
        )
        original_status = other_subscription.status
        DataSource.objects.filter(detector=detector).update(source_id=str(other_subscription.id))

        update_validator = MetricIssueDetectorValidator(
            instance=detector, data={"enabled": False}, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        update_validator.save()

        other_subscription.refresh_from_db()
        assert other_subscription.status == original_status

    @mock.patch("sentry.quotas.backend.get_metric_detector_limit", return_value=3)
    @with_feature("organizations:workflow-engine-metric-detector-limit")
    def test_enablement_request_rejected_at_limit(self, mock_get_limit: mock.MagicMock) -> None:
        self.create_static_detector()
        self.create_static_detector()
        disabled = self.create_static_detector()
        disabled.update(enabled=False)
        mock_get_limit.return_value = 2

        validator = MetricIssueDetectorValidator(
            instance=disabled, data={"enabled": True}, context=self.context, partial=True
        )
        assert validator.is_valid(), validator.errors
        with self.assertRaisesMessage(
            ValidationError,
            expected_message="This would exceed your plan's limit of 2 metric monitors.",
        ):
            validator.save()

        disabled.refresh_from_db()
        assert disabled.enabled is False

    @mock.patch("sentry.quotas.backend.get_metric_detector_limit", return_value=2)
    @with_feature("organizations:workflow-engine-metric-detector-limit")
    def test_enable_allowed_under_limit(self, mock_get_limit: mock.MagicMock) -> None:
        self.create_static_detector()
        disabled = self.create_static_detector()
        disabled.update(enabled=False)

        validator = MetricIssueDetectorValidator(
            instance=disabled, data={"enabled": True}, context=self.context, partial=True
        )
        assert validator.is_valid(), validator.errors
        assert validator.save().enabled is True

    @mock.patch("sentry.quotas.backend.get_metric_detector_limit", return_value=3)
    @with_feature("organizations:workflow-engine-metric-detector-limit")
    def test_disable_and_edit_allowed_over_limit(self, mock_get_limit: mock.MagicMock) -> None:
        first = self.create_static_detector()
        second = self.create_static_detector()
        self.create_static_detector()
        mock_get_limit.return_value = 2

        disable = MetricIssueDetectorValidator(
            instance=first, data={"enabled": False}, context=self.context, partial=True
        )
        assert disable.is_valid(), disable.errors
        assert disable.save().enabled is False

        rename = MetricIssueDetectorValidator(
            instance=second, data={"name": "Renamed"}, context=self.context, partial=True
        )
        assert rename.is_valid(), rename.errors
        assert rename.save().name == "Renamed"

    def test_update_data_source_ignores_subscription_outside_detector_project(self) -> None:
        detector = self.create_static_detector()
        other_project = self.create_project(organization=self.create_organization())
        other_snuba_query = create_snuba_query(
            query_type=SnubaQuery.Type.ERROR,
            dataset=Dataset.Events,
            query="original",
            aggregate="count()",
            time_window=timedelta(minutes=1),
            resolution=timedelta(minutes=1),
            environment=None,
            event_types=[SnubaQueryEventType.EventType.ERROR],
        )
        other_subscription = create_snuba_subscription(
            project=other_project,
            subscription_type=INCIDENTS_SNUBA_SUBSCRIPTION_TYPE,
            snuba_query=other_snuba_query,
        )
        DataSource.objects.filter(detector=detector).update(source_id=str(other_subscription.id))

        update_validator = MetricIssueDetectorValidator(
            instance=detector,
            data={
                "dataSources": [
                    {
                        "queryType": SnubaQuery.Type.ERROR.value,
                        "dataset": Dataset.Events.value,
                        "query": "rewritten",
                        "aggregate": "count()",
                        "timeWindow": 3600,
                        "environment": self.environment.name,
                        "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                    }
                ]
            },
            context=self.context,
            partial=True,
        )
        assert update_validator.is_valid(), update_validator.errors
        with pytest.raises(ValidationError):
            update_validator.save()

        other_snuba_query.refresh_from_db()
        assert other_snuba_query.query == "original"

    def test_update_data_source_marks_query_as_user_updated_when_snapshot_exists(self) -> None:
        detector = self.create_static_detector()

        data_source = DataSource.objects.get(detector=detector)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query.id)

        snuba_query.query_snapshot = {
            "type": snuba_query.type,
            "dataset": snuba_query.dataset,
            "query": snuba_query.query,
            "aggregate": snuba_query.aggregate,
        }
        snuba_query.save()

        updated_query = "transaction.duration:>200"
        update_data = {
            **self.valid_data,
            "id": detector.id,
            "projectId": self.project.id,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.ERROR.value,
                    "dataset": Dataset.Events.value,
                    "query": updated_query,  # change the query
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                }
            ],
        }

        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        update_validator.save()

        snuba_query.refresh_from_db()
        assert snuba_query.query_snapshot is not None
        assert snuba_query.query_snapshot.get("user_updated") is True

    def test_update_data_source_does_not_mark_user_updated_when_no_snapshot(self) -> None:
        detector = self.create_static_detector()

        data_source = DataSource.objects.get(detector=detector)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query.id)

        snuba_query.query_snapshot = None
        snuba_query.save()

        updated_query = "transaction.duration:>200"
        update_data = {
            **self.valid_data,
            "id": detector.id,
            "projectId": self.project.id,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.ERROR.value,
                    "dataset": Dataset.Events.value,
                    "query": updated_query,  # change the query
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                }
            ],
        }

        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        update_validator.save()

        snuba_query.refresh_from_db()
        assert snuba_query.query_snapshot is None

    @mock.patch("sentry.seer.anomaly_detection.delete_rule.delete_rule_in_seer")
    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_update_anomaly_detection_to_static(
        self,
        mock_audit: mock.MagicMock,
        mock_seer_store_request: mock.MagicMock,
        mock_seer_delete_request: mock.MagicMock,
    ) -> None:
        """
        Test that if a dynamic detector is changed to become a static one
        we tell Seer to delete the data for that detector
        """
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_store_request.return_value = HTTPResponse(
            orjson.dumps(seer_return_value), status=200
        )
        mock_seer_delete_request.return_value = HTTPResponse(
            orjson.dumps(seer_return_value), status=200
        )

        dynamic_detector = self.create_dynamic_detector()

        # Verify detector in DB
        self.assert_validated(dynamic_detector)

        assert mock_seer_store_request.call_count == 1

        update_validator = MetricIssueDetectorValidator(
            instance=dynamic_detector,
            data=self.valid_data,
            context=self.context,
            partial=True,
        )
        assert update_validator.is_valid(), update_validator.errors
        update_validator.save()

        assert mock_seer_delete_request.call_count == 1

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_update_anomaly_detection_from_static(
        self, mock_audit: mock.MagicMock, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that if a static detector is changed to become a dynamic one
        we send the historical data to Seer for that detector
        """
        static_detector = self.create_static_detector()

        mock_audit.assert_called()
        mock_audit.reset_mock()

        # Change to become a dynamic detector
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        update_validator = MetricIssueDetectorValidator(
            instance=static_detector,
            data=self.valid_anomaly_detection_data,
            context=self.context,
            partial=True,
        )
        assert update_validator.is_valid(), update_validator.errors
        dynamic_detector = update_validator.save()

        assert mock_seer_request.call_count == 1

        # Verify detector in DB
        self.assert_validated(dynamic_detector)

        # Verify condition group in DB
        condition_group = DataConditionGroup.objects.get(
            id=dynamic_detector.workflow_condition_group_id
        )
        assert condition_group.logic_type == DataConditionGroup.Type.ANY
        assert condition_group.organization_id == self.project.organization_id

        # Verify conditions in DB
        conditions = list(DataCondition.objects.filter(condition_group=condition_group))
        assert len(conditions) == 1

        condition = conditions[0]
        assert condition.type == Condition.ANOMALY_DETECTION
        assert condition.comparison == {
            "sensitivity": AnomalyDetectionSensitivity.HIGH,
            "seasonality": AnomalyDetectionSeasonality.AUTO,
            "threshold_type": AnomalyDetectionThresholdType.ABOVE_AND_BELOW,
        }
        assert condition.condition_result == DetectorPriorityLevel.HIGH

        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=dynamic_detector.id,
            event=audit_log.get_event_id("DETECTOR_EDIT"),
            data=dynamic_detector.get_audit_log_data(),
        )

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_update_anomaly_detection_from_static_with_warning_and_critical(
        self, mock_audit: mock.MagicMock, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that a static detector with both a warning (MEDIUM) and a critical (HIGH)
        trigger can be converted to a dynamic detector. The detector's persisted
        conditions still describe the static config at the point we send data to Seer,
        so the anomaly comparison must come from the incoming payload rather than from a
        lookup of a single existing HIGH/MEDIUM condition (which would match two rows).
        """
        static_data_with_warning = {
            **self.valid_data,
            "conditionGroup": {
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.GREATER,
                        "comparison": 100,
                        "conditionResult": DetectorPriorityLevel.HIGH,
                    },
                    {
                        "type": Condition.GREATER,
                        "comparison": 50,
                        "conditionResult": DetectorPriorityLevel.MEDIUM,
                    },
                    {
                        "type": Condition.LESS_OR_EQUAL,
                        "comparison": 50,
                        "conditionResult": DetectorPriorityLevel.OK,
                    },
                ],
            },
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
            },
        }
        validator = MetricIssueDetectorValidator(
            data=static_data_with_warning, context=self.context
        )
        assert validator.is_valid(), validator.errors
        with self.tasks():
            static_detector = validator.save()

        # Confirm the static detector has both a HIGH and a MEDIUM condition.
        static_conditions = list(
            DataCondition.objects.filter(
                condition_group=static_detector.workflow_condition_group,
                condition_result__in=[DetectorPriorityLevel.HIGH, DetectorPriorityLevel.MEDIUM],
            )
        )
        assert len(static_conditions) == 2

        mock_audit.reset_mock()

        # Change to become a dynamic detector
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        update_validator = MetricIssueDetectorValidator(
            instance=static_detector,
            data=self.valid_anomaly_detection_data,
            context=self.context,
            partial=True,
        )
        assert update_validator.is_valid(), update_validator.errors
        dynamic_detector = update_validator.save()

        assert mock_seer_request.call_count == 1

        # Verify conditions in DB now describe a single anomaly detection condition
        conditions = list(
            DataCondition.objects.filter(
                condition_group=dynamic_detector.workflow_condition_group_id
            )
        )
        assert len(conditions) == 1
        assert conditions[0].type == Condition.ANOMALY_DETECTION
        assert conditions[0].comparison == {
            "sensitivity": AnomalyDetectionSensitivity.HIGH,
            "seasonality": AnomalyDetectionSeasonality.AUTO,
            "threshold_type": AnomalyDetectionThresholdType.ABOVE_AND_BELOW,
        }

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_update_anomaly_detection_snuba_query_query(
        self, mock_audit: mock.MagicMock, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that when we update the snuba query query for a dynamic detector we make a call to Seer with the changes
        """
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        detector = self.create_dynamic_detector()

        # Verify detector in DB
        self.assert_validated(detector)

        assert mock_seer_request.call_count == 1
        mock_seer_request.reset_mock()

        # Verify audit log
        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=detector.id,
            event=audit_log.get_event_id("DETECTOR_ADD"),
            data=detector.get_audit_log_data(),
        )
        mock_audit.reset_mock()

        # Change the snuba query which should call Seer
        updated_query = "different query"
        update_data = {
            **self.valid_anomaly_detection_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.ERROR.value,
                    "dataset": Dataset.Events.value,
                    "query": updated_query,  # this is what's changing
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                }
            ],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        dynamic_detector = update_validator.save()

        assert mock_seer_request.call_count == 1
        mock_seer_request.reset_mock()

        # Verify snuba query changes
        data_source = DataSource.objects.get(detector=dynamic_detector)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query_id)
        assert snuba_query.query == updated_query

        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=dynamic_detector.id,
            event=audit_log.get_event_id("DETECTOR_EDIT"),
            data=dynamic_detector.get_audit_log_data(),
        )

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_update_anomaly_detection_snuba_query_aggregate(
        self, mock_audit: mock.MagicMock, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that when we update the snuba query aggregate for a dynamic detector we make a call to Seer with the changes
        """
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        detector = self.create_dynamic_detector()

        # Verify detector in DB
        self.assert_validated(detector)

        assert mock_seer_request.call_count == 1
        mock_seer_request.reset_mock()

        # Verify audit log
        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=detector.id,
            event=audit_log.get_event_id("DETECTOR_ADD"),
            data=detector.get_audit_log_data(),
        )
        mock_audit.reset_mock()

        # Change the aggregate which should call Seer
        updated_aggregate = "count_unique(user)"
        update_data = {
            **self.valid_anomaly_detection_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.ERROR.value,
                    "dataset": Dataset.Events.value,
                    "query": "updated_query",
                    "aggregate": updated_aggregate,  # this is what's changing
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                }
            ],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        dynamic_detector = update_validator.save()

        assert mock_seer_request.call_count == 1

        # Verify snuba query changes
        data_source = DataSource.objects.get(detector=dynamic_detector)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query_id)
        assert snuba_query.aggregate == "count_unique(tags[sentry:user])"

        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=dynamic_detector.id,
            event=audit_log.get_event_id("DETECTOR_EDIT"),
            data=dynamic_detector.get_audit_log_data(),
        )

    @mock.patch("sentry.seer.anomaly_detection.delete_rule.delete_rule_in_seer")
    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_update_anomaly_detection_no_config(
        self,
        mock_audit: mock.MagicMock,
        mock_seer_request: mock.MagicMock,
        mock_seer_delete_request: mock.MagicMock,
    ) -> None:
        """
        Test that when we update the snuba query aggregate in dataSources ONLY (not passing other data) it works as expected
        """
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        detector = self.create_dynamic_detector()

        # Verify detector in DB
        self.assert_validated(detector)

        assert mock_seer_request.call_count == 1
        mock_seer_request.reset_mock()

        # Verify audit log
        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=detector.id,
            event=audit_log.get_event_id("DETECTOR_ADD"),
            data=detector.get_audit_log_data(),
        )
        mock_audit.reset_mock()

        # Change the aggregate which should call Seer
        updated_aggregate = "count_unique(user)"
        update_data = {
            "dataSources": [
                {
                    # note we are NOT passing **self.valid_anomaly_detection_data
                    "queryType": SnubaQuery.Type.ERROR.value,
                    "dataset": Dataset.Events.value,
                    "query": "updated_query",
                    "aggregate": updated_aggregate,  # this is what's changing
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                }
            ],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        dynamic_detector = update_validator.save()

        assert mock_seer_request.call_count == 1
        # ensure we did not enter the delete path
        assert mock_seer_delete_request.call_count == 0

        # Verify snuba query changes
        data_source = DataSource.objects.get(detector=dynamic_detector)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query_id)
        assert snuba_query.aggregate == "count_unique(tags[sentry:user])"

        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=dynamic_detector.id,
            event=audit_log.get_event_id("DETECTOR_EDIT"),
            data=dynamic_detector.get_audit_log_data(),
        )

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_update_anomaly_detection_snuba_query_to_perf(
        self, mock_audit: mock.MagicMock, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that when we update the snuba query for a dynamic detector
        to become a performance query we make a call to Seer with the changes
        """
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        detector = self.create_dynamic_detector()
        assert mock_seer_request.call_count == 1
        mock_seer_request.reset_mock()
        mock_audit.reset_mock()

        # Change the dataset, queryType, and aggregate to perf stuff
        update_data = {
            **self.valid_anomaly_detection_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "updated_query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRANSACTION.name.lower()],
                }
            ],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        dynamic_detector = update_validator.save()

        assert mock_seer_request.call_count == 1

        # Verify snuba query changes
        data_source = DataSource.objects.get(detector=dynamic_detector)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query_id)
        assert snuba_query.aggregate == "count()"
        assert snuba_query.type == SnubaQuery.Type.PERFORMANCE.value
        assert snuba_query.dataset == Dataset.EventsAnalyticsPlatform.value
        assert snuba_query.query == "updated_query"

        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=dynamic_detector.id,
            event=audit_log.get_event_id("DETECTOR_EDIT"),
            data=dynamic_detector.get_audit_log_data(),
        )

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    @mock.patch(
        "sentry.seer.anomaly_detection.store_data_workflow_engine.handle_send_historical_data_to_seer"
    )
    def test_update_anomaly_detection_event_types(
        self, mock_send_historical_data: mock.MagicMock, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that when we update the eventTypes for a dynamic detector it gets sent through as expected
        """
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        detector = self.create_dynamic_detector()
        assert mock_send_historical_data.call_count == 1
        mock_send_historical_data.reset_mock()

        # Change the dataset, queryType, aggregate, and eventTypes to performance data
        data_source_data = {
            "queryType": SnubaQuery.Type.PERFORMANCE.value,
            "dataset": Dataset.EventsAnalyticsPlatform.value,
            "query": "updated_query",
            "aggregate": "count()",
            "timeWindow": 3600,
            "environment": self.environment.name,
            "eventTypes": [SnubaQueryEventType.EventType.TRANSACTION.name.lower()],
        }
        update_data = {
            **self.valid_anomaly_detection_data,
            "dataSources": [data_source_data],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        detector = update_validator.save()

        # Verify snuba query changes
        data_source = DataSource.objects.get(detector=detector)
        query_subscription = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query_id)
        condition_group = DataConditionGroup.objects.get(id=detector.workflow_condition_group_id)
        data_condition = DataCondition.objects.get(condition_group=condition_group)

        mock_send_historical_data.assert_called_once_with(
            detector,
            data_source,
            data_condition,
            snuba_query,
            detector.linked_project,
            "update",
            [SnubaQueryEventType.EventType.TRANSACTION],
        )

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    def test_anomaly_detection__send_historical_data_update_fails(
        self, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that if the call to Seer fails when we try to change a detector's type to dynamic from static that we do not update the detector or data condition
        """
        static_detector = self.create_static_detector()

        # Attempt to convert detector to dynamic type
        mock_seer_request.side_effect = TimeoutError

        update_validator = MetricIssueDetectorValidator(
            instance=static_detector,
            data=self.valid_anomaly_detection_data,
            context=self.context,
            partial=True,
        )
        assert update_validator.is_valid(), update_validator.errors

        with self.tasks(), pytest.raises(ValidationError):
            update_validator.save()

        # Re-fetch the models and ensure they're not updated
        detector = Detector.objects.get(id=static_detector.id)
        assert detector.config.get("detection_type") == AlertRuleDetectionType.STATIC.value

        condition_group = DataConditionGroup.objects.get(id=detector.workflow_condition_group_id)
        assert condition_group.logic_type == DataConditionGroup.Type.ANY
        assert condition_group.organization_id == self.project.organization_id

        conditions = list(DataCondition.objects.filter(condition_group=condition_group))
        assert len(conditions) == 2
        condition = conditions[0]
        assert condition.type == Condition.GREATER
        assert condition.comparison == 100
        assert condition.condition_result == DetectorPriorityLevel.HIGH

    @mock.patch("sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request")
    def test_anomaly_detection__send_historical_data_snuba_update_fails(
        self, mock_seer_request: mock.MagicMock
    ) -> None:
        """
        Test that if the call to Seer fails when we try to change a dynamic detector's snuba query that we do not update the snuba query
        """
        seer_return_value: StoreDataResponse = {"success": True}
        mock_seer_request.return_value = HTTPResponse(orjson.dumps(seer_return_value), status=200)

        detector = self.create_dynamic_detector()

        # Attempt to change the snuba query's query
        mock_seer_request.side_effect = TimeoutError

        updated_query = "different query"
        update_data = {
            **self.valid_anomaly_detection_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.ERROR.value,
                    "dataset": Dataset.Events.value,
                    "query": updated_query,  # this is what's changing
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.ERROR.name.lower()],
                }
            ],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors

        with self.tasks(), pytest.raises(ValidationError):
            update_validator.save()

        # Fetch data and ensure it hasn't changed
        data_source = DataSource.objects.get(detector=detector)
        query_sub = QuerySubscription.objects.get(id=data_source.source_id)
        snuba_query = query_sub.snuba_query
        assert snuba_query.query == "test query"

    def test_update_allowed_even_with_deprecated_dataset(self) -> None:
        # The deprecation only applies to creation, not updates
        validator = MetricIssueDetectorValidator(data=self.valid_data, context=self.context)
        assert validator.is_valid(), validator.errors
        detector = validator.save()

        # Update other fields (like name) should work fine
        update_data = {
            "name": "Updated Detector Name",
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        updated_detector = update_validator.save()
        assert updated_detector.name == "Updated Detector Name"

    def test_transaction_dataset_deprecation_update_to_transactions(self) -> None:
        data = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN.name.lower()],
                },
            ],
        }
        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors
        detector = validator.save()

        update_data = {
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.Transactions.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRANSACTION.name.lower()],
                }
            ],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors
        with self.assertRaisesMessage(
            ValidationError,
            expected_message="Updates to transaction-based alerts is disabled, as we migrate to the span dataset. Create span-based alerts (dataset: events_analytics_platform) with the is_transaction:true filter instead.",
        ):
            update_validator.save()

    def test_invalid_extrapolation_mode_create(self) -> None:
        data = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN.name.lower()],
                    "extrapolation_mode": ExtrapolationMode.SERVER_WEIGHTED.name.lower(),
                },
            ],
        }

        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert not validator.is_valid()
        assert validator.errors
        assert (
            validator.errors["dataSources"]["nonFieldErrors"][0]
            == "Invalid extrapolation mode for this alert type: server_weighted. Allowed modes are: client_and_server_weighted, unknown."
        )

    def test_invalid_extrapolation_mode_update(self) -> None:
        data = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN.name.lower()],
                    "extrapolation_mode": ExtrapolationMode.CLIENT_AND_SERVER_WEIGHTED.name.lower(),
                },
            ],
        }

        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors

        detector = validator.save()

        update_data = {
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "updated query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN.name.lower()],
                    "extrapolation_mode": ExtrapolationMode.SERVER_WEIGHTED.name.lower(),
                }
            ],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert not update_validator.is_valid()
        assert update_validator.errors
        assert (
            update_validator.errors["dataSources"]["nonFieldErrors"][0]
            == "Invalid extrapolation mode for this alert type: server_weighted. Allowed modes are: client_and_server_weighted, unknown."
        )

    def test_nonexistent_extrapolation_mode_create(self) -> None:
        data = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN.name.lower()],
                    "extrapolation_mode": "blah",
                },
            ],
        }

        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert not validator.is_valid(), validator.errors
        assert (
            validator.errors["dataSources"]["nonFieldErrors"][0]
            == "Invalid extrapolation mode: blah"
        )

    def test_nonexistent_extrapolation_mode_update(self) -> None:
        data = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "test query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN.name.lower()],
                    "extrapolation_mode": ExtrapolationMode.CLIENT_AND_SERVER_WEIGHTED.name.lower(),
                },
            ],
        }

        validator = MetricIssueDetectorValidator(data=data, context=self.context)
        assert validator.is_valid(), validator.errors

        detector = validator.save()

        update_data = {
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "updated query",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": self.environment.name,
                    "eventTypes": [SnubaQueryEventType.EventType.TRACE_ITEM_SPAN.name.lower()],
                    "extrapolation_mode": "blah",
                }
            ],
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )

        assert not update_validator.is_valid(), update_validator.errors
        assert (
            update_validator.errors["dataSources"]["nonFieldErrors"][0]
            == "Invalid extrapolation mode: blah"
        )

    @patch(
        "sentry.seer.anomaly_detection.store_data_workflow_engine.make_store_data_request",
        return_value=HTTPResponse(b'{"success":true}', status=200),
    )
    def test_validate_comparison_delta(self, mock_seer_request: MagicMock) -> None:
        static_type = AlertRuleDetectionType.STATIC.value
        percent_type = AlertRuleDetectionType.PERCENT.value
        anomaly_detection_type = AlertRuleDetectionType.DYNAMIC.value
        non_obj_config_error = "`config` must be an object."
        missing_comparison_delta_error = (
            "`comparisonDelta` is required when `detectionType` is 'percent'."
        )
        extraneous_comparison_delta_error = (
            "`comparisonDelta` can only be set when `detectionType` is 'percent', not '%s'."
        )

        valid_updates: list[dict[str, Any]] = [
            {
                "orig_type": percent_type,
                "config": {"detectionType": static_type},
            },
            {
                "orig_type": percent_type,
                "config": {"detectionType": anomaly_detection_type},
                "conditionGroup": self.valid_anomaly_detection_data["conditionGroup"],
            },
            {
                "orig_type": static_type,
                "config": {"detectionType": percent_type, "comparisonDelta": 3600},
            },
        ]
        for update_data in valid_updates:
            orig_type = update_data.pop("orig_type")
            new_config = update_data["config"]
            # Create a detector of a different type than the one we're going to update it to be
            detector = (
                self.create_percent_detector()
                if orig_type == percent_type
                else self.create_static_detector()
            )
            update_validator = MetricIssueDetectorValidator(
                instance=detector, data=update_data, context=self.context, partial=True
            )

            assert update_validator.is_valid(), (update_data, update_validator.errors)

            update_validator.save()
            detector.refresh_from_db()
            assert detector.config == {
                "detection_type": new_config["detectionType"],
                **(
                    {"comparison_delta": new_config["comparisonDelta"]}
                    if "comparisonDelta" in new_config
                    else {}
                ),
            }

        invalid_updates: list[dict[str, Any]] = [
            {
                "orig_type": static_type,
                "config": {"detectionType": percent_type},
                "error": missing_comparison_delta_error,
            },
            {
                "orig_type": percent_type,
                "config": {"detectionType": static_type, "comparisonDelta": 3600},
                "error": extraneous_comparison_delta_error % static_type,
            },
            {
                "orig_type": percent_type,
                "config": {"detectionType": anomaly_detection_type, "comparisonDelta": 3600},
                "error": extraneous_comparison_delta_error % anomaly_detection_type,
            },
            {"orig_type": percent_type, "config": [], "error": non_obj_config_error},
            {"orig_type": percent_type, "config": static_type, "error": non_obj_config_error},
            {"orig_type": percent_type, "config": 3600, "error": non_obj_config_error},
        ]
        for update_data in invalid_updates:
            orig_type = update_data.pop("orig_type")
            error_message = update_data.pop("error")
            new_config = update_data["config"]
            # Create a detector of a different type than the one we're going to update it to be
            detector = (
                self.create_percent_detector()
                if orig_type == percent_type
                else self.create_static_detector()
            )
            update_validator = MetricIssueDetectorValidator(
                instance=detector, data=update_data, context=self.context, partial=True
            )

            assert not update_validator.is_valid()
            assert update_validator.errors == {
                "config": [ErrorDetail(string=error_message, code="invalid")]
            }

    def test_null_comparison_delta_is_not_stored(self) -> None:
        detector = self.create_percent_detector()
        update_data = {
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
                "comparisonDelta": None,
            },
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors

        update_validator.save()

        detector.refresh_from_db()
        assert detector.config == {"detection_type": AlertRuleDetectionType.STATIC.value}

    def test_unknown_config_keys_are_not_stored(self) -> None:
        detector = self.create_percent_detector()
        update_data = {
            "config": {
                "detectionType": AlertRuleDetectionType.STATIC.value,
                "thresholdPeriod": 1,
                "sensitivity": "medium",
            },
        }
        update_validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert update_validator.is_valid(), update_validator.errors

        update_validator.save()

        detector.refresh_from_db()
        # Only the valid key is kept
        assert detector.config == {"detection_type": AlertRuleDetectionType.STATIC.value}


@with_feature("organizations:classifiers-ui")
class TestMetricAlertsClassifierValidator(TestMetricAlertsDetectorValidator):
    def setUp(self) -> None:
        super().setUp()
        self.classifier = self.create_telemetry_classifier(project=self.project)
        self.classifier_data: dict[str, Any] = {
            **self.valid_data,
            "dataSources": [
                {
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.EventsAnalyticsPlatform.value,
                    "query": "",
                    "aggregate": "count()",
                    "timeWindow": 3600,
                    "environment": None,
                    "eventTypes": ["trace_item_enrichment"],
                }
            ],
            "config": {"detectionType": "static", "classifierId": self.classifier.id},
        }

    def _validate(self, data: dict[str, Any], instance: Detector | None = None) -> Any:
        return MetricIssueDetectorValidator(
            data=data, context=self.context, instance=instance, partial=instance is not None
        )

    def test_create_requires_classifier(self) -> None:
        validator = self._validate({**self.classifier_data, "config": {"detectionType": "static"}})
        assert not validator.is_valid()
        assert validator.errors == {"config": ["`classifierId` is required."]}

    def test_rejects_classifier_outside_project(self) -> None:
        other = self.create_telemetry_classifier(project=self.create_project())
        unlinked = self.create_detector(project=self.project, type=MetricIssue.slug)

        for classifier_id in (other.id, 2**70, None):
            config = {"detectionType": "static", "classifierId": classifier_id}
            for instance in (None, unlinked):
                validator = self._validate({**self.classifier_data, "config": config}, instance)
                assert not validator.is_valid()
                assert list(validator.errors) == ["config"]

    def test_create_rejects_non_object_config(self) -> None:
        validator = self._validate({**self.classifier_data, "config": 5})
        assert not validator.is_valid()
        assert validator.errors == {"config": ["`config` must be an object."]}

    def test_create_links_and_update_keeps_classifier(self) -> None:
        validator = self._validate(self.classifier_data)
        assert validator.is_valid(), validator.errors
        detector = validator.save()
        assert detector.config["classifier_id"] == self.classifier.id

        update = self._validate({"config": {"detectionType": "static"}}, instance=detector)
        assert update.is_valid(), update.errors
        assert update.save().config["classifier_id"] == self.classifier.id

    def test_create_stores_string_classifier_id_as_integer(self) -> None:
        config = {"detectionType": "static", "classifierId": str(self.classifier.id)}
        validator = self._validate({**self.classifier_data, "config": config})
        assert validator.is_valid(), validator.errors

        detector = validator.save()
        assert detector.config["classifier_id"] == self.classifier.id


class TestMetricAlertsDetectorFloor(TestMetricAlertsDetectorValidator):
    unsupported_detector_error = (
        "A `floor` of type 'error_count' can only be set when `detectionType` is 'percent', on"
        + " detectors with the `events` dataset."
    )
    wrong_aggregate_error = (
        "A `floor` of type 'error_count' can only be set on detectors with the `count()`"
        + " aggregate."
    )
    malformed_floors = [
        {"type": "error_count", "value": 0},
        {"type": "error_count", "value": 1.5},
        {"type": "user_count", "value": 10},
        {"type": "error_count"},
        {"value": 10},
        {"type": "error_count", "value": 10, "extra": True},
        10,
    ]

    def setUp(self) -> None:
        super().setUp()
        self.floor = {"type": "error_count", "value": 10}
        self.valid_floored_data: dict[str, Any] = {
            **self.valid_percent_detector_data,
            "config": {
                "detectionType": AlertRuleDetectionType.PERCENT.value,
                "comparisonDelta": 3600,
                "floor": self.floor,
            },
        }

    def create_floored_detector(self) -> Detector:
        validator = MetricIssueDetectorValidator(data=self.valid_floored_data, context=self.context)
        assert validator.is_valid(), validator.errors
        with self.tasks():
            return validator.save()

    def assert_config_error(self, validator: MetricIssueDetectorValidator, message: str) -> None:
        assert not validator.is_valid()
        assert validator.errors == {"config": [ErrorDetail(string=message, code="invalid")]}

    def assert_config_schema_error(self, validator: MetricIssueDetectorValidator) -> None:
        assert not validator.is_valid()
        assert list(validator.errors) == ["config"]
        assert validator.errors["config"][0].startswith("Invalid config:")

    def test_floored_detector_creation(self) -> None:
        detector = self.create_floored_detector()

        detector.refresh_from_db()
        assert detector.config == {
            "detection_type": AlertRuleDetectionType.PERCENT.value,
            "comparison_delta": 3600,
            "floor": self.floor,
        }

    def test_detector_creation_fails_if_other_data_incompatible_with_floor(self) -> None:
        data_source = self.valid_floored_data["dataSources"][0]

        static_detector_data = {
            **self.valid_data,
            "config": {"detectionType": AlertRuleDetectionType.STATIC.value, "floor": self.floor},
        }
        dynamic_detector_data = {
            **self.valid_anomaly_detection_data,
            "config": {"detectionType": AlertRuleDetectionType.DYNAMIC.value, "floor": self.floor},
        }
        transactions_detector_data = {
            **self.valid_floored_data,
            "dataSources": [
                {
                    **data_source,
                    "queryType": SnubaQuery.Type.PERFORMANCE.value,
                    "dataset": Dataset.Transactions.value,
                    "eventTypes": [SnubaQueryEventType.EventType.TRANSACTION.name.lower()],
                }
            ],
        }
        unique_users_floor_data = {
            **self.valid_floored_data,
            "dataSources": [{**data_source, "aggregate": "count_unique(user)"}],
        }

        static_validator = MetricIssueDetectorValidator(
            data=static_detector_data, context=self.context
        )
        dynamic_validator = MetricIssueDetectorValidator(
            data=dynamic_detector_data, context=self.context
        )
        transactions_detector_validator = MetricIssueDetectorValidator(
            data=transactions_detector_data, context=self.context
        )
        unique_users_floor_validator = MetricIssueDetectorValidator(
            data=unique_users_floor_data, context=self.context
        )

        self.assert_config_error(static_validator, self.unsupported_detector_error)
        self.assert_config_error(dynamic_validator, self.unsupported_detector_error)
        self.assert_config_error(transactions_detector_validator, self.unsupported_detector_error)
        self.assert_config_error(unique_users_floor_validator, self.wrong_aggregate_error)

    def test_detector_creation_fails_in_schema_validation_if_floor_malformed(self) -> None:
        for floor in self.malformed_floors:
            data = {
                **self.valid_floored_data,
                "config": {**self.valid_floored_data["config"], "floor": floor},
            }
            validator = MetricIssueDetectorValidator(data=data, context=self.context)
            self.assert_config_schema_error(validator)

    def test_add_floor_to_detector(self) -> None:
        detector = self.create_percent_detector()
        update_data = {"config": self.valid_floored_data["config"]}

        validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert validator.is_valid(), validator.errors
        validator.save()

        detector.refresh_from_db()
        assert detector.config["floor"] == self.floor

    def test_remove_floor_from_detector(self) -> None:
        detector = self.create_floored_detector()
        update_data = {"config": self.valid_percent_detector_data["config"]}

        validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert validator.is_valid(), validator.errors
        validator.save()

        detector.refresh_from_db()
        assert "floor" not in detector.config

    def test_update_floor_config(self) -> None:
        detector = self.create_floored_detector()
        new_floor = {"type": "error_count", "value": 20}
        update_data = {"config": {**self.valid_floored_data["config"], "floor": new_floor}}

        validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert validator.is_valid(), validator.errors
        validator.save()

        detector.refresh_from_db()
        assert detector.config["floor"] == new_floor

    def test_update_detection_type(self) -> None:
        detector = self.create_floored_detector()
        # This is a valid update because in addition to switching from `percent` to `static`
        # detection type, it also removes the floor (by omitting it from the request)
        update_data = {"config": {"detectionType": AlertRuleDetectionType.STATIC.value}}

        validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert validator.is_valid(), validator.errors
        validator.save()

        detector.refresh_from_db()
        assert detector.config == {"detection_type": AlertRuleDetectionType.STATIC.value}

    def test_non_config_detector_update(self) -> None:
        detector = self.create_floored_detector()
        data_source = self.valid_floored_data["dataSources"][0]
        update_data = {
            "name": "Renamed",
            "dataSources": [{**data_source, "query": "is:unresolved"}],
        }

        validator = MetricIssueDetectorValidator(
            instance=detector, data=update_data, context=self.context, partial=True
        )
        assert validator.is_valid(), validator.errors
        with self.tasks():  # We need this to get the snuba-side update to run
            validator.save()

        detector.refresh_from_db()
        assert detector.name == "Renamed"

        snuba_query = fetch_snuba_query(detector)
        assert snuba_query is not None
        assert snuba_query.query == "is:unresolved"

        assert detector.config["floor"] == self.floor  # Floor is unaffected

    def test_floor_update_fails_if_other_data_incompatible_with_floor(self) -> None:
        # Update requests can leave out the config or the data source, in which case the stored one
        # is checked instead. Each case below takes the floor and the query from a different place.
        floored_detector_data_source = self.valid_floored_data["dataSources"][0]

        floored_detector = self.create_floored_detector()
        # A percent detector with no floor, whose stored query is switched to `count_unique(user)`
        unique_users_no_floor_detector = self.create_percent_detector()
        unique_users_snuba_query = fetch_snuba_query(unique_users_no_floor_detector)
        assert unique_users_snuba_query is not None
        unique_users_snuba_query.update(aggregate="count_unique(user)")

        # Floor and detection type from the request, dataset from the stored query
        static_detector_data = {
            "config": {"detectionType": AlertRuleDetectionType.STATIC.value, "floor": self.floor}
        }
        # Floor from the stored config, aggregate from the request
        bad_aggregate_data = {
            "dataSources": [{**floored_detector_data_source, "aggregate": "count_unique(user)"}]
        }
        # Floor from the request, aggregate from the stored query
        add_floor_data = {"config": self.valid_floored_data["config"]}

        static_detector_validator = MetricIssueDetectorValidator(
            instance=floored_detector, data=static_detector_data, context=self.context, partial=True
        )
        bad_aggregate_validator = MetricIssueDetectorValidator(
            instance=floored_detector, data=bad_aggregate_data, context=self.context, partial=True
        )
        add_floor_validator = MetricIssueDetectorValidator(
            instance=unique_users_no_floor_detector,
            data=add_floor_data,
            context=self.context,
            partial=True,
        )

        self.assert_config_error(static_detector_validator, self.unsupported_detector_error)
        self.assert_config_error(bad_aggregate_validator, self.wrong_aggregate_error)
        self.assert_config_error(add_floor_validator, self.wrong_aggregate_error)

    def test_floor_update_fails_in_schema_validation_if_floor_malformed(self) -> None:
        detector = self.create_floored_detector()

        for floor in self.malformed_floors:
            update_data = {"config": {**self.valid_floored_data["config"], "floor": floor}}
            validator = MetricIssueDetectorValidator(
                instance=detector, data=update_data, context=self.context, partial=True
            )
            self.assert_config_schema_error(validator)

        detector.refresh_from_db()
        assert detector.config["floor"] == self.floor
