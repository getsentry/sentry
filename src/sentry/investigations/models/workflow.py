from django.db import models
from django.db.models import Q

from sentry.backup.scopes import RelocationScope
from sentry.db.models import FlexibleForeignKey, cell_silo_model
from sentry.db.models.base import DefaultFieldsModel


@cell_silo_model
class WorkflowRun(DefaultFieldsModel):
    """The worker's durable checkpoint and the immutable definition accepted for this run."""

    __relocation_scope__ = RelocationScope.Excluded
    uuid = models.UUIDField(unique=True)
    organization = FlexibleForeignKey("sentry.Organization")
    # Exactly one of these owns the run: the user or service account that started it.
    user_id = models.BigIntegerField(null=True)
    service_account_id = models.BigIntegerField(null=True)
    request_id = models.UUIDField()
    version = models.PositiveBigIntegerField(default=1)
    definition = models.JSONField()
    checkpoint = models.JSONField()

    class Meta:
        app_label = "investigations"
        indexes = [models.Index(fields=("date_added", "id"), name="inv_workflow_retention")]
        constraints = [
            models.UniqueConstraint(
                fields=("organization", "request_id"), name="inv_workflow_request"
            ),
            models.CheckConstraint(
                condition=(
                    Q(user_id__isnull=False, service_account_id__isnull=True)
                    | Q(user_id__isnull=True, service_account_id__isnull=False)
                ),
                name="inv_workflow_owner_shape",
            ),
        ]


@cell_silo_model
class WorkflowNodeRun(DefaultFieldsModel):
    __relocation_scope__ = RelocationScope.Excluded
    uuid = models.UUIDField(unique=True)
    run = FlexibleForeignKey(WorkflowRun, related_name="nodes")
    checkpoint = models.JSONField()
    activity = models.JSONField(default=dict)
    next_check_at = models.DateTimeField(null=True, db_index=True)

    class Meta:
        app_label = "investigations"


@cell_silo_model
class WorkflowRunEvent(DefaultFieldsModel):
    """A notification about an applied checkpoint change, not a source of workflow state."""

    class Kind(models.TextChoices):
        NODE_UPDATED = "node_updated"
        RUN_UPDATED = "run_updated"

    __relocation_scope__ = RelocationScope.Excluded
    run = FlexibleForeignKey(WorkflowRun, related_name="events")
    version = models.PositiveBigIntegerField()
    kind = models.CharField(max_length=32, choices=Kind.choices)
    payload = models.JSONField()
    handled_at = models.DateTimeField(null=True)

    class Meta:
        app_label = "investigations"
        indexes = [
            models.Index(
                fields=("run", "version", "id"),
                condition=Q(handled_at__isnull=True),
                name="inv_workflow_event_pending",
            ),
        ]
