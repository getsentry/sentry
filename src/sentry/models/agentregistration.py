from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from enum import StrEnum

from django.db import models
from django.utils import timezone

from sentry.backup.scopes import RelocationScope
from sentry.db.models import FlexibleForeignKey, Model, control_silo_model
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey
from sentry.utils import hashlib

# POC: anonymous agent signup (auth.md "user claimed" flow).
REGISTRATION_LIFETIME = timedelta(days=7)
CLAIM_TOKEN_PREFIX = "clm_"
CLAIM_ATTEMPT_MAX_TRIES = 5


class AgentRegistrationStatus(StrEnum):
    PENDING = "pending"
    CLAIMED = "claimed"
    EXPIRED = "expired"


class AgentClaimMethod(StrEnum):
    CODE = "code"
    LINK = "link"


def default_registration_expiry() -> datetime:
    return timezone.now() + REGISTRATION_LIFETIME


def generate_registration_id() -> str:
    return f"reg_{secrets.token_urlsafe(16)}"


def generate_claim_token() -> str:
    return f"{CLAIM_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"


def hash_secret(value: str) -> str:
    return hashlib.sha256_text(value).hexdigest()


@control_silo_model
class AgentRegistration(Model):
    """
    An anonymous agent that registered without a Sentry account.

    The registration owns a sandbox organization through a per-registration
    placeholder user until a human claims it. Only hashes of the claim token and
    claim attempt token are stored.
    """

    __relocation_scope__ = RelocationScope.Excluded

    registration_id = models.CharField(max_length=64, unique=True, default=generate_registration_id)
    status = models.CharField(max_length=16, default=AgentRegistrationStatus.PENDING.value)
    organization_id = HybridCloudForeignKey(
        "sentry.Organization", null=True, db_index=True, on_delete="SET_NULL"
    )
    placeholder_user = FlexibleForeignKey(
        "sentry.User", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    claim_token_hash = models.CharField(max_length=64, unique=True)
    # Hash of the client IP bucket (IPv4 address or IPv6 /64), for abuse review.
    ip_bucket = models.CharField(max_length=64, db_index=True)
    expires_at = models.DateTimeField(db_index=True, default=default_registration_expiry)

    # Current claim attempt (device-style user code). Only one is live at a time.
    claim_device_code = FlexibleForeignKey(
        "sentry.ApiDeviceCode", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    claim_attempt_token_hash = models.CharField(max_length=64, null=True, unique=True)
    claim_attempt_tries = models.PositiveIntegerField(default=0)

    claimed_by_user = FlexibleForeignKey(
        "sentry.User", null=True, on_delete=models.SET_NULL, related_name="+"
    )
    claim_method = models.CharField(max_length=16, null=True)
    post_claim_token_issued = models.BooleanField(default=False)
    date_claimed = models.DateTimeField(null=True)
    date_added = models.DateTimeField(default=timezone.now)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_agentregistration"

    def __str__(self) -> str:
        return f"id={self.id}, registration_id={self.registration_id}, status={self.status}"

    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    def is_pending(self) -> bool:
        return self.status == AgentRegistrationStatus.PENDING and not self.is_expired()

    @classmethod
    def get_lock_key(cls, registration_id: int) -> str:
        return f"agent_registration:{registration_id}"
