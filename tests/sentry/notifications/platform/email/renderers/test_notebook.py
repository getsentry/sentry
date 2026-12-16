from sentry.notifications.platform.email.provider import EmailNotificationProvider
from sentry.notifications.platform.email.renderers.notebook import NotebookEmailRenderer
from sentry.notifications.platform.templates.notebook import (
    NotebookMentioned,
    NotebookMentionedTemplate,
    NotebookNotificationData,
    NotebookParticipantAdded,
    NotebookParticipantAddedTemplate,
)
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import NotificationProviderKey
from sentry.testutils.cases import TestCase


class NotebookEmailRendererTest(TestCase):
    def setUp(self) -> None:
        self.notebook = self.create_notebook(
            organization=self.organization,
            title="Checkout is slow",
            summary="A slow query blocked checkout",
        )

    def html(self, data: NotebookNotificationData) -> str:
        if isinstance(data, NotebookMentioned):
            rendered_template = NotebookMentionedTemplate().render(data)
        else:
            assert isinstance(data, NotebookParticipantAdded)
            rendered_template = NotebookParticipantAddedTemplate().render(data)
        email = NotebookEmailRenderer.render(
            data=data,
            rendered_template=rendered_template,
            link_decorator=NotificationLinkDecorator(
                data=data, provider=NotificationProviderKey.EMAIL
            ),
        )
        ((html, mimetype),) = email.alternatives
        assert mimetype == "text/html"
        assert isinstance(html, str)
        return html

    def test_is_registered_for_notebook_emails(self) -> None:
        for data in (
            NotebookMentionedTemplate.example_data,
            NotebookParticipantAddedTemplate.example_data,
        ):
            assert EmailNotificationProvider.get_renderer(data=data) is NotebookEmailRenderer

    def test_participant_added_draws_the_investigation_card(self) -> None:
        html = self.html(
            NotebookParticipantAdded(
                organization_id=self.organization.id,
                notebook_id=self.notebook.id,
                notebook_title=self.notebook.title,
                url="http://testserver/inbox/notebook/1/",
                settings_url="http://testserver/settings/account/notifications/inbox/",
            )
        )

        assert "been added as a participant to an investigation." in html
        assert "Checkout is slow" in html
        assert "Investigation in Sentry" in html
        assert "A slow query blocked checkout" in html
        assert "Draft" in html
        assert "Open in Sentry" in html
        assert "Manage Preferences" in html

    def test_mention_quotes_the_comment(self) -> None:
        html = self.html(
            NotebookMentioned(
                organization_id=self.organization.id,
                notebook_id=self.notebook.id,
                notebook_title=self.notebook.title,
                url="http://testserver/inbox/notebook/1/",
                settings_url="http://testserver/settings/account/notifications/inbox/",
                actor_name="Jane Doe",
                comment_text="Is it <the> deploy?",
            )
        )

        assert "Jane Doe mentioned you:" in html
        assert "Is it &lt;the&gt; deploy?" in html
        assert "Reply in Sentry" in html

    def test_example_data_keeps_the_default_email(self) -> None:
        html = self.html(NotebookMentionedTemplate.example_data)

        assert "Investigation in Sentry" not in html
        assert "Jane Doe mentioned you in Checkout latency spike" in html
