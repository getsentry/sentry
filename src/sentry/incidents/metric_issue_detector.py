from datetime import timedelta
from typing import Any

from django.core.exceptions import ValidationError
from parsimonious.exceptions import ParseError
from rest_framework import serializers
from urllib3.exceptions import MaxRetryError, TimeoutError

from sentry.api.utils import to_valid_int_id
from sentry.auth.principal import has_user
from sentry.incidents.logic import (
    DEFAULT_CMP_ALERT_RULE_RESOLUTION_MULTIPLIER,
    enable_disable_subscriptions,
    get_alert_resolution,
)
from sentry.incidents.metric_detector_quota import (
    can_enable_metric_detectors,
    get_metric_detector_quota,
    metric_detector_quota_message,
)
from sentry.incidents.models.alert_rule import AlertRuleDetectionType
from sentry.incidents.utils.constants import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.incidents.utils.floors import (
    METRIC_DETECTOR_FLOOR_REGISTRY,
    MetricDetectorFloorType,
    floor_type_is_valid_for_detector,
)
from sentry.incidents.utils.subscription_limits import is_metric_subscription_allowed
from sentry.search.eap.trace_metrics.validator import validate_trace_metrics_aggregate
from sentry.seer.anomaly_detection.delete_rule import delete_data_in_seer_for_detector
from sentry.seer.anomaly_detection.store_data_workflow_engine import (
    send_new_detector_data,
    update_detector_data,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.models import (
    ExtrapolationMode,
    QuerySubscription,
    SnubaQuery,
    SnubaQueryEventType,
)
from sentry.snuba.snuba_query_validator import SnubaQueryValidator
from sentry.snuba.subscriptions import update_snuba_query
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.workflow_engine.endpoints.validators.base import (
    BaseDataConditionGroupValidator,
    BaseDetectorTypeValidator,
    DetectorQuota,
)
from sentry.workflow_engine.endpoints.validators.base.data_condition import (
    BaseDataConditionValidator,
)
from sentry.workflow_engine.endpoints.validators.utils import log_alerting_quota_hit
from sentry.workflow_engine.models import DataCondition, DataSource, Detector
from sentry.workflow_engine.models.data_condition import Condition
from sentry.workflow_engine.registry import detector_settings_registry
from sentry.workflow_engine.types import (
    DetectorPriorityLevel,
    DetectorType,
    SnubaQueryDataSourceType,
)


def fetch_snuba_query(detector: Detector) -> SnubaQuery | None:
    try:
        source_instance = DataSource.objects.get(
            detector=detector, type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
        )
    except DataSource.DoesNotExist:
        return None
    if source_instance:
        try:
            query_subscription = QuerySubscription.objects.get(
                id=source_instance.source_id, project_id=detector.linked_project.id
            )
        except QuerySubscription.DoesNotExist:
            return None
    if query_subscription:
        try:
            snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query.id)
        except SnubaQuery.DoesNotExist:
            return None
    return snuba_query


TRANSACTION_UPDATES_DISABLED = "Updates to transaction-based alerts is disabled, as we migrate to the span dataset. Create span-based alerts (dataset: events_analytics_platform) with the is_transaction:true filter instead."


class MetricIssueComparisonConditionValidator(BaseDataConditionValidator):
    supported_conditions = frozenset(
        (
            Condition.GREATER,
            Condition.LESS,
            Condition.GREATER_OR_EQUAL,
            Condition.LESS_OR_EQUAL,
            Condition.ANOMALY_DETECTION,
        )
    )
    supported_condition_results = frozenset(
        (DetectorPriorityLevel.HIGH, DetectorPriorityLevel.MEDIUM, DetectorPriorityLevel.OK)
    )

    def validate_type(self, value: str) -> Condition:
        try:
            type = Condition(value)
        except ValueError:
            type = None

        if type not in self.supported_conditions:
            raise serializers.ValidationError(f"Unsupported type {value}")

        return type

    def validate_comparison(
        self, value: dict[str, Any] | float | int | str
    ) -> float | dict[str, Any]:
        if isinstance(value, (float, int)):
            try:
                value = float(value)
            except ValueError:
                raise serializers.ValidationError("A valid number is required.")
            return value

        elif isinstance(value, dict):
            return super().validate_comparison(value)

        else:
            raise serializers.ValidationError("A valid number or dict is required.")

    def validate_condition_result(self, value: str) -> DetectorPriorityLevel:
        try:
            result = DetectorPriorityLevel(int(value))
        except ValueError:
            result = None

        if result not in self.supported_condition_results:
            raise serializers.ValidationError("Unsupported condition result")

        return result


class MetricIssueConditionGroupValidator(BaseDataConditionGroupValidator):
    conditions = serializers.ListField(required=True)

    def validate_conditions(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        MetricIssueComparisonConditionValidator(
            data=value, many=True, context=self.context
        ).is_valid(raise_exception=True)
        condition_types = {condition["type"] for condition in value}
        has_anomaly_detection = Condition.ANOMALY_DETECTION in condition_types
        if has_anomaly_detection and condition_types != {Condition.ANOMALY_DETECTION}:
            # Dynamic (anomaly detection) detectors are evaluated against an
            # `AnomalyDetectionEvaluationValues` dict rather than a scalar. Mixing in a base
            # comparison condition (gt/lt/gte/lte) creates a malformed condition
            # group: the shared dict payload gets handed to an operator that
            # expects a number, which TypeErrors at evaluation time.
            raise serializers.ValidationError(
                "Cannot combine anomaly detection conditions with other condition types."
            )
        if (
            not any(
                condition["condition_result"] == DetectorPriorityLevel.OK for condition in value
            )
            and not has_anomaly_detection
        ):
            raise serializers.ValidationError(
                "Resolution condition required for metric issue detector."
            )
        return value


def is_invalid_extrapolation_mode(
    new_extrapolation_mode: int | str | ExtrapolationMode | None,
) -> bool:
    if isinstance(new_extrapolation_mode, int):
        new_extrapolation_mode = ExtrapolationMode(new_extrapolation_mode).name.lower()
    if isinstance(new_extrapolation_mode, ExtrapolationMode):
        new_extrapolation_mode = new_extrapolation_mode.name.lower()
    if (
        new_extrapolation_mode is not None
        and ExtrapolationMode.from_str(new_extrapolation_mode) is None
    ):
        return True
    if new_extrapolation_mode in [
        ExtrapolationMode.SERVER_WEIGHTED.name.lower(),
        ExtrapolationMode.NONE.name.lower(),
    ]:
        return True

    return False


def format_extrapolation_mode(
    extrapolation_mode: int | str | ExtrapolationMode | None,
) -> ExtrapolationMode | None:
    if extrapolation_mode is None:
        return None
    if isinstance(extrapolation_mode, int):
        return ExtrapolationMode(extrapolation_mode)
    if isinstance(extrapolation_mode, ExtrapolationMode):
        return extrapolation_mode
    return ExtrapolationMode.from_str(extrapolation_mode)


class MetricIssueDetectorValidator(BaseDetectorTypeValidator):
    data_sources = serializers.ListField(
        child=SnubaQueryValidator(), required=False, allow_empty=False
    )
    condition_group = MetricIssueConditionGroupValidator(required=True)

    def validate_eap_rule(self, attrs: dict[str, Any]) -> None:
        """
        Validate EAP rule data.
        """
        data_sources = attrs.get("data_sources", [])
        for data_source in data_sources:
            event_types = data_source.get("event_types", [])
            if (
                data_source.get("dataset") == Dataset.EventsAnalyticsPlatform
                and SnubaQueryEventType.EventType.TRACE_ITEM_METRIC in event_types
            ):
                aggregate = data_source.get("aggregate")
                validate_trace_metrics_aggregate(aggregate)
            elif (
                SnubaQueryEventType.EventType.TRACE_ITEM_ENRICHMENT in event_types
                and self.instance is None
                and "classifier_id" not in attrs.get("config", {})
            ):
                raise serializers.ValidationError({"config": ["`classifierId` is required."]})

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)

        if "condition_group" in attrs:
            conditions = attrs.get("condition_group", {}).get("conditions")
            if len(conditions) > 3:
                raise serializers.ValidationError("Too many conditions")

        if "config" in attrs:
            self._validate_config(attrs["config"])

        if "data_sources" in attrs:
            self._validate_data_sources(attrs)

        # Changing either the config or the query can make a floor invalid
        if "config" in attrs or "data_sources" in attrs:
            self._validate_floor(attrs)

        return attrs

    def _validate_metric_subscription_allowed(self, attrs: dict[str, Any]) -> None:
        organization = self.context.get("organization")
        if organization is None:
            raise serializers.ValidationError("Missing organization context")

        for data_source in attrs.get("data_sources", []):
            dataset = data_source.get("dataset")
            if dataset is not None and not is_metric_subscription_allowed(
                dataset.value, organization
            ):
                raise serializers.ValidationError(
                    f"Your organization does not have access to the {dataset.value} dataset "
                    "for metric alert subscriptions."
                )

    def _validate_transaction_dataset_deprecation(self, dataset: Dataset) -> None:
        if dataset in [Dataset.PerformanceMetrics, Dataset.Transactions]:
            raise serializers.ValidationError(
                "Creation of transaction-based alerts is disabled, as we migrate to the span dataset. Create span-based alerts (dataset: events_analytics_platform) with the is_transaction:true filter instead."
            )

    def _validate_extrapolation_mode(self, extrapolation_mode: ExtrapolationMode) -> None:
        if extrapolation_mode in [ExtrapolationMode.SERVER_WEIGHTED, ExtrapolationMode.NONE]:
            raise serializers.ValidationError(
                f"{extrapolation_mode.name.lower()} extrapolation mode is not supported for new detectors. Allowed modes are: client_and_server_weighted, unknown."
            )

    def _validate_data_sources(self, attrs: dict[str, Any]) -> None:
        self.validate_eap_rule(attrs)
        self._validate_metric_subscription_allowed(attrs)

    def _validate_config(self, config: Any) -> None:
        if not isinstance(config, dict):
            raise serializers.ValidationError({"config": ["`config` must be an object."]})

        detection_type = config.get("detection_type")
        if not detection_type:
            raise serializers.ValidationError({"config": ["`detectionType` is required."]})
        self._validate_comparison_delta(detection_type, config)

        self._validate_classifier_id(config)

        # Drop unknown keys here, before the base class runs schema validation, since the schema no
        # longer allows them
        self._clean_config(config)

    def _validate_comparison_delta(
        self, detection_type: AlertRuleDetectionType, config: dict[str, Any]
    ) -> None:
        """
        Ensure that all percent-type detectors have a lookback (`comparison_delta`) value and that
        no other detector types do
        """
        has_comparison_delta = config.get("comparison_delta") is not None
        if detection_type == AlertRuleDetectionType.PERCENT and not has_comparison_delta:
            raise serializers.ValidationError(
                {"config": ["`comparisonDelta` is required when `detectionType` is 'percent'."]}
            )
        elif has_comparison_delta and detection_type != AlertRuleDetectionType.PERCENT:
            raise serializers.ValidationError(
                {
                    "config": [
                        "`comparisonDelta` can only be set when `detectionType` is 'percent',"
                        + f" not '{detection_type}'."
                    ]
                }
            )

    def _validate_classifier_id(self, config: dict[str, Any]) -> None:
        if "classifier_id" in config:
            # `config` is raw JSON, so the value can be of any type.
            classifier_id = to_valid_int_id("config", str(config["classifier_id"]))
            if not TelemetryClassifier.objects.filter(
                id=classifier_id, project=self.context["project"]
            ).exists():
                raise serializers.ValidationError({"config": ["Classifier not found in project."]})

            # Store the validated integer, so that an id sent as a string (e.g. "5") doesn't fail
            # the config schema, which requires an integer
            config["classifier_id"] = classifier_id

    def _validate_floor(self, attrs: dict[str, Any]) -> None:
        """
        Check that the floor (if any) is supported for the detector's detection type and query. The
        floor's contents are checked separately, by the config schema check in `_validate_config`.

        A floor can be set on any detector for which it's valid, but floor logic will only be
        applied when the `organizations:metric-detector-volume-floor` feature flag is set.
        """
        existing_detector = self.instance
        existing_detector_config = existing_detector.config if existing_detector else {}
        # A config in the request replaces the stored one entirely
        detector_config = attrs.get("config") or existing_detector_config
        floor = detector_config.get("floor")

        # A floor in the request has already passed the config schema check in `_validate_config`,
        # and a stored one passed it when it was saved, so this only filters out detectors without
        # a floor (and narrows the type)
        if not isinstance(floor, dict) or floor.get("type") not in MetricDetectorFloorType:
            return

        floor_type = MetricDetectorFloorType(floor["type"])
        floor_type_config = METRIC_DETECTOR_FLOOR_REGISTRY[floor_type]
        detection_type = detector_config["detection_type"]

        data_source = attrs["data_sources"][0] if attrs.get("data_sources") else {}
        detector_dataset = data_source.get("dataset")
        detector_aggregate = data_source.get("aggregate")

        # Fall back to the stored query for anything not in the request
        if not detector_dataset or not detector_aggregate:
            existing_snuba_query = (
                fetch_snuba_query(existing_detector) if existing_detector else None
            )
            if existing_snuba_query:
                if not detector_dataset:
                    detector_dataset = Dataset(existing_snuba_query.dataset)
                if not detector_aggregate:
                    detector_aggregate = existing_snuba_query.aggregate

        if not detector_dataset or not floor_type_is_valid_for_detector(
            floor_type, detection_type, detector_dataset
        ):
            compatible_detection_types = " or ".join(
                sorted(
                    f"'{detection_type.value}'"
                    for detection_type in floor_type_config.compatible_detection_types
                )
            )
            compatible_datasets = " or ".join(
                sorted(f"`{dataset.value}`" for dataset in floor_type_config.compatible_datasets)
            )
            raise serializers.ValidationError(
                {
                    "config": [
                        f"A `floor` of type '{floor_type}' can only be set when `detectionType` is"
                        + f" {compatible_detection_types}, on detectors with the"
                        + f" {compatible_datasets} dataset."
                    ]
                }
            )

        # TODO: For now, only allow floors whose aggregate matches the detector's aggregate, to
        # prevent an extra snuba query from being run.
        if detector_aggregate != floor_type_config.aggregate:
            raise serializers.ValidationError(
                {
                    "config": [
                        f"A `floor` of type '{floor_type}' can only be set on detectors with the"
                        + f" `{floor_type_config.aggregate}` aggregate."
                    ]
                }
            )

    def _clean_config(self, config: dict[str, Any]) -> None:
        """
        Remove any `config` entries whose keys aren't in the metric detector config schema, and drop
        null `comparison_delta` entries. Though both are harmless, there's no reason to store data
        we'll never use.

        Modifies the given `config` dict in place. Designed to be called before schema validation
        runs, to prevent us from breaking customer tooling originally written when the schema
        allowed extra keys.
        """
        # To prevent a circular import, look the schema up in the registry rather than importing it
        # directly
        schema = detector_settings_registry.get(DetectorType.METRIC_ISSUE).config_schema

        # The schema will always be defined in prod, but technically `config_schema` is typed as
        # optional, so we need this check to keep mypy happy.
        if schema:
            known_keys = set(schema["properties"].keys())
            for key in list(config.keys()):
                if key not in known_keys:
                    config.pop(key)

        if "comparison_delta" in config and config["comparison_delta"] is None:
            config.pop("comparison_delta")

    def _get_resolution_for_window(
        self,
        time_window_seconds: int | float,
        detection_type: str | None,
        comparison_delta: int | float | None,
    ) -> timedelta:
        """
        Compute the appropriate SnubaQuery resolution for a given time window in seconds.
        """
        organization = self.context["organization"]

        if detection_type == AlertRuleDetectionType.DYNAMIC:
            resolution = timedelta(seconds=time_window_seconds)
        else:
            resolution = get_alert_resolution(int(time_window_seconds) // 60, organization)
            if comparison_delta is not None:
                resolution *= DEFAULT_CMP_ALERT_RULE_RESOLUTION_MULTIPLIER

        return resolution

    def get_quota(self) -> DetectorQuota:
        organization = self.context.get("organization")
        request = self.context.get("request")
        if organization is None or request is None:
            raise serializers.ValidationError("Missing organization/request context")
        return get_metric_detector_quota(organization, actor=request.user)

    def get_quota_message(self, quota: DetectorQuota) -> str:
        return metric_detector_quota_message(quota)

    def _enforce_enabled_detector_quota(self) -> None:
        quota = self.get_quota()
        if can_enable_metric_detectors(quota, 1):
            return
        request = self.context["request"]
        log_alerting_quota_hit(
            object_type=f"detector:{DetectorType.METRIC_ISSUE}",
            organization=self.context["organization"],
            actor=request.user if has_user(request.user) else None,
        )
        raise serializers.ValidationError(metric_detector_quota_message(quota))

    def is_editing_transaction_dataset(
        self, snuba_query: SnubaQuery, data_source: SnubaQueryDataSourceType
    ) -> bool:
        current_dataset = Dataset(snuba_query.dataset)
        new_dataset = data_source.get("dataset", current_dataset)

        if new_dataset in [Dataset.PerformanceMetrics, Dataset.Transactions] and (
            new_dataset != current_dataset
            or data_source.get("query", snuba_query.query) != snuba_query.query
            or data_source.get("aggregate", snuba_query.aggregate) != snuba_query.aggregate
            or data_source.get("time_window", snuba_query.time_window) != snuba_query.time_window
            or data_source.get("event_types", snuba_query.event_types) != snuba_query.event_types
        ):
            return True
        return False

    def update_data_source(
        self,
        instance: Detector,
        data_source: SnubaQueryDataSourceType,
        seer_updated: bool = False,
    ) -> None:
        try:
            source_instance = DataSource.objects.get(
                detector=instance, type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
            )
        except DataSource.DoesNotExist:
            return
        if source_instance:
            try:
                query_subscription = QuerySubscription.objects.get(
                    id=source_instance.source_id, project_id=instance.linked_project.id
                )
            except QuerySubscription.DoesNotExist:
                raise serializers.ValidationError("QuerySubscription not found, can't update")
        if query_subscription:
            try:
                snuba_query = SnubaQuery.objects.get(id=query_subscription.snuba_query.id)
            except SnubaQuery.DoesNotExist:
                raise serializers.ValidationError("SnubaQuery not found, can't update")

        event_types = snuba_query.event_types

        if self.is_editing_transaction_dataset(snuba_query, data_source):
            raise serializers.ValidationError(TRANSACTION_UPDATES_DISABLED)

        new_extrapolation_mode = data_source.get(
            "extrapolation_mode", snuba_query.extrapolation_mode
        )
        if data_source.get("dataset") == Dataset.EventsAnalyticsPlatform:
            if is_invalid_extrapolation_mode(new_extrapolation_mode):
                raise serializers.ValidationError(
                    "Invalid extrapolation_mode for this detector type. Allowed modes are: client_and_server_weighted, unknown."
                )

        # Handle a dynamic detector's snuba query changing
        if instance.config.get("detection_type") == AlertRuleDetectionType.DYNAMIC:
            try:
                validated_data_source: dict[str, Any] = {"data_sources": [data_source]}
                if not seer_updated:
                    update_detector_data(instance, validated_data_source)
            except (TimeoutError, MaxRetryError, ParseError, ValidationError) as e:
                # don't update the snuba query if we failed to send data to Seer
                raise serializers.ValidationError(str(e))

        extrapolation_mode = format_extrapolation_mode(
            data_source.get("extrapolation_mode", snuba_query.extrapolation_mode)
        )

        new_time_window = data_source.get("time_window", snuba_query.time_window)
        resolution = self._get_resolution_for_window(
            new_time_window,
            instance.config.get("detection_type"),
            instance.config.get("comparison_delta"),
        )

        update_snuba_query(
            snuba_query=snuba_query,
            query_type=data_source.get("query_type", SnubaQuery.Type(snuba_query.type)),
            dataset=data_source.get("dataset", Dataset(snuba_query.dataset)),
            query=data_source.get("query", snuba_query.query),
            aggregate=data_source.get("aggregate", snuba_query.aggregate),
            time_window=timedelta(seconds=new_time_window),
            resolution=resolution,
            environment=data_source.get("environment", snuba_query.environment),
            event_types=data_source.get("event_types", event_types),
            extrapolation_mode=extrapolation_mode,
        )

        # Mark that this detector's query was updated by a user
        self._mark_query_as_user_updated(snuba_query)

    def update_anomaly_detection(self, instance: Detector, validated_data: dict[str, Any]) -> bool:
        """
        When data changes on a detector we may need to tell Seer to update or remove their data for the detector
        """
        seer_updated = False
        is_currently_dynamic_detector = (
            instance.config.get("detection_type") == AlertRuleDetectionType.DYNAMIC
        )
        is_update_dynamic_detector = (
            validated_data.get("config", {}).get("detection_type") == AlertRuleDetectionType.DYNAMIC
        )
        if not is_currently_dynamic_detector and is_update_dynamic_detector:
            # Detector has been changed to become a dynamic detector. The detector's
            # persisted conditions still describe its previous (e.g. static) configuration
            # at this point, so build the anomaly condition to send to Seer from the
            # incoming payload rather than looking up the (not-yet-written) condition.
            conditions = validated_data.get("condition_group", {}).get("conditions", [])
            anomaly_condition_data = next(
                (c for c in conditions if c.get("type") == Condition.ANOMALY_DETECTION),
                None,
            )
            data_condition = (
                DataCondition(
                    type=anomaly_condition_data["type"],
                    comparison=anomaly_condition_data["comparison"],
                    condition_result=anomaly_condition_data["condition_result"],
                    condition_group=instance.workflow_condition_group,
                )
                if anomaly_condition_data
                else None
            )
            try:
                update_detector_data(instance, validated_data, data_condition=data_condition)
                seer_updated = True
            except (TimeoutError, MaxRetryError, ParseError, ValidationError) as e:
                # Don't update if we failed to send data to Seer
                raise serializers.ValidationError(str(e))

        elif (
            validated_data.get("config")
            and is_currently_dynamic_detector
            and not is_update_dynamic_detector
        ):
            # Detector has been changed from a dynamic detector to another type
            delete_data_in_seer_for_detector(instance)

        return seer_updated

    def update(self, instance: Detector, validated_data: dict[str, Any]) -> Detector:
        if validated_data.get("enabled") is True and not instance.enabled:
            self._enforce_enabled_detector_quota()

        if "config" in validated_data:
            # A monitor on classifier results always belongs to the classifier it was created for.
            if "classifier_id" in instance.config:
                validated_data["config"]["classifier_id"] = instance.config["classifier_id"]

        # Handle anomaly detection changes first in case we need to exit before saving so that the instance values do not get updated
        seer_updated = self.update_anomaly_detection(instance, validated_data)

        super().update(instance, validated_data)

        # Handle enable/disable query subscriptions
        if "enabled" in validated_data:
            enabled = validated_data.get("enabled")
            assert isinstance(enabled, bool)

            query_subscriptions = QuerySubscription.objects.filter(
                id__in=[
                    data_source.source_id
                    for data_source in instance.data_sources.filter(
                        type=DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
                    )
                ],
                project_id=instance.linked_project.id,
            )
            if query_subscriptions:
                enable_disable_subscriptions(query_subscriptions, enabled)

        # Handle data sources
        data_source: SnubaQueryDataSourceType | None = None

        if "data_sources" in validated_data:
            data_source = validated_data.pop("data_sources")[0]

        if data_source is not None:
            self.update_data_source(instance, data_source, seer_updated)
        elif "config" in validated_data:
            # Config changed (e.g. detection_type or comparison_delta) without a
            # data_source update — recalculate resolution to match the new config.
            self.update_data_source(instance, {}, seer_updated)

        instance.save()

        return instance

    def create(self, validated_data: dict[str, Any]) -> Detector:
        if "data_sources" in validated_data:
            config = validated_data.get("config", {})
            detection_type = config.get("detection_type")
            comparison_delta = config.get("comparison_delta")

            for validated_data_source in validated_data["data_sources"]:
                self._validate_transaction_dataset_deprecation(validated_data_source.get("dataset"))
                self._validate_extrapolation_mode(validated_data_source.get("extrapolation_mode"))

                time_window = validated_data_source.get("time_window")
                if time_window is not None:
                    validated_data_source["resolution"] = self._get_resolution_for_window(
                        time_window, detection_type, comparison_delta
                    )

        detector = super().create(validated_data)

        if detector.config.get("detection_type") == AlertRuleDetectionType.DYNAMIC.value:
            try:
                send_new_detector_data(detector)
            except Exception:
                # Sending historical data failed; Detector won't be saved, but we
                # need to clean up database state that has already been created.
                if detector.workflow_condition_group is not None:
                    detector.workflow_condition_group.delete()
                raise

        return detector

    def delete(self) -> None:
        # Let Seer know we're deleting a dynamic detector so the data can be deleted there too
        assert self.instance is not None
        detector: Detector = self.instance
        delete_data_in_seer_for_detector(detector)

        super().delete()

    def _mark_query_as_user_updated(self, snuba_query: SnubaQuery) -> None:
        """
        Mark the snuba query as user-updated in the query_snapshot field.
        This is used to skip automatic migrations for queries that users have already modified.
        Only marks queries that already have a snapshot (i.e., were previously migrated).
        """
        snuba_query.refresh_from_db()
        if snuba_query.query_snapshot is None:
            return
        snuba_query.query_snapshot["user_updated"] = True
        snuba_query.save()
