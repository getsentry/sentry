from typing import Any

from django.core.mail import EmailMultiAlternatives

from sentry.notifications.platform.email.provider import EmailNotificationProvider
from sentry.notifications.platform.email.renderers.deploy import DeployEmailRenderer
from sentry.notifications.platform.service import NotificationService
from sentry.notifications.platform.templates.deploy import DeployReleaseData, DeployReleaseTemplate
from sentry.notifications.platform.types import NotificationSource
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options

COMMIT_URL = "https://github.com/getsentry/sentry/commit/a1b2c3d4e5f6"
PULL_REQUEST_URL = "https://github.com/getsentry/sentry/pull/101"
LINK_STYLE = 'style="font-weight: 500; color: #4674ca; text-decoration: none"'


class DeployEmailRendererTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.release_url = self.organization.absolute_url(
            f"/organizations/{self.organization.slug}/releases/v1.0.0/", query="project=1"
        )

    def create_data(self, **overrides: Any) -> DeployReleaseData:
        return DeployReleaseTemplate.example_data.copy(
            update={
                "organization_id": self.organization.id,
                "release_projects": [
                    {
                        "project_slug": "backend",
                        "release_url": self.release_url,
                        "resolved_issue_count": 2,
                    }
                ],
                "repo_name_to_commits": {
                    "getsentry/sentry": [
                        {
                            "author_name": "Alice Example",
                            "date": "2026-01-01T06:00:40+00:00",
                            "sha": "a1b2c3d",
                            "message": "fix(auth): Correct the OAuth redirect URL (#101)",
                            "url": COMMIT_URL,
                            "pull_request_url": PULL_REQUEST_URL,
                        }
                    ]
                },
                **overrides,
            }
        )

    def render(self, data: DeployReleaseData) -> tuple[str, str]:
        email, _ = NotificationService.render_template(
            data=data, template=DeployReleaseTemplate(), provider=EmailNotificationProvider
        )
        assert isinstance(email, EmailMultiAlternatives)
        ((html, mimetype),) = email.alternatives
        assert mimetype == "text/html"
        assert isinstance(html, str)
        assert isinstance(email.body, str)
        return html, email.body

    def test_is_registered_for_deploy_emails(self) -> None:
        assert (
            EmailNotificationProvider.get_renderer(data=self.create_data()) is DeployEmailRenderer
        )

    def test_renders_projects_and_commits(self) -> None:
        html, text = self.render(self.create_data())

        assert "Version v1.0.0 was deployed to production" in html
        assert "2 Issues expected to be resolved" in html
        assert "fix(auth): Correct the OAuth redirect URL" in html
        assert f'(<a href="{PULL_REQUEST_URL}" {LINK_STYLE}>#101</a>)' in html
        assert f'<a href="{COMMIT_URL}" class="commit-id"' in html
        # Letter avatar with the author's initials
        assert ">AE</span>" in html
        assert "Notify #feed-deploys via Slack" in html
        # The plain-text part is still built from the template's blocks.
        assert "Release `v1.0.0` has been deployed to the production environment." in text

    def test_renders_repository_setup_without_commits(self) -> None:
        html, _ = self.render(self.create_data(repo_name_to_commits={}))

        assert "Deploy emails are better with commit data" in html
        assert "Connect a repository" in html
        assert "Commits</h6>" not in html

    @override_options({"notifications.tracking.sources": [NotificationSource.DEPLOY_RELEASE]})
    def test_tracks_sentry_links(self) -> None:
        data = self.create_data()

        html, text = self.render(data)

        tracking = f"referrer=deploy-release-email&amp;notification_uuid={data.notification_uuid}"
        assert f"project=1&amp;{tracking}" in html
        assert f"notification_uuid={data.notification_uuid}" in text
        assert f'href="{COMMIT_URL}"' in html
