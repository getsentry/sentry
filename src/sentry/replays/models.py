from django.contrib.postgres.fields.array import ArrayField
from django.core.exceptions import ObjectDoesNotExist
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy

from sentry.backup.scopes import RelocationScope
from sentry.db.models import (
    BoundedBigIntegerField,
    DefaultFieldsModel,
    FlexibleForeignKey,
    Model,
    cell_silo_model,
    sane_repr,
)
from sentry.db.models.fields.bounded import BoundedIntegerField, BoundedPositiveIntegerField


class DeletionJobStatus(models.TextChoices):
    PENDING = "pending", gettext_lazy("Pending")
    IN_PROGRESS = "in-progress", gettext_lazy("In Progress")
    COMPLETED = "completed", gettext_lazy("Completed")
    FAILED = "failed", gettext_lazy("Failed")


@cell_silo_model
class ReplayDeletionJobModel(DefaultFieldsModel):
    __relocation_scope__ = RelocationScope.Excluded

    range_start = models.DateTimeField()
    range_end = models.DateTimeField()
    environments = ArrayField(models.TextField(), default=list)
    organization_id = BoundedBigIntegerField(db_index=True)
    project_id = BoundedBigIntegerField(db_index=True)
    status = models.CharField(choices=DeletionJobStatus.choices, default=DeletionJobStatus.PENDING)
    query = models.TextField()
    offset = models.IntegerField(default=0)

    class Meta:
        app_label = "replays"
        db_table = "replays_replaydeletionjob"


# Based heavily on EventAttachment
@cell_silo_model
class ReplayRecordingSegment(Model):
    __relocation_scope__ = RelocationScope.Excluded

    project_id = BoundedBigIntegerField()
    replay_id = models.CharField(max_length=32, db_index=True)
    file_id = BoundedBigIntegerField(db_index=True)
    segment_id = BoundedIntegerField(db_column="sequence_id")
    date_added = models.DateTimeField(default=timezone.now, db_index=True)
    size = BoundedPositiveIntegerField(null=True)

    class Meta:
        app_label = "replays"
        db_table = "replays_replayrecordingsegment"
        unique_together = (
            ("project_id", "replay_id", "file_id"),
            ("project_id", "replay_id", "segment_id"),
        )

    __repr__ = sane_repr("replay_id", "segment_id", "file_id")

    def delete(
        self, using: object | None = None, keep_parents: bool = False
    ) -> tuple[int, dict[str, int]]:
        from sentry.models.files.file import File

        try:
            file = File.objects.get(id=self.file_id)
        except ObjectDoesNotExist:
            # It's possible that the File itself was deleted
            # before we were deleted when the object is in memory
            # This seems to be a case that happens during deletion
            # code.
            pass
        else:
            file.delete()

        rv = super().delete(using=using, keep_parents=keep_parents)
        return rv


@cell_silo_model
class OrganizationMemberReplayAccess(DefaultFieldsModel):
    """
    Tracks which organization members have permission to access replay data.

    Only consulted when the organization has granular replay permissions enabled.
    """

    __relocation_scope__ = RelocationScope.Organization

    organizationmember = FlexibleForeignKey(
        "sentry.OrganizationMember",
        on_delete=models.CASCADE,
        related_name="replay_access",
        unique=True,
    )

    class Meta:
        app_label = "replays"
        db_table = "sentry_organizationmemberreplayaccess"

    __repr__ = sane_repr("organizationmember_id")


@cell_silo_model
class TeamReplayAccess(DefaultFieldsModel):
    """
    Grants replay access to every active member of an IdP-provisioned team.

    Membership is checked at request time so that access follows the membership
    that the identity provider syncs through SCIM. Rows are deleted when the
    organization's IdP flags are reset, such as when SCIM is turned off.
    """

    __relocation_scope__ = RelocationScope.Organization

    team = FlexibleForeignKey(
        "sentry.Team",
        on_delete=models.CASCADE,
        related_name="replay_access",
        unique=True,
    )

    class Meta:
        app_label = "replays"
        db_table = "sentry_teamreplayaccess"

    __repr__ = sane_repr("team_id")
