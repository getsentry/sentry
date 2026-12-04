from datetime import timedelta
from typing import Any

from django.core.exceptions import ValidationError
from parsimonious.exceptions import ParseError
from rest_framework import serializers
from urllib3.exceptions import MaxRetryError, TimeoutError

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
from sentry.incidents.utils.subscription_limits import is_metric_subscription_allowed
from sentry.incidents.utils.types import DATA_SOURCE_SNUBA_QUERY_SUBSCRIPTION
from sentry.relay.config.metric_extraction import on_demand_metrics_feature_flags
from sentry.search.eap.trace_metrics.validator import validate_trace_metrics_aggregate
from sentry.seer.anomaly_detection.delete_rule import delete_data_in_seer_for_detector
from sentry.seer.anomaly_detection.store_data_workflow_engine import (
    send_new_detector_data,
    update_detector_data,
)
from sentry.snuba.dataset import Dataset
from sentry.snuba.metrics.extraction import should_use_on_demand_metrics
from sentry.snuba.models import (
    ExtrapolationMode,
    QuerySubscription,
    SnubaQuery,
    SnubaQueryEventType,
)
from sentry.snuba.snuba_query_validator import SnubaQueryValidator
from sentry.snuba.subscriptions import update_snuba_query
from sentry.tasks.relay import schedule_invalidate_project_config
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


def schedule_update_project_config(detector: Detector) -> None:
    """
    If `should_use_on_demand`, then invalidate the project configs
    """
    enabled_features = on_demand_metrics_feature_flags(detector.linked_project.organization)
    prefilling = "organizations:on-demand-metrics-prefill" in enabled_features
    if "organizations:on-demand-metrics-extraction" not in enabled_features and not prefilling:
        return

    snuba_query = fetch_snuba_query(detector)
    if not snuba_query:
        return

    should_use_on_demand = should_use_on_demand_metrics(
        snuba_query.dataset,
        snuba_query.aggregate,
        snuba_query.query,
        None,
        prefilling,
        prefilling_for_deprecation=False,
    )
    if should_use_on_demand:
        schedule_invalidate_project_config(
            trigger="alerts:create-on-demand-metric", project_id=detector.linked_project.id
        )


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
            # AnomalyDetectionValues dict rather than a scalar. Mixing in a base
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
    data_sources = serializers.ListField(child=SnubaQueryValidator(), required=False)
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

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        attrs = super().validate(attrs)

        if "condition_group" in attrs:
            conditions = attrs.get("condition_group", {}).get("conditions")
            if len(conditions) > 3:
                raise serializers.ValidationError("Too many conditions")

        if "data_sources" in attrs:
            self.validate_eap_rule(attrs)
            self._validate_metric_subscription_allowed(attrs)

        if "config" in attrs:
            self._validate_config(attrs["config"])

        self._validate_detection_type_matches_conditions(attrs)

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

    def _validate_config(self, config: Any) -> None:
        if not isinstance(config, dict):
            raise serializers.ValidationError({"config": ["`config` must be an object."]})

        # Ensure that all percent-type detectors have a lookback (`comparison_delta`) value and that
        # no other detector types do
        detection_type = config.get("detection_type")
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

    def _validate_detection_type_matches_conditions(self, attrs: dict[str, Any]) -> None:
        """
        Dynamic detectors evaluate an anomaly detection condition against a dict payload, and the
        other detection types evaluate comparison conditions against a number, so a mismatch
        fails on every subscription update.
        """
        if "config" not in attrs and "condition_group" not in attrs:
            # Leave unrelated edits alone, so a detector that is already mismatched can still be
            # renamed or disabled.
            return

        if "config" in attrs:
            detection_type = attrs["config"].get("detection_type")
        else:
            assert self.instance is not None, "creates always set `config`, which defaults to {}"
            detection_type = self.instance.config.get("detection_type")
        if detection_type is None:
            # The config schema requires `detection_type` and reports a clearer error.
            return

        if "condition_group" in attrs:
            condition_types = {
                condition["type"] for condition in attrs["condition_group"].get("conditions", [])
            }
        else:
            assert self.instance is not None, "creates require `condition_group`"
            condition_types = {condition.type for condition in self.instance.get_conditions()}

        has_anomaly_detection = Condition.ANOMALY_DETECTION in condition_types
        if detection_type == AlertRuleDetectionType.DYNAMIC and not has_anomaly_detection:
            raise serializers.ValidationError(
                "Detectors with `detectionType` 'dynamic' require an anomaly detection condition."
            )
        if detection_type != AlertRuleDetectionType.DYNAMIC and has_anomaly_detection:
            raise serializers.ValidationError(
                "Anomaly detection conditions require `detectionType` 'dynamic',"
                + f" not '{detection_type}'."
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
            self._clean_config(validated_data["config"])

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

        schedule_update_project_config(instance)
        return instance

    def create(self, validated_data: dict[str, Any]) -> Detector:
        if "config" in validated_data:
            self._clean_config(validated_data["config"])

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

        schedule_update_project_config(detector)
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
