from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from django.utils import timezone

from sentry import options
from sentry.utils import metrics

if TYPE_CHECKING:
    from sentry.sentry_apps.models.sentry_app import SentryApp

logger = logging.getLogger(__name__)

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


# The grant types the token-exchange flow accepts. Used to bound the metric tag so a caller-supplied
# grant_type cannot inflate its cardinality. A tuple, not a set, so membership compares by equality
# and tolerates a non-hashable grant_type (e.g. a JSON list or object) instead of raising.
_METERED_GRANT_TYPES = (AUTHORIZATION, REFRESH, CLIENT_SECRET_JWT)


def token_expiration() -> datetime:
    return timezone.now() + timedelta(hours=TOKEN_LIFE_IN_HOURS)


def internal_integration_token_exchange_blocked(
    sentry_app: SentryApp | None, grant_type: str | None, endpoint: str
) -> bool:
    """Meter an internal integration's use of the OAuth token-exchange flow and report whether it
    must be rejected. Returns False (and records nothing) for external integrations and non-app
    OAuth clients. For internal integrations it records the use and returns the killswitch option,
    so callers meter every attempt and block only once enforcement is turned on. ``endpoint``
    names the route doing the exchange ("authorizations" or "oauth_token")."""
    if sentry_app is None or not sentry_app.is_internal:
        return False

    blocked = bool(options.get(BLOCK_INTERNAL_TOKEN_EXCHANGE_OPTION))
    tag_grant_type = grant_type if grant_type in _METERED_GRANT_TYPES else "unknown"
    metrics.incr(
        "sentry_apps.internal_integration_token_exchange",
        sample_rate=1.0,
        tags={"grant_type": tag_grant_type, "endpoint": endpoint, "blocked": blocked},
    )
    # Logged so the integrations still relying on this flow can be identified and migrated before
    # enforcement is turned on; the metric alone cannot carry the per-app slug.
    logger.info(
        "sentry_apps.internal_integration_token_exchange",
        extra={
            "sentry_app_id": sentry_app.id,
            "sentry_app_slug": sentry_app.slug,
            "grant_type": grant_type,
            "endpoint": endpoint,
            "blocked": blocked,
        },
    )
    return blocked
