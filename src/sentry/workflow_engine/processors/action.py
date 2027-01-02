from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import NamedTuple

from django.db import IntegrityError, connections, router, transaction
from django.db.models import F
from django.utils import timezone

from sentry import features
from sentry.constants import ObjectStatus
from sentry.exceptions import NotRegistered
from sentry.integrations.base import IntegrationFeatures
from sentry.integrations.manager import default_manager as integrations_manager
from sentry.integrations.services.integration import RpcIntegration, integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.group import Group
from sentry.models.organization import Organization
from sentry.utils import metrics
from sentry.workflow_engine.handlers.action_validators import require_project_scoped_detector
from sentry.workflow_engine.models import (
    Action,
    DataCondition,
    DataConditionGroup,
    DataConditionGroupAction,
    Detector,
    WorkflowActionGroupStatus,
    WorkflowFireHistory,
)
from sentry.workflow_engine.processors.workflow_fire_history import create_workflow_fire_histories
from sentry.workflow_engine.registry import action_handler_registry
from sentry.workflow_engine.tasks.actions import build_trigger_action_task_params, trigger_action
from sentry.workflow_engine.types import (
    ActionId,
    UnsupportedActionEvent,
    WorkflowEventData,
    WorkflowId,
)
from sentry.workflow_engine.utils import log_context, scopedstats

logger = log_context.get_logger(__name__)

EnqueuedAction = tuple[DataConditionGroup, list[DataCondition]]
DroppedStatuses = list[tuple[int, int]]  # (workflow_id, action_id)


class TriggeredActions(NamedTuple):
    actions: list[Action]
    action_to_workflow_id: dict[ActionId, WorkflowId]
    histories: list[WorkflowFireHistory]


class StatusUpdateResult(NamedTuple):
    updated: int
    created: int
    not_created: DroppedStatuses


def get_workflow_action_group_statuses(
    action_to_workflows_ids: dict[ActionId, set[WorkflowId]],
    group: Group,
    workflow_ids: set[WorkflowId],
) -> dict[ActionId, list[WorkflowActionGroupStatus]]:
    """
    Returns a mapping of action IDs to their corresponding WorkflowActionGroupStatus objects
    given the provided action_to_workflows_ids and group.
    """

    all_statuses = WorkflowActionGroupStatus.objects.filter(
        group=group, action_id__in=action_to_workflows_ids.keys(), workflow_id__in=workflow_ids
    )

    actions_with_statuses: dict[ActionId, list[WorkflowActionGroupStatus]] = defaultdict(list)

    for status in all_statuses:
        workflow_id = status.workflow_id
        action_id = status.action_id
        if workflow_id not in action_to_workflows_ids[action_id]:
            # if the (workflow, action) combination shouldn't be processed, skip it
            # more difficult to query than to iterate
            continue

        actions_with_statuses[action_id].append(status)

    return actions_with_statuses


def process_workflow_action_group_statuses(
    action_to_workflows_ids: dict[ActionId, set[WorkflowId]],
    action_to_statuses: dict[ActionId, list[WorkflowActionGroupStatus]],
    workflow_frequencies: dict[WorkflowId, timedelta],
    group: Group,
    now: datetime,
) -> tuple[dict[ActionId, set[WorkflowId]], set[int], list[WorkflowActionGroupStatus]]:
    """
    Determine which workflow actions should be fired based on their statuses.
    Prepare the statuses to update and create.
    """

    updated_action_to_workflows_ids: dict[ActionId, set[WorkflowId]] = defaultdict(set)
    statuses_to_update: set[int] = set()

    for action_id, statuses in action_to_statuses.items():
        for status in statuses:
            if (now - status.date_updated) > workflow_frequencies[status.workflow_id]:
                # we should fire the workflow for this action
                updated_action_to_workflows_ids[action_id].add(status.workflow_id)
                statuses_to_update.add(status.id)

    missing_statuses: list[WorkflowActionGroupStatus] = []
    for action_id, expected_workflows in action_to_workflows_ids.items():
        wags = action_to_statuses.get(action_id, [])
        actual_workflows = {status.workflow_id for status in wags}
        missing_workflows = expected_workflows - actual_workflows

        for workflow_id in missing_workflows:
            # create a new status for the missing workflow
            missing_statuses.append(
                WorkflowActionGroupStatus(
                    workflow_id=workflow_id, action_id=action_id, group=group, date_updated=now
                )
            )
            updated_action_to_workflows_ids[action_id].add(workflow_id)

    return updated_action_to_workflows_ids, statuses_to_update, missing_statuses


def _bulk_insert_workflow_action_group_statuses(
    missing_statuses: list[WorkflowActionGroupStatus],
    now: datetime,
    *,
    exists_checks: bool,
) -> set[tuple[int, int]]:
    """Execute a batch INSERT and return the set of (workflow_id, action_id) rows created.

    When exists_checks=True the INSERT filters out rows whose FK targets have been
    deleted, avoiding IntegrityErrors at the cost of 3 correlated EXISTS subqueries
    per row.  Use exists_checks=False for the fast path and only retry with
    exists_checks=True after an IntegrityError.
    """
    # XXX: the query does not currently include batch size limit like bulk_create does
    values_placeholders: list[str] = []
    values_data: list[int | datetime] = []
    for s in missing_statuses:
        values_placeholders.append("(%s, %s, %s, %s, %s)")
        values_data.extend([s.workflow_id, s.action_id, s.group_id, now, now])

    values_clause = ", ".join(values_placeholders)

    if exists_checks:
        source = f"""
            SELECT v.workflow_id, v.action_id, v.group_id, v.date_added, v.date_updated
            FROM (VALUES {values_clause})
                AS v(workflow_id, action_id, group_id, date_added, date_updated)
            WHERE EXISTS (SELECT 1 FROM workflow_engine_workflow w WHERE w.id = v.workflow_id)
              AND EXISTS (SELECT 1 FROM workflow_engine_action a WHERE a.id = v.action_id)
              AND EXISTS (SELECT 1 FROM sentry_groupedmessage g WHERE g.id = v.group_id)
        """
    else:
        source = f"VALUES {values_clause}"

    sql = f"""
        INSERT INTO workflow_engine_workflowactiongroupstatus
        (workflow_id, action_id, group_id, date_added, date_updated)
        {source}
        ON CONFLICT (workflow_id, action_id, group_id) DO NOTHING
        RETURNING workflow_id, action_id
    """

    with connections[router.db_for_write(WorkflowActionGroupStatus)].cursor() as cursor:
        cursor.execute(sql, values_data)
        return set(cursor.fetchall())


def update_workflow_action_group_statuses(
    now: datetime, statuses_to_update: set[int], missing_statuses: list[WorkflowActionGroupStatus]
) -> StatusUpdateResult:
    updated_count = WorkflowActionGroupStatus.objects.filter(
        id__in=statuses_to_update, date_updated__lt=now
    ).update(date_updated=now)

    if not missing_statuses:
        return StatusUpdateResult(updated=updated_count, created=0, not_created=[])

    try:
        with transaction.atomic(router.db_for_write(WorkflowActionGroupStatus)):
            created_rows = _bulk_insert_workflow_action_group_statuses(
                missing_statuses, now, exists_checks=False
            )
    except IntegrityError:
        # A referenced workflow/action/group was deleted between our read and this
        # insert.  Retry with EXISTS checks to silently skip the orphaned rows.
        created_rows = _bulk_insert_workflow_action_group_statuses(
            missing_statuses, now, exists_checks=True
        )

    # Rows not returned were either unique conflicts or FK-missing (dropped)
    dropped_statuses: DroppedStatuses = [
        (s.workflow_id, s.action_id)
        for s in missing_statuses
        if (s.workflow_id, s.action_id) not in created_rows
    ]

    # Log action_ids for debugging
    attempted_action_ids = {s.action_id for s in missing_statuses}
    created_action_ids = {action_id for _, action_id in created_rows}
    logger.debug(
        "workflow_action_group_status.creation",
        extra={
            "attempted_action_ids": list(attempted_action_ids),
            "created_action_ids": list(created_action_ids),
        },
    )

    return StatusUpdateResult(
        updated=updated_count,
        created=len(created_rows),
        not_created=dropped_statuses,
    )


def _action_supports_event(
    action_type: str, event_data: WorkflowEventData, activity_detector: Detector | None = None
) -> bool:
    handler = action_handler_registry.get(Action.Type(action_type))
    # Check the handler's detector requirement before frequency and fire history are written.
    if (
        activity_detector is not None
        and activity_detector.project_id is None
        and require_project_scoped_detector in handler.invocation_validators
    ):
        return False
    try:
        handler.validate_event_data(event_data)
    except UnsupportedActionEvent:
        metrics.incr("workflow_engine.action.unsupported_event", tags={"action_type": action_type})
        return False
    return True


def get_unique_active_actions(
    actions: Iterable[Action],
    event_data: WorkflowEventData,
) -> list[Action]:
    """Return one active, supported action per handler deduplication key."""
    actions_by_key: dict[str, Action] = {}

    dropped = defaultdict[str, set[int]](set)

    # Validate organization ownership even if no action can handle the event.
    event_data.get_organization()
    for action in actions:
        if action.status != ObjectStatus.ACTIVE or not _action_supports_event(
            action.type, event_data
        ):
            continue
        dedup_key = action.get_dedup_key()
        previous_action = actions_by_key.get(dedup_key)
        if previous_action is not None:
            dropped[dedup_key].add(previous_action.id)
        actions_by_key[dedup_key] = action

    group = event_data.group
    for dedup_key, action_ids in dropped.items():
        group_type = group.issue_type.slug if group is not None else "none"
        logger.info(
            "workflow_engine.action.dedup.dropped",
            extra={
                "dedup_key": dedup_key,
                "dropped_action_ids": sorted(action_ids),
                "replacement_action_id": actions_by_key[dedup_key].id,
                "group_id": group.id if group is not None else None,
                "group_type": group_type,
            },
        )
        metrics.incr(
            "workflow_engine.action.dedup.dropped", len(action_ids), tags={"group_type": group_type}
        )

    return list(actions_by_key.values())


@scopedstats.timer()
def fire_actions(
    actions: Iterable[Action],
    event_data: WorkflowEventData,
    workflow_uuid_map: dict[WorkflowId, str],
    action_to_workflow_id: dict[ActionId, WorkflowId],
    *,
    activity_detector_id: int | None = None,
) -> None:
    """Dispatch the eligible actions returned by get_eligible_actions."""
    deduped_actions = get_unique_active_actions(actions, event_data)

    for action in deduped_actions:
        workflow_id = action_to_workflow_id[action.id]
        task_params = build_trigger_action_task_params(
            action, event_data, workflow_uuid_map, workflow_id=workflow_id
        )
        if activity_detector_id is not None:
            task_params["detector_id"] = activity_detector_id
        trigger_action.apply_async(kwargs=task_params, headers={"sentry-propagate-traces": False})


def _filter_by_group_frequency(
    action_to_workflows_ids: dict[ActionId, set[WorkflowId]],
    workflow_frequencies: dict[WorkflowId, timedelta],
    group: Group,
) -> dict[ActionId, set[WorkflowId]]:
    action_to_statuses = get_workflow_action_group_statuses(
        action_to_workflows_ids=action_to_workflows_ids,
        group=group,
        workflow_ids=set(workflow_frequencies),
    )
    now = timezone.now()
    action_to_workflows_ids, statuses_to_update, missing_statuses = (
        process_workflow_action_group_statuses(
            action_to_workflows_ids=action_to_workflows_ids,
            action_to_statuses=action_to_statuses,
            workflow_frequencies=workflow_frequencies,
            group=group,
            now=now,
        )
    )
    update_result = update_workflow_action_group_statuses(now, statuses_to_update, missing_statuses)

    # if statuses were not created for some reason, we should not fire for them
    for workflow_id, action_id in update_result.not_created:
        action_to_workflows_ids[action_id].remove(workflow_id)
        if not action_to_workflows_ids[action_id]:
            action_to_workflows_ids.pop(action_id)

    return action_to_workflows_ids


def _get_eligible_action_workflows(
    filtered_action_groups: set[DataConditionGroup],
    event_data: WorkflowEventData,
    *,
    activity_detector: Detector | None = None,
) -> dict[Action, set[WorkflowId]]:
    """Return eligible workflow IDs per action, applying per-group frequency where configured."""
    organization = event_data.get_organization()
    if not filtered_action_groups:
        return {}

    associations = (
        DataConditionGroupAction.objects.filter(
            condition_group__in=filtered_action_groups,
            condition_group__workflowdataconditiongroup__workflow__organization_id=organization.id,
        )
        # select_related bypasses the deletion filter on Action.objects.
        .exclude(
            action__status__in=(ObjectStatus.PENDING_DELETION, ObjectStatus.DELETION_IN_PROGRESS)
        )
        .select_related("action")
        .annotate(
            workflow_id=F("condition_group__workflowdataconditiongroup__workflow_id"),
            workflow_config=F("condition_group__workflowdataconditiongroup__workflow__config"),
        )
    )
    supported_by_action_id: dict[ActionId, bool] = {}
    eligible_actions: dict[Action, set[WorkflowId]] = defaultdict(set)
    actions_by_id: dict[ActionId, Action] = {}
    actions_with_frequency: dict[ActionId, set[WorkflowId]] = defaultdict(set)
    workflow_frequencies: dict[WorkflowId, timedelta] = {}
    group = event_data.group
    for association in associations:
        action = association.action
        action_id = action.id
        # Inactive actions count towards frequency and history, but may have retired handler types.
        if action.status == ObjectStatus.ACTIVE:
            if action_id not in supported_by_action_id:
                supported_by_action_id[action_id] = _action_supports_event(
                    action.type, event_data, activity_detector
                )
            if not supported_by_action_id[action_id]:
                continue
        workflow_id = association.workflow_id
        frequency = association.workflow_config.get("frequency") or 0
        if group is None or frequency == 0:
            eligible_actions[action].add(workflow_id)
        else:
            actions_by_id[action_id] = action
            actions_with_frequency[action_id].add(workflow_id)
            workflow_frequencies[workflow_id] = timedelta(minutes=frequency)

    if group is not None and actions_with_frequency:
        for action_id, workflow_ids in _filter_by_group_frequency(
            actions_with_frequency, workflow_frequencies, group
        ).items():
            eligible_actions[actions_by_id[action_id]].update(workflow_ids)

    return dict(eligible_actions)


def get_eligible_actions(
    filtered_action_groups: set[DataConditionGroup],
    event_data: WorkflowEventData,
    *,
    activity_detector: Detector | None = None,
) -> tuple[list[Action], dict[ActionId, WorkflowId], set[WorkflowId]]:
    """Return eligible actions, their dispatch attribution, and all workflows due for history."""
    workflows_by_action = _get_eligible_action_workflows(
        filtered_action_groups, event_data, activity_detector=activity_detector
    )
    action_to_workflow_id: dict[ActionId, WorkflowId] = {}
    eligible_workflow_ids: set[WorkflowId] = set()
    for action, workflow_ids in workflows_by_action.items():
        # Attribute a shared action to the lowest eligible workflow ID for dispatch.
        action_to_workflow_id[action.id] = min(workflow_ids)
        eligible_workflow_ids.update(workflow_ids)

    return list(workflows_by_action), action_to_workflow_id, eligible_workflow_ids


def trigger_actions(
    action_groups: set[DataConditionGroup],
    event_data: WorkflowEventData,
    *,
    is_delayed: bool,
    start_timestamp: datetime | None,
    activity_detector: Detector | None = None,
) -> TriggeredActions:
    """Record eligible workflows before dispatching their actions."""
    actions, action_to_workflow_id, eligible_workflow_ids = get_eligible_actions(
        action_groups, event_data, activity_detector=activity_detector
    )
    if not actions:
        return TriggeredActions([], {}, [])

    histories = create_workflow_fire_histories(
        eligible_workflow_ids, event_data, is_delayed=is_delayed, start_timestamp=start_timestamp
    )
    workflow_uuid_map = {
        history.workflow_id: str(history.notification_uuid) for history in histories
    }
    fire_actions(
        actions,
        event_data,
        workflow_uuid_map=workflow_uuid_map,
        action_to_workflow_id=action_to_workflow_id,
        activity_detector_id=activity_detector.id if activity_detector is not None else None,
    )
    return TriggeredActions(actions, action_to_workflow_id, histories)


def get_available_action_integrations_for_org(organization: Organization) -> list[RpcIntegration]:
    providers = [
        handler.provider_slug
        for handler in action_handler_registry.registrations.values()
        if hasattr(handler, "provider_slug")
    ]
    return integration_service.get_integrations(
        status=ObjectStatus.ACTIVE,
        org_integration_status=ObjectStatus.ACTIVE,
        organization_id=organization.id,
        providers=providers,
    )


def get_integration_services(organization_id: int) -> dict[int, list[tuple[int, str]]]:
    """
    Get all Pagerduty services and Opsgenie teams for an organization's integrations.
    """

    org_ints = integration_service.get_organization_integrations(
        organization_id=organization_id,
        providers=[IntegrationProviderSlug.PAGERDUTY, IntegrationProviderSlug.OPSGENIE],
    )

    services: dict[int, list[tuple[int, str]]] = defaultdict(list)

    for org_int in org_ints:
        pagerduty_services = org_int.config.get("pagerduty_services")
        if pagerduty_services:
            services[org_int.integration_id].extend(
                (s["id"], s["service_name"]) for s in pagerduty_services
            )
        opsgenie_teams = org_int.config.get("team_table")
        if opsgenie_teams:
            services[org_int.integration_id].extend(
                (team["id"], team["team"]) for team in opsgenie_teams
            )

    return services


def _get_integration_features(action_type: Action.Type) -> frozenset[IntegrationFeatures]:
    """
    Get the IntegrationFeatures for an integration-based action type.
    """
    assert action_type.is_integration()
    integration_key = action_type.value  # action types should be match integration keys.
    try:
        integration = integrations_manager.get(integration_key)
    except NotRegistered:
        raise ValueError(f"No integration found for action type: {action_type}")
    return integration.features


# The features that are relevant to Action behaviors;
# if the organization doesn't have access to all of the features an integration
# requires that are in this list, the action should not be permitted.
_ACTION_RELEVANT_INTEGRATION_FEATURES = {
    IntegrationFeatures.ISSUE_BASIC,
    IntegrationFeatures.ISSUE_SYNC,
    IntegrationFeatures.TICKET_RULES,
    IntegrationFeatures.ALERT_RULE,
    IntegrationFeatures.ENTERPRISE_ALERT_RULE,
    IntegrationFeatures.ENTERPRISE_INCIDENT_MANAGEMENT,
    IntegrationFeatures.INCIDENT_MANAGEMENT,
}


def is_action_permitted(action_type: Action.Type, organization: Organization) -> bool:
    """
    Check if an action type is permitted for an organization.
    """
    handler = action_handler_registry.get(action_type)
    feature_names = [gate.name for gate in handler.required_features]
    if action_type.is_integration():
        integration_features = _get_integration_features(action_type)
        required_org_features = integration_features.intersection(
            _ACTION_RELEVANT_INTEGRATION_FEATURES
        )
        feature_names.extend(
            f"organizations:integrations-{integration_feature}"
            for integration_feature in required_org_features
        )
    return all(features.has(feature_name, organization) for feature_name in feature_names)
