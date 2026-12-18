# Workflow Engine Data Model

This document describes the persistent graph used by the Workflow Engine. It focuses
on relationships, ownership, and invariants rather than repeating every Django field.
For runtime control flow, see [Execution](execution.md).

## Conceptual Graph

```mermaid
erDiagram
    ORGANIZATION ||--o{ DATA_SOURCE : owns
    PROJECT |o--o{ DETECTOR : owns
    DATA_SOURCE ||--o{ DATA_SOURCE_DETECTOR : maps
    DETECTOR ||--o{ DATA_SOURCE_DETECTOR : evaluates

    DETECTOR ||--o| DETECTOR_TRIGGER_GROUP : owns
    DETECTOR_TRIGGER_GROUP ||--o{ DETECTOR_CONDITION : contains

    DETECTOR ||--o{ DETECTOR_WORKFLOW : connects
    WORKFLOW ||--o{ DETECTOR_WORKFLOW : connects
    ORGANIZATION ||--o{ WORKFLOW : owns

    WORKFLOW ||--o| WHEN_GROUP : owns
    WHEN_GROUP ||--o{ WHEN_CONDITION : contains
    WORKFLOW ||--o{ WORKFLOW_DATA_CONDITION_GROUP : has
    IF_GROUP ||--o| WORKFLOW_DATA_CONDITION_GROUP : connects
    IF_GROUP ||--o{ IF_CONDITION : contains
    IF_GROUP ||--o{ DATA_CONDITION_GROUP_ACTION : gates
    ACTION ||--o{ DATA_CONDITION_GROUP_ACTION : executes

    DETECTOR ||--o{ DETECTOR_STATE : tracks
    DETECTOR ||--o{ DETECTOR_GROUP : creates
    GROUP ||--o| DETECTOR_GROUP : associates

    WORKFLOW ||--o{ WORKFLOW_ACTION_GROUP_STATUS : throttles
    ACTION ||--o{ WORKFLOW_ACTION_GROUP_STATUS : throttles
    GROUP ||--o{ WORKFLOW_ACTION_GROUP_STATUS : throttles

    WORKFLOW ||--o{ WORKFLOW_FIRE_HISTORY : records
    GROUP ||--o{ WORKFLOW_FIRE_HISTORY : records
    DETECTOR |o--o{ WORKFLOW_FIRE_HISTORY : attributes
```

The diagram is conceptual. Some relationships use join models rather than direct
foreign keys, and compatibility models are omitted from the main graph. The abbreviated
names are condition roles, not model names: `WHEN_GROUP`/`WHEN_CONDITION` correspond to
the `DataConditionGroup`/`DataCondition` on `Workflow.when_condition_group`;
`IF_GROUP`/`IF_CONDITION` to those on `WorkflowDataConditionGroup.condition_group`;
`DETECTOR_TRIGGER_GROUP` to `Detector.workflow_condition_group`.

## Detection Graph

### `DataSource`

[`DataSource`](../models/data_source.py) belongs to an organization and generically
references a product model that emits detector input. The pair `(type, source_id)` is
globally unique; the organization is not part of that database constraint.

`type` selects a registered
[`DataSourceTypeHandler`](../types.py). The handler provides behavior that cannot be
expressed by the generic reference alone:

- Bulk-loading the referenced product objects
- Deletion relationships
- Organization quota calculation
- Relocation model naming

`source_id` is text because source models do not share a primary-key type. Callers must
use the registered handler instead of assuming which model it references.

Known examples include Snuba query subscriptions, uptime subscriptions, and cron
monitors. Adding a source type requires both registration and startup import coverage.

### `DataSourceDetector`

[`DataSourceDetector`](../models/data_source_detector.py) is the many-to-many mapping
between sources and detectors. `(data_source, detector)` is unique.

One source can feed multiple detectors. One detector can also be connected to source
records according to the owning product's model. Detector lookup by source is cached,
so mutations must preserve the receiver-driven invalidation path.

### `Detector`

[`Detector`](../models/detector.py) is the configured unit of detection. Important
relationships and fields are:

| Field or relationship      | Meaning                                                                                    |
| -------------------------- | ------------------------------------------------------------------------------------------ |
| `project`                  | Owning project for normal detectors; nullable for organization-wide issue-stream detectors |
| `type`                     | Stored `DetectorType` value selecting registered detector settings                         |
| `workflow_condition_group` | Trigger conditions that map input to priority levels                                       |
| `config`                   | Detector-type-specific settings validated against `DetectorSettings.config_schema`         |
| `enabled`                  | User-controlled active/snoozed state                                                       |
| `status`                   | Lifecycle state, including pending deletion and plan-level disabling                       |

[`DetectorType`](../types.py) defines the valid detector implementation identities. A
[`DetectorSettings`](../types.py) subclass is registered in
[`detector_settings_registry`](../registry.py) using an enum member and can define:

- Runtime handler
- API validator
- Configuration JSON schema
- Query filter for detector visibility
- API operation availability
- Type discovery visibility

`Detector.settings` reads directly from this registry. Its handler, schema, and query
filters do not require a matching [`GroupType`](../../issues/grouptype.py). A group type
classifies the output issue; handlers select it through `DetectorOccurrence.type`.

The model field is a `CharField`, and database reads return strings. Settings lookup
validates enum membership and registration; normal model saves call that lookup before
validating configuration. Unknown stored types can still be loaded for inspection, but
accessing their settings or saving them raises and logs an error for existing detectors.
`config_schema=None` skips configuration validation for pipelines that
validate their own configuration. It does not skip type validation.

`api_availability[WorkflowEngineAPIOperation.DISCOVER]` controls type discovery and suggested
validation choices. It defaults to `True`; set it to `False` for internal types or use
a `FeatureGate` for a rollout. Discovery also requires a handler and `GET` availability;
suggested choices require a validator. `DISCOVER` does not restrict access to detector
rows or explicit creation requests. Row operations have their own availability gates.

Default provisioning gets detector names from `DEFAULT_DETECTOR_NAMES`. API validation
and discovery use detector settings; history lookup uses those settings and the
associated issues. `Detector.group_type` and `GroupType.detector_settings` assume
matching slugs; use the detector registry when implementing detector behavior.

`Detector` does not enforce a database uniqueness constraint for project and type.
Default detector creation uses short distributed locks and idempotent lookups instead.

### Detector trigger conditions

The detector's `workflow_condition_group` points to a
[`DataConditionGroup`](../models/data_condition_group.py). The relation is nullable and
unique independently of the Workflow condition relations.

The field name is historical: this group belongs to detector evaluation even though it
is named `workflow_condition_group`.

## Conditions

### `DataCondition`

[`DataCondition`](../models/data_condition.py) contains:

| Field              | Meaning                            |
| ------------------ | ---------------------------------- |
| `type`             | Stored condition type              |
| `comparison`       | JSON comparison/configuration      |
| `condition_result` | JSON result configured for a match |
| `condition_group`  | Required parent group              |

### `DataConditionGroup`

[`DataConditionGroup`](../models/data_condition_group.py) owns an organization and a
stored logic type. Groups have three intended roles:

- Detector trigger group
- Workflow WHEN group
- Workflow IF/action-filter group

Role exclusivity is not enforced across these relations, and generic validators do not
enforce handler placement. Creation code must keep the roles separate by convention.
See [Conditions](conditions.md) for the canonical evaluation, validation, and placement
contracts.

## Workflow Graph

### `DetectorWorkflow`

[`DetectorWorkflow`](../models/detector_workflow.py) connects detectors to workflows.
The connection determines which workflows are candidates for an issue event associated
with that detector.

An issue event can select more than one detector for lookup:

- Its specific detector, when known
- The project's issue-stream detector
- An optional organization-wide all-projects issue-stream detector

This allows workflows to target a product-specific detector or the broader issue stream.

### `Workflow`

[`Workflow`](../models/workflow.py) is organization-scoped. Important fields are:

| Field or relationship  | Meaning                                                                                   |
| ---------------------- | ----------------------------------------------------------------------------------------- |
| `type`                 | Stored `WorkflowType` value saying what the workflow is for; `alert` unless set otherwise |
| `when_condition_group` | Optional trigger group evaluated before action filters                                    |
| `environment`          | `NULL` for all environments or one specific environment                                   |
| `config.frequency`     | Repeat suppression interval in minutes                                                    |
| `config.default_key`   | The server sets `inbox_default` to identify the managed Inbox workflow across renames     |
| `enabled`              | Whether the workflow is eligible to run                                                   |

#### Workflow types

`Workflow.type` says what a
workflow is for. [`WorkflowType`](../types.py) defines the valid types:

Each member has a [`WorkflowSettings`](../types.py) subclass registered in
[`workflow_settings_registry`](../registry.py). The registrations live in
[`workflow_settings.py`](../workflow_settings.py) and use the enum member, and a test
fails if a member has none. The settings define:

- `api_availability`: which API operations are open for the type
- `config_schema`: the JSON schema used by the API validator and the `pre_save` receiver
- `creation_limit`: how many workflows of the type one organization can create through
  the API

`api_availability` comes from `BaseWorkflowEngineSettings`, which `DetectorSettings` also
extends, so the gates follow the rules in
[Register detector settings](adding-detectors.md#register-detector-settings).

The Workflow APIs read the gates through
[`get_excluded_workflow_types`](../endpoints/utils/workflow_filters.py) and exclude closed
types from their querysets, so a closed type looks the same as a workflow that does not
exist:

| Request                                                | Operation checked  | What a closed type does                                                                                         |
| ------------------------------------------------------ | ------------------ | --------------------------------------------------------------------------------------------------------------- |
| `GET /workflows/`                                      | `LIST`             | Left out of the results. Naming it in `?type=` returns 400.                                                     |
| `POST /workflows/`                                     | `POST`             | Rejected with a 400 on the `type` field.                                                                        |
| Bulk `PUT` and `DELETE /workflows/`                    | `PUT` or `DELETE`  | Skipped. An ID of that type is handled like an ID the caller cannot see.                                        |
| `/workflows/{id}/`, plus its stats, history, and scope | The request method | Returns 404.                                                                                                    |
| `workflowIds` on a detector                            | `LIST`             | Left out of the response. Connecting one returns 400, and an update leaves an existing connection where it was. |

The gates only cover these APIs. They do not decide which workflows are evaluated, and
code that reads or writes `Workflow` rows directly is not checked.

`creation_limit` is an `int`, `NoWorkflowCreationLimit()`, or a function that takes the
organization and returns either one. It defaults to 100.

### `WorkflowDataConditionGroup`

[`WorkflowDataConditionGroup`](../models/workflow_data_condition_group.py) connects one
workflow to one IF/action-filter condition group. A condition group can belong to only
one workflow through this relationship.

### `DataConditionGroupAction` and `Action`

[`DataConditionGroupAction`](../models/data_condition_group_action.py) connects actions
to IF groups. [`Action`](../models/action.py) stores the action type and its handler-
specific configuration and data.

The action type selects a handler from
[`action_handler_registry`](../registry.py). Handlers are commonly implemented in the
owning integration or notification package rather than in `workflow_engine`.

An action can be reachable from more than one Workflow. The data model does not define
action execution order.

API serializers load this graph in bulk: `WorkflowSerializer.get_attrs()` prefetches
environments and joins each `WorkflowDataConditionGroup` to its condition group;
`DataConditionGroupSerializer.get_attrs()` joins each `DataConditionGroupAction` to
its action. The latter also serves detector trigger groups. Per-object `serialize()`
methods use the loaded attributes without database queries. Keep these joins within
the cell silo; owner and integration references must not introduce cross-silo joins.

## Runtime State and History

### `DetectorState`

[`DetectorState`](../models/detector_state.py) stores durable detector status for a
detector and optional [`DetectorGroupKey`](../types.py). The group key lets one detector
track independent state for multiple values in a packet, such as separate endpoints.

The unique constraint treats a null group key as an empty value so that a non-grouped
detector has one state row.

Detector state is split across stores:

- PostgreSQL stores the durable priority and triggered status.
- Redis stores dedupe watermarks and priority threshold counters with a TTL.

The split is part of the runtime contract. For `StatefulDetectorHandler`, dedupe values
must be positive integers that increase with source order. The watermark defaults to
zero when absent and expires from Redis after seven days, so duplicate suppression is
not durable beyond that TTL.

### `DetectorGroup`

[`DetectorGroup`](../models/detector_group.py) associates an Issue Platform
[`Group`](../../models/group.py) with the detector that produced or owns it. The detector
foreign key can become null after deletion so existing issue history remains valid.

The association is normally created during Issue Platform ingestion. Compatibility
paths can backfill missing associations. Callers resolving a detector from an issue must
handle deleted or missing detector records.

Open-period history serialization groups activities by `group_open_period_id`, without
loading each activity's parent. Serializer attributes remain keyed by the original
`GroupOpenPeriod` instances from the page. Activities are ordered by creation time and
clipped to 100 per period after fetching and serialization. With a start bound, the
current query includes one globally latest pre-window activity across the page, not
one per period; ID grouping does not change this selection policy.

### `WorkflowActionGroupStatus`

[`WorkflowActionGroupStatus`](../models/workflow_action_group_status.py) records when a
`(workflow, action, group)` tuple last passed repeat-frequency filtering. Only events with
a group and a positive workflow frequency use this table. It is updated
before event-level deduplication and task execution, so it does not prove that an
external action completed.

### `WorkflowFireHistory`

[`WorkflowFireHistory`](../models/workflow_fire_history.py) stores a Workflow, optional issue
group, event ID, notification UUID, and optional detector. It has no action or delivery
outcome field. Each workflow whose conditions and repeat-frequency checks passed for a shared
action receives its own row. Rows are created before inactive-action filtering and event-level
deduplication, so they record pre-dispatch intent rather than a scheduled or successfully
delivered action.

## Compatibility Models

Compatibility association models map legacy issue and metric alert records to Detector,
Workflow, condition, action, and Issue Platform records. They are not part of normal
Detector or Workflow evaluation. See [Legacy alert API compatibility](legacy_backport.md)
for the model list and current mixed read/write behavior.

## Lifecycle and Invalidation

### Creation

Detector model API creation is coordinated by
[`BaseDetectorTypeValidator`](../endpoints/validators/base/detector.py). In one
transaction it creates or connects the detector's condition graph, product-specific
source object, generic data source, source mapping, and workflows.

Default detectors and workflows are created by [`defaults/`](../defaults) from project
and organization signal receivers. These functions must remain idempotent.

Workflows created through the public API go through
[`WorkflowValidator`](../endpoints/validators/base/workflow.py). It accepts an optional
`type` that defaults to `alert`, rejects a type that is closed for `POST`, and enforces
that type's creation limit. Code that calls `Workflow.objects.create` directly skips both
checks, which is how Seer automations create their `seer_investigation` workflow.

### Updates

Updates to detectors, workflows, conditions, source mappings, or action mappings can
invalidate cached processing graphs. Receivers in [`receivers/`](../receivers) generally
schedule invalidation with `transaction.on_commit()` so a cache cannot be repopulated
from uncommitted data.

Bypassing validators or relationship models can skip schema validation, audit logging,
or cache invalidation. Prefer the existing validator and service paths.

The API does not change a workflow's type. `WorkflowValidator` rejects an update whose
`type` differs from the stored one and never writes the field.

### Deletion

Detector API deletion marks the detector pending deletion and schedules a cell deletion
task. Related Issue Platform groups and historical fire records may outlive the detector.
Runtime lookup must therefore tolerate missing records.

Action cleanup for control-silo integration changes goes through the hybrid-cloud
[`ActionService`](../service/action/service.py).

## Scope and Relocation

Workflow Engine models live in the cell silo. Models participate in Sentry's relocation
framework according to their declared scopes. `DataSource` requires special
normalization because its generic `source_id` must be remapped using the registered
source handler's model name.

Do not infer organization ownership only through an arbitrary related ID. API lookups
must be explicitly scoped to the organization and permitted projects.

## Recommended Tests

- [`test_organization_project_detector_index.py`](../../../../tests/sentry/workflow_engine/endpoints/test_organization_project_detector_index.py)
  demonstrates transactional detector graph creation.
- [`test_detectors.py`](../../../../tests/sentry/workflow_engine/defaults/test_detectors.py)
  covers default creation and locking.
- [`test_workflows.py`](../../../../tests/sentry/workflow_engine/defaults/test_workflows.py)
  covers default workflow graphs.
- [`receivers/`](../../../../tests/sentry/workflow_engine/receivers) covers validation and
  cache invalidation.
- [`project_transfer.py`](../processors/project_transfer.py) contains project-transfer
  cloning and reconnection helpers; these currently have no dedicated processor test.
