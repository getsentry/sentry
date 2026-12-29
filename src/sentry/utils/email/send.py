import logging
from collections.abc import Sequence
from typing import Any

from django.conf import settings
from django.core import mail
from django.core.mail import EmailMultiAlternatives

from sentry import options
from sentry.silo.base import SiloMode
from sentry.utils import json, metrics

from .backend import get_mail_backend

logger = logging.getLogger("sentry.mail")

SMTPAPI_HEADER = "X-SMTPAPI"
UNKNOWN_SENDER_REGION = "unknown"


def get_sender_region() -> str:
    """
    Name of the region sending mail from this instance.

    Control returns "control" and cells return their local cell. Single-tenant
    instances have no local cell, so they return their customer ID. Anything
    else returns "unknown".
    """
    if SiloMode.get_current_mode() == SiloMode.CONTROL:
        return "control"
    return settings.SENTRY_LOCAL_CELL or settings.CUSTOMER_ID or UNKNOWN_SENDER_REGION


def tag_sender_region(message: EmailMultiAlternatives, region: str) -> None:
    """
    Add the sending region to the message's X-SMTPAPI unique_args.

    SendGrid echoes unique_args back on every event webhook call, so delivery
    events can be attributed to the region that sent the mail. Merges into any
    X-SMTPAPI header a caller already set (most set a category) and leaves an
    existing sender_region alone. An unparsable header is left untouched.
    """
    raw = message.extra_headers.get(SMTPAPI_HEADER)
    if raw:
        try:
            smtpapi = json.loads(raw)
        except ValueError:
            logger.warning("mail.smtpapi.invalid", extra={"header": raw[:200]})
            return
    else:
        smtpapi = {}
    if not isinstance(smtpapi, dict):
        return
    unique_args = smtpapi.setdefault("unique_args", {})
    if not isinstance(unique_args, dict):
        return
    unique_args.setdefault("sender_region", region)
    message.extra_headers[SMTPAPI_HEADER] = json.dumps(smtpapi)


def send_messages(messages: Sequence[EmailMultiAlternatives], fail_silently: bool = False) -> int:
    region = get_sender_region()
    for message in messages:
        tag_sender_region(message, region)

    try:
        connection = get_connection(fail_silently=fail_silently)
        sent = connection.send_messages(messages)
    except Exception as e:
        metrics.incr(
            "email.sent",
            len(messages),
            skip_internal=False,
            tags={"success": False, "error_type": type(e).__name__},
        )
        raise
    metrics.incr("email.sent", sent, skip_internal=False, tags={"success": True})
    failed = len(messages) - sent
    if failed > 0:
        metrics.incr("email.sent", failed, skip_internal=False, tags={"success": False})
        logger.info(
            "mail.sent.failure",
            extra={
                "message_count": len(messages),
                "sent": sent,
            },
        )

    for message in messages:
        extra = {
            "message_id": message.extra_headers["Message-Id"],
            "size": len(message.message().as_bytes()),
        }
        logger.info("mail.sent", extra=extra)
    return sent


def get_connection(fail_silently: bool = False) -> Any:
    """Gets an SMTP connection using our OptionsStore."""
    return mail.get_connection(
        backend=get_mail_backend(),
        host=options.get("mail.host"),
        port=options.get("mail.port"),
        username=options.get("mail.username"),
        password=options.get("mail.password"),
        use_tls=options.get("mail.use-tls"),
        use_ssl=options.get("mail.use-ssl"),
        timeout=options.get("mail.timeout"),
        fail_silently=fail_silently,
    )


def send_mail(
    subject: str,
    message: str,
    from_email: str,
    recipient_list: Sequence[str],
    fail_silently: bool = False,
    **kwargs: Any,
) -> int:
    """
    Wrapper that forces sending mail through our connection.
    Uses EmailMessage class which has more options than the simple send_mail
    """
    return mail.EmailMessage(
        subject,
        message,
        from_email,
        recipient_list,
        connection=get_connection(fail_silently=fail_silently),
        **kwargs,
    ).send(fail_silently=fail_silently)
