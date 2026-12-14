from django.contrib.postgres.fields.array import ArrayField
from django.db import models
from django.utils import timezone

from sentry.backup.scopes import RelocationScope
from sentry.db.models import Model, control_silo_model, sane_repr

FINDING_ID_MAX_LENGTH = 256
SOURCE_MAX_LENGTH = 128
URL_MAX_LENGTH = 2048


class PartnerFindingStatus(models.TextChoices):
    PENDING = "pending"
    PROCESSING = "processing"
    PROCESSED = "processed"


class PartnerFindingOutcome(models.TextChoices):
    REVOKED = "revoked"
    ALREADY_INACTIVE = "already_inactive"
    NOT_FOUND = "not_found"
    SKIPPED_UNSUPPORTED = "skipped_unsupported"
    # Not shaped like any Sentry token.
    UNRECOGNIZED = "unrecognized"
    # Processing failed every time it was tried.
    FAILED = "failed"


@control_silo_model
class ExposedTokenPartnerFinding(Model):
    """
    A token that a secret-scanning partner reported as exposed. The partner's
    finding id dedupes retried deliveries. Only the token's sha256 hashes are
    stored, never the token.

    `resolved_at` is set once nothing more is owed for the finding: when it was
    revoked, already inactive or not a Sentry token, or when the partner was told
    that it can't be revoked.
    """

    __relocation_scope__ = RelocationScope.Excluded

    partner = models.CharField(max_length=32)
    finding_id = models.CharField(max_length=FINDING_ID_MAX_LENGTH)
    token_type = models.CharField(max_length=16)
    hashes = ArrayField(models.CharField(max_length=64))
    url = models.TextField()
    source = models.CharField(max_length=SOURCE_MAX_LENGTH)

    status = models.CharField(
        max_length=16,
        choices=PartnerFindingStatus.choices,
        default=PartnerFindingStatus.PENDING,
    )
    outcome = models.CharField(max_length=32, choices=PartnerFindingOutcome.choices, null=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    received_at = models.DateTimeField(default=timezone.now)
    # When processing last started, then when it finished.
    processed_at = models.DateTimeField(null=True)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_exposedtokenpartnerfinding"
        constraints = [
            models.UniqueConstraint(
                fields=["partner", "finding_id"],
                name="sentry_exposedtokenpartnerfinding_partner_finding_uniq",
            )
        ]
        indexes = [
            models.Index(fields=["status", "received_at"]),
            models.Index(fields=["partner", "received_at"]),
        ]

    __repr__ = sane_repr("partner", "finding_id", "token_type", "status", "outcome")
