from django.contrib.postgres.fields.array import ArrayField
from django.db import models

from sentry.backup.scopes import RelocationScope
from sentry.db.models import (
    BoundedBigIntegerField,
    DefaultFieldsModel,
    control_silo_model,
    sane_repr,
)

REFERENCE_MAX_LENGTH = 256


class ExposedTokenNotificationStatus(models.TextChoices):
    PENDING = "pending"
    SENT = "sent"
    NO_RECIPIENTS = "no_recipients"


@control_silo_model
class ExposedTokenRevocation(DefaultFieldsModel):
    """
    Records a token that security revoked because it was reported as exposed.

    Revoked user ApiTokens are deleted, so this row is the only remaining record
    of them. Only the sha256 hash of the token is stored. `date_added` is when
    the token was revoked.
    """

    __relocation_scope__ = RelocationScope.Excluded

    token_hash = models.CharField(max_length=64)
    token_type = models.CharField(max_length=7)
    token_id = BoundedBigIntegerField()
    token_last_characters = models.CharField(max_length=4, null=True)
    # A snapshot taken at revocation, so the notice can describe the token even
    # though revoked personal tokens are deleted.
    token_name = models.CharField(max_length=255, null=True)
    scopes = ArrayField(models.TextField(), default=list)
    token_date_added = models.DateTimeField(null=True)
    created_by_id = BoundedBigIntegerField(null=True)
    date_last_used = models.DateTimeField(null=True)
    project_last_used_id = BoundedBigIntegerField(null=True)
    # Plain ids rather than foreign keys, so the record outlives the token, user and org.
    organization_id = BoundedBigIntegerField(null=True)
    user_id = BoundedBigIntegerField(null=True)

    reference = models.CharField(max_length=REFERENCE_MAX_LENGTH)
    source = models.TextField(null=True)

    notification_status = models.CharField(
        max_length=16,
        choices=ExposedTokenNotificationStatus.choices,
        default=ExposedTokenNotificationStatus.PENDING,
    )
    notified_at = models.DateTimeField(null=True)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_exposedtokenrevocation"
        constraints = [
            models.UniqueConstraint(
                fields=["reference", "token_hash"],
                name="sentry_exposedtokenrevocation_reference_hash_uniq",
            )
        ]
        indexes = [models.Index(fields=["reference", "notification_status"])]

    __repr__ = sane_repr("token_type", "token_id", "organization_id", "reference")
