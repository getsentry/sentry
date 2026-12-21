"""
Records whether each organization's integration works, so customers can be told what to fix.

The repo sync records `access` after each run, through the integration health RPC service while
the sync still runs in control.
"""

from __future__ import annotations

from typing import Any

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
    defaults: dict[str, Any] = {"reason": reason, "date_expires": now + INTEGRATION_HEALTH_TTL}
    if reason is None:
        defaults.update(first_failed_at=None, notified_at=None, last_success_at=now)
        create_defaults = None
    else:
        defaults.update(last_failed_at=now)
        # A new row has no first_failed_at to keep, and an insert can't read the row anyway.
        create_defaults = {**defaults, "first_failed_at": now}
        defaults["first_failed_at"] = Coalesce(F("first_failed_at"), Value(now))

    # The row comes and goes with the sync: the first result after an install, or after the
    # row expired, creates it.
    IntegrationHealth.objects.update_or_create(
        organization_id=organization_id,
        integration_id=integration_id,
        requirement=IntegrationRequirement.ACCESS,
        defaults=defaults,
        create_defaults=create_defaults,
    )
