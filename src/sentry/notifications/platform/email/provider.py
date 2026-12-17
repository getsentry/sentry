import mistune
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.core.mail.message import make_msgid
from django.utils.html import escape
from django.utils.safestring import mark_safe

from sentry import options
from sentry.notifications.platform.provider import (
    NotificationProvider,
    SendResult,
    SendSuccessResult,
)
from sentry.notifications.platform.registry import provider_registry
from sentry.notifications.platform.renderer import NotificationRenderer
from sentry.notifications.platform.target import GenericNotificationTarget
from sentry.notifications.platform.threading import ThreadContext
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    LinkTextBlock,
    MarkdownSection,
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSection,
    NotificationSectionType,
    NotificationTarget,
    NotificationTargetResourceType,
    NotificationTextBlock,
    NotificationTextBlockType,
    join_rendered_text,
)
from sentry.organizations.services.organization.model import RpcOrganizationSummary
from sentry.utils.email.address import get_from_email_domain
from sentry.utils.email.message_builder import inline_css
from sentry.utils.email.sanitize import strip_control_chars
from sentry.utils.email.send import send_messages
from sentry.web.helpers import render_to_string

DEFAULT_EMAIL_HTML_PATH = "sentry/emails/platform/default.html"
DEFAULT_EMAIL_TEXT_PATH = "sentry/emails/platform/default.txt"

type EmailRenderable = EmailMultiAlternatives


class EmailRenderer(NotificationRenderer[EmailRenderable]):
    @classmethod
    def render[DataT: NotificationData](
        cls,
        *,
        data: DataT,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> EmailRenderable:
        html_body_blocks = cls.render_body_blocks_to_html_string(rendered_template.body)
        txt_body_blocks = cls.render_body_blocks_to_txt_string(rendered_template.body)

        # Email doesn't support rich text in subjects (obviously, lol)
        subject = cls._format_subject(rendered_template)
        email_subject = cls._format_subject(rendered_template, for_header=True)
        footer_html = mark_safe(
            cls.render_text_blocks_to_html_string(rendered_template.footer_blocks)
        )
        footer_txt = cls.render_text_blocks_to_txt_string(rendered_template.footer_blocks)

        email_context = {
            "subject": subject,
            "actions": [(action.label, action.link) for action in rendered_template.actions],
            "chart_url": rendered_template.chart.url if rendered_template.chart else None,
            "chart_alt_text": rendered_template.chart.alt_text if rendered_template.chart else None,
        }

        html_email_context = {**email_context, "body": html_body_blocks, "footer": footer_html}
        txt_email_context = {**email_context, "body": txt_body_blocks, "footer": footer_txt}

        html_body = inline_css(
            render_to_string(
                template=(rendered_template.email_html_path or DEFAULT_EMAIL_HTML_PATH),
                context=html_email_context,
            )
        )
        txt_body = render_to_string(
            template=(rendered_template.email_text_path or DEFAULT_EMAIL_TEXT_PATH),
            context=txt_email_context,
        )
        # Required by RFC 2822 (https://www.rfc-editor.org/rfc/rfc2822.html)
        headers = dict(rendered_template.email_headers or {})
        headers.setdefault("Message-Id", make_msgid(domain=get_from_email_domain()))
        if settings.SENTRY_MAIL_ENABLE_REPLIES and "X-Sentry-Reply-To" in headers:
            headers["Reply-To"] = headers["X-Sentry-Reply-To"]

        email = EmailMultiAlternatives(
            subject=email_subject,
            body=txt_body,
            # TODO(ecosystem): Potentially allow templates to configure more attributes of emails
            from_email=options.get("mail.from"),
            to=None,
            cc=None,
            bcc=None,
            reply_to=None,
            # TODO(ecosystem): Ensure we add the List-Unsubscribe header
            headers=headers,
        )
        email.attach_alternative(html_body, "text/html")
        return email

    @classmethod
    def _format_subject(
        cls, rendered_template: NotificationRenderedTemplate, *, for_header: bool = False
    ) -> str:
        prefix = rendered_template.email_subject_prefix or ""
        if for_header and rendered_template.email_subject is not None:
            subject = f"{prefix}{rendered_template.email_subject}"
        else:
            subject = f"{prefix}{rendered_template.subject_text}"
        # Avoid BadHeaderError while preserving text from multi-line subjects.
        return strip_control_chars(" ".join(subject.splitlines()))

    @classmethod
    def render_body_blocks_to_html_string(cls, body: list[NotificationSection]) -> str:
        body_blocks = []
        for block in body:
            if block.type == NotificationSectionType.PARAGRAPH:
                safe_content = cls.render_text_blocks_to_html_string(block.blocks)
                body_blocks.append(f"<p>{safe_content}</p>")
            elif block.type == NotificationSectionType.CODE_BLOCK:
                safe_content = cls.render_text_blocks_to_html_string(block.blocks)
                body_blocks.append(f"<pre><code>{safe_content}</code></pre>")
            elif block.type == NotificationSectionType.BLOCK_QUOTE:
                safe_content = cls.render_text_blocks_to_html_string(block.blocks)
                body_blocks.append(f"<blockquote>{safe_content}</blockquote>")
            elif block.type == NotificationSectionType.MARKDOWN:
                # Escapes raw HTML and drops unsafe link schemes, such as javascript:.
                html = mistune.markdown(MarkdownSection.render_blocks(block.blocks), escape=True)
                assert isinstance(html, str)
                body_blocks.append(html)

        return mark_safe("".join(body_blocks))

    @classmethod
    def render_text_blocks_to_html_string(cls, blocks: list[NotificationTextBlock]) -> str:
        texts: list[str] = []
        for block in blocks:
            # Escape user content to prevent XSS
            escaped_text = escape(block.text)

            if block.type == NotificationTextBlockType.PLAIN_TEXT:
                texts.append(block.add_affixes(escaped_text, escape))
            elif block.type == NotificationTextBlockType.BOLD_TEXT:
                texts.append(block.add_affixes(f"<strong>{escaped_text}</strong>", escape))
            elif block.type == NotificationTextBlockType.ITALIC_TEXT:
                texts.append(block.add_affixes(f"<em>{escaped_text}</em>", escape))
            elif block.type == NotificationTextBlockType.CODE:
                texts.append(block.add_affixes(f"<code>{escaped_text}</code>", escape))
            elif block.type == NotificationTextBlockType.LINK and isinstance(block, LinkTextBlock):
                escaped_url = escape(block.url)
                texts.append(
                    block.add_affixes(f'<a href="{escaped_url}">{escaped_text}</a>', escape)
                )
            elif block.type == NotificationTextBlockType.LINE_BREAK:
                texts.append("<br>")

        return join_rendered_text(texts, line_break="<br>")

    @classmethod
    def render_body_blocks_to_txt_string(cls, blocks: list[NotificationSection]) -> str:
        body_blocks = []
        for block in blocks:
            if block.type == NotificationSectionType.PARAGRAPH:
                body_blocks.append(f"\n{cls.render_text_blocks_to_txt_string(block.blocks)}")
            elif block.type == NotificationSectionType.CODE_BLOCK:
                body_blocks.append(f"\n```{cls.render_text_blocks_to_txt_string(block.blocks)}```")
            elif block.type == NotificationSectionType.BLOCK_QUOTE:
                body_blocks.append(f"\n> {cls.render_text_blocks_to_txt_string(block.blocks)}")
            elif block.type == NotificationSectionType.MARKDOWN:
                body_blocks.append(f"\n{MarkdownSection.render_blocks(block.blocks)}")
        return " ".join(body_blocks)

    @classmethod
    def render_text_blocks_to_txt_string(cls, blocks: list[NotificationTextBlock]) -> str:
        texts = []
        for block in blocks:
            if block.type == NotificationTextBlockType.PLAIN_TEXT:
                texts.append(block.add_affixes(block.text))
            elif block.type == NotificationTextBlockType.BOLD_TEXT:
                texts.append(block.add_affixes(f"**{block.text}**"))
            elif block.type == NotificationTextBlockType.ITALIC_TEXT:
                texts.append(block.add_affixes(f"_{block.text}_"))
            elif block.type == NotificationTextBlockType.CODE:
                texts.append(block.add_affixes(f"`{block.text}`"))
            elif block.type == NotificationTextBlockType.LINK and isinstance(block, LinkTextBlock):
                texts.append(block.add_affixes(f"{block.text} ({block.url})"))
            elif block.type == NotificationTextBlockType.LINE_BREAK:
                texts.append("\n")
        return join_rendered_text(texts)


@provider_registry.register(NotificationProviderKey.EMAIL)
class EmailNotificationProvider(NotificationProvider[EmailRenderable]):
    key = NotificationProviderKey.EMAIL
    default_renderer = EmailRenderer
    target_class = GenericNotificationTarget
    target_resource_types = [NotificationTargetResourceType.EMAIL]

    @classmethod
    def is_available(cls, *, organization: RpcOrganizationSummary | None = None) -> bool:
        return True

    @classmethod
    def send(
        cls,
        *,
        target: NotificationTarget,
        renderable: EmailRenderable,
        thread_context: ThreadContext | None = None,
    ) -> SendResult:
        email = renderable
        email.to = [target.resource_id]

        if thread_context is not None:
            return cls._send_with_threading(email=email, thread_context=thread_context)

        send_messages([email])
        return SendSuccessResult(provider_message_id=email.extra_headers.get("Message-Id"))

    @classmethod
    def _send_with_threading(
        cls, *, email: EmailRenderable, thread_context: ThreadContext
    ) -> SendResult:
        # The first message's Message-Id is the thread root. Replies point at it, so mail clients
        # group them; reply_broadcast has no email equivalent.
        thread_identifier = (
            thread_context.thread.thread_identifier if thread_context.thread else None
        )
        if thread_identifier is not None:
            email.extra_headers["In-Reply-To"] = thread_identifier
            email.extra_headers["References"] = thread_identifier

        send_messages([email])
        return SendSuccessResult(
            provider_message_id=email.extra_headers.get("Message-Id"),
            is_threaded=True,
            thread_identifier=thread_identifier,
        )
