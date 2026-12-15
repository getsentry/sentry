import logging
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from email.utils import parseaddr
from functools import partial
from typing import Any

from django.conf import settings
from django.db import router, transaction
from django.utils import timezone

from sentry import options
from sentry.models.apiapplication import ApiApplication
from sentry.organizations.services.organization import RpcOrganization, organization_service
from sentry.projects.services.project import project_service
from sentry.security.models.exposedtokenrevocation import (
    ExposedTokenAction,
    ExposedTokenCredential,
    ExposedTokenKind,
    ExposedTokenNotificationStatus,
    ExposedTokenRevocation,
)
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.silo.base import SiloMode
from sentry.tasks.email import send_email, send_email_control
from sentry.types.token import AuthTokenType
from sentry.users.models.user import User
from sentry.utils.email import MessageBuilder
from sentry.utils.email.message_builder import message_to_dict
from sentry.utils.http import absolute_uri

logger = logging.getLogger(__name__)

# Revocations under references with this prefix came from a secret-scanning
# partner. Their notices say only that the token was found in a public location,
# and leave out the token's name and last use.
PARTNER_REFERENCE_PREFIX = "partner:"

# Rows with no recipients are retried on every run, in case an owner was added since.
_UNNOTIFIED = (
    ExposedTokenNotificationStatus.PENDING,
    ExposedTokenNotificationStatus.NO_RECIPIENTS,
)

TOKEN_TYPE_LABELS: dict[str, str] = {
    AuthTokenType.ORG: "Organization Token",
    AuthTokenType.SERVICE_ACCOUNT: "Service Account Token",
    AuthTokenType.USER: "Personal Token",
}

# Match the settings page titles, so the email doubles as directions without its links.
MANAGE_LABELS: dict[str, str] = {
    AuthTokenType.ORG: "Organization Tokens",
    AuthTokenType.SERVICE_ACCOUNT: "Service Accounts",
    AuthTokenType.USER: "Personal Tokens",
}

# Org paths name the org, so they work with and without customer domains.
SETTINGS_PATHS: dict[str, str] = {
    AuthTokenType.ORG: "/settings/{org_slug}/auth-tokens/",
    AuthTokenType.SERVICE_ACCOUNT: "/settings/{org_slug}/service-accounts/",
    AuthTokenType.USER: "/settings/account/api/auth-tokens/",
}


# Integration and OAuth notices use a template per kind, one notice per kind, recipient and app.
KIND_LABELS: dict[str, str] = {
    ExposedTokenKind.INTERNAL_INTEGRATION: "Internal Integration Token",
    ExposedTokenKind.SCIM: "SCIM Token",
    ExposedTokenKind.PUBLIC_INTEGRATION: "Integration access token",
}

KIND_MANAGE_LABELS: dict[str, str] = {
    ExposedTokenKind.INTERNAL_INTEGRATION: "Custom Integrations > {app_name}",
    ExposedTokenKind.SCIM: "Custom Integrations > {app_name}",
    ExposedTokenKind.PUBLIC_INTEGRATION: "Developer Settings > {app_name}",
    ExposedTokenKind.OAUTH_CONFIDENTIAL: "Authorized Applications",
    ExposedTokenKind.OAUTH_PUBLIC: "Authorized Applications",
}

# A public integration's path names the org that owns it, not the installing org.
KIND_SETTINGS_PATHS: dict[str, str] = {
    ExposedTokenKind.INTERNAL_INTEGRATION: "/settings/{org_slug}/developer-settings/{app_slug}/",
    ExposedTokenKind.SCIM: "/settings/{org_slug}/developer-settings/{app_slug}/",
    ExposedTokenKind.PUBLIC_INTEGRATION: "/settings/{org_slug}/developer-settings/{app_slug}/",
    ExposedTokenKind.OAUTH_CONFIDENTIAL: "/settings/account/authorizations/",
    ExposedTokenKind.OAUTH_PUBLIC: "/settings/account/authorizations/",
}

_OAUTH_KINDS = (ExposedTokenKind.OAUTH_CONFIDENTIAL, ExposedTokenKind.OAUTH_PUBLIC)


@dataclass(frozen=True)
class NoticeSummary:
    sent: int = 0
    no_recipients: int = 0
    failed: int = 0


@dataclass(frozen=True)
class _Notice:
    recipients: list[str]
    context: dict[str, Any]
    subject: str
    template: str = "body"


def send_exposed_token_notices(reference: str, *, dry_run: bool = True) -> NoticeSummary:
    """
    Send one notice per affected organization, and one per user for personal
    tokens, covering every revocation under `reference` that hasn't been
    notified yet. Re-running only sends what's still pending.
    """
    sent = no_recipients = 0
    failures: list[int] = []
    for rows in _pending_groups(reference):
        notice = _build_notice(rows)
        if notice.recipients:
            status, notified_at = ExposedTokenNotificationStatus.SENT, timezone.now()
        else:
            status, notified_at = ExposedTokenNotificationStatus.NO_RECIPIENTS, None

        failed_before = len(failures)
        if not dry_run:
            # Queue the email only once the rows are marked, so a failure between the
            # two can't leave rows pending for an email that already went out.
            using = router.db_for_write(ExposedTokenRevocation)
            with transaction.atomic(using=using):
                if _mark_notified(rows, status, notified_at) != len(rows):
                    # Another run notified some of these rows since they were read. Undo,
                    # and leave the rest for the next run rather than re-listing tokens.
                    transaction.set_rollback(True, using=using)
                    continue
                if notice.recipients:
                    transaction.on_commit(partial(_send, notice, rows, failures), using=using)

        if len(failures) > failed_before:
            continue
        if notice.recipients:
            sent += 1
        else:
            no_recipients += 1
    return NoticeSummary(sent=sent, no_recipients=no_recipients, failed=len(failures))


def _send(notice: _Notice, rows: Sequence[ExposedTokenRevocation], failures: list[int]) -> None:
    """
    "Sent" means handed to the mail task, which retries temporary SMTP errors;
    delivery itself can't be confirmed here.
    """
    try:
        queued = _queue(_message(notice), notice.recipients)
    except Exception:
        logger.exception("exposed_tokens.notice-queue-failure", extra={"row_id": rows[0].id})
        queued = 0
    if not queued:
        # Nobody was sent the notice. Put the rows back so a later run retries
        # them, and count the failure so the rest of the run continues.
        _mark_pending(rows)
        failures.append(rows[0].id)


def _queue(builder: MessageBuilder, to: Sequence[str]) -> int:
    """
    Queue one message per recipient and return how many were queued. Once any
    recipient has the notice, the rows count as sent, so a retry never mails
    the same owners twice; a recipient that failed is logged instead.
    """
    # MessageBuilder.send_async logs and swallows errors queueing the mail task,
    # which would leave rows marked sent for a notice that never went out.
    task = send_email_control if SiloMode.get_current_mode() == SiloMode.CONTROL else send_email
    queued = 0
    for message in builder.get_built_messages(to):
        try:
            task.delay(message=message_to_dict(message))
        except Exception:
            logger.exception("exposed_tokens.notice-recipient-queue-failure")
        else:
            queued += 1
    return queued


def _mark_notified(
    rows: Sequence[ExposedTokenRevocation],
    status: ExposedTokenNotificationStatus,
    notified_at: datetime | None,
) -> int:
    return ExposedTokenRevocation.objects.filter(
        id__in=[row.id for row in rows], notification_status__in=_UNNOTIFIED
    ).update(notification_status=status, notified_at=notified_at)


def _mark_pending(rows: Sequence[ExposedTokenRevocation]) -> None:
    ExposedTokenRevocation.objects.filter(id__in=[row.id for row in rows]).update(
        notification_status=ExposedTokenNotificationStatus.PENDING, notified_at=None
    )


class PreviewNotQueued(Exception):
    pass


def send_preview_notice(reference: str, to: str) -> bool:
    """
    Send the first pending notice under `reference` to `to` only, without
    marking anything as notified. Returns False when nothing is pending, and
    raises PreviewNotQueued when the preview couldn't be queued.
    """
    domain = _preview_domain()
    _, address = parseaddr(to)
    if address != to.strip() or not address.lower().endswith(domain):
        raise ValueError(f"Preview notices can only go to {domain} addresses")
    groups = _pending_groups(reference)
    if not groups:
        return False
    if not _queue(_message(_build_notice(groups[0])), [address]):
        raise PreviewNotQueued("Couldn't queue the preview notice. See the logs for the error.")
    return True


def _preview_domain() -> str:
    # Previews go only to the security contact's domain, so a typo can't send a
    # customer's token details to an outside address.
    contact = options.get("system.security-email")
    if not contact or "@" not in contact:
        raise ValueError("Set system.security-email to send preview notices")
    return "@" + contact.rpartition("@")[2].lower()


def _pending_groups(reference: str) -> list[list[ExposedTokenRevocation]]:
    groups: dict[tuple[str | int | None, ...], list[ExposedTokenRevocation]] = defaultdict(list)
    rows = ExposedTokenRevocation.objects.filter(
        reference=reference, notification_status__in=_UNNOTIFIED
    ).order_by("id")
    for row in rows:
        key: tuple[str | int | None, ...]
        if row.token_kind:
            recipient = row.user_id if row.token_kind in _OAUTH_KINDS else row.organization_id
            app = row.sentry_app_id or row.application_id
            key = (row.token_kind, recipient, app, _app_token_template(row))
        elif row.organization_id:
            key = ("org", row.organization_id)
        else:
            key = ("user", row.user_id)
        groups[key].append(row)
    return list(groups.values())


def unnotified_partner_references(since: datetime) -> list[str]:
    """
    Partner references that have revocations since `since` whose owners
    haven't been notified yet.
    """
    return list(
        ExposedTokenRevocation.objects.filter(
            reference__startswith=PARTNER_REFERENCE_PREFIX,
            date_added__gte=since,
            notification_status__in=_UNNOTIFIED,
        )
        .order_by("reference")
        .values_list("reference", flat=True)
        .distinct()
    )


def _build_notice(rows: Sequence[ExposedTokenRevocation]) -> _Notice:
    first = rows[0]
    if first.token_kind:
        return _build_app_token_notice(rows)
    found_by_partner = first.reference.startswith(PARTNER_REFERENCE_PREFIX)
    org_name = org_slug = None
    project_slugs: dict[int, str | None] = {}
    if first.organization_id is None:
        user_ids = [first.user_id]
    else:
        organization = organization_service.get(id=first.organization_id)
        user_ids = []
        if organization is not None:
            org_name = organization.name
            org_slug = organization.slug
            user_ids = [
                member.user_id
                for member in organization_service.get_organization_owner_members(
                    organization_id=organization.id
                )
            ]
            # Project lookups route through the org's mapping, so skip them once it's gone.
            # Partner notices leave out where the token was last used.
            if not found_by_partner:
                project_slugs = {
                    project_id: _project_slug(organization.id, project_id)
                    for project_id in {row.project_last_used_id for row in rows}
                    if project_id is not None
                }
    recipients = User.objects.filter(id__in=user_ids, is_active=True).values_list(
        "email", flat=True
    )

    creators = dict(
        User.objects.filter(
            id__in={row.created_by_id for row in rows if row.created_by_id}
        ).values_list("id", "email")
    )
    tokens = [
        {
            "type": TOKEN_TYPE_LABELS[row.token_type],
            "name": None if found_by_partner else row.token_name,
            "last_characters": row.token_last_characters,
            "sha256": row.token_hash,
            "scopes": ", ".join(row.scopes),
            "created_at": row.token_date_added,
            "created_by": creators.get(row.created_by_id) if row.created_by_id else None,
            "last_used_at": None if found_by_partner else row.date_last_used,
            "last_used_project": project_slugs.get(row.project_last_used_id),
            "revoked_at": row.date_added,
        }
        for row in rows
    ]
    context = {
        "organization_name": org_name,
        "found_in_public_location": found_by_partner,
        "audit_log_url": absolute_uri(f"/settings/{org_slug}/audit-log/") if org_slug else None,
        "tokens": tokens,
        "manage_links": [
            {
                "label": MANAGE_LABELS[token_type],
                "url": absolute_uri(SETTINGS_PATHS[token_type].format(org_slug=org_slug)),
            }
            for token_type in SETTINGS_PATHS
            if any(row.token_type == token_type for row in rows)
            and (org_slug or token_type == AuthTokenType.USER)
        ],
    }
    return _Notice(
        recipients=[email for email in recipients if email],
        context=context,
        subject=_subject(context),
    )


def _app_token_template(row: ExposedTokenRevocation) -> str:
    if row.token_kind == ExposedTokenKind.INTERNAL_INTEGRATION:
        return "integration"
    if row.token_kind == ExposedTokenKind.SCIM:
        return "scim"
    if row.token_kind == ExposedTokenKind.PUBLIC_INTEGRATION:
        return "public-integration"
    # An OAuth client loses its whole authorization when a refresh token is reported.
    if row.action == ExposedTokenAction.EXPIRED:
        return "oauth-expired"
    return "oauth-revoked"


def _build_app_token_notice(rows: Sequence[ExposedTokenRevocation]) -> _Notice:
    """
    The notice for one kind of integration or OAuth token of one app.
    Integration notices go to the owners of `organization_id`: the installing
    org for internal and SCIM tokens, and the org that owns a public
    integration. OAuth notices go to the user.
    """
    first = rows[0]
    kind = first.token_kind
    assert kind is not None
    organization: RpcOrganization | None = None
    user_ids: list[int]
    if kind in _OAUTH_KINDS:
        user_ids = [first.user_id] if first.user_id else []
    else:
        organization, user_ids = _organization_and_owners(first.organization_id)
    recipients = User.objects.filter(id__in=user_ids, is_active=True).values_list(
        "email", flat=True
    )

    sentry_app = (
        SentryApp.with_deleted.get_or_none(id=first.sentry_app_id) if first.sentry_app_id else None
    )
    if sentry_app is not None:
        app_name = sentry_app.name
    else:
        application = ApiApplication.objects.get_or_none(id=first.application_id)
        app_name = application.name if application else "an application"
    installations = dict(
        SentryAppInstallation.with_deleted.filter(
            id__in={
                row.sentry_app_installation_id for row in rows if row.sentry_app_installation_id
            }
        ).values_list("id", "uuid")
    )
    scoping_org_names = {
        org_id: org.name if org else None
        for org_id in {row.scoping_organization_id for row in rows if row.scoping_organization_id}
        for org in [organization_service.get(id=org_id)]
    }
    org_slug = organization.slug if organization else None
    app_slug = sentry_app.slug if sentry_app else None
    manage_url = None
    if kind in _OAUTH_KINDS or (org_slug and app_slug):
        manage_url = absolute_uri(
            KIND_SETTINGS_PATHS[kind].format(org_slug=org_slug, app_slug=app_slug)
        )

    tokens = [
        {
            "type": KIND_LABELS.get(kind),
            "credential": (
                "Refresh token"
                if row.credential == ExposedTokenCredential.REFRESH
                else "Access token"
            ),
            "last_characters": row.token_last_characters,
            "sha256": row.token_hash,
            "scopes": ", ".join(row.scopes),
            "created_at": row.token_date_added,
            "revoked_at": row.date_added,
            "installation_uuid": installations.get(row.sentry_app_installation_id),
            "scoping_organization_name": scoping_org_names.get(row.scoping_organization_id),
        }
        for row in rows
    ]
    context = {
        "organization_name": organization.name if organization else None,
        "app_name": app_name,
        "audit_log_url": absolute_uri(f"/settings/{org_slug}/audit-log/") if org_slug else None,
        "tokens": tokens,
        "manage_label": KIND_MANAGE_LABELS[kind].format(app_name=app_name),
        "manage_url": manage_url,
    }
    template = _app_token_template(first)
    return _Notice(
        recipients=[email for email in recipients if email],
        context=context,
        subject=_app_token_subject(template, len(rows), organization, app_name),
        template=template,
    )


def _app_token_subject(
    template: str, count: int, organization: RpcOrganization | None, app_name: str
) -> str:
    org_name = " ".join(organization.name.split()) if organization else None
    app_name = " ".join(app_name.split())
    one = count == 1
    if template == "integration":
        tokens = "an exposed integration token" if one else "exposed integration tokens"
        return f"Sentry revoked {tokens} for {org_name}"
    if template == "scim":
        tokens = "an exposed SCIM token" if one else "exposed SCIM tokens"
        return f"Sentry revoked {tokens} for {org_name}"
    if template == "public-integration":
        tokens = "an exposed token" if one else "exposed tokens"
        return f"Sentry expired {tokens} for your integration {app_name}"
    if template == "oauth-expired":
        tokens = "an exposed access token" if one else "exposed access tokens"
        return f"Sentry expired {tokens} for {app_name}"
    return f"Sentry revoked {app_name}'s access to your account"


def _organization_and_owners(
    organization_id: int | None,
) -> tuple[RpcOrganization | None, list[int]]:
    organization = organization_service.get(id=organization_id) if organization_id else None
    if organization is None:
        return None, []
    owners = organization_service.get_organization_owner_members(organization_id=organization.id)
    return organization, [member.user_id for member in owners if member.user_id is not None]


def _project_slug(organization_id: int, project_id: int) -> str | None:
    project = project_service.get_by_id(organization_id=organization_id, id=project_id)
    return project.slug if project else None


def _subject(context: dict[str, Any]) -> str:
    plural = "s" if len(context["tokens"]) > 1 else ""
    if context["organization_name"]:
        # Naming the org shows the mail is about the recipient's own account.
        org_name = " ".join(context["organization_name"].split())
        return f"Sentry revoked exposed auth token{plural} for {org_name}"
    return f"Sentry revoked exposed personal auth token{plural}"


def _message(notice: _Notice) -> MessageBuilder:
    return MessageBuilder(
        subject=f"{settings.EMAIL_SUBJECT_PREFIX}{notice.subject}",
        template=f"sentry/emails/exposed-tokens/{notice.template}.txt",
        html_template=f"sentry/emails/exposed-tokens/{notice.template}.html",
        type="user.exposed-tokens-revoked",
        context=notice.context,
    )
