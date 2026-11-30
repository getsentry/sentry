from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, call, patch
from uuid import uuid4

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from sentry.analytics.events.issue_resolved import IssueResolvedEvent
from sentry.api.exceptions import InvalidRepository
from sentry.api.release_search import INVALID_SEMVER_MESSAGE
from sentry.exceptions import InvalidSearchQuery
from sentry.integrations.models.external_issue import ExternalIssue
from sentry.integrations.source_code_management.metrics import (
    SCMIntegrationInteractionType,
    SCMResolutionHaltReason,
)
from sentry.issues.action_log import SYSTEM_ACTOR, ActionSource
from sentry.issues.action_log.types import SetResolvedInReleaseAction
from sentry.models.activity import Activity
from sentry.models.commit import Commit
from sentry.models.commitauthor import COMMIT_AUTHOR_EMAIL_LENGTH, CommitAuthor
from sentry.models.deploy import Deploy
from sentry.models.distribution import Distribution
from sentry.models.environment import Environment
from sentry.models.group import Group, GroupStatus
from sentry.models.groupenvironment import GroupEnvironment
from sentry.models.grouphistory import GroupHistory
from sentry.models.groupinbox import GroupInbox, GroupInboxReason, add_group_to_inbox
from sentry.models.grouplink import GroupLink
from sentry.models.grouprelease import GroupRelease
from sentry.models.groupresolution import GroupResolution
from sentry.models.latestreporeleaseenvironment import LatestRepoReleaseEnvironment
from sentry.models.project import Project
from sentry.models.release import (
    Release,
    ReleaseStatus,
    follows_semver_versioning_scheme,
    get_previous_release,
)
from sentry.models.releaseactivity import ReleaseActivity
from sentry.models.releasecommit import ReleaseCommit
from sentry.models.releaseenvironment import ReleaseEnvironment
from sentry.models.releaseheadcommit import ReleaseHeadCommit
from sentry.models.releaseprojectenvironment import ReleaseProjectEnvironment, ReleaseStages
from sentry.models.releases.release_project import ReleaseProject
from sentry.models.repository import Repository
from sentry.search.events.filter import parse_semver
from sentry.signals import receivers_raise_on_send
from sentry.testutils.cases import SetRefsTestCase, TestCase, TransactionTestCase
from sentry.testutils.factories import Factories
from sentry.testutils.helpers.action_log import capture_action_log
from sentry.testutils.helpers.analytics import assert_any_analytics_event
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.options import override_options
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.types.activity import ActivityType
from sentry.utils.strings import truncatechars


@django_db_all
@pytest.mark.parametrize("use_finalized_order", [False, True], ids=["legacy", "finalized"])
@pytest.mark.parametrize("successor_status", [ReleaseStatus.OPEN, None], ids=["open", "null"])
def test_next_release_excludes_archived_successors(
    factories: Factories,
    default_project: Project,
    use_finalized_order: bool,
    successor_status: int | None,
) -> None:
    now = timezone.now()
    # An archived starting point is still valid; only successors are filtered.
    anchor = factories.create_release(
        project=default_project,
        version="anchor",
        date_added=now - timedelta(days=3),
        status=ReleaseStatus.ARCHIVED,
    )
    factories.create_release(
        project=default_project,
        version="archived-successor",
        date_added=now - timedelta(days=2),
        status=ReleaseStatus.ARCHIVED,
    )
    with pytest.raises(Release.DoesNotExist):
        Release.objects.get_next_release(
            default_project, anchor, use_finalized_order=use_finalized_order
        )

    successor = factories.create_release(
        project=default_project,
        version="eligible-successor",
        date_added=now - timedelta(days=1),
        status=successor_status,
    )
    assert (
        Release.objects.get_next_release(
            default_project, anchor, use_finalized_order=use_finalized_order
        )
        == successor
    )


class NextReleaseOrderingTest(TestCase):
    def test_finalized_order_and_legacy_order(self) -> None:
        now = timezone.now()
        current = self.create_release(version="current", date_added=now - timedelta(days=3))
        next_release = self.create_release(
            version="next",
            date_added=now - timedelta(days=4),
            date_released=now - timedelta(days=2),
        )
        late_old_release = self.create_release(
            version="old", date_added=now - timedelta(days=1), date_released=now - timedelta(days=5)
        )
        assert (
            Release.objects.get_next_release(self.project, current, use_finalized_order=True)
            == next_release
        )
        assert (
            Release.objects.get_next_release(self.project, current, use_finalized_order=False)
            == late_old_release
        )

    def test_current_release_uses_its_finalized_date(self) -> None:
        now = timezone.now()
        current = self.create_release(
            version="current", date_added=now, date_released=now - timedelta(days=3)
        )
        next_release = self.create_release(version="next", date_added=now - timedelta(days=2))
        assert (
            Release.objects.get_next_release(self.project, current, use_finalized_order=True)
            == next_release
        )

    def test_no_successor(self) -> None:
        current = self.create_release(version="current")
        with pytest.raises(Release.DoesNotExist):
            Release.objects.get_next_release(self.project, current, use_finalized_order=True)

    def test_equal_dates_and_project_scope(self) -> None:
        current = self.create_release(version="current")
        other_project = self.create_project(organization=self.organization)
        self.create_release(
            project=other_project, version="other-project", date_added=current.date_added
        )
        next_release = self.create_release(version="next", date_added=current.date_added)
        self.create_release(version="later", date_added=current.date_added)
        assert (
            Release.objects.get_next_release(self.project, current, use_finalized_order=True)
            == next_release
        )


@pytest.mark.parametrize(
    "release_version",
    [
        "fake_package@1",  # Major version only
        "fake_package@1.0",  # Major and minor version
        "fake_package@1.0.0",  # Major, minor, and patch version
        "fake_package@1.0.0-alpha",  # With prerelease
        "fake_package@1.0.0-alpha.1",  # With prerelease and number
        "fake_package@1.0.0-alpha.beta",  # With prerelease and text
        "fake_package@1.0.0-rc.1+43",  # With prerelease and build
        "fake_package@1-alpha+43",  # major only with prerelease and build
        "org.example.FooApp@1.0+whatever",  # With build metadata
        # Additional valid semver patterns
        "fake_package@1.0.0.1",  # Four version components with revision (major.minor.patch.revision)
        "fake_package@1.0.0-alpha.1.2",  # pre-release
        "fake_package@1.0.0-beta+exp.sha.5114f85",  # pre-release and build
        "fake_package@1.0.0+20130313144700",  # version and build
        "fake_package@1.0.0-0.3.7",  # Prerelease starting with number
        "fake_package@1.0.0.0-beta+exp.sha.5114f85",  # major, minor, patch, revision, pre-release, and build
    ],
)
def test_version_is_semver_valid(release_version: str) -> None:
    assert Release.is_semver_version(release_version) is True


@pytest.mark.parametrize(
    "release_version",
    [
        "helloworld",
        "alpha@helloworld",
        "alpha@helloworld-1.0",
        "org.example.FooApp@9223372036854775808.1.2.3-r1+12345",
        # Additional invalid semver patterns
        "package@1a",  # Invalid character in version
        "package@1.0.0.0.0",  # Too many version components
        "package@1.0.0+",  # Incomplete build
        "package@1.0.0-+",  # Empty prerelease and build
        "package@1.0.0-@",  # Invalid character in prerelease
        "package@1.0.0+@",  # Invalid character in build
        "package@1.0.0-alpha.01",  # Leading zero in prerelease
        "package@1.0.0-alpha..1",  # Empty prerelease component
        "package@1.0.0-alpha.1.",  # Trailing dot in prerelease
        "package@1.0.0+.1",  # Invalid build
        "package@1.0.0+1.",  # Trailing dot in build
        "package@1.0.0-alpha.1+1.",  # Trailing dot in build
        "package@1.0.0-alpha.1+1..2",  # Empty build component
    ],
)
def test_version_is_semver_invalid(release_version: str) -> None:
    assert Release.is_semver_version(release_version) is False


class GetOrCreateNoCreateTest(TestCase):
    def setUp(self) -> None:
        self.org = self.create_organization()
        self.project = self.create_project(organization=self.org, name="foo")

    def test_returns_none_on_miss_without_creating(self) -> None:
        release = Release.get_or_create(project=self.project, version="1.0", create=False)
        assert release is None
        assert not Release.objects.filter(organization_id=self.org.id).exists()

    def test_does_not_cache_miss(self) -> None:
        # A miss must not be cached, so a release created later is still found.
        assert Release.get_or_create(project=self.project, version="1.0", create=False) is None

        existing = Release.objects.create(version="1.0", organization=self.org)
        existing.add_project(self.project)

        release = Release.get_or_create(project=self.project, version="1.0", create=False)
        assert release is not None
        assert release.id == existing.id

    def test_returns_existing_release(self) -> None:
        existing = Release.objects.create(version="1.0", organization=self.org)
        existing.add_project(self.project)

        release = Release.get_or_create(project=self.project, version="1.0", create=False)
        assert release is not None
        assert release.id == existing.id

    def test_associates_existing_org_release_with_project(self) -> None:
        # A release that exists in the org but is linked to a different project is
        # associated with the ingesting project, not skipped.
        other_project = self.create_project(organization=self.org, name="bar")
        existing = Release.objects.create(version="1.0", organization=self.org)
        existing.add_project(other_project)
        assert not existing.projects.filter(id=self.project.id).exists()

        release = Release.get_or_create(project=self.project, version="1.0", create=False)
        assert release is not None
        assert release.id == existing.id
        assert release.projects.filter(id=self.project.id).exists()


class MergeReleasesTest(TestCase):
    @receivers_raise_on_send()
    def test_simple(self) -> None:
        org = self.create_organization()
        commit = Commit.objects.create(organization_id=org.id, repository_id=5)
        commit2 = Commit.objects.create(organization_id=org.id, repository_id=6)

        # merge to
        project = self.create_project(organization=org, name="foo")
        environment = Environment.get_or_create(project=project, name="env1")
        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)
        release_commit = ReleaseCommit.objects.create(
            organization_id=org.id, release=release, commit=commit, order=1
        )
        release_environment = ReleaseEnvironment.objects.create(
            organization_id=org.id,
            project_id=project.id,
            release_id=release.id,
            environment_id=environment.id,
        )
        release_project_environment = ReleaseProjectEnvironment.objects.create(
            release_id=release.id, project_id=project.id, environment_id=environment.id
        )
        group_release = GroupRelease.objects.create(
            project_id=project.id, release_id=release.id, group_id=1
        )
        group = self.create_group(project=project, first_release=release)
        group_resolution = GroupResolution.objects.create(group=group, release=release)

        # merge from #1
        project2 = self.create_project(organization=org, name="bar")
        environment2 = Environment.get_or_create(project=project2, name="env2")
        release2 = Release.objects.create(version="bbbbbbb", organization=org)
        release2.add_project(project2)
        release_commit2 = ReleaseCommit.objects.create(
            organization_id=org.id, release=release2, commit=commit, order=2
        )
        release_environment2 = ReleaseEnvironment.objects.create(
            organization_id=org.id,
            project_id=project2.id,
            release_id=release2.id,
            environment_id=environment2.id,
        )
        release_project_environment2 = ReleaseProjectEnvironment.objects.create(
            release_id=release2.id, project_id=project2.id, environment_id=environment2.id
        )
        group_release2 = GroupRelease.objects.create(
            project_id=project2.id, release_id=release2.id, group_id=2
        )
        group2 = self.create_group(project=project2, first_release=release2)
        group_resolution2 = GroupResolution.objects.create(group=group2, release=release2)

        # merge from #2
        project3 = self.create_project(organization=org, name="baz")
        environment3 = Environment.get_or_create(project=project3, name="env3")
        release3 = Release.objects.create(version="cccccc", organization=org)
        release3.add_project(project3)
        release_commit3 = ReleaseCommit.objects.create(
            organization_id=org.id, release=release2, commit=commit2, order=3
        )
        release_environment3 = ReleaseEnvironment.objects.create(
            organization_id=org.id,
            project_id=project3.id,
            release_id=release3.id,
            environment_id=environment3.id,
        )
        release_project_environment3 = ReleaseProjectEnvironment.objects.create(
            release_id=release3.id, project_id=project3.id, environment_id=environment3.id
        )
        group_release3 = GroupRelease.objects.create(
            project_id=project3.id, release_id=release3.id, group_id=3
        )
        group3 = self.create_group(project=project3, first_release=release3)
        group_resolution3 = GroupResolution.objects.create(group=group3, release=release3)

        Release.merge(release, [release2, release3])

        # ReleaseCommit.release
        assert ReleaseCommit.objects.get(id=release_commit.id).release == release
        # should not exist because they referenced the same commit
        assert not ReleaseCommit.objects.filter(id=release_commit2.id).exists()
        assert ReleaseCommit.objects.get(id=release_commit3.id).release == release

        # ReleaseEnvironment.release_id
        assert ReleaseEnvironment.objects.get(id=release_environment.id).release_id == release.id
        assert ReleaseEnvironment.objects.get(id=release_environment2.id).release_id == release.id
        assert ReleaseEnvironment.objects.get(id=release_environment3.id).release_id == release.id

        # ReleaseProject.release
        assert release.projects.count() == 3
        assert ReleaseProject.objects.filter(release=release, project=project).exists()
        assert ReleaseProject.objects.filter(release=release, project=project2).exists()
        assert ReleaseProject.objects.filter(release=release, project=project3).exists()

        # ReleaseProjectEnvironment.release
        assert (
            ReleaseProjectEnvironment.objects.get(id=release_project_environment.id).release_id
            == release.id
        )
        assert (
            ReleaseProjectEnvironment.objects.get(id=release_project_environment2.id).release_id
            == release.id
        )
        assert (
            ReleaseProjectEnvironment.objects.get(id=release_project_environment3.id).release_id
            == release.id
        )

        # GroupRelease.release_id
        assert GroupRelease.objects.get(id=group_release.id).release_id == release.id
        assert GroupRelease.objects.get(id=group_release2.id).release_id == release.id
        assert GroupRelease.objects.get(id=group_release3.id).release_id == release.id

        # GroupResolution.release
        assert GroupResolution.objects.get(id=group_resolution.id).release == release
        assert GroupResolution.objects.get(id=group_resolution2.id).release == release
        assert GroupResolution.objects.get(id=group_resolution3.id).release == release

        # Group.first_release
        assert Group.objects.get(id=group.id).first_release == release
        assert Group.objects.get(id=group2.id).first_release == release
        assert Group.objects.get(id=group3.id).first_release == release

        # Releases are gone
        assert Release.objects.filter(id=release.id).exists()
        assert not Release.objects.filter(id=release2.id).exists()
        assert not Release.objects.filter(id=release3.id).exists()

    @patch("sentry.issues.attributes.produce_snapshot_to_kafka")
    def test_merging_first_release_emits_snapshot(self, produce_snapshot: MagicMock) -> None:
        release = self.create_release()

        merged_release = self.create_release()

        self.create_group(first_release=merged_release)

        produce_snapshot.reset_mock()

        Release.merge(release, [merged_release])

        assert produce_snapshot.called


class SetCommitsTestCase(TestCase):
    @receivers_raise_on_send()
    def test_simple(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)
        add_group_to_inbox(group, GroupInboxReason.MANUAL)
        assert GroupInbox.objects.filter(group=group).exists()

        repo = Repository.objects.create(organization_id=org.id, name="test/repo")
        commit = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            message="fixes %s" % (group.qualified_short_id),
            key="alksdflskdfjsldkfajsflkslk",
        )
        commit2 = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            message="i fixed something",
            key="lskfslknsdkcsnlkdflksfdkls",
        )

        assert GroupLink.objects.filter(
            group_id=group.id, linked_type=GroupLink.LinkedType.commit, linked_id=commit.id
        ).exists()

        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)
        release.set_commits(
            [
                {"id": commit.key, "repository": repo.name},
                {"id": commit2.key, "repository": repo.name},
                {"id": "a" * 40, "repository": repo.name},
                {"id": "b" * 40, "repository": repo.name, "message": "#skipsentry"},
            ]
        )

        assert ReleaseCommit.objects.filter(commit=commit, release=release).exists()
        assert ReleaseCommit.objects.filter(commit=commit2, release=release).exists()

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED
        # test that backfilling works
        assert Commit.objects.filter(key="a" * 40, repository_id=repo.id).exists()
        assert not Commit.objects.filter(key="b" * 40, repository_id=repo.id).exists()

        release = Release.objects.get(id=release.id)
        assert release.commit_count == 3
        assert release.authors == []
        assert release.last_commit_id == commit.id

        assert ReleaseHeadCommit.objects.filter(
            release_id=release.id, commit_id=commit.id, repository_id=repo.id
        ).exists()

        assert not GroupInbox.objects.filter(group=group).exists()

    @receivers_raise_on_send()
    def test_backfilling_commits(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)
        add_group_to_inbox(group, GroupInboxReason.MANUAL)
        assert GroupInbox.objects.filter(group=group).exists()
        repo = Repository.objects.create(organization_id=org.id, name="test/repo")

        commit = Commit.objects.create(repository_id=repo.id, organization_id=org.id, key="b" * 40)

        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)
        release.set_commits(
            [
                {
                    "id": "a" * 40,
                    "repository": repo.name,
                    "author_email": "Foo@example.com",  # throw in an upper case letter
                    "author_name": "foo bar baz",
                    "message": "i fixed a bug",
                },
                {
                    "id": "b" * 40,
                    "repository": repo.name,
                    "author_email": "foo@example.com",
                    "author_name": "foo bar baz",
                    "message": "i fixed another bug",
                },
                {
                    "id": "c" * 40,
                    "repository": repo.name,
                    "author_email": "foo@example.com",
                    "author_name": "foo bar baz",
                    "message": "fixes %s" % (group.qualified_short_id),
                },
            ]
        )

        author = CommitAuthor.objects.get(
            name="foo bar baz", email="foo@example.com", organization_id=org.id
        )

        commit_a = Commit.objects.get(repository_id=repo.id, organization_id=org.id, key="a" * 40)
        assert commit_a
        assert commit_a.message == "i fixed a bug"
        assert commit_a.author_id == author.id

        commit_c = Commit.objects.get(repository_id=repo.id, organization_id=org.id, key="c" * 40)
        assert commit_c
        assert commit_c.message is not None
        assert "fixes" in commit_c.message
        assert commit_c.author_id == author.id

        # test that backfilling fills in missing message and author
        commit = Commit.objects.get(id=commit.id)
        assert commit.message == "i fixed another bug"
        assert commit.author_id == author.id

        assert ReleaseCommit.objects.filter(
            commit__key="a" * 40, commit__repository_id=repo.id, release=release
        ).exists()
        assert ReleaseCommit.objects.filter(
            commit__key="b" * 40, commit__repository_id=repo.id, release=release
        ).exists()
        assert ReleaseCommit.objects.filter(
            commit__key="c" * 40, commit__repository_id=repo.id, release=release
        ).exists()

        assert GroupLink.objects.filter(
            group_id=group.id, linked_type=GroupLink.LinkedType.commit, linked_id=commit_c.id
        ).exists()

        assert GroupResolution.objects.filter(group=group, release=release).exists()
        assert (
            GroupResolution.objects.get(group=group, release=release).status
            == GroupResolution.Status.resolved
        )
        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED

        latest_commit = Commit.objects.get(repository_id=repo.id, key="a" * 40)

        release = Release.objects.get(id=release.id)
        assert release.commit_count == 3
        assert release.authors == [str(author.id)]
        assert release.last_commit_id == latest_commit.id
        assert not GroupInbox.objects.filter(group=group).exists()

    @freeze_time()
    @receivers_raise_on_send()
    def test_using_saved_data(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")

        repo = Repository.objects.create(organization_id=org.id, name="test/repo")

        author = CommitAuthor.objects.create(
            name="foo bar baz", email="foo@example.com", organization_id=org.id
        )

        author.preload_users()
        Commit.objects.create(
            repository_id=repo.id,
            organization_id=org.id,
            key="b" * 40,
            author=author,
            date_added="2019-03-01 12:00:00+00:00",
            message="fixed a thing",
        )

        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)
        release.set_commits(
            [
                {"id": "a" * 40, "repository": repo.name},
                {"id": "b" * 40, "repository": repo.name},
                {"id": "c" * 40, "repository": repo.name},
            ]
        )

        date_format = "%Y-%m-%d %H:%M:%S"
        assert Commit.objects.filter(
            repository_id=repo.id, organization_id=org.id, key="a" * 40
        ).exists()
        commit_c = Commit.objects.get(repository_id=repo.id, organization_id=org.id, key="c" * 40)
        assert commit_c.date_added.strftime(date_format) == timezone.now().strftime(date_format)
        assert commit_c.message is None

        # Using the id/repository payload should retain existing data.
        commit_b = Commit.objects.get(repository_id=repo.id, organization_id=org.id, key="b" * 40)
        assert commit_b.message == "fixed a thing"
        assert commit_b.date_added.strftime(date_format) == "2019-03-01 12:00:00"

        latest_commit = Commit.objects.get(repository_id=repo.id, key="a" * 40)

        release = Release.objects.get(id=release.id)
        assert release.commit_count == 3
        assert release.authors == [str(author.id)]
        assert release.last_commit_id == latest_commit.id

    @patch("sentry.models.Commit.update")
    @freeze_time()
    @receivers_raise_on_send()
    def test_multiple_releases_only_updates_once(self, mock_update: MagicMock) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")

        repo = Repository.objects.create(organization_id=org.id, name="test/repo")

        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)

        release.set_commits([{"id": "b" * 40, "repository": repo.name, "message": "old message"}])

        # Setting the exact same commits, shouldn't call update
        release.set_commits([{"id": "b" * 40, "repository": repo.name, "message": "old message"}])
        assert mock_update.call_count == 0

        # Setting a different commit message, should call update
        release.set_commits([{"id": "b" * 40, "repository": repo.name, "message": "new message"}])
        assert mock_update.call_count == 1

    @receivers_raise_on_send()
    def test_resolution_support_full_featured(self) -> None:
        org = self.create_organization(owner=self.user)
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)
        add_group_to_inbox(group, GroupInboxReason.MANUAL)
        assert GroupInbox.objects.filter(group=group).exists()
        repo = Repository.objects.create(organization_id=org.id, name="test/repo")
        author = CommitAuthor.objects.create(
            organization_id=org.id, name="Foo Bar", email=self.user.email
        )
        author.preload_users()
        commit = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            message="fixes %s" % (group.qualified_short_id),
            key="alksdflskdfjsldkfajsflkslk",
            author=author,
        )

        old_release = self.create_release(project=project, version="pre-1.0")

        resolution = GroupResolution.objects.create(
            group=group,
            release=old_release,
            type=GroupResolution.Type.in_next_release,
            status=GroupResolution.Status.pending,
        )

        release = self.create_release(project=project, version="abcdabc")
        release.set_commits([{"id": commit.key, "repository": repo.name}])

        assert GroupLink.objects.filter(
            group_id=group.id, linked_type=GroupLink.LinkedType.commit, linked_id=commit.id
        ).exists()

        # Pull the object from the DB again to test updated attributes
        resolution = GroupResolution.objects.get(group=group)
        assert resolution.status == GroupResolution.Status.resolved
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.actor_id == self.user.id

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED
        assert not GroupInbox.objects.filter(group=group).exists()

    @patch("sentry.models.releases.set_commits.SCMIntegrationInteractionEvent")
    @receivers_raise_on_send()
    def test_resolution_creates_activity_when_group_already_resolved(
        self, mock_lifecycle_event: MagicMock
    ) -> None:
        # A group already RESOLVED (e.g. "resolve now", no GroupResolution)
        # whose commit later ships in a release gets a new GroupResolution. That
        # resolution must still get a matching SET_RESOLVED_IN_RELEASE activity,
        # even though the group's status didn't transition.
        org = self.create_organization(owner=self.user)
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project, status=GroupStatus.RESOLVED)
        repo = Repository.objects.create(
            organization_id=org.id,
            name="test/repo",
            provider="integrations:github",
            integration_id=123,
        )
        author = CommitAuthor.objects.create(
            organization_id=org.id, name="Foo Bar", email=self.user.email
        )
        author.preload_users()
        commit = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            message="fixes %s" % (group.qualified_short_id),
            key="a" * 40,
            author=author,
        )

        release = self.create_release(project=project, version="abcdabc")
        release.set_commits([{"id": commit.key, "repository": repo.name}])

        resolution = GroupResolution.objects.get(group=group)
        assert resolution.release == release
        assert Activity.objects.filter(
            group=group,
            type=ActivityType.SET_RESOLVED_IN_RELEASE.value,
            ident=resolution.id,
        ).exists()
        lifecycle = mock_lifecycle_event.return_value.capture.return_value.__enter__.return_value
        lifecycle.record_halt.assert_called_once_with(
            SCMResolutionHaltReason.ISSUE_ALREADY_RESOLVED
        )
        lifecycle.record_success.assert_not_called()

    @receivers_raise_on_send()
    def test_resolution_support_without_author(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)
        add_group_to_inbox(group, GroupInboxReason.MANUAL)
        assert GroupInbox.objects.filter(group=group).exists()
        repo = Repository.objects.create(organization_id=org.id, name="test/repo")
        commit = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            message="fixes %s" % (group.qualified_short_id),
            key="alksdflskdfjsldkfajsflkslk",
        )

        release = self.create_release(project=project, version="abcdabc")
        release.set_commits([{"id": commit.key, "repository": repo.name}])

        assert GroupLink.objects.filter(
            group_id=group.id, linked_type=GroupLink.LinkedType.commit, linked_id=commit.id
        ).exists()

        resolution = GroupResolution.objects.get(group=group)
        assert resolution.status == GroupResolution.Status.resolved
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.actor_id is None

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED
        assert not GroupInbox.objects.filter(group=group).exists()

    @receivers_raise_on_send()
    def test_commit_resolves_only_when_released_to_issue_project(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        frontend_project = self.create_project(organization=org, name="frontend")
        backend_project = self.create_project(organization=org, name="backend")
        frontend_group = self.create_group(project=frontend_project)
        repo = self.create_repo(project=backend_project, name="test/monorepo")
        commit = self.create_commit(
            repo=repo,
            message=f"fixes {frontend_group.qualified_short_id}",
        )
        backend_release = self.create_release(project=backend_project, version="backend@1.0.0")

        backend_release.set_commits([{"id": commit.key, "repository": repo.name}])

        assert list(backend_release.projects.all()) == [backend_project]
        assert not GroupResolution.objects.filter(
            group=frontend_group, release=backend_release
        ).exists()
        assert Group.objects.get(id=frontend_group.id).status == GroupStatus.UNRESOLVED

        frontend_release = self.create_release(project=frontend_project, version="frontend@1.0.0")
        frontend_release.set_commits([{"id": commit.key, "repository": repo.name}])

        resolution = GroupResolution.objects.get(group=frontend_group)
        assert resolution.release == frontend_release
        assert resolution.status == GroupResolution.Status.resolved
        assert Group.objects.get(id=frontend_group.id).status == GroupStatus.RESOLVED

    @patch("sentry.models.releases.set_commits.SCMIntegrationInteractionEvent")
    @patch("sentry.analytics.record")
    @receivers_raise_on_send()
    def test_resolution_records_commit_provider(
        self, mock_record: MagicMock, mock_lifecycle_event: MagicMock
    ) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)
        add_group_to_inbox(group, GroupInboxReason.MANUAL)
        repo = Repository.objects.create(
            organization_id=org.id,
            name="test/repo",
            provider="integrations:github",
            integration_id=123,
        )
        commit = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            message="fixes %s" % (group.qualified_short_id),
            key="alksdflskdfjsldkfajsflkslk",
        )

        release = self.create_release(project=project, version="abcdabc")
        release.set_commits([{"id": commit.key, "repository": repo.name}])

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED
        assert org.default_owner_id is not None
        assert_any_analytics_event(
            mock_record,
            IssueResolvedEvent(
                user_id=None,
                project_id=project.id,
                default_user_id=org.default_owner_id,
                organization_id=org.id,
                group_id=group.id,
                resolution_type="with_commit",
                provider="github",
                commit_id=commit.id,
                issue_type=group.issue_type.slug,
                issue_category=group.issue_category.name.lower(),
            ),
        )
        mock_lifecycle_event.assert_called_once_with(
            interaction_type=SCMIntegrationInteractionType.RESOLVE_ISSUE_VIA_COMMIT,
            provider_key="github",
            organization_id=org.id,
            integration_id=repo.integration_id,
        )
        mock_lifecycle_event.return_value.capture.assert_called_once_with(assume_success=False)
        capture_context = mock_lifecycle_event.return_value.capture.return_value
        lifecycle = capture_context.__enter__.return_value
        lifecycle.record_success.assert_called_once_with()
        assert capture_context.mock_calls.index(
            call.__enter__().record_success()
        ) < capture_context.mock_calls.index(call.__exit__(None, None, None))

    @patch("sentry.analytics.record")
    @receivers_raise_on_send()
    def test_resolution_without_repository_records_no_provider(
        self, mock_record: MagicMock
    ) -> None:
        """A commit with no repository configured (as uploaded manually via the API)
        still resolves the referenced issue; the auto-created repo has no provider,
        so the IssueResolvedEvent records provider=None."""
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)
        add_group_to_inbox(group, GroupInboxReason.MANUAL)

        release = self.create_release(project=project, version="abcdabc")
        release.set_commits([{"id": "a" * 40, "message": "fixes %s" % (group.qualified_short_id)}])

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED
        commit = Commit.objects.get(organization_id=org.id, key="a" * 40)
        assert org.default_owner_id is not None
        assert_any_analytics_event(
            mock_record,
            IssueResolvedEvent(
                user_id=None,
                project_id=project.id,
                default_user_id=org.default_owner_id,
                organization_id=org.id,
                group_id=group.id,
                resolution_type="with_commit",
                provider=None,
                commit_id=commit.id,
                issue_type=group.issue_type.slug,
                issue_category=group.issue_category.name.lower(),
            ),
        )

    @receivers_raise_on_send()
    def test_resolution_attributes_to_system(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)

        release = self.create_release(project=project, version="abcdabc")
        with capture_action_log() as log:
            release.set_commits(
                [{"id": "a" * 40, "message": "fixes %s" % (group.qualified_short_id)}]
            )

        log.assert_logged(
            SetResolvedInReleaseAction,
            group_id=group.id,
            source=ActionSource.SYSTEM,
            actor=SYSTEM_ACTOR,
        )

    @patch("sentry.models.releases.set_commits.SCMIntegrationInteractionEvent")
    @patch("sentry.analytics.record")
    @receivers_raise_on_send()
    def test_resolution_via_pull_request_records_merge_commit(
        self, mock_record: MagicMock, mock_lifecycle_event: MagicMock
    ) -> None:
        """A group resolved by a pull request records the PR's merge commit id on
        the IssueResolvedEvent, resolved through the release's matching commit."""
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)
        add_group_to_inbox(group, GroupInboxReason.MANUAL)
        repo = Repository.objects.create(
            organization_id=org.id,
            name="test/repo",
            provider="integrations:github",
            integration_id=123,
        )
        commit = Commit.objects.create(organization_id=org.id, repository_id=repo.id, key="b" * 40)
        pull_request = self.create_pull_request(repository_id=repo.id, organization_id=org.id)
        pull_request.update(merge_commit_sha=commit.key)
        GroupLink.objects.create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=GroupLink.LinkedType.pull_request,
            relationship=GroupLink.Relationship.resolves,
            linked_id=pull_request.id,
        )

        release = self.create_release(project=project, version="abcdabc")
        release.set_commits([{"id": commit.key, "repository": repo.name}])

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED
        assert org.default_owner_id is not None
        assert_any_analytics_event(
            mock_record,
            IssueResolvedEvent(
                user_id=None,
                project_id=project.id,
                default_user_id=org.default_owner_id,
                organization_id=org.id,
                group_id=group.id,
                resolution_type="with_commit",
                provider="github",
                commit_id=commit.id,
                issue_type=group.issue_type.slug,
                issue_category=group.issue_category.name.lower(),
            ),
        )
        mock_lifecycle_event.assert_called_once_with(
            interaction_type=SCMIntegrationInteractionType.RESOLVE_ISSUE_VIA_PR,
            provider_key="github",
            organization_id=org.id,
            integration_id=repo.integration_id,
        )
        mock_lifecycle_event.return_value.capture.assert_called_once_with(assume_success=False)
        lifecycle = mock_lifecycle_event.return_value.capture.return_value.__enter__.return_value
        lifecycle.record_success.assert_called_once_with()

    @patch("sentry.integrations.example.integration.ExampleIntegration.sync_status_outbound")
    @receivers_raise_on_send()
    def test_resolution_support_with_integration(
        self, mock_sync_status_outbound: MagicMock
    ) -> None:
        org = self.create_organization(owner=Factories.create_user())
        integration = self.create_integration(
            organization=org,
            external_id="example:1",
            provider="example",
            name="Example",
            oi_params={
                "config": {
                    "sync_comments": True,
                    "sync_status_outbound": True,
                    "sync_status_inbound": True,
                    "sync_assignee_outbound": True,
                    "sync_assignee_inbound": True,
                }
            },
        )
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)
        add_group_to_inbox(group, GroupInboxReason.MANUAL)
        assert GroupInbox.objects.filter(group=group).exists()
        external_issue = ExternalIssue.objects.get_or_create(
            organization_id=org.id, integration_id=integration.id, key="APP-%s" % group.id
        )[0]

        GroupLink.objects.get_or_create(
            group_id=group.id,
            project_id=group.project_id,
            linked_type=GroupLink.LinkedType.issue,
            linked_id=external_issue.id,
            relationship=GroupLink.Relationship.references,
        )[0]

        repo = Repository.objects.create(organization_id=org.id, name="test/repo")
        commit = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            message="fixes %s" % (group.qualified_short_id),
            key="alksdflskdfjsldkfajsflkslk",
        )

        release = self.create_release(project=project, version="abcdabc")

        with self.tasks():
            with self.feature({"organizations:integrations-issue-sync": True}):
                release.set_commits([{"id": commit.key, "repository": repo.name}])

        mock_sync_status_outbound.assert_called_once_with(external_issue, True, group.project_id)

        assert GroupLink.objects.filter(
            group_id=group.id, linked_type=GroupLink.LinkedType.commit, linked_id=commit.id
        ).exists()

        resolution = GroupResolution.objects.get(group=group)
        assert resolution.status == GroupResolution.Status.resolved
        assert resolution.release == release
        assert resolution.type == GroupResolution.Type.in_release
        assert resolution.actor_id is None

        assert Group.objects.get(id=group.id).status == GroupStatus.RESOLVED
        assert not GroupInbox.objects.filter(group=group).exists()

    @receivers_raise_on_send()
    def test_long_email(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")

        repo = Repository.objects.create(organization_id=org.id, name="test/repo")

        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)
        commit_email = "a" * 248 + "@a.com"  # 254 chars long, max valid email.
        release.set_commits(
            [
                {
                    "id": "a" * 40,
                    "repository": repo.name,
                    "author_name": "foo bar baz",
                    "author_email": commit_email,
                    "message": "i fixed a bug",
                }
            ]
        )
        commit = Commit.objects.get(repository_id=repo.id, organization_id=org.id, key="a" * 40)
        assert commit.author is not None
        assert commit.author.email == truncatechars(commit_email, COMMIT_AUTHOR_EMAIL_LENGTH)

    @receivers_raise_on_send()
    def test_multiple_authors(self) -> None:
        """Test that multiple unique authors are created and existing authors are reused."""
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        repo = Repository.objects.create(organization_id=org.id, name="test/repo")

        # Pre-create one author to test reuse
        existing_author = CommitAuthor.objects.create(
            organization_id=org.id,
            email="existing@example.com",
            name="Old Name",
        )

        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)
        release.set_commits(
            [
                {
                    "id": "a" * 40,
                    "repository": repo.name,
                    "author_email": "author1@example.com",
                    "author_name": "Author One",
                    "message": "commit 1",
                },
                {
                    "id": "b" * 40,
                    "repository": repo.name,
                    "author_email": "author2@example.com",
                    "author_name": "Author Two",
                    "message": "commit 2",
                },
                {
                    "id": "c" * 40,
                    "repository": repo.name,
                    "author_email": "EXISTING@example.com",  # Test case-insensitive reuse
                    "author_name": "New Name",  # Test name update
                    "message": "commit 3",
                },
                {
                    "id": "d" * 40,
                    "repository": repo.name,
                    # No author_email - should handle gracefully
                    "message": "commit 4",
                },
            ]
        )

        # Verify new authors were created
        assert CommitAuthor.objects.filter(
            organization_id=org.id, email="author1@example.com"
        ).exists()
        assert CommitAuthor.objects.filter(
            organization_id=org.id, email="author2@example.com"
        ).exists()

        # Verify existing author was reused (not duplicated) and name was updated
        assert (
            CommitAuthor.objects.filter(
                organization_id=org.id, email="existing@example.com"
            ).count()
            == 1
        )
        existing_author.refresh_from_db()
        assert existing_author.name == "New Name"

        # Verify commits have correct authors
        commit_a = Commit.objects.get(repository_id=repo.id, key="a" * 40)
        assert commit_a.author is not None
        assert commit_a.author.email == "author1@example.com"

        commit_c = Commit.objects.get(repository_id=repo.id, key="c" * 40)
        assert commit_c.author is not None
        assert commit_c.author.id == existing_author.id

        commit_d = Commit.objects.get(repository_id=repo.id, key="d" * 40)
        assert commit_d.author is None

    def _set_coauthor_commit(self, message: str) -> tuple[list[str] | None, CommitAuthor]:
        repo, _ = Repository.objects.get_or_create(
            organization_id=self.organization.id, name="test/repo"
        )
        release = Release.objects.create(version=uuid4().hex, organization=self.organization)
        release.add_project(self.project)
        release.set_commits(
            [
                {
                    "id": uuid4().hex,
                    "repository": repo.name,
                    "author_email": "123+some-bot[bot]@users.noreply.github.com",
                    "author_name": "some-bot[bot]",
                    "message": message,
                },
            ]
        )
        bot = CommitAuthor.objects.get(
            organization_id=self.organization.id,
            email="123+some-bot[bot]@users.noreply.github.com",
        )
        release.refresh_from_db()
        return release.authors, bot

    def _create_commit_author(self, email: str, external_id: str | None = None) -> CommitAuthor:
        return CommitAuthor.objects.create(
            organization_id=self.organization.id, email=email, external_id=external_id
        )

    _COAUTHORS_MESSAGE = (
        "feat: Do a thing\n\n"
        "Co-authored-by: Co Author <CoAuthor@example.com>\n"
        "Co-Authored-By: Octo Cat <456+octocat@users.noreply.github.com>\n"
        "co-authored-by: Stranger <stranger@example.com>"
    )

    def test_coauthors_are_release_authors(self) -> None:
        by_email = self._create_commit_author("coauthor@example.com")
        by_login = self._create_commit_author("octocat@example.com", "github:OctoCat")

        with self.feature("organizations:release-commit-coauthors"):
            authors, bot = self._set_coauthor_commit(self._COAUTHORS_MESSAGE)

        stranger = CommitAuthor.objects.get(
            organization_id=self.organization.id, email="stranger@example.com"
        )
        assert stranger.name == "Stranger"
        assert authors == [str(bot.id), str(by_email.id), str(by_login.id), str(stranger.id)]

    def test_coauthors_ignored_without_feature(self) -> None:
        self._create_commit_author("coauthor@example.com")

        authors, bot = self._set_coauthor_commit(self._COAUTHORS_MESSAGE)

        assert authors == [str(bot.id)]
        assert not CommitAuthor.objects.filter(email="stranger@example.com").exists()

    def test_coauthor_created_when_unknown(self) -> None:
        with self.feature("organizations:release-commit-coauthors"):
            authors, bot = self._set_coauthor_commit(
                "feat: Do a thing\n\nCo-authored-by: Octo Cat <456+OctoCat@users.noreply.github.com>"
            )
            again, _ = self._set_coauthor_commit(
                "feat: Do another thing\n\nCo-authored-by: Octo Cat <456+octocat@users.noreply.github.com>"
            )

        created = CommitAuthor.objects.get(
            organization_id=self.organization.id, email="456+octocat@users.noreply.github.com"
        )
        assert created.name == "Octo Cat"
        assert authors == [str(bot.id), str(created.id)]
        # A later trailer for the same person reuses the author.
        assert again == [str(bot.id), str(created.id)]

    def test_coauthors_capped_per_commit(self) -> None:
        trailers = "\n".join(
            f"Co-authored-by: Person {i} <person{i}@example.com>" for i in range(12)
        )

        with self.feature("organizations:release-commit-coauthors"):
            authors, _ = self._set_coauthor_commit(f"feat: Do a thing\n\n{trailers}")

        assert authors is not None
        assert len(authors) == 11
        assert not CommitAuthor.objects.filter(email="person10@example.com").exists()

    def test_coauthor_noreply_author_replaced_by_resolved_login(self) -> None:
        self._create_commit_author("456+octocat@users.noreply.github.com")
        resolved = self._create_commit_author("octocat@example.com", "github:OctoCat")

        with self.feature("organizations:release-commit-coauthors"):
            authors, bot = self._set_coauthor_commit(
                "feat: Do a thing\n\nCo-authored-by: Octo Cat <456+OctoCat@users.noreply.github.com>"
            )

        assert authors == [str(bot.id), str(resolved.id)]

    def test_coauthor_matches_login_only_noreply_address(self) -> None:
        unresolved = self._create_commit_author("octocat@users.noreply.github.com")

        with self.feature("organizations:release-commit-coauthors"):
            authors, bot = self._set_coauthor_commit(
                "feat: Do a thing\n\nCo-authored-by: Octo Cat <456+OctoCat@users.noreply.github.com>"
            )

        assert authors == [str(bot.id), str(unresolved.id)]

    def test_coauthors_only_from_trailer_block(self) -> None:
        self._create_commit_author("alice@example.com")
        self._create_commit_author("bob@example.com")

        with self.feature("organizations:release-commit-coauthors"):
            authors, bot = self._set_coauthor_commit(
                'Revert "feat: Do a thing"\n\n'
                "The reverted commit said:\n\n"
                "Co-authored-by: Alice <alice@example.com>\n\n"
                "This restores the old behavior."
            )
            subject_only, _ = self._set_coauthor_commit("Co-authored-by: Bob <bob@example.com>")

        assert authors == [str(bot.id)]
        assert subject_only == [str(bot.id)]

    @override_options({"releases.set-commits.max-commits": 2})
    def test_keeps_only_newest_commits_over_limit(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org)
        repo = Repository.objects.create(organization_id=org.id, name="test/repo")
        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)
        now = timezone.now()

        with patch("sentry.models.releases.set_commits.logger") as mock_logger:
            release.set_commits(
                [
                    {
                        "id": "a" * 40,
                        "repository": repo.name,
                        "timestamp": now - timedelta(hours=2),
                    },
                    {"id": "b" * 40, "repository": repo.name, "timestamp": now},
                    {
                        "id": "c" * 40,
                        "repository": repo.name,
                        "timestamp": now - timedelta(hours=1),
                    },
                    # Ignored commits are dropped before the limit is applied.
                    {
                        "id": "d" * 40,
                        "repository": repo.name,
                        "timestamp": now + timedelta(hours=1),
                        "message": "#skipsentry",
                    },
                ]
            )

        assert set(
            ReleaseCommit.objects.filter(release=release).values_list("commit__key", flat=True)
        ) == {"b" * 40, "c" * 40}
        assert not Commit.objects.filter(repository_id=repo.id, key="a" * 40).exists()

        release.refresh_from_db()
        assert release.commit_count == 2
        assert release.last_commit_id == Commit.objects.get(repository_id=repo.id, key="b" * 40).id

        mock_logger.info.assert_any_call(
            "set_commits.truncated",
            extra={
                "organization_id": org.id,
                "release_id": release.id,
                "original_count": 3,
                "truncated_count": 2,
            },
        )


class SetRefsTest(SetRefsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.release = Release.objects.create(version="abcdabc", organization=self.org)
        self.release.add_project(self.project)

    @patch("sentry.tasks.commits.fetch_commits")
    @receivers_raise_on_send()
    def test_simple(self, mock_fetch_commit: MagicMock) -> None:
        refs: list[dict[str, Any]] = [
            {
                "repository": "test/repo",
                "previousCommit": "previous-commit-id",
                "commit": "current-commit-id",
            },
            {
                "repository": "test/repo",
                "previousCommit": "previous-commit-id-2",
                "commit": "current-commit-id-2",
            },
        ]

        self.release.set_refs(refs, self.user.id, True)

        commits = Commit.objects.all().order_by("id")
        self.assert_commit(commits[0], refs[0]["commit"])
        self.assert_commit(commits[1], refs[1]["commit"])

        head_commits = ReleaseHeadCommit.objects.all()
        self.assert_head_commit(head_commits[0], refs[1]["commit"])

        self.assert_fetch_commits(mock_fetch_commit, None, self.release.id, refs)

    @patch("sentry.tasks.commits.fetch_commits")
    @receivers_raise_on_send()
    def test_invalid_repos(self, mock_fetch_commit: MagicMock) -> None:
        refs = [
            {
                "repository": "unknown-repository-name",
                "previousCommit": "previous-commit-id",
                "commit": "current-commit-id",
            },
            {
                "repository": "unknown-repository-name",
                "previousCommit": "previous-commit-id-2",
                "commit": "current-commit-id-2",
            },
        ]

        with pytest.raises(InvalidRepository):
            self.release.set_refs(refs, self.user.id)

        assert len(Commit.objects.all()) == 0
        assert len(ReleaseHeadCommit.objects.all()) == 0

    @patch("sentry.tasks.commits.fetch_commits")
    @receivers_raise_on_send()
    def test_handle_commit_ranges(self, mock_fetch_commit: MagicMock) -> None:
        refs: list[dict[str, Any]] = [
            {
                "repository": "test/repo",
                "previousCommit": None,
                "commit": "previous-commit-id..current-commit-id",
            },
            {
                "repository": "test/repo",
                "previousCommit": "previous-commit-will-be-ignored",
                "commit": "previous-commit-id-2..current-commit-id-2",
            },
            {"repository": "test/repo", "commit": "previous-commit-id-3..current-commit-id-3"},
        ]

        self.release.set_refs(refs, self.user.id, True)

        commits = Commit.objects.all().order_by("id")
        self.assert_commit(commits[0], "current-commit-id")
        self.assert_commit(commits[1], "current-commit-id-2")
        self.assert_commit(commits[2], "current-commit-id-3")

        head_commits = ReleaseHeadCommit.objects.all()
        self.assert_head_commit(head_commits[0], "current-commit-id-3")

        self.assert_fetch_commits(mock_fetch_commit, None, self.release.id, refs)

    @patch("sentry.tasks.commits.fetch_commits")
    @receivers_raise_on_send()
    def test_fetch_false(self, mock_fetch_commit: MagicMock) -> None:
        refs = [
            {
                "repository": "test/repo",
                "previousCommit": "previous-commit-id",
                "commit": "current-commit-id",
            },
            {
                "repository": "test/repo",
                "previousCommit": "previous-commit-id-2",
                "commit": "current-commit-id-2",
            },
        ]

        self.release.set_refs(refs, self.user.id, False)

        commits = Commit.objects.all().order_by("id")
        self.assert_commit(commits[0], refs[0]["commit"])
        self.assert_commit(commits[1], refs[1]["commit"])

        head_commits = ReleaseHeadCommit.objects.all()
        self.assert_head_commit(head_commits[0], refs[1]["commit"])

        assert len(mock_fetch_commit.method_calls) == 0

    def test_invalid_version_none_value(self) -> None:
        assert not Release.is_valid_version(None)

    def test_invalid_version(self) -> None:
        cases = ["", "latest", ".", "..", "\t", "\n", "  "]

        for case in cases:
            with pytest.raises(ValidationError):
                Release.objects.create(version=case, organization=self.org)

        with pytest.raises(ValidationError):
            Release.objects.create(organization=self.org)

    # @staticmethod
    def test_invalid_chars_in_version(self) -> None:
        version = (
            "\n> rfrontend@0.1.0 release:version\n> echo 'dev-19be1b7e-dirty'\n\ndev-19be1b7e-dirty"
        )
        assert not Release.is_valid_version(version)

        version = "\t hello world"
        assert not Release.is_valid_version(version)

        version = "\f hello world again"
        assert not Release.is_valid_version(version)

        version = "/ helo"
        assert not Release.is_valid_version(version)

        version = "\r hello world again"
        assert not Release.is_valid_version(version)

        version = "\x0c dogs and rabbits"
        assert not Release.is_valid_version(version)

        version = "\\ hello world again"
        assert not Release.is_valid_version(version)

    def test_get_previous_release(self) -> None:
        project = self.create_project()
        release1 = Release.objects.create(version="1", organization=self.org)
        release1.add_project(project)

        # Other release is assigned to a different project.
        release = get_previous_release(self.release)
        assert release is None

        release2 = Release.objects.create(version="2", organization=self.org)
        release2.add_project(self.project)

        # Other release is assigned to a matching project.
        release = get_previous_release(self.release)
        assert release is not None
        assert release.id == release2.id


class SemverReleaseParseTestCase(TestCase):
    def setUp(self) -> None:
        self.org = self.create_organization()

    def test_parse_release_into_semver_cols(self) -> None:
        """
        Test that ensures that release version is parsed into the semver cols on Release model
        and that if build code can be parsed as a 64 bit integer then it is stored in build_number
        """
        version = "org.example.FooApp@1.0rc1+20200101100"
        release = Release.objects.create(organization=self.org, version=version)
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == "rc1"
        assert release.build_code == "20200101100"
        assert release.build_number == 20200101100
        assert release.package == "org.example.FooApp"

    def test_parse_release_into_semver_cols_using_custom_get_or_create(self) -> None:
        """
        Test that ensures that release version is parsed into the semver cols on Release model
        when using the custom `Release.get_or_create` method
        """
        version = "org.example.FooApp@1.0rc1+20200101100"
        project = self.create_project(organization=self.org, name="foo")
        release = Release.get_or_create(project=project, version=version)
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == "rc1"
        assert release.build_code == "20200101100"
        assert release.build_number == 20200101100
        assert release.package == "org.example.FooApp"

    def test_parse_release_into_semver_cols_with_non_int_build_code(self) -> None:
        """
        Test that ensures that if the build_code passed as part of the semver version cannot be
        parsed as a 64 bit integer due to non int release then build number is left empty
        """
        version = "org.example.FooApp@1.0rc1+whatever"
        release = Release.objects.create(organization=self.org, version=version)
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == "rc1"
        assert release.build_code == "whatever"
        assert release.build_number is None
        assert release.package == "org.example.FooApp"

    def test_parse_release_into_semver_cols_with_int_build_code_gt_64_int(self) -> None:
        """
        Test that ensures that if the build_code passed as part of the semver version cannot be
        parsed as a 64 bit integer due to bigger than 64 bit integer then build number is left empty
        """
        version = "org.example.FooApp@1.0rc1+202001011005464576758979789794566455464746"
        release = Release.objects.create(organization=self.org, version=version)
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == "rc1"
        assert release.build_code == "202001011005464576758979789794566455464746"
        assert release.build_number is None
        assert release.package == "org.example.FooApp"

    def test_parse_release_into_semver_cols_with_negative_build_code(self) -> None:
        """
        Test that ensures that if the build_code passed as part of the semver version can be
        parsed as a 64 bit integer but has a negative sign then build number is left
        empty
        """
        version = "org.example.FooApp@1.0rc1+-2020"
        release = Release.objects.create(organization=self.org, version=version)
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == "rc1"
        assert release.build_code == "-2020"
        assert release.build_number is None
        assert release.package == "org.example.FooApp"

    def test_parse_release_into_semver_cols_with_no_prerelease(self) -> None:
        """
        Test that ensures that prerelease is stores as an empty string if not included
        in the version.
        """
        version = "org.example.FooApp@1.0+whatever"
        release = Release.objects.create(organization=self.org, version=version)
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == ""
        assert release.build_code == "whatever"
        assert release.build_number is None
        assert release.package == "org.example.FooApp"

    def test_parse_non_semver_should_not_fail(self) -> None:
        """
        Test that ensures nothing breaks when sending a non semver compatible release
        """
        version = "hello world"
        release = Release.objects.create(organization=self.org, version=version)
        assert release.version == "hello world"

    def test_parse_release_overflow_bigint(self) -> None:
        """
        Tests that we don't error if we have a version component that is larger than
        a postgres bigint.
        """
        version = "org.example.FooApp@9223372036854775808.1.2.3-r1+12345"
        release = Release.objects.create(organization=self.org, version=version)
        assert release.version == version
        assert release.major is None
        assert release.minor is None
        assert release.patch is None
        assert release.revision is None
        assert release.prerelease is None
        assert release.build_code is None
        assert release.build_number is None
        assert release.package is None

    def test_parse_release_into_semver_cols_with_get_or_create(self) -> None:
        """
        Test that ensures get_or_create populates semver fields
        """
        version = "org.example.FooApp@1.0rc1+-2020"
        release, _ = Release.objects.get_or_create(
            organization=self.org, version=version, defaults={"status": ReleaseStatus.OPEN}
        )
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == "rc1"
        assert release.build_code == "-2020"
        assert release.build_number is None
        assert release.package == "org.example.FooApp"

    def test_parse_release_into_semver_cols_on_pre_save(self) -> None:
        """
        Test that ensures that calling save on a new Release instance parses version into semver
        columns
        """
        version = "org.example.FooApp@1.0rc1+-2020"
        release = Release(organization=self.org, version=version)
        release.save()
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == "rc1"
        assert release.build_code == "-2020"
        assert release.build_number is None
        assert release.package == "org.example.FooApp"

    def test_does_not_parse_release_into_semver_cols_on_pre_save_for_existing_release(self) -> None:
        """
        Test that ensures that calling save on an existing Release instance does not re-parse
        version into semver columns
        """
        version = "org.example.FooApp@1.0rc1+-2020"
        release = Release(organization=self.org, version=version)
        release.save()
        assert release.major == 1
        assert release.minor == 0
        assert release.patch == 0
        assert release.revision == 0
        assert release.prerelease == "rc1"
        assert release.build_code == "-2020"
        assert release.build_number is None
        assert release.package == "org.example.FooApp"
        release.version = "org.example.FooApp@1.0rc1+-1999"
        release.save()
        assert release.build_code == "-2020"


class ReleaseFilterBySemverTest(TestCase):
    def test_invalid_query(self) -> None:
        with pytest.raises(
            InvalidSearchQuery,
            match=INVALID_SEMVER_MESSAGE,
        ):
            Release.objects.filter_by_semver(self.organization.id, parse_semver("1.2.hi", ">"))

    def run_test(
        self,
        operator: str,
        version: str,
        expected_releases: list[Release],
        organization_id: int | None = None,
        projects: list[Project] | None = None,
    ) -> None:
        organization_id = organization_id if organization_id else self.organization.id
        project_ids = [p.id for p in projects] if projects else None
        assert set(
            Release.objects.filter_by_semver(
                organization_id, parse_semver(version, operator), project_ids=project_ids
            )
        ) == set(expected_releases)

    def test(self) -> None:
        release = self.create_release(version="test@1.2.3")
        release_2 = self.create_release(version="test@1.2.4")
        self.run_test(">", "1.2.3", [release_2])
        self.run_test(">=", "1.2.4", [release_2])
        self.run_test("<", "1.2.4", [release])
        self.run_test("<=", "1.2.3", [release])
        self.run_test("!=", "1.2.3", [release_2])

    def test_prerelease(self) -> None:
        # Prerelease has weird sorting rules, where an empty string is higher priority
        # than a non-empty string. Make sure this sorting works
        release = self.create_release(version="test@1.2.3-alpha")
        release_1 = self.create_release(version="test@1.2.3-beta")
        release_2 = self.create_release(version="test@1.2.3")
        release_3 = self.create_release(version="test@1.2.4-alpha")
        release_4 = self.create_release(version="test@1.2.4")
        self.run_test(">=", "1.2.3", [release_2, release_3, release_4])
        self.run_test(
            ">=",
            "1.2.3-beta",
            [release_1, release_2, release_3, release_4],
        )
        self.run_test("<", "1.2.3", [release_1, release])

    def test_granularity(self) -> None:
        self.create_release(version="test@1.0.0.0")
        release_2 = self.create_release(version="test@1.2.0.0")
        release_3 = self.create_release(version="test@1.2.3.0")
        release_4 = self.create_release(version="test@1.2.3.4")
        release_5 = self.create_release(version="test@2.0.0.0")
        self.run_test(
            ">",
            "1",
            [release_2, release_3, release_4, release_5],
        )
        self.run_test(">", "1.2", [release_3, release_4, release_5])
        self.run_test(">", "1.2.3", [release_4, release_5])
        self.run_test(">", "1.2.3.4", [release_5])
        self.run_test(">", "2", [])

    def test_wildcard(self) -> None:
        release_1 = self.create_release(version="test@1.0.0.0")
        release_2 = self.create_release(version="test@1.2.0.0")
        release_3 = self.create_release(version="test@1.2.3.0")
        release_4 = self.create_release(version="test@1.2.3.4")
        release_5 = self.create_release(version="test@2.0.0.0")

        self.run_test(
            "=",
            "1.X",
            [release_1, release_2, release_3, release_4],
        )
        self.run_test("=", "1.2.*", [release_2, release_3, release_4])
        self.run_test("=", "1.2.3.*", [release_3, release_4])
        self.run_test("=", "1.2.3.4", [release_4])
        self.run_test("=", "2.*", [release_5])

    def test_package(self) -> None:
        release = self.create_release(version="test@1.2.3")
        release_2 = self.create_release(version="test2@1.2.3")
        self.run_test(">=", "test@1.2.3", [release])
        self.run_test(">=", "test2@1.2.3", [release_2])

    def test_project(self) -> None:
        project_2 = self.create_project()
        release = self.create_release(version="test@1.2.3")
        release_2 = self.create_release(version="test@1.2.4")
        release_3 = self.create_release(version="test@1.2.5", additional_projects=[project_2])
        release_4 = self.create_release(version="test@1.2.6", project=project_2)
        self.run_test(">=", "test@1.2.3", [release, release_2, release_3, release_4])
        self.run_test(
            ">=",
            "test@1.2.3",
            [release, release_2, release_3, release_4],
            projects=[self.project, project_2],
        )
        self.run_test(">=", "test@1.2.3", [release, release_2, release_3], projects=[self.project])
        self.run_test(">=", "test@1.2.3", [release_3, release_4], projects=[project_2])


class ReleaseFilterBySemverBuildTest(TestCase):
    def run_test(
        self,
        operator: str,
        build: str,
        expected_releases: list[Release],
        organization_id: int | None = None,
        projects: list[Project] | None = None,
    ) -> None:
        organization_id = organization_id if organization_id else self.organization.id
        project_ids = [p.id for p in projects] if projects else None
        assert set(
            Release.objects.filter_by_semver_build(
                organization_id, operator, build, project_ids=project_ids
            )
        ) == set(expected_releases)

    def test_no_build(self) -> None:
        self.create_release(version="test@1.2.3")
        self.create_release(version="test@1.2.4")
        self.run_test("gt", "100", [])
        self.run_test("exact", "105aab", [])

    def test_numeric(self) -> None:
        release_1 = self.create_release(version="test@1.2.3+123")
        release_2 = self.create_release(version="test@1.2.4+456")
        self.create_release(version="test@1.2.4+123abc")
        self.run_test("gt", "123", [release_2])
        self.run_test("lte", "123", [release_1])
        self.run_test("exact", "123", [release_1])

    def test_large_numeric(self) -> None:
        release_1 = self.create_release(version="test@1.2.3+9223372036854775808")
        self.create_release(version="test@1.2.3+9223372036854775809")

        # This should only return `release_1`, since this exceeds the max size for a bigint and
        # so should fall back to an exact string match instead.
        self.run_test("gt", "9223372036854775808", [release_1])

    def test_text(self) -> None:
        release_1 = self.create_release(version="test@1.2.3+123")
        release_2 = self.create_release(version="test@1.2.4+1234")
        release_3 = self.create_release(version="test@1.2.4+123abc")

        self.run_test("exact", "", [release_1, release_2, release_3])
        self.run_test("exact", "*", [release_1, release_2, release_3])
        self.run_test("exact", "123*", [release_1, release_2, release_3])
        self.run_test("exact", "123a*", [release_3])
        self.run_test("exact", "123ab", [])
        self.run_test("exact", "123abc", [release_3])


class ReleaseFilterByStageTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.production = self.create_environment(name="production", project=self.project)
        self.staging = self.create_environment(name="staging", project=self.project)
        now = timezone.now()

        # Adopted in production, low adoption in staging.
        self.adopted_in_production = self.create_release(
            version="adopted-in-production",
            environments=[self.production, self.staging],
            adopted=now,
        )
        ReleaseProjectEnvironment.objects.filter(
            release=self.adopted_in_production, environment=self.staging
        ).update(adopted=None)

        # Adopted in production, replaced in staging.
        self.replaced_in_staging = self.create_release(
            version="replaced-in-staging",
            environments=[self.production, self.staging],
            adopted=now,
        )
        ReleaseProjectEnvironment.objects.filter(
            release=self.replaced_in_staging, environment=self.staging
        ).update(unadopted=now)

    def run_test(
        self,
        operator: str,
        stage: str | list[str],
        environment: str | int,
        expected_releases: list[Release],
    ) -> None:
        assert set(
            Release.objects.filter_by_stage(
                self.organization.id,
                operator,
                stage,
                project_ids=[self.project.id],
                environments=[environment],
            )
        ) == set(expected_releases)

    def test_stage_is_scoped_to_environment(self) -> None:
        self.run_test(
            "=",
            ReleaseStages.ADOPTED,
            "production",
            [self.adopted_in_production, self.replaced_in_staging],
        )
        self.run_test("=", ReleaseStages.ADOPTED, "staging", [])
        self.run_test("=", ReleaseStages.LOW_ADOPTION, "production", [])
        self.run_test("=", ReleaseStages.LOW_ADOPTION, "staging", [self.adopted_in_production])
        self.run_test("=", ReleaseStages.REPLACED, "production", [])
        self.run_test("=", ReleaseStages.REPLACED, "staging", [self.replaced_in_staging])

    def test_negated_stage_is_scoped_to_environment(self) -> None:
        self.run_test("!=", ReleaseStages.ADOPTED, "production", [])
        self.run_test(
            "!=",
            ReleaseStages.ADOPTED,
            "staging",
            [self.adopted_in_production, self.replaced_in_staging],
        )

    def test_multiple_stages_are_scoped_to_environment(self) -> None:
        self.run_test(
            "IN",
            [ReleaseStages.ADOPTED, ReleaseStages.REPLACED],
            "staging",
            [self.replaced_in_staging],
        )

    def test_environment_id(self) -> None:
        self.run_test(
            "=",
            ReleaseStages.ADOPTED,
            self.production.id,
            [self.adopted_in_production, self.replaced_in_staging],
        )
        self.run_test("=", ReleaseStages.ADOPTED, self.staging.id, [])
        self.run_test(
            "=", ReleaseStages.LOW_ADOPTION, self.staging.id, [self.adopted_in_production]
        )

    def test_unknown_environment(self) -> None:
        self.run_test("=", ReleaseStages.ADOPTED, "does-not-exist", [])

    def test_requires_single_environment(self) -> None:
        with pytest.raises(InvalidSearchQuery, match="Choose a single environment"):
            Release.objects.filter_by_stage(
                self.organization.id, "=", ReleaseStages.ADOPTED, environments=None
            )
        with pytest.raises(InvalidSearchQuery, match="Choose a single environment"):
            Release.objects.filter_by_stage(
                self.organization.id,
                "=",
                ReleaseStages.ADOPTED,
                environments=["production", "staging"],
            )

    def test_rejects_environment_that_is_not_a_name_or_id(self) -> None:
        with pytest.raises(TypeError, match="Expected an environment name or id"):
            Release.objects.filter_by_stage(
                self.organization.id,
                "=",
                ReleaseStages.ADOPTED,
                environments=[self.production],  # type: ignore[list-item]
            )


class FollowsSemverVersioningSchemeTestCase(TestCase):
    def setUp(self) -> None:
        self.org = self.create_organization()
        self.fake_package = "_fake_package_prj_"

        # Project with 10 semver releases
        self.proj_1 = self.create_project(organization=self.org)
        for i in range(10):
            self.create_release(version=f"fake_package-ahmed@1.1.{i}", project=self.proj_1)

    def test_follows_semver_with_all_releases_semver_and_semver_release_version(self) -> None:
        """
        Test that ensures that when the last 10 releases and the release version passed in as an arg
        follow semver versioning, then True should be returned
        """
        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id, project_id=self.proj_1.id, release_version="fake_package@2.0.0"
            )
            is True
        )

    def test_follows_semver_all_releases_semver_and_missing_package_semver_release_version(
        self,
    ) -> None:
        """
        Test that ensures that even if a project is following semver, then if the release_version
        supplied lacks a package, then for that specific release we opt the project out of being
        considered a semver project
        """
        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id, project_id=self.proj_1.id, release_version="2.0.0"
            )
            is False
        )

    def test_follows_semver_with_all_releases_semver_and_no_release_version(self) -> None:
        """
        Test that ensures that when the last 10 releases follow semver versioning and no release
        version is passed in as an argument, then True should be returned
        """
        assert (
            follows_semver_versioning_scheme(org_id=self.org.id, project_id=self.proj_1.id) is True
        )

    def test_follows_semver_with_all_releases_semver_and_non_semver_release_version(self) -> None:
        """
        Test that ensures that even if the last 10 releases follow semver but the passed in
        release_version doesn't then we should return False because we should not follow semver
        versioning in this case
        """
        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id, project_id=self.proj_1.id, release_version="fizbuzz"
            )
            is False
        )

    def test_follows_semver_user_accidentally_stopped_using_semver_a_few_times(self) -> None:
        """
        Test that ensures that when a user accidentally stops using semver versioning for a few
        times but there exists at least one semver compliant release in the last 3 releases and
        at least 3 releases that are semver compliant in the last 10 then we still consider
        project to be following semantic versioning
        """
        proj = self.create_project(organization=self.org)

        for i in range(2):
            self.create_release(version=f"{self.fake_package}{proj.id}@1.{i}", project=proj)
        for i in range(7):
            self.create_release(version=f"foo release {i}", project=proj)
        self.create_release(version=f"{self.fake_package}{proj.id}@1.9", project=proj)

        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id,
                project_id=proj.id,
            )
            is True
        )

    def test_follows_semver_user_stops_using_semver(self) -> None:
        """
        Test that ensures that if a user stops using semver and so the last 3 releases in the last
        10 releases are all non-semver releases, then the project does not follow semver anymore
        since 1st condition of at least one semver release in the last 3 has to be a semver
        release is not satisfied
        """
        proj = self.create_project(organization=self.org)

        for i in range(7):
            self.create_release(version=f"{self.fake_package}{proj.id}@1.{i}", project=proj)
        for i in range(3):
            self.create_release(version=f"helloworld {i}", project=proj)

        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id,
                project_id=proj.id,
            )
            is False
        )

    def test_follows_semver_user_accidentally_uses_semver_a_few_times(self) -> None:
        """
        Test that ensures that if user accidentally uses semver compliant versions for a few
        times then the project will not be considered to be using semver
        """
        proj = self.create_project(organization=self.org)

        for i in range(8):
            self.create_release(version=f"foo release {i}", project=proj)
        for i in range(2):
            self.create_release(version=f"{self.fake_package}{proj.id}@1.{i}", project=proj)

        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id,
                project_id=proj.id,
            )
            is False
        )

    def test_follows_semver_user_starts_using_semver(self) -> None:
        """
        Test that ensures if a user starts using semver by having at least the last 3 releases
        using semver then we consider the project to be using semver
        """
        proj = self.create_project(organization=self.org)

        for i in range(7):
            self.create_release(version=f"foo release {i}", project=proj)
        for i in range(3):
            self.create_release(version=f"{self.fake_package}{proj.id}@1.{i}", project=proj)

        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id,
                project_id=proj.id,
            )
            is True
        )

    def test_follows_semver_user_starts_using_semver_with_less_than_10_recent_releases(
        self,
    ) -> None:
        """
        Test that ensures that a project with only 5 (<10) releases and at least one semver
        release in the most recent releases is considered to be following semver
        """
        proj = self.create_project(organization=self.org)

        for i in range(4):
            self.create_release(version=f"helloworld {i}", project=proj)
        self.create_release(version=f"{self.fake_package}{proj.id}@1.0", project=proj)

        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id,
                project_id=proj.id,
            )
            is True
        )

    def test_follows_semver_check_when_project_only_has_two_releases(self) -> None:
        """
        Test that ensures that when a project has only two releases, then we consider project to
        be semver or not based on if the most recent release follows semver or not
        """
        # Case: User just started using semver
        proj = self.create_project(organization=self.org)
        self.create_release(version="helloworld 0", project=proj)
        self.create_release(version=f"{self.fake_package}{proj.id}@1.0", project=proj)
        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id,
                project_id=proj.id,
            )
            is True
        )

        # Case: User just stopped using semver
        proj_2 = self.create_project(organization=self.org)
        self.create_release(version=f"{self.fake_package}{proj_2.id}@1.0", project=proj_2)
        self.create_release(version="helloworld 1", project=proj_2)
        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id,
                project_id=proj_2.id,
            )
            is False
        )

    def test_follows_semver_check_with_archived_non_semver_releases(self) -> None:
        """
        Test that ensures that when a project has a mix of archived non-semver releases and active semver releases,
        then we consider the project to be following semver.
        """
        proj = self.create_project(organization=self.org)

        # Create semver releases that are not archived
        for i in range(4):
            self.create_release(version=f"{self.fake_package}@1.0.{i}", project=proj)

        # Create non-semver releases and archive them
        for i in range(6):
            release = self.create_release(version=f"notsemver-{i}", project=proj)
            release.update(status=ReleaseStatus.ARCHIVED)

        assert (
            follows_semver_versioning_scheme(
                org_id=self.org.id,
                project_id=proj.id,
            )
            is True
        )


class ClearCommitsTestCase(TestCase):
    @receivers_raise_on_send()
    def test_simple(self) -> None:
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")
        group = self.create_group(project=project)

        repo = Repository.objects.create(organization_id=org.id, name="test/repo")

        author = CommitAuthor.objects.create(
            name="foo bar baz", email="foo@example.com", organization_id=org.id
        )

        author2 = CommitAuthor.objects.create(
            name="foo bar boo", email="baroo@example.com", organization_id=org.id
        )

        author.preload_users()
        author2.preload_users()
        commit = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            author=author,
            date_added="2019-03-01 12:00:00+00:00",
            message="fixes %s" % (group.qualified_short_id),
            key="alksdflskdfjsldkfajsflkslk",
        )
        commit2 = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo.id,
            author=author2,
            date_added="2019-03-01 12:02:00+00:00",
            message="i fixed something",
            key="lskfslknsdkcsnlkdflksfdkls",
        )

        release = Release.objects.create(version="abcdabc", organization=org)
        release.add_project(project)
        release.set_commits(
            [
                {"id": commit.key, "repository": repo.name},
                {"id": commit2.key, "repository": repo.name},
            ]
        )
        # Confirm setup works
        assert ReleaseCommit.objects.filter(commit=commit, release=release).exists()
        assert ReleaseCommit.objects.filter(commit=commit2, release=release).exists()

        assert release.commit_count == 2
        assert release.authors == [str(author.id), str(author2.id)]
        assert release.last_commit_id == commit.id

        assert ReleaseHeadCommit.objects.filter(
            release_id=release.id, commit_id=commit.id, repository_id=repo.id
        ).exists()

        # Now clear the release;
        release.clear_commits()
        assert not ReleaseCommit.objects.filter(commit=commit, release=release).exists()
        assert not ReleaseCommit.objects.filter(commit=commit2, release=release).exists()
        assert not ReleaseHeadCommit.objects.filter(
            release_id=release.id, commit_id=commit.id, repository_id=repo.id
        ).exists()

        assert release.commit_count == 0
        assert release.authors == []
        assert not release.last_commit_id

        # Commits should still exist
        assert Commit.objects.filter(
            id=commit.id, organization_id=org.id, repository_id=repo.id
        ).exists()
        assert Commit.objects.filter(
            id=commit2.id, organization_id=org.id, repository_id=repo.id
        ).exists()

    @receivers_raise_on_send()
    def test_clear_commits_with_multiple_repositories(self) -> None:
        """
        Test that clear_commits works correctly when a release has commits
        from multiple repositories, which creates multiple ReleaseHeadCommit objects.

        This test would fail on master with .get() raising MultipleObjectsReturned,
        but passes with the fix using .filter().
        """
        org = self.create_organization(owner=Factories.create_user())
        project = self.create_project(organization=org, name="foo")

        # Create multiple repositories
        repo1 = Repository.objects.create(organization_id=org.id, name="test/repo1")
        repo2 = Repository.objects.create(organization_id=org.id, name="test/repo2")

        # Create commits in each repository
        commit1 = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo1.id,
            key="commit1key",
            message="First commit",
        )
        commit2 = Commit.objects.create(
            organization_id=org.id,
            repository_id=repo2.id,
            key="commit2key",
            message="Second commit",
        )

        release = Release.objects.create(version="multi-repo-release", organization=org)
        release.add_project(project)

        # Set commits from both repositories
        release.set_commits(
            [
                {"id": commit1.key, "repository": repo1.name},
                {"id": commit2.key, "repository": repo2.name},
            ]
        )

        # Verify we have multiple ReleaseHeadCommit objects for this release
        head_commits = ReleaseHeadCommit.objects.filter(organization_id=org.id, release=release)
        assert head_commits.count() == 2
        assert ReleaseHeadCommit.objects.filter(
            release_id=release.id, commit_id=commit1.id, repository_id=repo1.id
        ).exists()
        assert ReleaseHeadCommit.objects.filter(
            release_id=release.id, commit_id=commit2.id, repository_id=repo2.id
        ).exists()

        # Verify ReleaseCommit objects exist
        assert ReleaseCommit.objects.filter(commit=commit1, release=release).exists()
        assert ReleaseCommit.objects.filter(commit=commit2, release=release).exists()

        # Now clear the commits - this would fail on master with .get()
        release.clear_commits()

        # Verify all ReleaseHeadCommit objects are deleted
        assert (
            ReleaseHeadCommit.objects.filter(organization_id=org.id, release=release).count() == 0
        )

        # Verify all ReleaseCommit objects are deleted
        assert not ReleaseCommit.objects.filter(release=release).exists()

        # Verify release fields are cleared
        assert release.commit_count == 0
        assert release.authors == []
        assert not release.last_commit_id

        # Commits should still exist in their repositories
        assert Commit.objects.filter(id=commit1.id).exists()
        assert Commit.objects.filter(id=commit2.id).exists()


class ReleaseGetUnusedFilterTestCase(TestCase):
    """Test the Release.get_unused_filter() method logic"""

    def setUp(self) -> None:
        self.organization = self.create_organization()
        self.project = self.create_project(organization=self.organization)
        self.cutoff_date = timezone.now() - timedelta(days=30)

    def test_get_unused_filter_includes_old_releases_without_dependencies(self) -> None:
        """Old releases with no dependencies should be included in unused filter"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        assert old_release in unused_releases

    def test_get_unused_filter_excludes_recently_added_releases(self) -> None:
        """Recently added releases should be excluded from unused filter"""
        recent_release = self.create_release(
            project=self.project,
            version="2.0.0",
            date_added=timezone.now() - timedelta(days=10),  # Within cutoff
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        assert recent_release not in unused_releases

    def test_get_unused_filter_excludes_releases_with_groups(self) -> None:
        """Releases referenced by groups should be excluded from unused filter"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        self.create_group(project=self.project, first_release=old_release)

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        assert old_release not in unused_releases

    def test_get_unused_filter_excludes_releases_with_group_environments(self) -> None:
        """Releases referenced by GroupEnvironment should be excluded from unused filter"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        group = self.create_group(project=self.project)
        environment = self.create_environment(project=self.project)
        GroupEnvironment.objects.create(
            group=group,
            environment=environment,
            first_release=old_release,
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        assert old_release not in unused_releases

    def test_get_unused_filter_excludes_releases_with_group_history(self) -> None:
        """Releases referenced by GroupHistory should be excluded from unused filter"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        group = self.create_group(project=self.project)
        GroupHistory.objects.create(
            organization=self.organization,
            group=group,
            project=self.project,
            release=old_release,
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        assert old_release not in unused_releases

    def test_get_unused_filter_excludes_releases_with_group_resolutions(self) -> None:
        """Releases referenced by GroupResolution should be excluded from unused filter"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        group = self.create_group(project=self.project)
        GroupResolution.objects.create(
            group=group,
            release=old_release,
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        assert old_release not in unused_releases

    def test_get_unused_filter_excludes_releases_with_distributions(self) -> None:
        """Releases with distributions should be excluded from unused filter"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        Distribution.objects.create(
            release=old_release,
            name="android",
            organization_id=self.organization.id,
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        assert old_release not in unused_releases

    def test_get_unused_filter_excludes_releases_with_deploys(self) -> None:
        """Releases with deploys should be excluded from unused filter"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        environment = self.create_environment(project=self.project)
        Deploy.objects.create(
            release=old_release,
            environment_id=environment.id,
            organization_id=self.organization.id,
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        assert old_release not in unused_releases

    def test_get_unused_filter_ignores_safe_child_relations(self) -> None:
        """Safe child relations should not prevent inclusion in unused filter"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        environment = self.create_environment(project=self.project)

        # Create safe child relations that would be deleted during cleanup
        ReleaseEnvironment.objects.create(
            release=old_release,
            environment=environment,
            organization_id=self.organization.id,
        )
        ReleaseProjectEnvironment.objects.create(
            release=old_release,
            project=self.project,
            environment=environment,
            last_seen=timezone.now()
            - timedelta(days=40),  # Old activity, shouldn't prevent cleanup
        )
        ReleaseActivity.objects.create(
            release=old_release,
            type=1,
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        # These relations should not prevent the release from being considered unused
        assert old_release in unused_releases

    def test_get_unused_filter_multiple_releases_mixed_dependencies(self) -> None:
        """Test filter correctly handles multiple releases with different dependency patterns"""
        # Create various releases with different dependency patterns
        unused_old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        recent_release = self.create_release(
            project=self.project,
            version="2.0.0",
            date_added=timezone.now() - timedelta(days=10),  # Recent
        )

        release_with_group = self.create_release(
            project=self.project,
            version="3.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        self.create_group(project=self.project, first_release=release_with_group)

        release_with_deploy = self.create_release(
            project=self.project,
            version="4.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        environment = self.create_environment(project=self.project)
        Deploy.objects.create(
            release=release_with_deploy,
            environment_id=environment.id,
            organization_id=self.organization.id,
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)

        # Only the old release without dependencies should be in the unused filter
        assert unused_old_release in unused_releases
        assert recent_release not in unused_releases
        assert release_with_group not in unused_releases
        assert release_with_deploy not in unused_releases

    def test_get_unused_filter_with_latest_repo_release_environment(self) -> None:
        """Test that LatestRepoReleaseEnvironment subquery works correctly"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        repo = self.create_repo(project=self.project)
        environment = self.create_environment(project=self.project)

        # Release should be unused initially
        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

        # Create LatestRepoReleaseEnvironment - now should be excluded
        LatestRepoReleaseEnvironment.objects.create(
            repository_id=repo.id,
            environment_id=environment.id,
            release_id=old_release.id,
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release not in unused_releases

    def test_get_unused_filter_with_recent_activity(self) -> None:
        """Test that ReleaseProjectEnvironment last_seen subquery works correctly"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        environment = self.create_environment(project=self.project)

        # Release should be unused initially
        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

        # Create ReleaseProjectEnvironment with recent activity - now should be excluded
        ReleaseProjectEnvironment.objects.create(
            release=old_release,
            project=self.project,
            environment=environment,
            last_seen=timezone.now() - timedelta(days=10),  # Recent activity
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release not in unused_releases

    def test_get_unused_filter_excludes_release_that_is_first_release_of_group(self) -> None:
        """Test that a release is not considered unused if it is the first_release of any group"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        # Release should be unused initially (not the first_release of any group)
        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

        # Create a Group with this release as first_release
        self.create_group(project=self.project, first_release=old_release)

        # Now release should not be considered unused (it is the first_release of a group)
        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release not in unused_releases

        # Verify that the release is the first_release of a group
        from sentry.models.group import Group

        assert Group.objects.filter(first_release=old_release).exists() is True

    def test_get_unused_filter_excludes_releases_with_recent_deploys(self) -> None:
        """Test that releases with recent deploys are not considered unused"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        # Release should be unused initially
        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

        # Create a recent deploy (within cutoff) - should keep the release
        from sentry.models.deploy import Deploy

        environment = self.create_environment(project=self.project)
        Deploy.objects.create(
            organization_id=self.organization.id,
            release=old_release,
            environment_id=environment.id,
            date_finished=timezone.now() - timedelta(days=10),  # Recent deploy
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release not in unused_releases

    def test_get_unused_filter_allows_cleanup_with_old_deploys(self) -> None:
        """Test that releases with old deploys can be cleaned up"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        # Create an old deploy (before cutoff) - should allow cleanup
        from sentry.models.deploy import Deploy

        environment = self.create_environment(project=self.project)
        Deploy.objects.create(
            organization_id=self.organization.id,
            release=old_release,
            environment_id=environment.id,
            date_finished=timezone.now() - timedelta(days=100),  # Old deploy
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

    def test_get_unused_filter_excludes_releases_with_recent_distributions(self) -> None:
        """Test that releases with recent distributions are not considered unused"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        # Release should be unused initially
        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

        # Create a recent distribution (within cutoff) - should keep the release
        from sentry.models.distribution import Distribution

        Distribution.objects.create(
            organization_id=self.organization.id,
            release=old_release,
            name="recent-dist",
            date_added=timezone.now() - timedelta(days=10),  # Recent distribution
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release not in unused_releases

    def test_get_unused_filter_allows_cleanup_with_old_distributions(self) -> None:
        """Test that releases with old distributions can be cleaned up"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        # Create an old distribution (before cutoff) - should allow cleanup
        from sentry.models.distribution import Distribution

        Distribution.objects.create(
            organization_id=self.organization.id,
            release=old_release,
            name="old-dist",
            date_added=timezone.now() - timedelta(days=100),  # Old distribution
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

    def test_get_unused_filter_excludes_releases_with_recent_group_releases(self) -> None:
        """Test that releases with recent group releases are not considered unused"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        # Release should be unused initially
        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

        # Create a recent group release (within cutoff) - should keep the release
        from sentry.models.grouprelease import GroupRelease

        group = self.create_group(project=self.project)
        GroupRelease.objects.create(
            project_id=self.project.id,
            group_id=group.id,
            release_id=old_release.id,
            environment="",
            first_seen=timezone.now() - timedelta(days=100),  # Old first_seen (not used in filter)
            last_seen=timezone.now() - timedelta(days=10),  # Recent last_seen (used in filter)
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release not in unused_releases

    def test_get_unused_filter_allows_cleanup_with_old_group_releases(self) -> None:
        """Test that releases with old group releases can be cleaned up"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )

        # Create an old group release (before cutoff) - should allow cleanup
        from sentry.models.grouprelease import GroupRelease

        group = self.create_group(project=self.project)
        GroupRelease.objects.create(
            project_id=self.project.id,
            group_id=group.id,
            release_id=old_release.id,
            environment="",
            first_seen=timezone.now()
            - timedelta(days=10),  # Recent first_seen (not used in filter)
            last_seen=timezone.now() - timedelta(days=100),  # Old last_seen (used in filter)
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release in unused_releases

    def test_get_unused_filter_excludes_releases_with_old_group_resolutions(self) -> None:
        """Test that releases with old GroupResolutions are still protected"""
        old_release = self.create_release(
            project=self.project,
            version="1.0.0",
            date_added=timezone.now() - timedelta(days=35),
        )
        group = self.create_group(project=self.project)

        # Even old GroupResolutions should protect the release
        GroupResolution.objects.create(
            group=group,
            release=old_release,
            datetime=timezone.now() - timedelta(days=100),
        )

        unused_filter = Release.get_unused_filter(self.cutoff_date)
        unused_releases = Release.objects.filter(unused_filter)
        assert old_release not in unused_releases


class WorkerKilled(BaseException):
    pass


class SetCommitsTransactionTest(TransactionTestCase):
    def _swap_transaction(self, statements: list[str]) -> list[str]:
        delete_index = None
        for index, statement in enumerate(statements):
            if statement.startswith('DELETE FROM "sentry_releasecommit"'):
                delete_index = index
                break
        assert delete_index is not None
        begin_index = delete_index
        while statements[begin_index] != "BEGIN":
            begin_index -= 1
        commit_index = delete_index
        while statements[commit_index] != "COMMIT":
            commit_index += 1
        return statements[begin_index:commit_index]

    def test_swap_transaction_opens_no_subtransactions(self) -> None:
        repo = self.create_repo(project=self.project, name="example/repo")
        groups = [self.create_group(project=self.project) for _ in range(3)]
        messages = [f"fixes {group.qualified_short_id}" for group in groups]
        messages += [f"commit {i}" for i in range(len(groups), 70)]
        commit_list: list[dict[str, Any]] = [
            {"id": f"{i:040x}", "repository": repo.name, "message": message}
            for i, message in enumerate(messages)
        ]
        commit_list.append(dict(commit_list[-1]))
        release = self.create_release(project=self.project, version="1.0")

        with CaptureQueriesContext(connection) as ctx:
            release.set_commits(commit_list)

        statements = [query["sql"] for query in ctx.captured_queries]
        swap_statements = self._swap_transaction(statements)
        savepoints = [s for s in swap_statements if s.startswith("SAVEPOINT")]
        commit_upserts = [
            s for s in swap_statements if s.startswith('INSERT INTO "sentry_commit" ')
        ]
        assert savepoints == []
        assert commit_upserts == []
        orders = ReleaseCommit.objects.filter(release=release).values_list("order", flat=True)
        assert sorted(orders) == list(range(70))

    def test_commit_update_and_issue_links_commit_together(self) -> None:
        repo = self.create_repo(project=self.project, name="example/repo")
        group = self.create_group(project=self.project)
        release = self.create_release(project=self.project, version="1.0")
        sha = "a" * 40
        self.create_commit(repo=repo, key=sha, message="placeholder")
        commit_list = [
            {"id": sha, "repository": repo.name, "message": f"fixes {group.qualified_short_id}"}
        ]

        with patch.object(GroupLink.objects, "create", side_effect=WorkerKilled()):
            with pytest.raises(WorkerKilled):
                release.set_commits([dict(data) for data in commit_list])

        commit = Commit.objects.get(repository_id=repo.id, key=sha)
        assert commit.message == "placeholder"
        assert not GroupLink.objects.filter(linked_id=commit.id).exists()

        release.set_commits([dict(data) for data in commit_list])

        commit = Commit.objects.get(repository_id=repo.id, key=sha)
        assert commit.message == f"fixes {group.qualified_short_id}"
        assert GroupLink.objects.filter(group_id=group.id, linked_id=commit.id).exists()
