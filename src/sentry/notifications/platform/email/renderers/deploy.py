from __future__ import annotations

from typing import Any

import meteorjson as orjson
from sentry_relay.processing import parse_release

from sentry.notifications.platform.email.provider import EmailRenderable, EmailRenderer
from sentry.notifications.platform.registry import renderer_registry
from sentry.notifications.platform.templates.deploy import (
    DeployReleaseCommit,
    DeployReleaseData,
    get_commit_pull_request,
)
from sentry.notifications.platform.templates.utils import format_datetime
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.utils.avatar import get_email_avatar
from sentry.utils.email.message_builder import inline_css
from sentry.web.helpers import render_to_string

AVATAR_SIZE = 36


@renderer_registry.register(
    NotificationProviderKey.EMAIL, sources=[NotificationSource.DEPLOY_RELEASE]
)
class DeployEmailRenderer(EmailRenderer):
    """
    Renders the HTML part with project and commit tables. The subject, headers and plain-text
    part come from the default email renderer.
    """

    @classmethod
    def render[DataT: NotificationData](
        cls,
        *,
        data: DataT,
        rendered_template: NotificationRenderedTemplate,
        link_decorator: NotificationLinkDecorator,
    ) -> EmailRenderable:
        if not isinstance(data, DeployReleaseData):
            raise ValueError(f"DeployEmailRenderer does not support {data.__class__.__name__}")

        # The service only decorates links for default renderers, and the plain-text part is
        # rendered from the template's blocks.
        email = super().render(
            data=data,
            rendered_template=link_decorator.decorate_rendered_template(rendered_template),
            link_decorator=link_decorator,
        )
        html = render_to_string(
            template="sentry/emails/platform/deploy.html",
            context=cls._build_context(data=data, link_decorator=link_decorator),
        )
        email.alternatives = []
        email.attach_alternative(inline_css(html), "text/html")
        return email

    @classmethod
    def _build_context(
        cls, *, data: DeployReleaseData, link_decorator: NotificationLinkDecorator
    ) -> dict[str, Any]:
        def decorate(url: str | None) -> str | None:
            return link_decorator.decorate_url(url) if url else None

        projects = [
            {
                "slug": rp["project_slug"],
                "release_url": decorate(rp["release_url"]),
                "resolved_issue_count": rp["resolved_issue_count"],
            }
            for rp in data.release_projects
        ]
        return {
            "version_parsed": parse_release(data.version, json_loads=orjson.loads)["description"],
            "environment": data.environment_name,
            "date": format_datetime(data.date) if data.date else None,
            "commit_count": data.commit_count,
            "author_count": data.author_count,
            "file_count": data.file_count,
            "project_count": len(data.release_projects),
            "projects": projects,
            "link": projects[0]["release_url"] if projects else None,
            "repos": [
                {"name": name, "commits": [cls._build_commit(commit) for commit in commits]}
                for name, commits in data.repo_name_to_commits.items()
            ],
            "setup_repo_link": decorate(data.repo_setup_link),
            "alert_name": data.alert_name,
            "alert_url": decorate(data.alert_url),
            "notification_settings_link": decorate(data.user_settings_url),
        }

    @classmethod
    def _build_commit(cls, commit: DeployReleaseCommit) -> dict[str, Any]:
        pull_request = get_commit_pull_request(commit)
        author_name = commit["author_name"]
        return {
            "title": pull_request["title"] if pull_request else commit["message"],
            "pull_request": pull_request,
            "url": commit.get("url"),
            "sha": commit["sha"],
            "author_name": author_name,
            "date": format_datetime(commit["date"]) if commit["date"] else None,
            "avatar": (
                get_email_avatar(author_name, author_name, AVATAR_SIZE, try_gravatar=False)
                if author_name
                else None
            ),
        }
