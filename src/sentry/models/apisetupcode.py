from __future__ import annotations

import secrets
from base64 import b64encode
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from django.contrib.postgres.fields.array import ArrayField
from django.db import IntegrityError, models, router, transaction
from django.utils import timezone

from sentry import options
from sentry.backup.scopes import RelocationScope
from sentry.db.models import (
    BoundedBigIntegerField,
    FlexibleForeignKey,
    Model,
    control_silo_model,
)
from sentry.db.models.fields.hybrid_cloud_foreign_key import HybridCloudForeignKey
from sentry.utils import hashlib, json

if TYPE_CHECKING:
    from sentry.models.apiapplication import ApiApplication

SETUP_CODE_PREFIX = "sntryc_"

DEFAULT_EXPIRATION = timedelta(minutes=5)

SETUP_CODE_SECRET_BYTES = 32

MAX_MINT_ATTEMPTS = 3


def default_expiration() -> datetime:
    return timezone.now() + DEFAULT_EXPIRATION


def hash_setup_code(code: str) -> str:
    return hashlib.sha256_text(code).hexdigest()


def generate_setup_code() -> str:
    """
    Generate a setup code in the same shape as org auth tokens:
    `sntryc_<base64 JSON claim>_<secret>`.

    The claim is unsigned and only tells clients which Sentry instance to
    redeem the code against. The secret carries 256 bits of entropy.
    """
    sentry_url = options.get("system.url-prefix")
    if not sentry_url:
        raise ValueError("system.url-prefix must be set to generate setup codes")

    payload = {"iat": timezone.now().timestamp(), "url": sentry_url}
    payload_encoded = b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    secret = b64encode(secrets.token_bytes(SETUP_CODE_SECRET_BYTES)).decode("ascii").rstrip("=")
    return f"{SETUP_CODE_PREFIX}{payload_encoded}_{secret}"


@control_silo_model
class ApiSetupCode(Model):
    """
    A short-lived, single-use code minted for a user and exchanged at
    `/oauth/token/` for an OAuth token through the
    `urn:sentry:params:oauth:grant-type:setup_code` grant.

    This lets a headless client (for example `curl ... | SENTRY_SETUP_CODE=... bash`)
    obtain a token without running the device flow. Only the hash of the code
    is stored, and minting a new code for a user revokes their unredeemed codes.
    """

    __relocation_scope__ = RelocationScope.Excluded

    hashed_code = models.CharField(max_length=64, unique=True)

    # The OAuth application the code can be redeemed for
    application = FlexibleForeignKey("sentry.ApiApplication")

    # User the code was minted for; the issued token belongs to this user.
    # The unique constraint below covers lookups, so no separate index.
    user = FlexibleForeignKey("sentry.User", on_delete=models.CASCADE, db_index=False)

    # Organization selected when minting (for org-level access apps)
    organization_id = HybridCloudForeignKey(
        "sentry.Organization",
        db_index=True,
        null=True,
        on_delete="CASCADE",
    )

    scope_list = ArrayField(models.TextField(), default=list)

    # Copied to ApiToken.sso_identity_ids when the code is redeemed.
    sso_identity_ids = ArrayField(BoundedBigIntegerField(), default=list, db_default=[])

    expires_at = models.DateTimeField(db_index=True, default=default_expiration)

    date_added = models.DateTimeField(default=timezone.now)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_apisetupcode"
        # Minting revokes a user's earlier codes, so a user has at most one
        # live code. Enforce that here so concurrent mints can't leave two.
        constraints = [
            models.UniqueConstraint(fields=["user"], name="sentry_apisetupcode_user_uniq"),
        ]

    def __str__(self) -> str:
        return f"id={self.id}, application={self.application_id}, user={self.user_id}"

    def get_scopes(self) -> list[str]:
        return self.scope_list

    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at

    @classmethod
    def mint(
        cls,
        application: ApiApplication,
        user_id: int,
        scope_list: Sequence[str],
        organization_id: int | None,
        sso_identity_ids: Sequence[int] = (),
    ) -> tuple[ApiSetupCode, str]:
        """
        Create a setup code for the user and revoke any of their unredeemed
        codes. Returns the model and the plaintext code, which is not stored.
        """
        code = generate_setup_code()
        # A concurrent mint for the same user can insert between our delete
        # and create, tripping the per-user unique constraint. Retrying
        # deletes that row so the newest mint wins.
        for attempt in range(MAX_MINT_ATTEMPTS):
            try:
                with transaction.atomic(router.db_for_write(cls)):
                    cls.objects.filter(user_id=user_id).delete()
                    setup_code = cls.objects.create(
                        hashed_code=hash_setup_code(code),
                        application=application,
                        user_id=user_id,
                        organization_id=organization_id,
                        scope_list=list(scope_list),
                        sso_identity_ids=list(sso_identity_ids),
                    )
                return setup_code, code
            except IntegrityError:
                if attempt == MAX_MINT_ATTEMPTS - 1:
                    raise
        raise AssertionError("unreachable")
