from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from django.utils import timezone

from sentry.auth.principal import RequestPrincipal
from sentry.users.services.user.model import RpcUser
from sentry.utils.email import MessageBuilder

if TYPE_CHECKING:
    from sentry.users.models.user import User


class SecurityEmailAccount(Protocol):
    """The minimal account shape a security email needs.

    Hard deletion removes the User row before the email is sent, so that flow has
    no User or RpcUser left to pass. It supplies a stand-in instead. Only `id`
    (logging) and `email` (recipient and template body) are ever read.
    """

    @property
    def id(self) -> int: ...

    @property
    def email(self) -> str: ...


def generate_security_email(
    account: User | RpcUser | SecurityEmailAccount,
    type: str,
    actor: RequestPrincipal,
    ip_address: str,
    context: Mapping[str, Any] | None = None,
    current_datetime: datetime | None = None,
) -> MessageBuilder:
    if current_datetime is None:
        current_datetime = timezone.now()

    subject = "Security settings changed"
    if type == "mfa-removed":
        assert context is not None
        assert "authenticator" in context
        template = "sentry/emails/mfa-removed.txt"
        html_template = "sentry/emails/mfa-removed.html"
    elif type == "mfa-added":
        assert context is not None
        assert "authenticator" in context
        template = "sentry/emails/mfa-added.txt"
        html_template = "sentry/emails/mfa-added.html"
    elif type == "password-changed":
        template = "sentry/emails/password-changed.txt"
        html_template = "sentry/emails/password-changed.html"
    elif type == "recovery-codes-regenerated":
        template = "sentry/emails/recovery-codes-regenerated.txt"
        html_template = "sentry/emails/recovery-codes-regenerated.html"
    elif type == "api-token-generated":
        template = "sentry/emails/api-token-generated.txt"
        html_template = "sentry/emails/api-token-generated.html"
    elif type == "token-organizations-added":
        assert context is not None
        assert "organizations" in context
        template = "sentry/emails/token-organizations-added.txt"
        html_template = "sentry/emails/token-organizations-added.html"
    elif type == "org-auth-token-created":
        template = "sentry/emails/org-auth-token-created.txt"
        html_template = "sentry/emails/org-auth-token-created.html"
    elif type == "oauth-application-created":
        assert context is not None
        assert "application" in context
        subject = "New API application in your Sentry account"
        template = "sentry/emails/oauth-application-created.txt"
        html_template = "sentry/emails/oauth-application-created.html"
    elif type == "oauth-application-authorized":
        assert context is not None
        assert "application" in context
        subject = "An application has new access to your Sentry account"
        template = "sentry/emails/oauth-application-authorized.txt"
        html_template = "sentry/emails/oauth-application-authorized.html"
    elif type == "user.removed":
        subject = "Your Sentry account has been deleted"
        template = "sentry/emails/user-deleted.txt"
        html_template = "sentry/emails/user-deleted.html"
    elif type == "user.deactivated":
        subject = "Your Sentry account has been deactivated"
        template = "sentry/emails/user-deactivated.txt"
        html_template = "sentry/emails/user-deactivated.html"
    else:
        raise ValueError(f"unknown type: {type}")

    new_context = {
        "account": account,
        "actor": actor,
        "ip_address": ip_address,
        "datetime": current_datetime,
    }
    if context:
        new_context.update(context)

    return MessageBuilder(
        subject=subject,
        context=new_context,
        template=template,
        html_template=html_template,
        type=type,
    )
