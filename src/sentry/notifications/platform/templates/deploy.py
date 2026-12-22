import re
from collections.abc import Iterable
from itertools import batched
from typing import NotRequired, TypedDict
from urllib.parse import urlencode

import meteorjson as orjson
from django.conf import settings
from django.core.mail.message import make_msgid
from django.template.defaultfilters import pluralize
from sentry_relay.processing import parse_release

from sentry.models.activity import Activity
from sentry.models.commit import Commit
from sentry.models.commitfilechange import CommitFileChange
from sentry.models.deploy import Deploy
from sentry.models.organization import Organization
from sentry.models.organizationmember import OrganizationMember
from sentry.models.project import Project
from sentry.models.release import Release
from sentry.models.repository import Repository
from sentry.notifications.platform.registry import template_registry
from sentry.notifications.platform.templates.utils import format_datetime
from sentry.notifications.platform.types import (
    BoldTextBlock,
    CodeTextBlock,
    ItalicTextBlock,
    LineBreakTextBlock,
    LinkTextBlock,
    NotificationCategory,
    NotificationData,
    NotificationProviderKey,
    NotificationRenderedAction,
    NotificationRenderedTemplate,
    NotificationSection,
    NotificationSource,
    NotificationTarget,
    NotificationTemplate,
    NotificationTextBlock,
    ParagraphSection,
    PlainTextBlock,
)
from sentry.users.services.user.service import user_service
from sentry.utils.email.address import get_from_email_domain
from sentry.utils.strings import is_valid_dot_atom

TEXT_DELIMITER = " · "
MAX_SUBJECT_PROJECTS = 2
MAX_LINES_PER_SECTION = 10
# A trailing pull request reference, e.g. "(#123)", as GitHub adds to squash-merged commits.
PULL_REQUEST_REF_RE = re.compile(r"\(#(?P<number>\d+)\)\s*$")
# Bitbucket is the only supported provider that doesn't use "{repo_url}/commit/{sha}".
BITBUCKET_PROVIDERS = frozenset({"bitbucket", "integrations:bitbucket"})
GITHUB_PROVIDERS = frozenset({"github", "integrations:github", "integrations:github_enterprise"})


class DeployReleaseCommit(TypedDict):
    author_name: str
    date: str  # ISO string
    sha: str
    message: str
    url: NotRequired[str | None]
    pull_request_url: NotRequired[str | None]


class DeployReleaseProject(TypedDict):
    resolved_issue_count: int
    release_url: str
    project_slug: str


class DeployReleaseData(NotificationData):
    source: NotificationSource = NotificationSource.DEPLOY_RELEASE
    # If this notification was triggered by an alert (Workflow)...
    alert_name: str | None = None
    alert_url: str | None = None
    # If the target recipient is a user, this link will direct them to their notification preferences.
    user_settings_url: str | None = None
    date: str  # ISO string
    author_count: int
    commit_count: int
    file_count: int
    release_projects: list[DeployReleaseProject]
    repo_name_to_commits: dict[str, list[DeployReleaseCommit]]
    repo_setup_link: str | None = None
    version: str = "unknown"
    environment_name: str = "default"
    email_headers: dict[str, str] | None = None
    email_subject_prefix: str | None = None


def build_deploy_email_headers(*, project: Project, organization: Organization) -> dict[str, str]:
    headers = {
        "X-SMTPAPI": orjson.dumps({"category": "release_activity"}).decode(),
        "X-Sentry-Project": project.slug,
        "Message-Id": make_msgid(domain=get_from_email_domain()),
    }
    list_id_label = f"{project.slug}.{organization.slug}"
    if is_valid_dot_atom(list_id_label):
        headers["List-Id"] = f"<{list_id_label}.{settings.SENTRY_MAIL_LIST_NAMESPACE}>"
    return headers


def build_deploy_subject(data: DeployReleaseData) -> list[NotificationTextBlock]:
    readable_version = parse_release(data.version, json_loads=orjson.loads)["description"]
    project_slugs = [rp["project_slug"] for rp in data.release_projects]
    visible_project_slugs = list(project_slugs[:MAX_SUBJECT_PROJECTS])
    remaining_projects = len(project_slugs) - len(visible_project_slugs)
    projects_text = ", ".join(visible_project_slugs)
    if remaining_projects > 0:
        projects_text = f"{projects_text} (+{remaining_projects} more)"
    if not projects_text:
        projects_text = "a project"
    return [
        PlainTextBlock(text="Deployed"),
        CodeTextBlock(text=readable_version),
        PlainTextBlock(text=f"of {projects_text} to {data.environment_name}"),
    ]


class CommitPullRequest(TypedDict):
    title: str  # The commit message without the "(#123)" reference
    number: str
    url: str


def get_commit_pull_request(commit: DeployReleaseCommit) -> CommitPullRequest | None:
    url = commit.get("pull_request_url") or commit.get("url")
    match = PULL_REQUEST_REF_RE.search(commit["message"])
    if not url or not match:
        return None
    return CommitPullRequest(
        title=commit["message"][: match.start()].rstrip(),
        number=match.group("number"),
        url=url,
    )


def build_commit_blocks(commit: DeployReleaseCommit) -> list[NotificationTextBlock]:
    url = commit.get("url")
    blocks: list[NotificationTextBlock] = [
        LinkTextBlock(text=commit["sha"], url=url) if url else CodeTextBlock(text=commit["sha"])
    ]
    if pull_request := get_commit_pull_request(commit):
        blocks += [
            PlainTextBlock(text=pull_request["title"]),
            LinkTextBlock(
                text=f"#{pull_request['number']}", url=pull_request["url"], prefix="(", suffix=")"
            ),
        ]
    else:
        blocks.append(PlainTextBlock(text=commit["message"]))
    return [
        *blocks,
        PlainTextBlock(text=TEXT_DELIMITER),
        ItalicTextBlock(text=commit["author_name"]),
        PlainTextBlock(text=TEXT_DELIMITER),
        ItalicTextBlock(text=format_datetime(commit["date"])),
    ]


def join_lines(lines: Iterable[list[NotificationTextBlock]]) -> list[NotificationTextBlock]:
    blocks: list[NotificationTextBlock] = []
    for line in lines:
        if blocks:
            blocks.append(LineBreakTextBlock())
        blocks += line
    return blocks


def build_deploy_body(data: DeployReleaseData) -> list[NotificationSection]:
    readable_version = parse_release(data.version, json_loads=orjson.loads)["description"]
    project_count = len(data.release_projects)
    sections: list[NotificationSection] = [
        ParagraphSection(
            blocks=[
                PlainTextBlock(text="Release"),
                CodeTextBlock(text=readable_version),
                PlainTextBlock(
                    text=f"has been deployed to the {data.environment_name} environment."
                ),
                LineBreakTextBlock(),
                PlainTextBlock(
                    text=f"{format_datetime(data.date)} {TEXT_DELIMITER} "
                    f"{data.commit_count} commit{pluralize(data.commit_count)}, "
                    f"{data.author_count} author{pluralize(data.author_count)}, and "
                    f"{data.file_count} file{pluralize(data.file_count)} changed across "
                    f"{project_count} project{pluralize(project_count)}"
                ),
            ]
        ),
    ]

    if data.release_projects:
        project_lines: list[list[NotificationTextBlock]] = [[BoldTextBlock(text="Projects:")]]
        for rp in data.release_projects:
            line: list[NotificationTextBlock] = [
                PlainTextBlock(text=f"{rp['project_slug']} -"),
                LinkTextBlock(text="View Release", url=rp["release_url"]),
            ]
            if count := rp["resolved_issue_count"]:
                line.append(PlainTextBlock(text=f"resolving {count} issue{pluralize(count)}."))
            project_lines.append(line)
        sections.append(ParagraphSection(blocks=join_lines(project_lines)))

    if not data.repo_name_to_commits:
        sections.append(
            ParagraphSection(
                blocks=[
                    ItalicTextBlock(
                        text="Deploys are better with commit data. Connecting repositories to Sentry will show a list of deploy commits in this message."
                    )
                ]
            )
        )
        return sections

    sections.append(ParagraphSection(blocks=[BoldTextBlock(text="Repositories:")]))
    for repo_name, commits in data.repo_name_to_commits.items():
        lines: list[list[NotificationTextBlock]] = [
            [BoldTextBlock(text=repo_name)],
            *map(build_commit_blocks, commits),
        ]
        sections += [
            ParagraphSection(blocks=join_lines(chunk))
            for chunk in batched(lines, MAX_LINES_PER_SECTION)
        ]
    return sections


def build_deploy_actions(data: DeployReleaseData) -> list[NotificationRenderedAction]:
    if data.repo_name_to_commits or not data.repo_setup_link:
        return []
    return [NotificationRenderedAction(label="Connect a repository", link=data.repo_setup_link)]


def build_deploy_footer(data: DeployReleaseData) -> list[NotificationTextBlock]:
    blocks: list[NotificationTextBlock] = []
    if data.alert_name and data.alert_url:
        blocks.append(PlainTextBlock(text="Alert:"))
        blocks.append(LinkTextBlock(text=data.alert_name, url=data.alert_url))
    if data.user_settings_url and blocks:
        blocks.append(PlainTextBlock(text=TEXT_DELIMITER))
    if data.user_settings_url:
        blocks.append(LinkTextBlock(text="Manage Preferences", url=data.user_settings_url))
    return blocks


@template_registry.register(NotificationSource.DEPLOY_RELEASE)
class DeployReleaseTemplate(NotificationTemplate[DeployReleaseData]):
    category = NotificationCategory.DEPLOY
    example_data = DeployReleaseData(
        source=NotificationSource.DEPLOY_RELEASE,
        organization_id=1,
        user_settings_url="https://sentry.io/settings/account/notifications/deploy/",
        alert_name="Notify #feed-deploys via Slack",
        alert_url="https://sentry.io/organizations/acme/monitors/alerts/1/",
        author_count=3,
        commit_count=4,
        file_count=12,
        environment_name="production",
        repo_setup_link="https://sentry.io/organizations/acme/repos/",
        version="v1.0.0",
        date="2026-02-01T06:00:40+00:00",
        release_projects=[
            {
                "resolved_issue_count": 2,
                "release_url": "https://sentry.io/organizations/acme/releases/v1.0.0/?project=1",
                "project_slug": "backend",
            },
            {
                "resolved_issue_count": 4,
                "release_url": "https://sentry.io/organizations/acme/releases/v1.0.0/?project=1",
                "project_slug": "frontend",
            },
        ],
        repo_name_to_commits={
            "getsentry/sentry": [
                {
                    "author_name": "alice",
                    "date": "2026-01-01T06:00:40+00:00",
                    "sha": "a1b2c3d",
                    "message": "fix(auth): correct oauth redirect url (#101)",
                    "url": "https://github.com/getsentry/sentry/commit/a1b2c3d",
                    "pull_request_url": "https://github.com/getsentry/sentry/pull/101",
                },
                {
                    "author_name": "bob",
                    "date": "2026-01-02T07:00:40+00:00",
                    "sha": "a4b5c6d",
                    "message": "chore(platform): sort modules alphabetically (#102)",
                    "url": "https://github.com/getsentry/sentry/commit/a4b5c6d",
                    "pull_request_url": "https://github.com/getsentry/sentry/pull/102",
                },
                {
                    "author_name": "charlie",
                    "date": "2026-01-03T08:00:40+00:00",
                    "sha": "a7b8c9d",
                    "message": "tests(infra): skip a few flaky tests",
                    "url": "https://github.com/getsentry/sentry/commit/a7b8c9d",
                },
            ],
            "getsentry/getsentry": [
                {
                    "author_name": "alice",
                    "date": "2026-01-04T09:00:40+00:00",
                    "sha": "d1e2f30",
                    "message": "fix(platform): undo bob's sorting (#7)",
                    "url": "https://github.com/getsentry/getsentry/commit/d1e2f30",
                    "pull_request_url": "https://github.com/getsentry/getsentry/pull/7",
                }
            ],
        },
    )

    def render(self, data: DeployReleaseData) -> NotificationRenderedTemplate:
        return NotificationRenderedTemplate(
            subject=build_deploy_subject(data=data),
            body=build_deploy_body(data=data),
            actions=build_deploy_actions(data=data),
            footer=build_deploy_footer(data=data),
            email_headers=data.email_headers,
            email_subject_prefix=data.email_subject_prefix,
        )


class DeployReleaseDataResult(TypedDict):
    data: DeployReleaseData
    # These are attached here because they're also used in the strategy, saving duplicate queries
    committer_user_ids: set[int]
    projects: set[Project]


def build_deploy_release_data(deploy: Deploy | None, release: Release) -> DeployReleaseDataResult:
    from sentry.notifications.utils import get_environment_for_deploy, get_group_counts_by_project

    organization = release.organization
    projects = set(release.projects.all())
    commit_list = list(Commit.objects.get_for_release(release))
    email_list = {c.author.email for c in commit_list if c.author}
    users = user_service.get_many_by_email(
        emails=list(email_list),
        organization_id=organization.id,
        is_verified=True,
    )
    users_by_email = {u.email: u for u in users}

    environment = get_environment_for_deploy(deploy)
    group_counts_by_project = get_group_counts_by_project(release, projects)

    release_projects: list[DeployReleaseProject] = []
    for project in sorted(projects, key=lambda p: p.slug):
        release_url = organization.absolute_url(
            f"/organizations/{organization.slug}/releases/{release.version}/",
            query=urlencode({"project": project.id}),
        )
        release_projects.append(
            DeployReleaseProject(
                project_slug=project.slug,
                release_url=release_url,
                resolved_issue_count=group_counts_by_project.get(project.id, 0),
            )
        )

    repo_name_to_commits: dict[str, list[DeployReleaseCommit]] = {}

    repositories_by_id = {
        repo_id: (repo_name, repo_url, repo_provider)
        for repo_id, repo_name, repo_url, repo_provider in Repository.objects.filter(
            organization_id=organization.id,
            id__in={c.repository_id for c in commit_list},
        ).values_list("id", "name", "url", "provider")
    }
    for commit in commit_list:
        repo_name, repo_url, repo_provider = repositories_by_id.get(
            commit.repository_id, ("unknown", None, None)
        )
        commit_url = None
        pull_request_url = None
        if repo_url:
            repo_url = repo_url.rstrip("/")
            commit_path = "commits" if repo_provider in BITBUCKET_PROVIDERS else "commit"
            commit_url = f"{repo_url}/{commit_path}/{commit.key}"
            if repo_provider in GITHUB_PROVIDERS and (
                match := PULL_REQUEST_REF_RE.search(commit.title)
            ):
                pull_request_url = f"{repo_url}/pull/{match.group('number')}"
        author_name = ""
        if commit.author:
            user_option = users_by_email.get(commit.author.email)
            author_name = (
                user_option.get_display_name() if user_option else commit.author.name or ""
            )
        repo_name_to_commits.setdefault(repo_name, []).append(
            DeployReleaseCommit(
                author_name=author_name,
                date=commit.date_added.isoformat() if commit.date_added else "",
                sha=commit.short_id,
                message=commit.title,
                url=commit_url,
                pull_request_url=pull_request_url,
            )
        )

    data = DeployReleaseData(
        organization_id=organization.id,
        date=deploy.date_finished.isoformat() if deploy and deploy.date_finished else "",
        author_count=len(email_list),
        commit_count=len(commit_list),
        file_count=CommitFileChange.objects.get_count_for_commits(commit_list),
        release_projects=release_projects,
        repo_name_to_commits=repo_name_to_commits,
        repo_setup_link=organization.absolute_url(f"/organizations/{organization.slug}/repos/"),
        version=release.version,
        environment_name=environment,
    )

    return DeployReleaseDataResult(
        data=data,
        committer_user_ids={u.id for u in users},
        projects=projects,
    )


def create_target_specific_deploy_data(
    *,
    data: DeployReleaseData,
    activity: Activity,
    target: NotificationTarget,
    organization: Organization,
) -> DeployReleaseData:
    from sentry.mail.notifications import build_subject_prefix

    is_email_target = target.provider_key == NotificationProviderKey.EMAIL
    email_headers = (
        build_deploy_email_headers(project=activity.project, organization=organization)
        if is_email_target
        else None
    )
    email_subject_prefix = (
        f"{build_subject_prefix(activity.project).rstrip()} " if is_email_target else None
    )
    email_kwargs = {"email_headers": email_headers, "email_subject_prefix": email_subject_prefix}

    user_id = target.specific_data.get("user_id") if target.specific_data else None
    if user_id is None:
        return data.copy(update=email_kwargs)

    user_settings_url = organization.absolute_url("settings/account/notifications/deploy/")
    if organization.flags.allow_joinleave:
        return data.copy(update={"user_settings_url": user_settings_url, **email_kwargs})

    user_team_ids = OrganizationMember.objects.get_teams_by_user(organization).get(user_id, [])
    user_project_slugs = (
        set(Project.objects.get_for_team_ids(user_team_ids).values_list("slug", flat=True))
        if user_team_ids
        else set()
    )
    filtered_release_projects = [
        rp for rp in data.release_projects if rp["project_slug"] in user_project_slugs
    ]

    return data.copy(
        update={
            "release_projects": filtered_release_projects,
            "user_settings_url": user_settings_url,
            **email_kwargs,
        }
    )
