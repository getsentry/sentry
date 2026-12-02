"""
Cryptographic helpers for the AWS integration setup pipeline.

Why
------
During first-time setup, the organization's cell checks the customer's
AWS role. The AWS identity is stored on the cell. Control doesn't know
but control is the silo that will finish the integration. There's no
installed integration to save the result against yet, so the cell gives
the browser a verificationReceipt to carry back to control.

If we can install the integration from the cell silo then this machinery
can go away.

The tl;dr is we're using the user's browsers as a cross-region state
store for some properties which were verified by the cell.
"""

from __future__ import annotations

from django.conf import settings
from django.core.signing import TimestampSigner
from django.utils import timezone

from sentry.integrations.aws.client import AWS_STATUS_ERROR, AwsVerifyConnectionResult

VERIFICATION_MAX_AGE_SECONDS = 5 * 60


def verification_fields(result: AwsVerifyConnectionResult | None) -> dict[str, str | None]:
    if result is None:
        return {
            "connection_status": AWS_STATUS_ERROR,
            "error_detail": "Verification failed to run during setup.",
            "last_verified_at": None,
        }
    return {
        "connection_status": result["connection_status"],
        "error_detail": result["error_detail"],
        "verified_principal_arn": result["verified_principal_arn"],
        "last_verified_at": timezone.now().isoformat(),
    }


def verification_signer(
    *, organization_id: int, role_arn: str, region: str, external_id: str
) -> TimestampSigner:
    salt = f"sentry.aws-seer.verification.v2|{organization_id}|{role_arn}|{region}|{external_id}"
    keys = settings.RPC_SHARED_SECRET
    if keys:
        fallback_keys: list[str | bytes] = list(keys[1:])
        return TimestampSigner(salt=salt, key=keys[0], fallback_keys=fallback_keys)
    return TimestampSigner(salt=salt)
