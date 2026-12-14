from collections import defaultdict
from collections.abc import Mapping, MutableMapping, Sequence
from datetime import datetime
from typing import Annotated, Any, TypedDict

from django.db.models import OuterRef, Subquery

from sentry.api.serializers import Serializer, register, serialize
from sentry.api.serializers.models.actor import ActorSerializer, ActorSerializerResponse
from sentry.api.serializers.models.group import (
    SimpleGroupSerializer,
    SimpleGroupSerializerResponse,
)
from sentry.api.serializers.rest_framework.base import convert_dict_key_case, snake_to_camel_case
from sentry.apidocs.descriptions import ApiDescription, ApiSchema
from sentry.apidocs.omissions import sentry_schema_serializer
from sentry.models.group import Group
from sentry.models.options.project_option import ProjectOption
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.service_accounts.identity import creator_user_id
from sentry.types.actor import Actor
from sentry.workflow_engine.endpoints.serializers.data_source_serializer import (
    DataSourceSerializerResponse,
)
from sentry.workflow_engine.endpoints.serializers.response_schemas import detector_config_schema
from sentry.workflow_engine.endpoints.serializers.workflow_serializer import (
    TriggerSerializerResponse,
)
from sentry.workflow_engine.endpoints.utils.workflow_filters import get_excluded_workflow_types
from sentry.workflow_engine.generated_schema_types import DetectorConfigResponse
from sentry.workflow_engine.models import (
    AlertRuleDetector,
    DataConditionGroup,
    DataSourceDetector,
    Detector,
    DetectorGroup,
    DetectorWorkflow,
)
from sentry.workflow_engine.types import DetectorType, WorkflowEngineAPIOperation


class DetectorSerializerResponseOptional(TypedDict, total=False):
    owner: Annotated[
        ActorSerializerResponse | None, ApiDescription("Team or user that owns the monitor")
    ]
    createdBy: Annotated[str | None, ApiDescription("ID of the user who created the monitor")]
    alertRuleId: int | None
    ruleId: int | None
    latestGroup: Annotated[
        SimpleGroupSerializerResponse | None, ApiDescription("Latest issue the monitor created")
    ]
    description: Annotated[str | None, ApiDescription("Description of the monitor")]


@sentry_schema_serializer(
    omit_from_public_schema={
        "alertRuleId": "Legacy identifier retained during the alert-rule to detector migration.",
        "ruleId": "Legacy identifier retained during the alert-rule to detector migration.",
    }
)
class DetectorSerializerResponse(DetectorSerializerResponseOptional):
    id: Annotated[str, ApiDescription("Monitor ID")]
    projectId: Annotated[str | None, ApiDescription("ID of the project the monitor belongs to")]
    name: Annotated[str, ApiDescription("Monitor name")]
    type: Annotated[str, ApiDescription("Type of the monitor, such as metric_issue or error")]
    workflowIds: Annotated[
        list[str] | None, ApiDescription("IDs of the alerts connected to the monitor")
    ]
    dateCreated: Annotated[datetime, ApiDescription("When the monitor was created (ISO 8601)")]
    dateUpdated: Annotated[datetime, ApiDescription("When the monitor was last updated (ISO 8601)")]
    dataSources: Annotated[
        list[DataSourceSerializerResponse] | None,
        ApiDescription("Data sources the monitor evaluates, such as a query subscription"),
    ]
    conditionGroup: Annotated[
        TriggerSerializerResponse | None,
        ApiDescription("Conditions that decide the monitor's status"),
    ]
    config: Annotated[
        DetectorConfigResponse,
        ApiDescription("Configuration of the monitor, which depends on its type"),
        ApiSchema(detector_config_schema),
    ]
    enabled: Annotated[bool, ApiDescription("Whether the monitor is enabled")]


def _get_detector_organization(detector: Detector) -> Organization:
    if detector.project_id is None:
        organization_id = detector.config["organization_id"]
    else:
        organization_id = Project.objects.get_from_cache(id=detector.project_id).organization_id

    return Organization.objects.get_from_cache(id=organization_id)


@register(Detector)
class DetectorSerializer(Serializer[DetectorSerializerResponse]):
    def get_attrs(
        self, item_list: Sequence[Detector], user: Any, **kwargs: Any
    ) -> MutableMapping[Detector, dict[str, Any]]:
        attrs: MutableMapping[Detector, dict[str, Any]] = defaultdict(dict)

        if not item_list:
            return attrs

        organization = _get_detector_organization(item_list[0])

        dsd_list = list(
            DataSourceDetector.objects.filter(detector__in=item_list).select_related("data_source")
        )
        data_sources = {dsd.data_source for dsd in dsd_list}
        serialized_data_sources = {
            ds.id: serialized
            for ds, serialized in zip(data_sources, serialize(data_sources, user=user))
        }
        ds_map = defaultdict(list)
        for dsd in dsd_list:
            ds_map[dsd.detector_id].append(serialized_data_sources[dsd.data_source_id])

        condition_groups = list(
            DataConditionGroup.objects.filter(
                id__in=[
                    d.workflow_condition_group_id
                    for d in item_list
                    if d.workflow_condition_group_id
                ]
            )
        )
        condition_group_map = {
            str(group.id): serialized
            for group, serialized in zip(condition_groups, serialize(condition_groups, user=user))
        }

        workflows_map = defaultdict(list)

        # Ensure the workflow_ids belonging to workflow types without LIST permissions
        # are omitted from the response
        excluded_workflow_types = get_excluded_workflow_types(
            WorkflowEngineAPIOperation.LIST, organization, actor=user
        )

        detector_workflows = (
            DetectorWorkflow.objects.filter(detector__in=item_list)
            .exclude(workflow__type__in=excluded_workflow_types)
            .values_list("detector_id", "workflow_id")
        )

        for detector_id, workflow_id in detector_workflows:
            workflows_map[detector_id].append(str(workflow_id))

        # Fetch alert rule mappings
        # TODO: Remove alert rule mappings as they're deprecated
        alert_rule_mappings = list(AlertRuleDetector.objects.filter(detector__in=item_list))
        alert_rule_map = {
            mapping.detector_id: {
                "alert_rule_id": mapping.alert_rule_id,
                "rule_id": mapping.rule_id,
            }
            for mapping in alert_rule_mappings
        }

        # LIMIT 1 subquery, not DISTINCT ON: Postgres lacks skip scan, so
        # DISTINCT ON reads all rows per detector before deduplicating.
        # LIMIT 1 stops after one index probe per detector.
        # Impact is _dramatic_ for high cardinality DetectorGroups like error Detectors.
        latest_group_subquery = (
            DetectorGroup.objects.filter(detector_id=OuterRef("pk"))
            .order_by("-date_added")
            .values("group_id")[:1]
        )
        latest_group_ids_by_detector_id = {
            d.id: d.latest_group_id
            for d in Detector.objects.filter(id__in=[item.id for item in item_list]).annotate(
                latest_group_id=Subquery(latest_group_subquery)
            )
            if d.latest_group_id is not None
        }
        project_ids = {item.project_id for item in item_list}
        latest_groups = list(
            Group.objects.filter(
                id__in=latest_group_ids_by_detector_id.values(),
                project_id__in=project_ids,
            ).select_related("project")
        )
        serialized_latest_groups = {
            group.id: serialized
            for group, serialized in zip(
                latest_groups,
                serialize(latest_groups, user=user, serializer=SimpleGroupSerializer()),
            )
        }
        latest_groups_map = {
            detector_id: serialized_latest_groups.get(group_id)
            for detector_id, group_id in latest_group_ids_by_detector_id.items()
        }

        filtered_item_list = [item for item in item_list if item.type == DetectorType.ERROR]
        error_detector_project_ids = [item.project_id for item in filtered_item_list]

        project_options_list = list(
            ProjectOption.objects.filter(
                key__in=Detector.error_detector_project_options.values(),
                project__in=error_detector_project_ids,
            )
        )

        configs: dict[int, dict[str, Any]] = defaultdict(
            dict
        )  # make the config for Error Detectors
        for option in project_options_list:
            configs[option.project_id][option.key] = option.value

        # Serialize owners
        owners = [item.owner for item in item_list if item.owner]
        owners_serialized = serialize(
            Actor.resolve_many(owners, filter_none=False), user, ActorSerializer()
        )
        owner_lookup = {owner: serialized for owner, serialized in zip(owners, owners_serialized)}

        for item in item_list:
            attrs[item]["data_sources"] = ds_map.get(item.id)
            attrs[item]["condition_group"] = condition_group_map.get(
                str(item.workflow_condition_group_id)
            )
            attrs[item]["workflow_ids"] = workflows_map[item.id]
            attrs[item]["alert_rule_mapping"] = alert_rule_map.get(
                item.id,
                {
                    "alert_rule_id": None,
                    "rule_id": None,
                },
            )
            attrs[item]["latest_group"] = latest_groups_map.get(item.id)
            if item.type == DetectorType.ERROR and item.project_id in configs:
                attrs[item]["config"] = configs[item.project_id]
            else:
                attrs[item]["config"] = item.config
            attrs[item]["owner"] = item.owner and owner_lookup.get(item.owner) or None

        return attrs

    def serialize(
        self, obj: Detector, attrs: Mapping[str, Any], user: Any, **kwargs: Any
    ) -> DetectorSerializerResponse:
        alert_rule_mapping = attrs.get("alert_rule_mapping", {})
        return {
            "id": str(obj.id),
            "projectId": str(obj.project_id) if obj.project_id is not None else None,
            "name": obj.name,
            "description": obj.description,
            "type": obj.type,
            "workflowIds": attrs.get("workflow_ids"),
            "owner": attrs.get("owner"),
            "createdBy": creator_user_id(obj.created_by_id, obj.created_by_service_account_id),
            "dateCreated": obj.date_added,
            "dateUpdated": obj.date_updated,
            "dataSources": attrs.get("data_sources"),
            "conditionGroup": attrs.get("condition_group"),
            "config": convert_dict_key_case(attrs.get("config", {}), snake_to_camel_case),
            "enabled": obj.enabled,
            "alertRuleId": alert_rule_mapping.get("alert_rule_id"),
            "ruleId": alert_rule_mapping.get("rule_id"),
            "latestGroup": attrs.get("latest_group"),
        }
