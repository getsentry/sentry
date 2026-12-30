from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from django.utils import timezone

from sentry import options
from sentry.utils import metrics

if TYPE_CHECKING:
    from sentry.sentry_apps.models.sentry_app import SentryApp

TOKEN_LIFE_IN_HOURS = 8

# Killswitch for enforcing that internal integrations do not use the OAuth token-exchange flow.
# Enforcement is gated behind this option so the flow can be metered and the affected integrations
# migrated before the block is turned on, and so it can be turned off again without a revert.
BLOCK_INTERNAL_TOKEN_EXCHANGE_OPTION = "sentry-apps.block-internal-integration-token-exchange"

SENSITIVE_CHARACTER_LIMIT = 4

AUTHORIZATION = "authorization_code"
REFRESH = "refresh_token"
CLIENT_SECRET_JWT = "urn:sentry:params:oauth:grant-type:jwt-bearer"
DEVICE_CODE = "urn:ietf:params:oauth:grant-type:device_code"
SETUP_CODE = "urn:sentry:params:oauth:grant-type:setup_code"


class GrantTypes:
    AUTHORIZATION = AUTHORIZATION
    REFRESH = REFRESH
    CLIENT_SECRET_JWT = CLIENT_SECRET_JWT
    DEVICE_CODE = DEVICE_CODE
    SETUP_CODE = SETUP_CODE


def token_expiration() -> datetime:
    return timezone.now() + timedelta(hours=TOKEN_LIFE_IN_HOURS)


def internal_integration_token_exchange_blocked(
    sentry_app: SentryApp | None, grant_type: str | None
) -> bool:
    """Meter an internal integration's use of the OAuth token-exchange flow and report whether it
    must be rejected. Returns False (and records nothing) for external integrations and non-app
    OAuth clients. For internal integrations it records the use and returns the killswitch option,
    so callers meter every attempt and block only once enforcement is turned on."""
    if sentry_app is None or not sentry_app.is_internal:
        return False

    blocked = bool(options.get(BLOCK_INTERNAL_TOKEN_EXCHANGE_OPTION))
    metrics.incr(
        "sentry_apps.internal_integration_token_exchange",
        tags={"grant_type": grant_type or "unknown", "blocked": blocked},
    )
    return blocked
