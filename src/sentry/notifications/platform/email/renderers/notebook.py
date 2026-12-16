from __future__ import annotations

from django.utils.safestring import mark_safe

from sentry.integrations.slack.work_objects.investigations import get_investigation_card_fields
from sentry.notebooks.models import Notebook
from sentry.notifications.platform.email.provider import EmailRenderable, EmailRenderer
from sentry.notifications.platform.registry import renderer_registry
from sentry.notifications.platform.templates.notebook import (
    OPEN_LABEL,
    PARTICIPANT_ADDED_TEXT,
    REPLY_LABEL,
    NotebookMentioned,
    NotebookNotificationData,
    get_comment_excerpt,
    get_mention_lead,
)
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.utils.email.message_builder import inline_css
from sentry.web.helpers import render_to_string


@renderer_registry.register(
    NotificationProviderKey.EMAIL,
    sources=[NotificationSource.NOTEBOOK_MENTIONED, NotificationSource.NOTEBOOK_PARTICIPANT_ADDED],
)
class NotebookEmailRenderer(EmailRenderer):
    """
    Renders the HTML part with a card like the investigation's Slack card. The subject, headers
    and plain-text part come from the default email renderer.
    """

    @classmethod
    def render[DataT: NotificationData](
        cls,
        *,
        data: DataT,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> EmailRenderable:
        if not isinstance(data, NotebookNotificationData):
            raise ValueError(f"NotebookEmailRenderer does not support {data.__class__.__name__}")

        # The service only decorates links for default renderers, and the plain-text part is
        # rendered from the template's blocks.
        rendered_template = link_decorator.decorate_rendered_template(rendered_template)
        email = super().render(
            data=data, rendered_template=rendered_template, link_decorator=link_decorator
        )
        notebook = (
            Notebook.objects.get_or_none(id=data.notebook_id, organization_id=data.organization_id)
            if data.notebook_id is not None
            else None
        )
        if notebook is None:
            # Examples, and investigations deleted since: the default email still makes sense.
            return email

        if isinstance(data, NotebookMentioned):
            lead = get_mention_lead(data) + (":" if data.comment_text else "")
            comment = get_comment_excerpt(data)
            action_label = REPLY_LABEL
        else:
            lead, comment, action_label = PARTICIPANT_ADDED_TEXT, None, OPEN_LABEL
        html = render_to_string(
            template="sentry/emails/platform/notebook.html",
            context={
                "lead": lead,
                "comment": comment,
                "card": get_investigation_card_fields(notebook),
                "url": link_decorator.decorate_url(data.url),
                "action_label": action_label,
                "footer": mark_safe(
                    cls.render_text_blocks_to_html_string(rendered_template.footer_blocks)
                ),
            },
        )
        email.alternatives = []
        email.attach_alternative(inline_css(html), "text/html")
        return email
