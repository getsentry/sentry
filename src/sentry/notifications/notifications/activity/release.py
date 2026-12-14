from __future__ import annotations

from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from typing import Any
from urllib.parse import urlencode

import meteorjson as orjson
from sentry_relay.processing import parse_release

from sentry.api.serializers.models.release import get_author_users_by_external_actors
from sentry.integrations.types import ExternalProviders
from sentry.models.activity import Activity
from sentry.models.commit import Commit
from sentry.models.commitauthor import CommitAuthor
from sentry.models.commitfilechange import CommitFileChange
from sentry.models.organizationmember import OrganizationMember
from sentry.models.project import Project
from sentry.notifications.types import NotificationSettingEnum
from sentry.notifications.utils import (
    get_deploy,
    get_environment_for_deploy,
    get_group_counts_by_project,
    get_release,
    get_repos,
)
from sentry.notifications.utils.actions import MessageAction
from sentry.notifications.utils.participants import ParticipantMap, get_participants_for_release
from sentry.types.actor import Actor
from sentry.users.services.user.model import RpcUser
from sentry.users.services.user.service import user_service

from .base import ActivityNotification


def get_users_by_commit_author(
    authors: Sequence[CommitAuthor], organization_id: int
) -> tuple[dict[int, RpcUser], set[int]]:
    """
    Resolve commit authors to Sentry users, preferring User Mappings over verified
    emails like suspect-commit author resolution does. Private SCM addresses such as
    GitHub noreply emails can't be verified, so a mapping is the only way to match them.

    Returns the matched user per commit author id, and the ids of every matched user.
    """
    mapped_user_ids, unmapped_authors = get_author_users_by_external_actors(
        list(authors), organization_id
    )

    users_by_author_id: dict[int, RpcUser] = {}
    if mapped_user_ids:
        mapped_users = {
            user.id: user
            for user in user_service.get_many(
                filter={
                    "user_ids": [int(user_id) for user_id in set(mapped_user_ids.values())],
                    "organization_id": organization_id,
                    "is_active": True,
                }
            )
        }
        for author, user_id in mapped_user_ids.items():
            mapped_user = mapped_users.get(int(user_id))
            if mapped_user is None:
                unmapped_authors.append(author)
            else:
                users_by_author_id[author.id] = mapped_user

    user_ids = {user.id for user in users_by_author_id.values()}
    if unmapped_authors:
        email_users = user_service.get_many_by_email(
            emails=list({author.email for author in unmapped_authors}),
            organization_id=organization_id,
            is_verified=True,
        )
        user_ids.update(user.id for user in email_users)
        users_by_email = {user.email: user for user in email_users}
        for author in unmapped_authors:
            email_user = users_by_email.get(author.email)
            if email_user is not None:
                users_by_author_id[author.id] = email_user

    return users_by_author_id, user_ids


class ReleaseActivityNotification(ActivityNotification):
    metrics_key = "release_activity"
    notification_setting_type_enum = NotificationSettingEnum.DEPLOY
    template_path = "sentry/emails/activity/release"
    max_subject_projects = 2

    def __init__(self, activity: Activity) -> None:
        super().__init__(activity)
        self.user_id_team_lookup: Mapping[int, list[int]] | None = None
        self.deploy = get_deploy(activity)
        self.release = get_release(activity, self.organization)

        if not self.release:
            self.email_list: set[str] = set()
            self.repos: Iterable[Mapping[str, Any]] = set()
            self.projects: set[Project] = set()
            self.version = "unknown"
            self.version_parsed = self.version
            self.user_ids: set[int] = set()
            return

        self.projects = set(self.release.projects.all())
        self.commit_list = list(Commit.objects.get_for_release(self.release))
        authors = list({c.author for c in self.commit_list if c.author})
        self.email_list = {author.email for author in authors}
        users_by_author_id, self.user_ids = get_users_by_commit_author(
            authors, self.organization.id
        )
        self.repos = get_repos(self.commit_list, users_by_author_id, self.organization)
        self.environment = get_environment_for_deploy(self.deploy)
        self.group_counts_by_project = get_group_counts_by_project(self.release, self.projects)

        self.version = self.release.version
        self.version_parsed = parse_release(self.version, json_loads=orjson.loads)["description"]

    def get_participants_with_group_subscription_reason(self) -> ParticipantMap:
        return get_participants_for_release(self.projects, self.organization, self.user_ids)

    def get_users_by_teams(self) -> Mapping[int, list[int]]:
        if not self.user_id_team_lookup:
            lookup = OrganizationMember.objects.get_teams_by_user(self.organization)
            self.user_id_team_lookup = lookup
        return self.user_id_team_lookup

    def get_context(self) -> MutableMapping[str, Any]:
        return {
            **self.get_base_context(),
            "author_count": len(self.email_list),
            "commit_count": len(self.commit_list),
            "deploy": self.deploy,
            "environment": self.environment,
            "file_count": CommitFileChange.objects.get_count_for_commits(self.commit_list),
            "release": self.release,
            "repos": self.repos,
            "setup_repo_link": self.organization.absolute_url(
                f"/organizations/{self.organization.slug}/repos/",
                query=urlencode(
                    {"referrer": self.metrics_key, "notification_uuid": self.notification_uuid}
                ),
            ),
            "text_description": f"Version {self.version_parsed} was deployed to {self.environment}",
            "version_parsed": self.version_parsed,
        }

    def get_projects(self, recipient: Actor) -> set[Project]:
        if not self.release:
            return set()

        if recipient.is_user:
            if self.organization.flags.allow_joinleave:
                return self.projects
            team_ids = self.get_users_by_teams()[recipient.id]
        else:
            team_ids = [recipient.id]

        projects = Project.objects.get_for_team_ids(team_ids).filter(
            id__in={p.id for p in self.projects}
        )
        return set(projects)

    def get_subject_project_text(self, project_slugs: Sequence[str]) -> str:
        visible_project_slugs = list(project_slugs[: self.max_subject_projects])
        remaining_projects = len(project_slugs) - len(visible_project_slugs)
        projects_text = ", ".join(visible_project_slugs)
        if remaining_projects > 0:
            projects_text = f"{projects_text} +{remaining_projects} more"
        return projects_text

    def get_recipient_context(
        self, recipient: Actor, extra_context: Mapping[str, Any]
    ) -> MutableMapping[str, Any]:
        projects = sorted(self.get_projects(recipient), key=lambda project: project.slug)
        release_links = [
            self.organization.absolute_url(
                f"/organizations/{self.organization.slug}/releases/{self.version}/",
                query=urlencode(
                    {
                        "project": p.id,
                        "referrer": self.metrics_key,
                        "notification_uuid": self.notification_uuid,
                    }
                ),
            )
            for p in projects
        ]

        resolved_issue_counts = [self.group_counts_by_project.get(p.id, 0) for p in projects]
        return {
            **super().get_recipient_context(recipient, extra_context),
            "projects": list(zip(projects, release_links, resolved_issue_counts)),
            "project_count": len(projects),
            "subject_project_slugs": [project.slug for project in projects],
        }

    def get_subject(self, context: Mapping[str, Any] | None = None) -> str:
        project_slugs = context.get("subject_project_slugs", []) if context else []
        if project_slugs:
            projects_text = self.get_subject_project_text(project_slugs)
            return f"Deployed {projects_text} version {self.version_parsed} to {self.environment}"
        return f"Deployed version {self.version_parsed} to {self.environment}"

    @property
    def title(self) -> str:
        return self.get_subject()

    def get_notification_title(
        self, provider: ExternalProviders, context: Mapping[str, Any] | None = None
    ) -> str:
        projects_text = ""
        if len(self.projects) == 1:
            projects_text = " for this project"
        elif len(self.projects) > 1:
            projects_text = " for these projects"
        return f"Release {self.version_parsed} was deployed to {self.environment}{projects_text}"

    def get_message_actions(
        self, recipient: Actor, provider: ExternalProviders
    ) -> Sequence[MessageAction]:
        if self.release:
            release = get_release(self.activity, self.project.organization)
            if release:
                return [
                    MessageAction(
                        name=project.slug,
                        label=project.slug,
                        url=self.organization.absolute_url(
                            f"/organizations/{project.organization.slug}/releases/{release.version}/",
                            query=f"project={project.id}&unselectedSeries=Healthy&referrer={self.metrics_key}&notification_uuid={self.notification_uuid}",
                        ),
                    )
                    for project in self.release.projects.all()
                ]
        return []

    def build_attachment_title(self, recipient: Actor) -> str:
        return ""

    def get_title_link(self, recipient: Actor, provider: ExternalProviders) -> str | None:
        return None

    def build_notification_footer(self, recipient: Actor, provider: ExternalProviders) -> str:
        settings_url = self.get_settings_url(recipient, provider)

        # no environment related to a deploy
        footer = ""
        if self.release:
            footer += f"{self.release.projects.all()[0].slug} | "

        footer += (
            f"{self.format_url(text='Notification Settings', url=settings_url, provider=provider)}"
        )

        return footer

    def send(self) -> None:
        # Don't create a message when the Activity doesn't have a release and deploy.
        if bool(self.release and self.deploy):
            return super().send()
