from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Self

from django.db import models
from pydantic import BaseModel, Field, StrictStr, ValidationError, root_validator, validator

from sentry.backup.dependencies import NormalizedModelName, PrimaryKeyMap
from sentry.backup.helpers import ImportFlags
from sentry.backup.scopes import ImportScope, RelocationScope
from sentry.db.models import (
    BoundedPositiveIntegerField,
    FlexibleForeignKey,
    cell_silo_model,
    sane_repr,
)
from sentry.db.models.base import DefaultFieldsModel
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey


class SeerWorkflowStrategy(models.TextChoices):
    AGENTIC_TRIAGE = "agentic_triage"
    DUPLICATE_MONITORS = "duplicate_monitors"
    BREACHED_METRIC_INVESTIGATION = "breached_metric_investigation"
    SCHEDULED_INVESTIGATION = "scheduled_investigation"
    TRIGGERED_INVESTIGATION = "triggered_investigation"


# Strategies with one config per organization, found or created by get_or_create_for_strategy.
# We are hard-cutting over to the newer configurable strategies
SEER_LEGACY_WORKFLOW_STRATEGIES = frozenset(
    {SeerWorkflowStrategy.AGENTIC_TRIAGE, SeerWorkflowStrategy.DUPLICATE_MONITORS}
)

# Strategies with any number of configs per organization. Each config is looked up by its id.
SEER_CONFIGURABLE_WORKFLOW_STRATEGIES = frozenset(
    {
        SeerWorkflowStrategy.BREACHED_METRIC_INVESTIGATION,
        SeerWorkflowStrategy.SCHEDULED_INVESTIGATION,
        SeerWorkflowStrategy.TRIGGERED_INVESTIGATION,
    }
)

# Soft bound on configs per organization. Actual count could go over a bit from concurrent writes.
MAX_WORKFLOW_CONFIGS_PER_ORG = 50


class SeerSkill(StrEnum):
    """A prompt Seer maintains, which an investigation can run instead of a user's prompt."""

    AGENTIC_TRIAGE = "agentic_triage"


class WorkflowSlackDestination(BaseModel):
    integration_id: int
    channel_id: str
    channel_name: str


class _ReportModel(BaseModel):
    class Config:
        extra = "forbid"

    @classmethod
    def validate(cls, value: object) -> Self:
        # Pydantic v1 otherwise accepts arrays of key-value pairs in place of JSON objects.
        if not isinstance(value, (dict, cls)):
            raise TypeError("Expected a report object")
        return super().validate(value)


class _ReportProperty(_ReportModel):
    name: StrictStr = Field(regex=r"^[a-z][a-z0-9_]{0,39}\Z")
    description: StrictStr = Field(min_length=1, max_length=180)

    @validator("description", pre=True)
    def trim_description(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


ReportScalar = Literal["string", "integer", "number", "boolean"]


class AutomationReportColumn(_ReportProperty):
    type: ReportScalar


class AutomationReportField(_ReportProperty):
    type: ReportScalar | Literal["strings", "records"]
    columns: list[AutomationReportColumn] | None = Field(default=None, min_items=1, max_items=6)

    @root_validator(skip_on_failure=True)
    def validate_columns(cls, values: dict[str, Any]) -> dict[str, Any]:
        columns = values["columns"]
        if (values["type"] == "records") != (columns is not None):
            raise ValueError("Only record fields require and accept columns")
        if columns and len({column.name for column in columns}) != len(columns):
            raise ValueError("Column names must be unique within a record")
        return values


class AutomationOutputSchema(_ReportModel):
    fields: list[AutomationReportField] = Field(min_items=1, max_items=6)

    @validator("fields")
    def validate_fields(cls, fields: list[AutomationReportField]) -> list[AutomationReportField]:
        if len({field.name for field in fields}) != len(fields):
            raise ValueError("Field names must be unique")
        if sum(len(field.columns or []) for field in fields) > 12:
            raise ValueError("A report can have at most 12 columns")
        return fields


class AutomationReportSchema(_ReportModel):
    """Keep Seer's keys in both the cache and the workflow input."""

    reportSections: list[StrictStr] = Field(min_items=1, max_items=6)
    outputSchema: AutomationOutputSchema

    @validator("reportSections")
    def validate_sections(cls, headings: list[str]) -> list[str]:
        headings = [heading.strip() for heading in headings]
        if any(not (1 <= len(h) <= 100) or len(h.splitlines()) != 1 for h in headings):
            raise ValueError("Headings must be single lines of 1 to 100 characters")
        if len(set(headings)) != len(headings):
            raise ValueError("Headings must be unique")
        return headings

    @root_validator(skip_on_failure=True)
    def validate_field_count(cls, values: dict[str, Any]) -> dict[str, Any]:
        if len(values["reportSections"]) != len(values["outputSchema"].fields):
            raise ValueError("Each heading must have one output field in the same order")
        return values


class CachedAutomationReport(_ReportModel):
    """The schema generated for one version of an automation's saved prompt."""

    prompt_hash: StrictStr
    report_schema: AutomationReportSchema


class SeerWorkflowConfigExtras(BaseModel):
    slack_destination: WorkflowSlackDestination | None = None
    # The default strategy that seeded this config; unset for user-created configs.
    seeded_default: SeerWorkflowStrategy | None = None
    # The user who most recently updated this config through the API, or "bot" for
    # non-user callers. Unset until the first update.
    updated_by: int | Literal["bot"] | None = None
    # Settings for the automation's trigger and action, in the shapes those classes declare.
    trigger_settings: dict[str, Any] | None = None
    action_settings: dict[str, Any] | None = None
    automation_report: CachedAutomationReport | None = None

    @validator("automation_report", pre=True)
    def read_cached_report(cls, value: object) -> CachedAutomationReport | None:
        if value is None or isinstance(value, CachedAutomationReport):
            return value
        try:
            return CachedAutomationReport.parse_obj(value)
        except ValidationError:
            # A stale cache entry must never prevent editing or running an automation.
            return None


class SeerWorkflowFilters(BaseModel):
    """Which work a workflow picks. Strategies subclass this to add their own filters."""

    # False means only the config's SeerWorkflowConfigProject rows, so a config with no rows
    # covers no projects rather than every project.
    all_projects: bool = False
    # An empty list means all environments.
    environments: list[str] = []


@cell_silo_model
class SeerWorkflowConfig(DefaultFieldsModel):
    """A workflow's saved configuration.

    Repositories are not configured here. Execution uses the resolved projects' existing Seer
    project-repository associations. Read and change it through SeerWorkflow in
    sentry.seer.workflows.workflow.
    """

    __relocation_scope__ = RelocationScope.Organization
    __relocation_dependencies__ = {"sentry.integration"}

    organization = FlexibleForeignKey("sentry.Organization", on_delete=models.CASCADE)
    backing_workflow = models.OneToOneField(
        "workflow_engine.Workflow",
        on_delete=models.SET_NULL,
        null=True,
        related_name="seer_workflow_config",
    )
    service_account_id = HybridCloudForeignKey(
        "service_accounts.ServiceAccount",
        on_delete="SET_NULL",
        null=True,
    )
    strategy = models.CharField(max_length=256, choices=SeerWorkflowStrategy.choices)
    # Deprecated and being removed: automations read and write their enabled state, name and
    # creator on `backing_workflow`.
    enabled = models.BooleanField(default=False)
    # Metadata in the shape of SeerWorkflowConfigExtras.
    extras = models.JSONField(db_default={}, default=dict)
    # Incremented on every saved change, so runs can record which configuration they used.
    version = BoundedPositiveIntegerField(default=1, db_default=1)
    # Which work to pick, in the shape of SeerWorkflowFilters.
    filters = models.JSONField(default=dict, db_default={})
    # Result destinations, notifications and review behavior.
    output_policy = models.JSONField(default=dict, db_default={})

    class Meta:
        app_label = "seer"
        db_table = "seer_workflowconfig"
        constraints = [
            # Scoped to only the legacy workflows that allowed one per org
            models.UniqueConstraint(
                fields=["organization", "strategy"],
                condition=models.Q(
                    strategy__in=sorted(s.value for s in SEER_LEGACY_WORKFLOW_STRATEGIES)
                ),
                name="seer_workflowconfig_legacy_org_strategy_uniq",
            ),
        ]

    __repr__ = sane_repr("organization_id", "strategy", "enabled")

    def normalize_before_relocation_import(
        self, pk_map: PrimaryKeyMap, scope: ImportScope, flags: ImportFlags
    ) -> int | None:
        old_pk = super().normalize_before_relocation_import(pk_map, scope, flags)
        if old_pk is not None and (destination := self.extras.get("slack_destination")):
            mapped = pk_map.get_pk(
                NormalizedModelName("sentry.integration"), destination["integration_id"]
            )
            if mapped is None:
                del self.extras["slack_destination"]
            else:
                destination["integration_id"] = mapped
        return old_pk

    @classmethod
    def get_or_create_for_strategy(
        cls, organization_id: int, strategy: SeerWorkflowStrategy
    ) -> SeerWorkflowConfig:
        if strategy not in SEER_LEGACY_WORKFLOW_STRATEGIES:
            raise ValueError(f"{strategy} configs are addressed by id, not by strategy")
        config, _ = cls.objects.get_or_create(
            organization_id=organization_id,
            strategy=strategy.value,
        )
        return config


@cell_silo_model
class SeerWorkflowConfigProject(DefaultFieldsModel):
    """One selected project of a config whose filters do not select all projects."""

    __relocation_scope__ = RelocationScope.Organization

    config = FlexibleForeignKey("seer.SeerWorkflowConfig", on_delete=models.CASCADE)
    project = FlexibleForeignKey("sentry.Project", on_delete=models.CASCADE)

    class Meta:
        app_label = "seer"
        db_table = "seer_workflowconfigproject"
        constraints = [
            models.UniqueConstraint(
                fields=["config", "project"], name="seer_workflowconfigproject_config_project_uniq"
            ),
        ]

    __repr__ = sane_repr("config_id", "project_id")


class SeerWorkflowRunStatus(models.TextChoices):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"
    REJECTED = "rejected"


class SeerWorkflowRunSource(models.TextChoices):
    CRON = "cron"
    MANUAL = "manual"
    EVENT = "event"


class SeerWorkflowExecutionStatus(models.TextChoices):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"


class WorkflowSnapshotFilters(SeerWorkflowFilters):
    class Config:
        extra = "allow"


class WorkflowRunSnapshot(BaseModel):
    slack_destination: WorkflowSlackDestination | None = None
    automation_name: str | None = None
    config_version: int
    strategy: SeerWorkflowStrategy
    filters: WorkflowSnapshotFilters
    project_ids: tuple[int, ...]
    output_policy: dict[str, Any]
    inputs: dict[str, Any]

    class Config:
        allow_mutation = False


class WorkflowRunError(BaseModel):
    # Stable snake_case failure category chosen by the caller, e.g. "dispatch_failed".
    code: str
    # Explanation safe to display, e.g. "Could not start the execution."
    message: str


class SeerWorkflowRunExtras(BaseModel):
    snapshot: WorkflowRunSnapshot
    error: WorkflowRunError | None = None

    class Config:
        # Preserve strategy-specific metadata when updating shared fields.
        extra = "allow"


class SeerWorkflowExecutionExtras(BaseModel):
    error: WorkflowRunError | None = None

    class Config:
        extra = "allow"


@cell_silo_model
class SeerWorkflowRun(DefaultFieldsModel):
    """Records each workflow invocation for an organization.

    A run can split its work into multiple SeerWorkflowRunExecution records,
    each dispatched independently to Seer.
    """

    __relocation_scope__ = RelocationScope.Excluded

    organization = FlexibleForeignKey("sentry.Organization", on_delete=models.CASCADE)
    workflow_config = FlexibleForeignKey(
        "seer.SeerWorkflowConfig", on_delete=models.CASCADE, null=True
    )
    # Cron window (e.g. 2024-07-22T22:00) or event identity (e.g. issue_created:123).
    trigger_key = models.CharField(max_length=256, null=True, db_column="schedule_id")
    # Null for historical runs that have not adopted the shared lifecycle.
    status = models.CharField(max_length=256, choices=SeerWorkflowRunStatus.choices, null=True)
    # Null for historical runs recorded before sources were tracked.
    source = models.CharField(max_length=256, choices=SeerWorkflowRunSource.choices, null=True)
    date_completed = models.DateTimeField(null=True)
    # Shape: SeerWorkflowRunExtras.
    extras = models.JSONField(db_default={}, default=dict)

    class Meta:
        app_label = "seer"
        db_table = "seer_nightshiftrun"
        indexes = [
            models.Index(fields=["organization", "date_added"]),
            models.Index(fields=["date_added"]),
            models.Index(fields=["workflow_config", "date_added"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "workflow_config", "trigger_key"],
                condition=models.Q(trigger_key__isnull=False),
                name="seer_nightshiftrun_unique_org_config_schedule",
            ),
        ]

    __repr__ = sane_repr("organization_id", "workflow_config_id", "date_added")


@cell_silo_model
class SeerWorkflowRunExecution(DefaultFieldsModel):
    """One chunk of a workflow run's work, dispatched as a single Seer feature run.

    A workflow run can use one execution for all its work or multiple executions
    to process smaller chunks. Each execution links to its own SeerRun when dispatched.
    """

    __relocation_scope__ = RelocationScope.Excluded

    run = FlexibleForeignKey(
        "seer.SeerWorkflowRun", on_delete=models.CASCADE, related_name="executions"
    )
    seer_run = models.OneToOneField(
        "seer.SeerRun", on_delete=models.SET_NULL, null=True, related_name="workflow_execution"
    )
    status = models.CharField(
        max_length=256, choices=SeerWorkflowExecutionStatus.choices, null=True
    )
    date_completed = models.DateTimeField(null=True)
    # Shape: SeerWorkflowExecutionExtras.
    extras = models.JSONField(db_default={}, default=dict)

    class Meta:
        app_label = "seer"
        db_table = "seer_nightshiftrunshard"

    __repr__ = sane_repr("run_id", "seer_run_id")
