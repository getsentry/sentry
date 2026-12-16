from __future__ import annotations

from slack_sdk.models.blocks import MarkdownTextObject, SectionBlock

from sentry.constants import ObjectStatus
from sentry.inbox.notebook import NOTEBOOK
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.slack.utils.escape import escape_slack_text
from sentry.models.organization import Organization
from sentry.notebooks.models import Notebook
from sentry.notifications.platform.registry import renderer_registry
from sentry.notifications.platform.renderer import NotificationRenderer
from sentry.notifications.platform.slack.provider import SlackRenderable
from sentry.notifications.platform.templates.notebook import (
    OPEN_LABEL,
    PARTICIPANT_ADDED_TEXT,
    REPLY_LABEL,
    NotebookMentioned,
    NotebookNotificationData,
    get_comment_excerpt,
    get_mention_lead,
)
from sentry.notifications.platform.threading import ThreadingService
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.seer.entrypoints.slack.investigation import (
    build_investigation_metadata,
    can_post_work_object,
    get_visible_announcement_url,
)

# A zero-width space: Slack still previews a link labelled with it, but shows no link text.
INVISIBLE_LABEL = "\u200b"


@renderer_registry.register(
    NotificationProviderKey.SLACK,
    sources=[NotificationSource.NOTEBOOK_MENTIONED, NotificationSource.NOTEBOOK_PARTICIPANT_ADDED],
)
class NotebookSlackRenderer(NotificationRenderer[SlackRenderable]):
    """
    A short line of copy, then the investigation: a link to its channel thread if the
    recipient can see it, or else its card. Later messages in the same direct message thread
    are the copy and a link alone, since the thread's first message already shows the
    investigation.
    """

    @classmethod
    def render[DataT: NotificationData](
        cls,
        *,
        data: DataT,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> SlackRenderable:
        if not isinstance(data, NotebookNotificationData):
            raise ValueError(f"NotebookSlackRenderer does not support {data.__class__.__name__}")

        url = link_decorator.decorate_url(data.url)
        label = REPLY_LABEL if isinstance(data, NotebookMentioned) else OPEN_LABEL
        lead = cls._render_lead(data)
        fallback = rendered_template.subject_text
        notebook, integration = cls._get_investigation(data)
        if notebook is None or integration is None or data.slack_user_id is None:
            return cls._message(
                f"{lead}\n<{url}|{escape_slack_text(data.notebook_title)}>", fallback
            )

        if cls._is_reply(notebook=notebook, integration=integration, user_id=data.slack_user_id):
            return cls._message(f"{lead} <{url}|{label}>", fallback)

        announcement_url = get_visible_announcement_url(
            investigation=notebook, integration_id=integration.id, slack_user_id=data.slack_user_id
        )
        if announcement_url is not None:
            # Slack previews the link as the channel's message, for people who can see it. The
            # invisible label hides the link itself, so only the preview shows.
            return {
                **cls._message(f"{lead}\n<{announcement_url}|{INVISIBLE_LABEL}>", fallback),
                "unfurl_links": True,
            }

        if can_post_work_object(organization=notebook.organization, integration=integration):
            return {
                **cls._message(lead, fallback),
                # The card links to the inbox event, like the rest of the notification.
                "metadata": build_investigation_metadata(
                    investigation=notebook, integration=integration, url=url
                ),
            }

        return cls._message(f"{lead}\n<{url}|{escape_slack_text(data.notebook_title)}>", fallback)

    @classmethod
    def _render_lead(cls, data: NotebookNotificationData) -> str:
        if not isinstance(data, NotebookMentioned):
            return f"*{PARTICIPANT_ADDED_TEXT}*"
        mention = escape_slack_text(get_mention_lead(data))
        excerpt = get_comment_excerpt(data)
        if excerpt is None:
            return f"*{mention}*"
        return f"*{mention}:* “{escape_slack_text(excerpt)}”"

    @classmethod
    def _message(cls, text: str, fallback: str) -> SlackRenderable:
        return {
            "blocks": [SectionBlock(text=MarkdownTextObject(text=text))],
            # Push notifications and screen readers show this instead of the blocks.
            "text": fallback,
        }

    @classmethod
    def _get_investigation(
        cls, data: NotebookNotificationData
    ) -> tuple[Notebook | None, RpcIntegration | None]:
        if data.notebook_id is None or data.slack_integration_id is None:
            return None, None
        notebook = Notebook.objects.get_or_none(
            id=data.notebook_id, organization_id=data.organization_id
        )
        if notebook is None:
            return None, None
        # Keep the cached organization, so feature checks don't load it again.
        notebook.organization = Organization.objects.get_from_cache(id=data.organization_id)
        integration = integration_service.get_integration(
            integration_id=data.slack_integration_id,
            organization_id=data.organization_id,
            status=ObjectStatus.ACTIVE,
        )
        return notebook, integration

    @classmethod
    def _is_reply(cls, *, notebook: Notebook, integration: RpcIntegration, user_id: str) -> bool:
        thread_key = NOTEBOOK.get_thread_key(subject=notebook)
        return (
            ThreadingService.resolve(
                threading_lookup={
                    "key_type": thread_key.key_type,
                    "key_data": thread_key.key_data,
                    "provider_key": NotificationProviderKey(integration.provider),
                    "target_id": user_id,
                }
            )
            is not None
        )
