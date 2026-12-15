import pytest
from django.conf import settings
from django.utils import timezone

from sentry.integrations.types import ExternalProviders
from sentry.models.activity import Activity
from sentry.models.deploy import Deploy
from sentry.notifications.platform.slack.provider import SlackRenderer
from sentry.notifications.platform.target import (
    GenericNotificationTarget,
    IntegrationNotificationTarget,
)
from sentry.notifications.platform.templates.deploy import (
    CommitPullRequest,
    DeployReleaseCommit,
    DeployReleaseData,
    DeployReleaseTemplate,
    build_deploy_release_data,
    create_target_specific_deploy_data,
    get_commit_pull_request,
)
from sentry.notifications.platform.tracking import NotificationLinkDecorator
from sentry.notifications.platform.types import (
    NotificationProviderKey,
    NotificationSource,
    NotificationTargetResourceType,
)
from sentry.testutils.cases import TestCase
from sentry.types.activity import ActivityType


class CreateTargetSpecificDeployDataTest(TestCase):
    data = DeployReleaseData(
        source=NotificationSource.DEPLOY_RELEASE,
        organization_id=1,
        date="2025-01-01T00:00:00+00:00",
        author_count=1,
        commit_count=1,
        file_count=1,
        release_projects=[
            {
                "project_slug": "proj-a",
                "release_url": "https://example.com/proj-a",
                "resolved_issue_count": 0,
            },
            {
                "project_slug": "proj-b",
                "release_url": "https://example.com/proj-b",
                "resolved_issue_count": 2,
            },
        ],
        repo_name_to_commits={},
        version="1.0.0",
        environment_name="production",
    )
    unknown_target = GenericNotificationTarget(
        provider_key=NotificationProviderKey.EMAIL,
        resource_type=NotificationTargetResourceType.EMAIL,
        resource_id="no-user-id@example.com",
    )

    def setUp(self) -> None:
        self.activity = Activity(
            project=self.project,
            type=ActivityType.DEPLOY.value,
            data={"version": "1.0.0"},
        )
        self.user_target = GenericNotificationTarget(
            provider_key=NotificationProviderKey.EMAIL,
            resource_type=NotificationTargetResourceType.EMAIL,
            resource_id="user@example.com",
            specific_data={"user_id": self.user.id},
        )

    def create_email_target(self, user_id: int) -> GenericNotificationTarget:
        return GenericNotificationTarget(
            provider_key=NotificationProviderKey.EMAIL,
            resource_type=NotificationTargetResourceType.EMAIL,
            resource_id="user@example.com",
            specific_data={"user_id": user_id},
        )

    def test_preserves_projects_when_target_has_no_user(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.unknown_target,
            organization=self.organization,
        )

        assert result.release_projects == self.data.release_projects

    def test_preserves_projects_when_all_projects_are_visible(self) -> None:
        self.organization.flags.allow_joinleave = True
        self.organization.save()

        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.create_email_target(self.user.id),
            organization=self.organization,
        )

        assert result.release_projects == self.data.release_projects

    def test_filters_projects_for_target_user(self) -> None:
        project_a = self.create_project(organization=self.organization, slug="proj-a")
        project_a.add_team(self.team)

        team_b = self.create_team(organization=self.organization)
        other_user = self.create_user()
        self.create_member(organization=self.organization, user=other_user, teams=[team_b])
        self.create_project(organization=self.organization, slug="proj-b", teams=[team_b])

        self.organization.flags.allow_joinleave = False
        self.organization.save()

        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.create_email_target(self.user.id),
            organization=self.organization,
        )

        slugs = [rp["project_slug"] for rp in result.release_projects]
        assert "proj-a" in slugs
        assert "proj-b" not in slugs

    def test_returns_no_projects_when_target_user_has_no_teams(self) -> None:
        other_user = self.create_user()
        self.create_member(organization=self.organization, user=other_user)

        self.organization.flags.allow_joinleave = False
        self.organization.save()

        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.create_email_target(other_user.id),
            organization=self.organization,
        )

        assert result.release_projects == []

    def test_adds_user_settings_url_for_target_user(self) -> None:
        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.create_email_target(self.user.id),
            organization=self.organization,
        )

        assert result.user_settings_url is not None
        assert "notifications/deploy/" in result.user_settings_url

    def test_adds_user_settings_url_when_projects_are_filtered(self) -> None:
        self.organization.flags.allow_joinleave = False
        self.organization.save()

        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.create_email_target(self.user.id),
            organization=self.organization,
        )

        assert result.user_settings_url is not None
        assert "notifications/deploy/" in result.user_settings_url

    def test_omits_user_settings_url_when_target_has_no_user(self) -> None:
        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.unknown_target,
            organization=self.organization,
        )

        assert result.user_settings_url is None

    def test_does_not_mutate_original_data(self) -> None:
        other_user = self.create_user()
        self.create_member(organization=self.organization, user=other_user)

        self.organization.flags.allow_joinleave = False
        self.organization.save()

        original_projects = list(self.data.release_projects)

        create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.create_email_target(other_user.id),
            organization=self.organization,
        )

        assert self.data.release_projects == original_projects

    def test_adds_email_metadata_for_email_target(self) -> None:
        self.project.update_option("mail:subject_prefix", "[Project]")

        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=self.unknown_target,
            organization=self.organization,
        )
        headers = result.email_headers
        assert headers is not None
        assert headers == {
            "X-SMTPAPI": '{"category":"release_activity"}',
            "X-Sentry-Project": self.project.slug,
            "Message-Id": headers["Message-Id"],
            "List-Id": (
                f"<{self.project.slug}.{self.organization.slug}."
                f"{settings.SENTRY_MAIL_LIST_NAMESPACE}>"
            ),
        }
        assert result.email_subject_prefix == "[Project] "

        rendered_template = DeployReleaseTemplate().render(result)
        assert rendered_template.email_headers == headers
        assert rendered_template.email_subject_prefix == "[Project] "

    def test_omits_email_metadata_for_non_email_target(self) -> None:
        target = IntegrationNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_type=NotificationTargetResourceType.DIRECT_MESSAGE,
            resource_id="U12345",
            integration_id=1,
            organization_id=self.organization.id,
        )

        result = create_target_specific_deploy_data(
            data=self.data,
            activity=self.activity,
            target=target,
            organization=self.organization,
        )

        assert result.email_headers is None
        assert result.email_subject_prefix is None


def render_slack_texts(data: DeployReleaseData) -> list[str | None]:
    rendered = DeployReleaseTemplate().render(data)
    blocks = SlackRenderer.render(
        data=data,
        rendered_template=rendered,
        link_decorator=NotificationLinkDecorator(data, NotificationProviderKey.SLACK),
    )["blocks"]
    return [block.to_dict().get("text", {}).get("text") for block in blocks]


def test_render_links_shas_and_pull_requests_and_groups_commit_lines() -> None:
    texts = render_slack_texts(DeployReleaseTemplate.example_data)

    assert (
        "*getsentry/sentry*\n"
        "<https://github.com/getsentry/sentry/commit/a1b2c3d|a1b2c3d> "
        "fix(auth): correct oauth redirect url "
        "(<https://github.com/getsentry/sentry/pull/101|#101>)"
        "  ·  _alice_  ·  _Jan. 1, 2026, 6 a.m. UTC_\n"
        "<https://github.com/getsentry/sentry/commit/a4b5c6d|a4b5c6d> "
        "chore(platform): sort modules alphabetically "
        "(<https://github.com/getsentry/sentry/pull/102|#102>)"
    ) in (texts[4] or "")
    # Commits without a pull request reference keep their message as is.
    assert (
        "\n<https://github.com/getsentry/sentry/commit/a7b8c9d|a7b8c9d> "
        "tests(infra): skip a few flaky tests  ·  _charlie_"
    ) in (texts[4] or "")
    assert "environment.\nFeb. 1, 2026" in (texts[1] or "")


def test_render_without_links() -> None:
    commit: DeployReleaseCommit = {
        "author_name": "alice",
        "date": "2026-01-01T06:00:40+00:00",
        "sha": "a1b2c3d",
        "message": "fix(auth): correct oauth redirect url (#101)",
    }
    # Validates, since notifications serialized before the links existed don't have them.
    data = DeployReleaseData.parse_obj(
        {**DeployReleaseTemplate.example_data.dict(), "repo_name_to_commits": {"repo": [commit]}}
    )
    texts = render_slack_texts(data)

    assert "*repo*\n`a1b2c3d` fix(auth): correct oauth redirect url (#101)  ·  _alice_" in (
        texts[4] or ""
    )


def test_render_links_pull_request_ref_to_commit_without_pull_request_url() -> None:
    commit: DeployReleaseCommit = {
        "author_name": "alice",
        "date": "2026-01-01T06:00:40+00:00",
        "sha": "a1b2c3d",
        "message": "fix(auth): correct oauth redirect url (#101)",
        "url": "https://gitlab.com/acme/repo/commit/a1b2c3d",
    }
    texts = render_slack_texts(
        DeployReleaseTemplate.example_data.copy(update={"repo_name_to_commits": {"repo": [commit]}})
    )

    assert "(<https://gitlab.com/acme/repo/commit/a1b2c3d|#101>)" in (texts[4] or "")


class BuildDeployReleaseDataTest(TestCase):
    def build_commits(self, *, provider: str, url: str) -> list[DeployReleaseCommit]:
        release = self.create_release(project=self.project)
        repo = self.create_repo(project=self.project, name="acme/repo", provider=provider, url=url)
        self.create_commit(
            repo=repo,
            project=self.project,
            release=release,
            key="a" * 40,
            message="feat(api): Add an endpoint (#123)\n\nMore details.",
        )
        deploy = Deploy(
            organization_id=self.organization.id,
            release=release,
            environment_id=self.environment.id,
            date_finished=timezone.now(),
        )
        return build_deploy_release_data(deploy, release)["data"].repo_name_to_commits["acme/repo"]

    def test_links_github_commits_and_pull_requests(self) -> None:
        (commit,) = self.build_commits(
            provider="integrations:github", url="https://github.com/acme/repo/"
        )

        assert commit["message"] == "feat(api): Add an endpoint (#123)"
        assert commit.get("url") == f"https://github.com/acme/repo/commit/{'a' * 40}"
        assert commit.get("pull_request_url") == "https://github.com/acme/repo/pull/123"

    def test_links_bitbucket_commits_without_pull_requests(self) -> None:
        (commit,) = self.build_commits(
            provider="integrations:bitbucket", url="https://bitbucket.org/acme/repo"
        )

        assert commit.get("url") == f"https://bitbucket.org/acme/repo/commits/{'a' * 40}"
        assert commit.get("pull_request_url") is None

    def test_matches_commit_author_by_user_mapping(self) -> None:
        user = self.create_user(email="mapped@example.com", name="Mapped User")
        self.create_member(user=user, organization=self.organization)
        integration = self.create_provider_integration(provider="github")
        self.create_organization_integration(
            organization_id=self.organization.id, integration_id=integration.id
        )
        self.create_external_user(
            user=user,
            integration=integration,
            external_name="@mapped",
            provider=ExternalProviders.GITHUB.value,
        )
        # A GitHub noreply address can't be verified, so only the mapping can match it.
        author = self.create_commit_author(
            organization_id=self.organization.id, email="123456+mapped@users.noreply.github.com"
        )
        author.update(external_id="github:mapped")
        release = self.create_release()
        self.create_commit(
            repo=self.create_repo(), project=self.project, author=author, release=release
        )
        deploy = Deploy.objects.create(
            organization_id=self.organization.id,
            release=release,
            environment_id=self.environment.id,
        )

        result = build_deploy_release_data(deploy=deploy, release=release)

        assert result["committer_user_ids"] == {user.id}
        [commits] = result["data"].repo_name_to_commits.values()
        assert [commit["author_name"] for commit in commits] == ["Mapped User"]


COMMIT_URL = "https://github.com/acme/repo/commit/a1b2c3d"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (
            "fix(auth): Correct the redirect (#123)",
            {"title": "fix(auth): Correct the redirect", "number": "123", "url": COMMIT_URL},
        ),
        (
            "fix(auth): Correct the redirect (#123)  ",
            {"title": "fix(auth): Correct the redirect", "number": "123", "url": COMMIT_URL},
        ),
        # Only the trailing reference is linked.
        (
            'Revert "feat: Add a thing (#12)" (#34)',
            {"title": 'Revert "feat: Add a thing (#12)"', "number": "34", "url": COMMIT_URL},
        ),
        ("fix(parser): Handle #123 in messages", None),
        ("fix(parser): Handle (#123) mid-message", None),
        ("fix(parser): Handle a trailing #123", None),
    ],
)
def test_get_commit_pull_request(message: str, expected: CommitPullRequest | None) -> None:
    commit: DeployReleaseCommit = {
        "author_name": "alice",
        "date": "2026-01-01T06:00:40+00:00",
        "sha": "a1b2c3d",
        "message": message,
        "url": COMMIT_URL,
    }

    assert get_commit_pull_request(commit) == expected
