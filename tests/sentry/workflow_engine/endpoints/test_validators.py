from typing import Any
from unittest import mock

import pytest
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail, ValidationError

from sentry import audit_log
from sentry.auth.services.auth import AuthenticatedToken
from sentry.constants import ObjectStatus
from sentry.deletions.models.scheduleddeletion import CellScheduledDeletion
from sentry.incidents.grouptype import MetricIssue
from sentry.incidents.metric_issue_detector import MetricIssueDetectorValidator
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.issues import grouptype
from sentry.issues.grouptype import GroupTypeRegistry
from sentry.models.orgauthtoken import OrgAuthToken
from sentry.snuba.models import QuerySubscriptionDataSourceHandler
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import assume_test_silo_mode_of
from sentry.workflow_engine.endpoints.validators.base import (
    BaseDataConditionGroupValidator,
    BaseDataSourceValidator,
    BaseDetectorTypeValidator,
    DataSourceCreator,
)
from sentry.workflow_engine.endpoints.validators.base.data_condition import (
    BaseDataConditionValidator,
)
from sentry.workflow_engine.models import DataCondition, DataConditionGroup, DataSource
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.models.detector import Detector
from sentry.workflow_engine.registry import (
    data_source_type_registry,
    detector_settings_registry,
)
from sentry.workflow_engine.types import DetectorPriorityLevel, DetectorSettings, DetectorType
from tests.sentry.workflow_engine.test_base import MockModel


class BaseValidatorTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.data_condition_group = self.create_data_condition_group(
            organization_id=self.organization.id,
            logic_type=DataConditionGroup.Type.ANY,
        )


class TestDataSourceCreator(TestCase):
    def test_create_calls_once(self) -> None:
        mock_instance = MockModel()
        mock_fn = mock.Mock(return_value=mock_instance)
        creator = DataSourceCreator(create_fn=mock_fn)

        result1 = creator.create()
        assert result1 == mock_instance
        mock_fn.assert_called_once()

        result2 = creator.create()
        assert result2 == mock_instance
        mock_fn.assert_called_once()


class MockDataSourceValidator(BaseDataSourceValidator[MockModel]):
    field1 = serializers.CharField()
    field2 = serializers.IntegerField()
    data_source_type_handler = QuerySubscriptionDataSourceHandler

    class Meta:
        model = MockModel
        fields = [
            "field1",
            "field2",
        ]

    def create_source(self, validated_data: Any) -> MockModel:
        return MockModel.objects.create()


class TestBaseDataSourceValidator(TestCase):
    def test_validate_adds_creator_and_type(self) -> None:
        validator = MockDataSourceValidator(
            data={
                "field1": "test",
                "field2": 123,
            }
        )
        assert validator.is_valid()
        assert "_creator" in validator.validated_data
        assert isinstance(validator.validated_data["_creator"], DataSourceCreator)
        assert validator.validated_data["data_source_type"] == data_source_type_registry.get_key(
            QuerySubscriptionDataSourceHandler
        )


class MockDataConditionValidator(BaseDataConditionValidator):
    pass


class MockConditionGroupValidator(BaseDataConditionGroupValidator):
    conditions = serializers.ListField(required=True)

    def validate_conditions(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for condition in value:
            MockDataConditionValidator(data=condition).is_valid(raise_exception=True)

        return value


class MockDetectorValidator(BaseDetectorTypeValidator):
    data_sources = serializers.ListField(child=MockDataSourceValidator(), required=True)
    condition_group = MockConditionGroupValidator()


class TestBaseDetectorTypeValidator(BaseValidatorTest):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project()
        self.validator_class = BaseDetectorTypeValidator
        self.registry_patcher = mock.patch(
            "sentry.issues.grouptype.registry", new=GroupTypeRegistry()
        )
        self.registry_patcher.__enter__()

        self.detector_settings_patcher = mock.patch.dict(
            detector_settings_registry.registrations,
            {DetectorType.ERROR: detector_settings_registry.get(DetectorType.ERROR)},
            clear=True,
        )
        self.detector_settings_patcher.__enter__()

    def tearDown(self) -> None:
        super().tearDown()
        self.detector_settings_patcher.__exit__(None, None, None)
        self.registry_patcher.__exit__(None, None, None)

    def test_validate_type_valid(self) -> None:
        @detector_settings_registry.register(DetectorType.METRIC_ISSUE)
        class TestDetectorSettings(DetectorSettings):
            validator = MetricIssueDetectorValidator

        assert grouptype.registry.get_by_slug(DetectorType.METRIC_ISSUE) is None
        validator = self.validator_class()
        assert validator.validate_type("metric_issue") is DetectorType.METRIC_ISSUE

    def test_validate_type_unknown(self) -> None:
        validator = self.validator_class(context={"organization": self.project.organization})
        with pytest.raises(
            ValidationError,
            match="Unknown detector type 'unknown_type'. Must be one of: error",
        ):
            validator.validate_type("unknown_type")

    def test_validate_type_incompatible(self) -> None:
        detector_settings_registry.register(DetectorType.ISSUE_STREAM)(DetectorSettings)
        validator = self.validator_class()
        with pytest.raises(ValidationError, match="Detector type not compatible with detectors"):
            validator.validate_type(DetectorType.ISSUE_STREAM)

    def test_validate_type_matches_instance(self) -> None:
        validator = self.validator_class(instance=Detector(type=DetectorType.ERROR))
        assert validator.validate_type("error") is DetectorType.ERROR

    def test_validate_type_rejects_change_on_update(self) -> None:
        @detector_settings_registry.register(DetectorType.METRIC_ISSUE)
        class TestDetectorSettings(DetectorSettings):
            validator = MetricIssueDetectorValidator

        validator = self.validator_class(instance=Detector(type=DetectorType.ERROR))
        with pytest.raises(ValidationError, match="The type of a monitor cannot be changed."):
            validator.validate_type("metric_issue")


# TODO - Move these tests into a base detector test file
class DetectorValidatorTest(BaseValidatorTest):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.create_project()
        self.context = {
            "organization": self.project.organization,
            "project": self.project,
            "request": self.make_request(user=self.user),
        }
        self.valid_data = {
            "name": "Test Detector",
            "type": MetricIssue.slug,
            "dataSources": [
                {
                    "field1": "test",
                    "field2": 123,
                }
            ],
            "conditionGroup": {
                "id": self.data_condition_group.id,
                "organizationId": self.organization.id,
                "logicType": self.data_condition_group.logic_type,
                "conditions": [
                    {
                        "type": Condition.GREATER_OR_EQUAL,
                        "comparison": 100,
                        "condition_result": DetectorPriorityLevel.HIGH,
                        "conditionGroupId": self.data_condition_group.id,
                    }
                ],
            },
            "config": {"detection_type": AlertRuleDetectionType.STATIC.value},
        }

    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_create_with_org_auth_token(self, mock_audit: mock.MagicMock) -> None:
        with assume_test_silo_mode_of(OrgAuthToken):
            token = self.create_org_auth_token(
                name="ci token",
                token_hashed="abc123",
                organization_id=self.project.organization_id,
                scope_list=["org:ci"],
            )
        context = {
            **self.context,
            "request": self.make_request(auth=AuthenticatedToken.from_token(token)),
        }
        validator = MockDetectorValidator(data=self.valid_data, context=context)
        assert validator.is_valid(), validator.errors
        detector = validator.save()

        detector = Detector.objects.get(id=detector.id)
        assert detector.created_by_id is None
        assert detector.created_by_service_account_id is None
        assert detector.created_by_org_auth_token_id == token.id

    # TODO - Refactor into multiple tests - basically where there are comment blocks
    @mock.patch("sentry.workflow_engine.endpoints.validators.base.detector.create_audit_entry")
    def test_create_with_mock_validator(self, mock_audit: mock.MagicMock) -> None:
        validator = MockDetectorValidator(data=self.valid_data, context=self.context)
        assert validator.is_valid(), validator.errors
        detector = validator.save()

        # Verify detector in DB
        detector = Detector.objects.get(id=detector.id)
        assert detector.name == "Test Detector"
        assert detector.type == MetricIssue.slug
        assert detector.project_id == self.project.id
        assert detector.created_by_id == self.user.id

        # Verify data source in DB
        data_source = DataSource.objects.get(detector=detector)
        assert data_source.type == data_source_type_registry.get_key(
            QuerySubscriptionDataSourceHandler
        )
        assert data_source.organization_id == self.project.organization_id

        # Verify condition group in DB
        condition_group = DataConditionGroup.objects.get(id=detector.workflow_condition_group_id)
        assert condition_group.logic_type == DataConditionGroup.Type.ANY
        assert condition_group.organization_id == self.project.organization_id

        # Verify conditions in DB
        conditions = list(DataCondition.objects.filter(condition_group=condition_group))
        assert len(conditions) == 1
        condition = conditions[0]
        assert condition.type == "gte"
        assert condition.comparison == 100
        assert condition.condition_result == DetectorPriorityLevel.HIGH

        mock_audit.assert_called_once_with(
            request=self.context["request"],
            organization=self.project.organization,
            target_object=detector.id,
            event=audit_log.get_event_id("DETECTOR_ADD"),
            data=detector.get_audit_log_data(),
        )

    def test_validate_invalid_condition_result__invalid_int(self) -> None:
        invalid_condition_group = {
            "id": self.data_condition_group.id,
            "organizationId": self.organization.id,
            "logicType": self.data_condition_group.logic_type,
            "conditions": [
                {
                    "type": Condition.GREATER_OR_EQUAL,
                    "comparison": 100,
                    "condition_result": 1,
                    "conditionGroupId": self.data_condition_group.id,
                }
            ],
        }
        validator = MockDetectorValidator(
            data={
                **self.valid_data,
                "conditionGroup": invalid_condition_group,
                "type": "uptime_domain_failure",
            }
        )
        assert not validator.is_valid()
        assert validator.errors.get("conditionGroup") == [
            ErrorDetail(string="Invalid detector priority level: 1", code="invalid")
        ], validator.errors

    def test_validate_invalid_condition_result__invalid_type(self) -> None:
        invalid_condition_group = {
            "id": self.data_condition_group.id,
            "organizationId": self.organization.id,
            "logicType": self.data_condition_group.logic_type,
            "conditions": [
                {
                    "type": Condition.GREATER_OR_EQUAL,
                    "comparison": 100,
                    "condition_result": "high",
                    "conditionGroupId": self.data_condition_group.id,
                }
            ],
        }
        validator = MockDetectorValidator(
            data={
                **self.valid_data,
                "conditionGroup": invalid_condition_group,
                "type": "uptime_domain_failure",
            }
        )
        assert not validator.is_valid()
        assert validator.errors.get("conditionGroup") == [
            ErrorDetail(
                string="condition_result must be an integer corresponding to a valid detector priority level",
                code="invalid",
            )
        ], validator.errors

    def test_validate_type_unknown(self) -> None:
        validator = MockDetectorValidator(data={**self.valid_data, "type": "unknown_type"})
        assert not validator.is_valid()
        assert validator.errors.get("type") == [
            ErrorDetail(string="Unknown detector type 'unknown_type'", code="invalid")
        ], validator.errors

    def test_validate_type_incompatible(self) -> None:
        validator = MockDetectorValidator(
            data={**self.valid_data, "type": DetectorType.ISSUE_STREAM}
        )
        assert not validator.is_valid()
        assert validator.errors.get("type") == [
            ErrorDetail(string="Detector type not compatible with detectors", code="invalid")
        ]

    def test_validate_rejects_config_failing_schema_on_create(self) -> None:
        config = {"detection_type": AlertRuleDetectionType.STATIC.value, "unknown_key": True}
        validator = MockDetectorValidator(
            data={**self.valid_data, "config": config}, context=self.context
        )

        # The config is rejected during validation, before `create` can run
        assert not validator.is_valid()
        assert validator.errors.get("config") == [
            ErrorDetail(
                string="Invalid config: Additional properties are not allowed "
                + "('unknown_key' was unexpected)",
                code="invalid",
            )
        ]

    def test_validate_rejects_config_failing_schema_on_update(self) -> None:
        detector = self.create_detector(
            project=self.project,
            type=MetricIssue.slug,
            config={"detection_type": AlertRuleDetectionType.STATIC.value},
        )
        config = {"detection_type": AlertRuleDetectionType.STATIC.value, "unknown_key": True}
        # No `type` is sent, so the schema has to come from the detector being updated
        validator = MockDetectorValidator(
            instance=detector, data={"config": config}, context=self.context, partial=True
        )

        # The config is rejected during validation, before `update` can run
        assert not validator.is_valid()
        assert validator.errors.get("config") == [
            ErrorDetail(
                string="Invalid config: Additional properties are not allowed "
                + "('unknown_key' was unexpected)",
                code="invalid",
            )
        ]

    def test_validate_checks_config_schema_after_subclass_validate(self) -> None:
        class CleaningDetectorValidator(MockDetectorValidator):
            def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
                attrs = super().validate(attrs)
                attrs["config"].pop("unknown_key", None)
                return attrs

        config = {"detection_type": AlertRuleDetectionType.STATIC.value, "unknown_key": True}
        validator = CleaningDetectorValidator(
            data={**self.valid_data, "config": config}, context=self.context
        )

        # The schema rejects unknown keys, so this only passes if the subclass's `validate` has
        # already removed the key by the time the schema check runs
        assert validator.is_valid(), validator.errors
        assert validator.validated_data["config"] == {
            "detection_type": AlertRuleDetectionType.STATIC.value
        }

    def test_delete(self) -> None:
        """Test that delete() schedules the detector for deletion"""
        validator = MockDetectorValidator(data=self.valid_data, context=self.context)
        assert validator.is_valid()
        detector = validator.save()

        delete_validator = MockDetectorValidator(instance=detector, data={}, context=self.context)
        delete_validator.delete()

        assert CellScheduledDeletion.objects.filter(
            model_name="Detector", object_id=detector.id
        ).exists()

        detector.refresh_from_db()
        assert detector.status == ObjectStatus.PENDING_DELETION
