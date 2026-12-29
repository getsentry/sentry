"""
Continuing without SSO, for owners who may skip it because no owner has linked it yet.

An owner chooses this on the organization's SSO page, then verifies that it's them with
their second factor, or with an emailed code when they have none. The request waits in the
session until the sign-in endpoints accept that proof and call `finish`.
"""

from __future__ import annotations

from datetime import timedelta
from time import time
from typing import TypedDict

from django.http import HttpRequest
from django.utils import timezone

from sentry import audit_log
from sentry.audit_log.services.log import AuditLogEvent, log_service
from sentry.organizations.services.organization import RpcOrganization
from sentry.tasks.auth.sso_fallback import email_owners_about_skipped_sso
from sentry.users.models.user import User
from sentry.utils import auth

PENDING_MAX_AGE = timedelta(minutes=15)


class PendingSsoSkip(TypedDict):
    user_id: int
    organization_id: int
    organization_slug: str
    created_at: float


def start(request: HttpRequest, user: User, organization: RpcOrganization) -> None:
    request.session[auth.PENDING_SSO_SKIP_SESSION_KEY] = PendingSsoSkip(
        user_id=user.id,
        organization_id=organization.id,
        organization_slug=organization.slug,
        created_at=time(),
    )


def finish(request: HttpRequest, user: User) -> None:
    """Call only after the user passed a second factor or entered an emailed code."""
    pending: PendingSsoSkip | None = request.session.pop(auth.PENDING_SSO_SKIP_SESSION_KEY, None)
    if (
        pending is None
        or pending["user_id"] != user.id
        or pending["created_at"] < time() - PENDING_MAX_AGE.total_seconds()
    ):
        return

    organization_id = pending["organization_id"]
    ip_address = request.META["REMOTE_ADDR"]
    now = timezone.now()

    auth.mark_sso_skipped(request, organization_id)
    auth.set_active_org(request, pending["organization_slug"])
    log_service.record_audit_log(
        event=AuditLogEvent(
            organization_id=organization_id,
            date_added=now,
            event_id=audit_log.get_event_id("SSO_SKIP"),
            actor_user_id=user.id,
            actor_label=user.username,
            ip_address=ip_address,
            target_object_id=organization_id,
            target_user_id=user.id,
            data={},
        )
    )
    email_owners_about_skipped_sso.delay(
        organization_id=organization_id,
        user_id=user.id,
        ip_address=ip_address,
        skipped_at=now.isoformat(),
    )
