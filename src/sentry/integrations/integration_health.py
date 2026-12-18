"""
Records whether each organization's integration works, so customers can be told what to fix.

The repo sync records `access` after each run, through the integration health RPC service while
the sync still runs in control.
"""

from __future__ import annotations

from django.db.models import F, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from sentry.integrations.models.integration_health import (
    INTEGRATION_HEALTH_TTL,
    IntegrationHealth,
    IntegrationRequirement,
)


def record_access(*, organization_id: int, integration_id: int, reason: str | None) -> None:
    """
    Record that Sentry could reach and log in to an organization's integration, or why it couldn't.

    Pass `reason=None` after a success. A failure keeps the time the current problem started,
    even when its reason changes, and keeps `notified_at`, so the customer isn't told again about
    the same problem. Only record failures the customer can fix: one that passes on
    its own says nothing about whether the integration works.
    """
    now = timezone.now()
    if reason is None:
        IntegrationHealth.objects.update_or_create(
            organization_id=organization_id,
            integration_id=integration_id,
            requirement=IntegrationRequirement.ACCESS,
            defaults={
                "reason": None,
                "first_failed_at": None,
                "notified_at": None,
                "last_success_at": now,
                "date_expires": now + INTEGRATION_HEALTH_TTL,
            },
        )
        return

    IntegrationHealth.objects.update_or_create(
        organization_id=organization_id,
        integration_id=integration_id,
        requirement=IntegrationRequirement.ACCESS,
        defaults={
            "reason": reason,
            "first_failed_at": Coalesce(F("first_failed_at"), Value(now)),
            "last_failed_at": now,
            "date_expires": now + INTEGRATION_HEALTH_TTL,
        },
        create_defaults={
            "reason": reason,
            "first_failed_at": now,
            "last_failed_at": now,
            "date_expires": now + INTEGRATION_HEALTH_TTL,
        },
    )
