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
from django.db.models import Q
from django.utils import timezone

from sentry import options
from sentry.hybridcloud.services.organization_mapping import organization_mapping_service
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

# Revocations under references with this prefix came from a public self-report:
# someone submitted a token they found to the public revocation endpoint. Treated
# the same as a partner finding for notices, since both are "found in public" and
# the reporter is untrusted, so the notice must not leak the token's details.
SELF_REPORT_REFERENCE_PREFIX = "self-report:"

# Prefixes whose revocations were found exposed in a public location. Their
# notices leave out the token's name and last use.
FOUND_IN_PUBLIC_PREFIXES = (PARTNER_REFERENCE_PREFIX, SELF_REPORT_REFERENCE_PREFIX)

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


@dataclass(frozen=True)
class _AppNoticeSpec:
    """How a notice for integration or OAuth tokens is labeled, linked and titled."""

    manage_label: str
    # A public integration's path names the org that owns it, not the installing org.
    settings_path: str
    subject_one: str
    subject_many: str
    token_label: str | None = None


_DEVELOPER_SETTINGS_PATH = "/settings/{org_slug}/developer-settings/{app_slug}/"
_AUTHORIZATIONS_PATH = "/settings/account/authorizations/"

# Keyed by template. Integration and OAuth notices go out one per template,
# recipient and app.
_APP_NOTICES: dict[str, _AppNoticeSpec] = {
    "integration": _AppNoticeSpec(
        manage_label="Custom Integrations > {app_name}",
        settings_path=_DEVELOPER_SETTINGS_PATH,
        subject_one="Sentry revoked an exposed integration token for {org_name}",
        subject_many="Sentry revoked exposed integration tokens for {org_name}",
        token_label="Internal Integration Token",
    ),
    "scim": _AppNoticeSpec(
        manage_label="Custom Integrations > {app_name}",
        settings_path=_DEVELOPER_SETTINGS_PATH,
        subject_one="Sentry revoked an exposed SCIM token for {org_name}",
        subject_many="Sentry revoked exposed SCIM tokens for {org_name}",
        token_label="SCIM Token",
    ),
    "public-integration": _AppNoticeSpec(
        manage_label="Developer Settings > {app_name}",
        settings_path=_DEVELOPER_SETTINGS_PATH,
        subject_one="Sentry expired an exposed token for your integration {app_name}",
        subject_many="Sentry expired exposed tokens for your integration {app_name}",
        token_label="Integration access token",
    ),
    "oauth-expired": _AppNoticeSpec(
        manage_label="Authorized Applications",
        settings_path=_AUTHORIZATIONS_PATH,
        subject_one="Sentry expired an exposed access token for {app_name}",
        subject_many="Sentry expired exposed access tokens for {app_name}",
    ),
    "oauth-revoked": _AppNoticeSpec(
        manage_label="Authorized Applications",
        settings_path=_AUTHORIZATIONS_PATH,
        subject_one="Sentry revoked {app_name}'s access to your account",
        subject_many="Sentry revoked {app_name}'s access to your account",
    ),
}

_KIND_TEMPLATES: dict[str, str] = {
    ExposedTokenKind.INTERNAL_INTEGRATION: "integration",
    ExposedTokenKind.SCIM: "scim",
    ExposedTokenKind.PUBLIC_INTEGRATION: "public-integration",
}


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
        # The org's owners get org tokens and integration tokens, and the user gets
        # personal and OAuth tokens. App tokens get a notice per template and app,
        # except that an OAuth app's expired and revoked tokens share one.
        key: tuple[str | int | None, ...] = (
            ("org", row.organization_id) if row.organization_id else ("user", row.user_id)
        )
        if row.token_kind:
            notice = _KIND_TEMPLATES.get(row.token_kind, "oauth")
            key = (*key, notice, row.sentry_app_id or row.application_id)
        groups[key].append(row)
    return list(groups.values())


def unnotified_public_references(since: datetime) -> list[str]:
    """
    References for tokens found exposed in a public location (by a partner or a
    self-report) that have revocations since `since` whose owners haven't been
    notified yet.
    """
    found_in_public = Q()
    for prefix in FOUND_IN_PUBLIC_PREFIXES:
        found_in_public |= Q(reference__startswith=prefix)
    return list(
        ExposedTokenRevocation.objects.filter(
            found_in_public,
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
    found_in_public = first.reference.startswith(FOUND_IN_PUBLIC_PREFIXES)
    org_name = org_slug = None
    project_slugs: dict[int, str | None] = {}
    if first.organization_id is None:
        user_ids = [first.user_id]
    else:
        organization, user_ids = _organization_and_owners(first.organization_id)
        if organization is not None:
            org_name = organization.name
            org_slug = organization.slug
            # Project lookups route through the org's mapping, so skip them once it's gone.
            # Found-in-public notices leave out where the token was last used.
            if not found_in_public:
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
            "name": None if found_in_public else row.token_name,
            "last_characters": row.token_last_characters,
            "sha256": row.token_hash,
            "scopes": ", ".join(row.scopes),
            "created_at": row.token_date_added,
            "created_by": creators.get(row.created_by_id) if row.created_by_id else None,
            "last_used_at": None if found_in_public else row.date_last_used,
            "last_used_project": project_slugs.get(row.project_last_used_id),
            "revoked_at": row.date_added,
        }
        for row in rows
    ]
    context = {
        "organization_name": org_name,
        "found_in_public_location": found_in_public,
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


def _app_token_template(rows: Sequence[ExposedTokenRevocation]) -> str:
    first = rows[0]
    assert first.token_kind is not None
    if first.token_kind in _KIND_TEMPLATES:
        return _KIND_TEMPLATES[first.token_kind]
    # Once an OAuth app's authorization is revoked, its expired tokens don't matter:
    # the app has to be authorized again either way.
    if any(row.action == ExposedTokenAction.DELETED for row in rows):
        return "oauth-revoked"
    return "oauth-expired"


def _build_app_token_notice(rows: Sequence[ExposedTokenRevocation]) -> _Notice:
    """
    The notice for one kind of integration or OAuth token of one app.
    Integration notices go to the owners of `organization_id`: the installing
    org for internal and SCIM tokens, and the org that owns a public
    integration. OAuth notices go to the user.
    """
    first = rows[0]
    template = _app_token_template(rows)
    spec = _APP_NOTICES[template]
    organization: RpcOrganization | None = None
    user_ids: list[int]
    if first.organization_id:
        organization, user_ids = _organization_and_owners(first.organization_id)
    else:
        user_ids = [first.user_id] if first.user_id else []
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
        mapping.id: mapping.name
        for mapping in organization_mapping_service.get_many(
            organization_ids=list(
                {row.scoping_organization_id for row in rows if row.scoping_organization_id}
            )
        )
    }
    org_slug = organization.slug if organization else None
    app_slug = sentry_app.slug if sentry_app else None
    manage_url = None
    if "{org_slug}" not in spec.settings_path or (org_slug and app_slug):
        manage_url = absolute_uri(spec.settings_path.format(org_slug=org_slug, app_slug=app_slug))

    tokens = [
        {
            "type": spec.token_label,
            "credential": (
                "refresh token"
                if row.credential == ExposedTokenCredential.REFRESH
                else "access token"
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
        "manage_label": spec.manage_label.format(app_name=app_name),
        "manage_url": manage_url,
    }
    subject = spec.subject_one if len(rows) == 1 else spec.subject_many
    return _Notice(
        recipients=[email for email in recipients if email],
        context=context,
        subject=subject.format(
            org_name=_one_line(organization.name) if organization else None,
            app_name=_one_line(app_name),
        ),
        template=template,
    )


def _one_line(name: str) -> str:
    return " ".join(name.split())


def _organization_and_owners(
    organization_id: int | None,
) -> tuple[RpcOrganization | None, list[int]]:
    context = (
        organization_service.get_organization_by_id(
            id=organization_id, include_projects=False, include_teams=False
        )
        if organization_id
        else None
    )
    if context is None:
        return None, []
    organization = context.organization
    owners = organization_service.get_organization_owner_members(organization_id=organization.id)
    return organization, [member.user_id for member in owners if member.user_id is not None]


def _project_slug(organization_id: int, project_id: int) -> str | None:
    project = project_service.get_by_id(organization_id=organization_id, id=project_id)
    return project.slug if project else None


def _subject(context: dict[str, Any]) -> str:
    plural = "s" if len(context["tokens"]) > 1 else ""
    if context["organization_name"]:
        # Naming the org shows the mail is about the recipient's own account.
        org_name = _one_line(context["organization_name"])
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
