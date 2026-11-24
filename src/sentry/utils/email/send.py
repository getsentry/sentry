import logging
from collections.abc import Sequence
from typing import Any

from django.core import mail
from django.core.mail import EmailMultiAlternatives

from sentry import options
from sentry.utils import metrics

from .backend import get_mail_backend

logger = logging.getLogger("sentry.mail")


# POC: agent sandbox placeholder owners use this undeliverable domain.
AGENT_PLACEHOLDER_EMAIL_DOMAIN = "@agents.invalid"


def _is_agent_placeholder_only(message: EmailMultiAlternatives) -> bool:
    recipients = message.recipients()
    return bool(recipients) and all(
        r.lower().endswith(AGENT_PLACEHOLDER_EMAIL_DOMAIN) for r in recipients
    )


def send_messages(messages: Sequence[EmailMultiAlternatives], fail_silently: bool = False) -> int:
    # Unclaimed agent sandboxes never send mail; their only member is a placeholder.
    dropped = [m for m in messages if _is_agent_placeholder_only(m)]
    if dropped:
        metrics.incr("email.agent_sandbox_dropped", len(dropped), skip_internal=False)
        logger.info(
            "mail.agent_sandbox_dropped",
            extra={"subjects": [m.subject for m in dropped]},
        )
        messages = [m for m in messages if not _is_agent_placeholder_only(m)]
        if not messages:
            return 0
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
