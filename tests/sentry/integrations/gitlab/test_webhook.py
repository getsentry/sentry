from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock, patch

import meteorjson as orjson
from django.db import connections, router
from django.test.utils import CaptureQueriesContext

from fixtures.gitlab import (
    EXTERNAL_ID,
    ISSUE_ASSIGNED_EVENT,
    ISSUE_CLOSED_EVENT,
    ISSUE_OPENED_EVENT,
    ISSUE_REOPENED_EVENT,
    ISSUE_UNASSIGNED_EVENT,
    MERGE_REQUEST_OPENED_EVENT,
    PUSH_EVENT,
    PUSH_EVENT_IGNORED_COMMIT,
    WEBHOOK_TOKEN,
    GitLabTestCase,
)
from sentry.api.serializers.models.release import get_author_users_by_external_actors
from sentry.integrations.gitlab.integration import GitlabIntegration
from sentry.integrations.gitlab.webhooks import IssuesEventWebhook, MergeEventWebhook
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.types import ExternalProviders
from sentry.models.commit import Commit
from sentry.models.commitauthor import CommitAuthor
from sentry.models.commitfilechange import CommitFileChange
from sentry.models.group import Group, GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.models.grouplink import GroupLink
from sentry.models.pullrequest import PullRequest, PullRequestLifecycleState
from sentry.seer.code_review.webhooks.merge_request import handle_merge_request_event
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_failure_metric
from sentry.testutils.silo import assume_test_silo_mode, assume_test_silo_mode_of
from sentry.types.activity import ActivityType
from sentry.users.models.user import User

ISSUE_KEY = "example.gitlab.com/group-x:cool-group/sentry#23"


class GitLabWebhookTestCase(GitLabTestCase):
    url = "/extensions/gitlab/webhook/"

    def link_issue(self) -> Group:
        group = self.create_group(project=self.project)
        self.create_integration_external_issue(
            group=group, integration=self.integration, key=ISSUE_KEY
        )
        return group

    def install_on_other_organizations(self, count: int) -> None:
        for _ in range(count):
            other_org = self.create_organization(owner=self.user)
            with assume_test_silo_mode(SiloMode.CONTROL):
                self.integration.add_organization(other_org, self.user)


class WebhookTest(GitLabWebhookTestCase):
    def _post_push_event(self, data: bytes = PUSH_EVENT) -> None:
        response = self.client.post(
            self.url,
            data=data,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 204

    def assert_commit_author(self, author: CommitAuthor) -> None:
        assert author.email
        assert author.name
        assert author.organization_id == self.organization.id

    def assert_pull_request(self, pull: PullRequest, author: CommitAuthor) -> None:
        assert pull.title
        assert pull.external_id == "90"
        assert pull.message
        assert pull.date_added
        assert pull.author == author
        assert pull.merge_commit_sha is None
        assert pull.organization_id == self.organization.id
        assert pull.state == PullRequestLifecycleState.OPEN
        assert pull.opened_at is not None
        assert pull.closed_at is None
        assert pull.merged_at is None
        assert pull.head_commit_sha == "ba3e0d8ff79c80d5b0bbb4f3e2e343e0aaa662b7"
        assert pull.draft is False

    def assert_group_link(self, group: Group, pull: PullRequest) -> None:
        link = GroupLink.objects.get()
        assert link.group_id == group.id
        assert link.linked_type == GroupLink.LinkedType.pull_request
        assert link.linked_id == pull.id

    def test_get(self) -> None:
        response = self.client.get(self.url)
        assert response.status_code == 405
        assert response.reason_phrase == "HTTP method not supported."

    def test_missing_x_gitlab_token(self) -> None:
        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_EVENT="lol",
        )
        assert response.status_code == 400
        assert (
            response.reason_phrase == "The customer needs to set a Secret Token in their webhook."
        )

    def test_unknown_event(self) -> None:
        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="lol",
        )
        assert response.status_code == 400
        assert (
            response.reason_phrase
            == "The customer has edited the webhook in Gitlab to include other types of events. We only support these kinds of events: Issue Hook, Merge Request Hook, Note Hook, Push Hook"
        )

    @patch("sentry.integrations.gitlab.webhooks.logger")
    def test_invalid_token(self, mock_logger: MagicMock) -> None:
        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN="wrong",
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 400
        assert response.reason_phrase == "The customer's Secret Token is malformed."

        # The token is malformed so we can't resolve the org, but the payload
        # body still identifies the source repo/owner — attach it to the log.
        mock_logger.warning.assert_called_once()
        extra = mock_logger.warning.call_args.kwargs["extra"]
        assert extra["webhook.repo.path"] == "cool-group/sentry"
        assert extra["webhook.repo.web_url"] == "http://example.com/cool-group/sentry"
        assert extra["webhook.object_kind"] == "push"

    def test_token_without_scope_is_malformed(self) -> None:
        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN="example.gitlab.com:secret",
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 400
        assert response.reason_phrase == "The customer's Secret Token is malformed."

    def test_token_with_port_in_host(self) -> None:
        external_id = "gitlab.example.com:8443:1-1"
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(external_id=external_id)
        self.create_gitlab_repo("getsentry/sentry")

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=f"{external_id}:{self.integration.metadata['webhook_secret']}",
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        assert response.status_code == 204
        assert Commit.objects.count() == 2

    @patch("sentry.integrations.gitlab.webhooks.logger")
    def test_valid_id_invalid_secret(self, mock_logger: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.update(metadata={**self.integration.metadata, "scopes": ["api"]})

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=f"{EXTERNAL_ID}:wrong",
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 409
        assert (
            response.reason_phrase
            == "Gitlab's webhook secret does not match. Refresh token (or re-install the integration) by following this https://docs.sentry.io/organization/integrations/integration-platform/public-integration/#refreshing-tokens."
        )

        mock_logger.info.assert_called_once()
        extra = mock_logger.info.call_args.kwargs["extra"]
        assert "webhook.integration.metadata" not in extra
        assert {
            key: value
            for key, value in extra.items()
            if key.startswith("webhook.integration.metadata.")
        } == {
            "webhook.integration.metadata.instance": "example.gitlab.com",
            "webhook.integration.metadata.domain_name": "example.gitlab.com/group-x",
            "webhook.integration.metadata.scopes": ["api"],
            "webhook.integration.metadata.verify_ssl": False,
        }

    @patch("sentry.integrations.gitlab.webhooks.logger")
    def test_missing_webhook_secret(self, mock_logger: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            metadata = self.integration.metadata.copy()
            del metadata["webhook_secret"]
            self.integration.update(metadata=metadata)

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        assert response.status_code == 409
        mock_logger.warning.assert_called_once()
        assert mock_logger.warning.call_args.args == ("gitlab.webhook.missing-webhook-secret",)
        assert (
            mock_logger.warning.call_args.kwargs["extra"]["webhook.integration.id"]
            == self.integration.id
        )

    @patch("sentry.integrations.gitlab.webhooks.logger")
    @patch("sentry.integrations.gitlab.webhooks.PushEventWebhook.__call__")
    def test_no_organization_integrations(
        self, mock_handler: MagicMock, mock_logger: MagicMock
    ) -> None:
        integration = self.create_provider_integration(
            provider="gitlab",
            external_id="example.gitlab.com:uninstalled-group",
            metadata=self.integration.metadata,
        )

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=f"{integration.external_id}:{integration.metadata['webhook_secret']}",
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        assert response.status_code == 204
        mock_handler.assert_not_called()
        mock_logger.info.assert_called_once()
        assert mock_logger.info.call_args.args == ("gitlab.webhook.no-organization-integration",)
        assert (
            mock_logger.info.call_args.kwargs["extra"]["webhook.integration.id"] == integration.id
        )

    def test_invalid_payload(self) -> None:
        response = self.client.post(
            self.url,
            data="lol not json",
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 400
        assert response.reason_phrase == "Data received is not JSON."

    def test_push_event_missing_repo(self) -> None:
        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        # Missing repositories don't 40x as we can't explode
        # on missing repositories due to the possibility of multiple
        # organizations sharing an integration and not having the same
        # repositories enabled.
        assert response.status_code == 204

    @patch("sentry.integrations.gitlab.webhooks.PushEventWebhook.__call__")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_push_event_failure_metric(self, mock_record: MagicMock, mock_event: MagicMock) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        error = Exception("oops")
        mock_event.side_effect = error

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 500

        assert_failure_metric(mock_record, error)

    def test_push_event_multiple_organizations_one_missing_repo(self) -> None:
        # Create a repo on the primary organization
        repo = self.create_gitlab_repo("getsentry/sentry")

        # Second org with no repo.
        other_org = self.create_organization(owner=self.user)
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.add_organization(other_org, self.user)

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 204
        commits = Commit.objects.all()
        assert len(commits) == 2
        for commit in commits:
            assert commit.organization_id == self.organization.id
            assert commit.repository_id == repo.id

    def test_push_event_multiple_organizations(self) -> None:
        # Create a repo on the primary organization
        repo = self.create_gitlab_repo("getsentry/sentry")

        # Second org with the same repo
        other_org = self.create_organization(owner=self.user)

        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.add_organization(other_org, self.user)

        other_repo = self.create_gitlab_repo("getsentry/sentry", organization_id=other_org.id)

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 204

        commits = Commit.objects.filter(repository_id=repo.id).all()
        assert len(commits) == 2
        for commit in commits:
            assert commit.organization_id == self.organization.id
        file_changes = CommitFileChange.objects.filter(
            commit_id__in=[commit.id for commit in commits]
        )
        assert file_changes.count() == 4
        assert {change.organization_id for change in file_changes} == {self.organization.id}

        commits = Commit.objects.filter(repository_id=other_repo.id).all()
        assert len(commits) == 2
        for commit in commits:
            assert commit.organization_id == other_org.id
        file_changes = CommitFileChange.objects.filter(
            commit_id__in=[commit.id for commit in commits]
        )
        assert file_changes.count() == 4
        assert {change.organization_id for change in file_changes} == {other_org.id}

    def test_merge_event_handled_only_by_organizations_with_the_repo(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        self.install_on_other_organizations(3)

        with patch.object(MergeEventWebhook, "__call__", autospec=True) as handle:
            response = self.client.post(
                self.url,
                data=MERGE_REQUEST_OPENED_EVENT,
                content_type="application/json",
                HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
                HTTP_X_GITLAB_EVENT="Merge Request Hook",
            )

        assert response.status_code == 204
        handled_org_ids = [call.kwargs["organization"].id for call in handle.call_args_list]
        assert handled_org_ids == [self.organization.id]

    def test_merge_event_without_project_is_rejected(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        event = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        del event["project"]

        response = self.client.post(
            self.url,
            data=orjson.dumps(event),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )

        assert response.status_code == 404

    def test_push_event_create_commits_and_authors(self) -> None:
        repo = self.create_gitlab_repo("getsentry/sentry")
        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 204

        commits = Commit.objects.all()
        assert len(commits) == 2
        for commit in commits:
            assert commit.key
            assert commit.message
            assert commit.author
            assert commit.date_added
            assert commit.repository_id == repo.id
            assert commit.organization_id == self.organization.id

        authors = CommitAuthor.objects.all()
        assert len(authors) == 2
        for author in authors:
            assert author.email
            assert "example.org" in author.email
            assert author.name
            assert author.organization_id == self.organization.id

    def test_push_event_creates_commit_file_changes(self) -> None:
        repo = self.create_gitlab_repo("getsentry/sentry")
        push_event = orjson.loads(PUSH_EVENT)
        push_event["commits"][0]["removed"] = ["src/deleted.py"]
        self._post_push_event(orjson.dumps(push_event))

        commit_keys = dict(Commit.objects.filter(repository_id=repo.id).values_list("id", "key"))
        file_changes = CommitFileChange.objects.filter(commit_id__in=commit_keys).order_by(
            "commit_id", "filename"
        )
        assert {change.organization_id for change in file_changes} == {self.organization.id}
        assert [
            (commit_keys[change.commit_id], change.filename, change.type) for change in file_changes
        ] == [
            (push_event["commits"][0]["id"], "CHANGELOG", "A"),
            (push_event["commits"][0]["id"], "app/controller/application.rb", "M"),
            (push_event["commits"][0]["id"], "src/deleted.py", "D"),
            (push_event["commits"][1]["id"], "CHANGELOG", "A"),
            (push_event["commits"][1]["id"], "app/controller/application.rb", "M"),
        ]

    @patch("sentry.tasks.codeowners.code_owners_auto_sync")
    def test_push_event_codeowners_change_triggers_auto_sync(
        self, mock_code_owners_auto_sync: MagicMock
    ) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        push_event = orjson.loads(PUSH_EVENT)
        push_event["commits"][0]["added"] = [".gitlab/CODEOWNERS"]
        push_event["commits"][1]["added"] = []
        self._post_push_event(orjson.dumps(push_event))

        commit = Commit.objects.get(key=push_event["commits"][0]["id"])
        mock_code_owners_auto_sync.delay.assert_called_once_with(commit_id=commit.id)

    @patch("sentry.tasks.codeowners.code_owners_auto_sync")
    def test_push_event_non_codeowners_change_does_not_trigger_auto_sync(
        self, mock_code_owners_auto_sync: MagicMock
    ) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        self._post_push_event()
        mock_code_owners_auto_sync.delay.assert_not_called()

    def test_push_event_missing_file_change_fields(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        push_event = orjson.loads(PUSH_EVENT)
        for commit in push_event["commits"]:
            del commit["added"]
            del commit["modified"]
            del commit["removed"]

        self._post_push_event(orjson.dumps(push_event))
        assert Commit.objects.count() == 2
        assert CommitFileChange.objects.count() == 0

    def test_push_event_duplicate_delivery_is_idempotent(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")

        for _ in range(2):
            self._post_push_event()

        assert Commit.objects.count() == 2
        assert CommitFileChange.objects.count() == 4

    @patch("sentry.tasks.codeowners.code_owners_auto_sync")
    def test_push_event_duplicate_filename_creates_one_change_and_sync_task(
        self, mock_code_owners_auto_sync: MagicMock
    ) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        push_event = orjson.loads(PUSH_EVENT)
        push_event["commits"] = [push_event["commits"][0]]
        push_event["commits"][0]["added"] = ["CODEOWNERS"]
        push_event["commits"][0]["modified"] = ["CODEOWNERS"]
        push_event["commits"][0]["removed"] = []
        self._post_push_event(orjson.dumps(push_event))

        commit = Commit.objects.get()
        assert list(
            CommitFileChange.objects.filter(commit_id=commit.id).values_list("filename", "type")
        ) == [("CODEOWNERS", "A")]
        mock_code_owners_auto_sync.delay.assert_called_once_with(commit_id=commit.id)

    def test_push_event_create_commits_with_no_author_email(self) -> None:
        repo = self.create_gitlab_repo("getsentry/sentry")
        push_event = orjson.loads(PUSH_EVENT)
        push_event["commits"][0]["author"]["email"] = None

        response = self.client.post(
            self.url,
            data=orjson.dumps(push_event),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 204

        commits = Commit.objects.all()
        assert len(commits) == 2
        for index, commit in enumerate(commits):
            assert commit.key
            assert commit.message
            if index == 0:
                assert commit.author is None
            else:
                assert commit.author
            assert commit.date_added
            assert commit.repository_id == repo.id
            assert commit.organization_id == self.organization.id

        authors = CommitAuthor.objects.all()
        assert len(authors) == 1
        for author in authors:
            assert author.email
            assert "example.org" in author.email
            assert author.name
            assert author.organization_id == self.organization.id

    def test_push_event_preloads_users_once_per_author(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        push_event = orjson.loads(PUSH_EVENT)
        first_commit = push_event["commits"][0]
        repeat_commit = dict(first_commit, id="f" * 40)
        push_event["commits"] = [first_commit, repeat_commit, push_event["commits"][1]]

        with patch.object(
            CommitAuthor, "preload_users", autospec=True, return_value=[]
        ) as mock_preload:
            self._post_push_event(orjson.dumps(push_event))

        assert Commit.objects.count() == 3
        assert CommitAuthor.objects.count() == 2
        preloaded_emails = sorted(call.args[0].email for call in mock_preload.call_args_list)
        assert preloaded_emails == ["gitlabdev@example.org", "jordi@example.org"]

    def test_push_event_ignore_commit(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        response = self.client.post(
            self.url,
            data=PUSH_EVENT_IGNORED_COMMIT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 204
        assert 0 == Commit.objects.count()
        assert 0 == CommitFileChange.objects.count()

    def test_push_event_known_author(self) -> None:
        CommitAuthor.objects.create(
            organization_id=self.organization.id, email="jordi@example.org", name="Jordi"
        )
        self.create_gitlab_repo("getsentry/sentry")
        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
        assert response.status_code == 204
        assert 2 == CommitAuthor.objects.count(), "No dupes made"

    def _post_push_event_from(self, *emails: str) -> None:
        push_event = orjson.loads(PUSH_EVENT)
        commit = push_event["commits"][0]
        push_event["commits"] = [
            dict(commit, id=str(index) * 40, author={"name": "Jordi", "email": email})
            for index, email in enumerate(emails)
        ]
        self._post_push_event(orjson.dumps(push_event))

    def test_push_event_noreply_email_matches_user_mapping(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        self.create_external_user(
            user=self.user,
            organization=self.organization,
            integration=self.integration,
            provider=ExternalProviders.GITLAB.value,
            external_name="@Jordi-M",
        )

        self._post_push_event_from("1234-Jordi-M@users.noreply.example.gitlab.com")

        author = CommitAuthor.objects.get()
        assert author.email == "1234-jordi-m@users.noreply.example.gitlab.com"
        assert author.external_id == "gitlab:Jordi-M"
        found, missed = get_author_users_by_external_actors([author], self.organization.id)
        assert found == {author: str(self.user.id)}
        assert missed == []

    def test_push_event_noreply_email_updates_existing_author(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        author = CommitAuthor.objects.create(
            organization_id=self.organization.id,
            email="1234-jordi@users.noreply.example.gitlab.com",
            name="Jordi",
        )
        [cached_author] = CommitAuthor.objects.get_many_from_cache([author.id])
        assert cached_author.external_id is None

        self._post_push_event_from(author.email)

        author.refresh_from_db()
        assert author.external_id == "gitlab:jordi"
        [cached_author] = CommitAuthor.objects.get_many_from_cache([author.id])
        assert cached_author.external_id == "gitlab:jordi"

    def test_push_event_noreply_email_with_taken_username(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")

        self._post_push_event_from(
            "1234-jordi@users.noreply.example.gitlab.com",
            "5678-jordi@users.noreply.example.gitlab.com",
        )

        assert Commit.objects.count() == 2
        assert dict(CommitAuthor.objects.values_list("email", "external_id")) == {
            "1234-jordi@users.noreply.example.gitlab.com": "gitlab:jordi",
            "5678-jordi@users.noreply.example.gitlab.com": None,
        }

        # Later pushes must not try the update again, as it would fail every time.
        with CaptureQueriesContext(connections[router.db_for_write(CommitAuthor)]) as queries:
            self._post_push_event_from("5678-jordi@users.noreply.example.gitlab.com")
        assert not [
            query["sql"]
            for query in queries.captured_queries
            if query["sql"].startswith('UPDATE "sentry_commitauthor"')
        ]

    def _create_second_integration(self, base_url: str) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.create_integration(
                organization=self.organization,
                provider="gitlab",
                external_id="second-gitlab:group-y",
                metadata={"base_url": base_url},
            )

    def test_push_event_noreply_email_with_several_gitlab_hosts(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        self._create_second_integration("https://gitlab.com")
        self.create_external_user(
            user=self.user,
            organization=self.organization,
            integration=self.integration,
            provider=ExternalProviders.GITLAB.value,
            external_name="@jordi",
        )

        self._post_push_event_from("1234-jordi@users.noreply.example.gitlab.com")

        author = CommitAuthor.objects.get()
        assert author.external_id is None
        assert get_author_users_by_external_actors([author], self.organization.id) == ({}, [author])

    def test_push_event_noreply_email_after_adding_a_second_gitlab_host(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        email = "1234-jordi@users.noreply.example.gitlab.com"
        self._post_push_event_from(email)
        author_id = CommitAuthor.objects.get().id
        [cached_author] = CommitAuthor.objects.get_many_from_cache([author_id])
        assert cached_author.external_id == "gitlab:jordi"

        self._create_second_integration("https://gitlab.com")
        self._post_push_event_from(email)

        assert CommitAuthor.objects.get().external_id is None
        [cached_author] = CommitAuthor.objects.get_many_from_cache([author_id])
        assert cached_author.external_id is None

    def test_push_event_looks_up_gitlab_hosts_once(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")

        with patch(
            "sentry.integrations.gitlab.webhooks.has_multiple_gitlab_hosts", return_value=False
        ) as mock_has_multiple_hosts:
            self._post_push_event_from("jordi@example.org")
            mock_has_multiple_hosts.assert_not_called()

            self._post_push_event_from(
                "1234-jordi@users.noreply.example.gitlab.com",
                "5678-alex@users.noreply.example.gitlab.com",
            )
            mock_has_multiple_hosts.assert_called_once_with(self.organization.id)

    def test_push_event_noreply_email_with_several_integrations_on_one_host(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        self._create_second_integration("https://Example.gitlab.com/")

        self._post_push_event_from("1234-jordi@users.noreply.example.gitlab.com")

        assert CommitAuthor.objects.get().external_id == "gitlab:jordi"

    def test_push_event_noreply_email_ignores_hosts_of_other_organizations(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.create_integration(
                organization=self.create_organization(),
                provider="gitlab",
                external_id="gitlab.com:group-z",
                metadata={"base_url": "https://gitlab.com"},
            )

        self._post_push_event_from("1234-jordi@users.noreply.example.gitlab.com")

        assert CommitAuthor.objects.get().external_id == "gitlab:jordi"

    def test_push_event_other_emails_get_no_external_id(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")

        self._post_push_event_from(
            "1234-jordi@example.org",
            # Another instance, whose usernames belong to other people.
            "1234-jordi@users.noreply.gitlab.com",
            # Not a private commit email, which always starts with the user's id.
            "jordi@users.noreply.example.gitlab.com",
            # The username is too long to store.
            f"1-{'a' * 160}@users.noreply.example.gitlab.com",
        )

        assert CommitAuthor.objects.count() == 4
        assert not CommitAuthor.objects.filter(external_id__isnull=False).exists()

    def test_merge_event_missing_repo(self) -> None:
        response = self.client.post(
            self.url,
            data=MERGE_REQUEST_OPENED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 204
        assert 0 == PullRequest.objects.count()

    @patch("sentry.integrations.gitlab.webhooks.MergeEventWebhook.__call__")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_merge_event_failure_metric(
        self, mock_record: MagicMock, mock_event: MagicMock
    ) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)

        error = Exception("oops")
        mock_event.side_effect = error

        response = self.client.post(
            self.url,
            data=orjson.dumps(payload),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 500

        assert_failure_metric(mock_record, error)

    def test_merge_event_no_last_commit_updates_available_fields(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")

        response = self.client.post(
            self.url,
            data=MERGE_REQUEST_OPENED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 204

        pull_request = PullRequest.objects.get()
        author_id = pull_request.author_id
        head_commit_sha = pull_request.head_commit_sha

        payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        payload["object_attributes"]["action"] = "update"
        payload["object_attributes"]["title"] = "Updated title"
        payload["object_attributes"]["updated_at"] = "2017-09-29T16:12:57Z"
        payload["object_attributes"]["last_commit"] = None

        response = self.client.post(
            self.url,
            data=orjson.dumps(payload),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 204

        pull_request.refresh_from_db()
        assert pull_request.title == "Updated title"
        assert pull_request.author_id == author_id
        assert pull_request.head_commit_sha == head_commit_sha

    def test_merge_event_no_author_email_processes_partial_event(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        payload["object_attributes"]["last_commit"]["author"]["email"] = None

        processor = MagicMock()
        with patch.object(MergeEventWebhook, "WEBHOOK_EVENT_PROCESSORS", (processor,)):
            response = self.client.post(
                self.url,
                data=orjson.dumps(payload),
                content_type="application/json",
                HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
                HTTP_X_GITLAB_EVENT="Merge Request Hook",
            )
        assert response.status_code == 204

        pull_request = PullRequest.objects.get()
        assert pull_request.author is None
        assert pull_request.head_commit_sha == "ba3e0d8ff79c80d5b0bbb4f3e2e343e0aaa662b7"
        processor.assert_called_once()

    def test_merge_event_invokes_code_review_handler(self) -> None:
        # The code-review handler is wired into the endpoint via the processor
        # tuple. Confirm both that it is registered and that an inbound
        # merge_request event is dispatched into it with the expected context.
        assert handle_merge_request_event in MergeEventWebhook.WEBHOOK_EVENT_PROCESSORS

        self.create_gitlab_repo("getsentry/sentry")

        # wraps the real handler so it still runs while we record the invocation
        spy = MagicMock(wraps=handle_merge_request_event)
        with patch.object(MergeEventWebhook, "WEBHOOK_EVENT_PROCESSORS", (spy,)):
            response = self.client.post(
                self.url,
                data=MERGE_REQUEST_OPENED_EVENT,
                content_type="application/json",
                HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
                HTTP_X_GITLAB_EVENT="Merge Request Hook",
            )

        assert response.status_code == 204
        spy.assert_called_once()
        call_kwargs = spy.call_args.kwargs
        assert call_kwargs["event"]["object_attributes"]["action"] == "open"
        assert call_kwargs["integration"].id == self.integration.id
        assert call_kwargs["organization"].id == self.organization.id
        assert call_kwargs["repo"].name == "getsentry/sentry"

    def test_merge_event_create_pull_request(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        group = self.create_group(project=self.project, short_id=9)
        response = self.client.post(
            self.url,
            data=MERGE_REQUEST_OPENED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 204
        author = CommitAuthor.objects.get()
        self.assert_commit_author(author)

        pull = PullRequest.objects.get()
        self.assert_pull_request(pull, author)
        self.assert_group_link(group, pull)

    def test_merge_event_noreply_email_sets_external_id(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        event = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        event["object_attributes"]["last_commit"]["author"]["email"] = (
            "1234-jordi@users.noreply.example.gitlab.com"
        )

        response = self.client.post(
            self.url,
            data=orjson.dumps(event),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )

        assert response.status_code == 204
        assert PullRequest.objects.get().author == CommitAuthor.objects.get()
        assert CommitAuthor.objects.get().external_id == "gitlab:jordi"

    def test_merge_event_update_pull_request(self) -> None:
        repo = self.create_gitlab_repo("getsentry/sentry")
        group = self.create_group(project=self.project, short_id=9)
        PullRequest.objects.create(
            organization_id=self.organization.id,
            repository_id=repo.id,
            key=1,
            title="Old title",
            message="Old message",
        )

        response = self.client.post(
            self.url,
            data=MERGE_REQUEST_OPENED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 204
        author = CommitAuthor.objects.get()
        self.assert_commit_author(author)

        pull = PullRequest.objects.get()
        assert pull.title != "Old title"
        assert pull.message != "Old message"

        self.assert_pull_request(pull, author)
        self.assert_group_link(group, pull)

    def test_merge_event_merged_pull_request_state(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        self.create_group(project=self.project, short_id=9)

        payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        payload["object_attributes"]["state"] = "merged"
        payload["object_attributes"]["action"] = "merge"
        payload["object_attributes"]["merge_commit_sha"] = "abc123"
        payload["object_attributes"]["merged_at"] = "2017-09-28T12:23:42.365Z"

        response = self.client.post(
            self.url,
            data=orjson.dumps(payload),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 204

        pull = PullRequest.objects.get()
        assert pull.state == PullRequestLifecycleState.MERGED
        assert pull.merge_commit_sha == "abc123"
        # merged_at is taken directly from the webhook's object_attributes.
        assert pull.merged_at == datetime(2017, 9, 28, 12, 23, 42, 365000, tzinfo=timezone.utc)
        # A merged merge request is also closed.
        assert pull.closed_at == pull.merged_at

    def test_merge_event_edit_after_merge_preserves_terminal_timestamps(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")

        # Merge the merge request, stamping merged_at from the reported
        # merged_at and closed_at from the same value.
        merge_payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        merge_payload["object_attributes"]["state"] = "merged"
        merge_payload["object_attributes"]["action"] = "merge"
        merge_payload["object_attributes"]["merged_at"] = "2017-09-28T12:23:42.365Z"
        self.client.post(
            self.url,
            data=orjson.dumps(merge_payload),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )

        pull = PullRequest.objects.get()
        merged_at = pull.merged_at
        closed_at = pull.closed_at
        assert merged_at is not None
        assert closed_at is not None

        # GitLab fires the hook again for an edit (e.g. label change) with a
        # later updated_at while the state is still "merged". The edit carries
        # the same absolute merged_at, and an "update" action never touches
        # closed_at, so the terminal timestamps must not drift to the edit time.
        edit_payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        edit_payload["object_attributes"]["state"] = "merged"
        edit_payload["object_attributes"]["action"] = "update"
        edit_payload["object_attributes"]["updated_at"] = "2018-01-01T00:00:00.000Z"
        edit_payload["object_attributes"]["merged_at"] = "2017-09-28T12:23:42.365Z"
        edit_payload["object_attributes"]["title"] = "Edited after merge"
        response = self.client.post(
            self.url,
            data=orjson.dumps(edit_payload),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 204

        pull.refresh_from_db()
        assert pull.title == "Edited after merge"
        assert pull.state == PullRequestLifecycleState.MERGED
        assert pull.merged_at == merged_at
        assert pull.closed_at == closed_at

    def _post_merge_event(self, payload: dict[str, Any]) -> None:
        response = self.client.post(
            self.url,
            data=orjson.dumps(payload),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 204

    def test_merge_event_stale_update_after_merge_does_not_regress_state(self) -> None:
        # An `update` hook that failed its first delivery is retried minutes later,
        # landing after the `merge` it preceded. Its object_attributes still
        # describe an open merge request, so replaying it would rewrite the merged
        # row back to open. The older snapshot must be dropped wholesale.
        self.create_gitlab_repo("getsentry/sentry")

        merge_payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        merge_payload["object_attributes"]["state"] = "merged"
        merge_payload["object_attributes"]["action"] = "merge"
        merge_payload["object_attributes"]["updated_at"] = "2017-09-28T12:23:42.365Z"
        merge_payload["object_attributes"]["merged_at"] = "2017-09-28T12:23:42.365Z"
        merge_payload["object_attributes"]["merge_commit_sha"] = "abc123"
        self._post_merge_event(merge_payload)

        stale_payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        stale_payload["object_attributes"]["action"] = "update"
        stale_payload["object_attributes"]["state"] = "opened"
        stale_payload["object_attributes"]["updated_at"] = "2017-09-28T12:20:00.000Z"
        stale_payload["object_attributes"]["title"] = "Stale title"
        self._post_merge_event(stale_payload)

        pull = PullRequest.objects.get()
        assert pull.state == PullRequestLifecycleState.MERGED
        assert pull.merged_at == datetime(2017, 9, 28, 12, 23, 42, 365000, tzinfo=timezone.utc)
        assert pull.closed_at == pull.merged_at
        assert pull.merge_commit_sha == "abc123"
        assert pull.title != "Stale title"

    def test_merge_event_stale_update_after_close_does_not_reopen(self) -> None:
        # Same reordering, but the merge request was closed unmerged. `close` ->
        # `reopen` is a legitimate transition, so only the payload timestamp can
        # tell the stale replay from a real reopen.
        self.create_gitlab_repo("getsentry/sentry")

        close_payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        close_payload["object_attributes"]["state"] = "closed"
        close_payload["object_attributes"]["action"] = "close"
        close_payload["object_attributes"]["updated_at"] = "2017-09-28T12:23:42.365Z"
        self._post_merge_event(close_payload)

        stale_payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        stale_payload["object_attributes"]["action"] = "update"
        stale_payload["object_attributes"]["state"] = "opened"
        stale_payload["object_attributes"]["updated_at"] = "2017-09-28T12:20:00.000Z"
        self._post_merge_event(stale_payload)

        pull = PullRequest.objects.get()
        assert pull.state == PullRequestLifecycleState.CLOSED
        assert pull.closed_at == datetime(2017, 9, 28, 12, 23, 42, 365000, tzinfo=timezone.utc)

    def test_merge_event_reopen_after_close_is_applied(self) -> None:
        # The guard rejects only *older* snapshots: a genuine reopen carries a
        # later updated_at and must still land.
        self.create_gitlab_repo("getsentry/sentry")

        close_payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        close_payload["object_attributes"]["state"] = "closed"
        close_payload["object_attributes"]["action"] = "close"
        close_payload["object_attributes"]["updated_at"] = "2017-09-28T12:23:42.365Z"
        self._post_merge_event(close_payload)

        reopen_payload = orjson.loads(MERGE_REQUEST_OPENED_EVENT)
        reopen_payload["object_attributes"]["state"] = "opened"
        reopen_payload["object_attributes"]["action"] = "reopen"
        reopen_payload["object_attributes"]["updated_at"] = "2017-09-28T12:30:00.000Z"
        self._post_merge_event(reopen_payload)

        pull = PullRequest.objects.get()
        assert pull.state == PullRequestLifecycleState.OPEN
        assert pull.closed_at is None
        assert pull.provider_updated_at == datetime(2017, 9, 28, 12, 30, tzinfo=timezone.utc)

    def test_update_repo_path(self) -> None:
        repo_out_of_date_path = self.create_gitlab_repo(
            name="Cool Group / Sentry", url="http://example.com/cool-group/sentry"
        )
        repo_out_of_date_path.update(
            config=dict(
                repo_out_of_date_path.config,
                path="uncool-group/sentry",  # path out of date
            )
        )

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        assert response.status_code == 204

        # path has been updated
        repo_out_of_date_path.refresh_from_db()
        assert repo_out_of_date_path.config["path"] == "cool-group/sentry"

    def test_update_repo_url(self) -> None:
        repo_out_of_date_url = self.create_gitlab_repo(
            name="Cool Group / Sentry",
            url="http://example.com/uncool-group/sentry",  # url out of date
        )
        repo_out_of_date_url.update(
            config=dict(repo_out_of_date_url.config, path="cool-group/sentry")
        )

        response = self.client.post(
            self.url,
            data=PUSH_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )

        assert response.status_code == 204

        # url has been updated
        repo_out_of_date_url.refresh_from_db()
        assert repo_out_of_date_url.url == "http://example.com/cool-group/sentry"

    def test_no_valid_integration_for_organization(self) -> None:
        self.create_gitlab_repo("getsentry/sentry")
        self.create_group(project=self.project, short_id=9)

        with assume_test_silo_mode_of(Integration):
            self.integration.delete()

        response = self.client.post(
            self.url,
            data=MERGE_REQUEST_OPENED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Merge Request Hook",
        )
        assert response.status_code == 409
        assert response.reason_phrase == "There is no integration that matches your organization."

    @patch("sentry.integrations.gitlab.webhooks.sync_group_assignee_inbound_by_external_actor")
    def test_issue_assigned(self, mock_sync: MagicMock) -> None:
        self.link_issue()
        response = self.client.post(
            self.url,
            data=ISSUE_ASSIGNED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

        # Verify sync_group_assignee_inbound_by_external_actor was called
        assert mock_sync.called
        call_args = mock_sync.call_args
        assert call_args[1]["external_user_name"] == "@root"
        assert (
            call_args[1]["external_issue_key"] == "example.gitlab.com/group-x:cool-group/sentry#23"
        )
        assert call_args[1]["assign"] is True
        assert call_args[1]["external_user_id"] == 1

    @patch("sentry.integrations.gitlab.webhooks.sync_group_assignee_inbound_by_external_actor")
    def test_issue_assigned_with_dotted_username(self, mock_sync: MagicMock) -> None:
        self.link_issue()
        event = orjson.loads(ISSUE_ASSIGNED_EVENT)
        event["assignees"][0]["id"] = 123
        event["assignees"][0]["username"] = "first.last"

        response = self.client.post(
            self.url,
            data=orjson.dumps(event),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

        assert mock_sync.called
        call_args = mock_sync.call_args
        assert call_args[1]["external_user_name"] == "@first.last"
        assert call_args[1]["external_user_id"] == 123
        assert (
            call_args[1]["external_issue_key"] == "example.gitlab.com/group-x:cool-group/sentry#23"
        )
        assert call_args[1]["assign"] is True

    @patch("sentry.integrations.gitlab.webhooks.sync_group_assignee_inbound_by_external_actor")
    def test_issue_unassigned(self, mock_sync: MagicMock) -> None:
        self.link_issue()
        response = self.client.post(
            self.url,
            data=ISSUE_UNASSIGNED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

        # Verify sync_group_assignee_inbound_by_external_actor was called for deassignment
        assert mock_sync.called
        call_args = mock_sync.call_args
        assert call_args[1]["external_user_name"] == ""
        assert (
            call_args[1]["external_issue_key"] == "example.gitlab.com/group-x:cool-group/sentry#23"
        )
        assert call_args[1]["assign"] is False

    ASSIGNEE_SYNC_FEATURES = [
        "organizations:integrations-issue-sync",
        "organizations:integrations-gitlab-project-management",
    ]

    def _post_issue_event(self, event: dict[str, Any]) -> None:
        response = self.client.post(
            self.url,
            data=orjson.dumps(event),
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

    def _linked_group_for_assignee_sync(self) -> Group:
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=self.integration.id
            ).update(config={"sync_reverse_assignment": True})
        return self.link_issue()

    def _create_gitlab_member(self, username: str, external_id: int) -> User:
        member = self.create_user(email=f"{username}@example.com")
        self.create_member(organization=self.organization, user=member, teams=[self.team])
        self.create_external_user(
            user=member,
            organization=self.organization,
            integration=self.integration,
            provider=ExternalProviders.GITLAB.value,
            external_name=f"@{username}",
            external_id=str(external_id),
        )
        return member

    def _assigned_event(self, username: str, external_id: int, updated_at: str) -> dict[str, Any]:
        event = orjson.loads(ISSUE_ASSIGNED_EVENT)
        if not isinstance(event, dict):
            raise TypeError("Issue assigned event is not a JSON object")
        event["object_attributes"]["updated_at"] = updated_at
        event["assignees"] = [{"id": external_id, "username": username}]
        return event

    def test_assignment_delivered_out_of_order_keeps_newer_assignee(self) -> None:
        # The reassignment to bob happened after the one to alice, so it wins even though
        # it was delivered first.
        group = self._linked_group_for_assignee_sync()
        self._create_gitlab_member("alice", 11)
        bob = self._create_gitlab_member("bob", 12)

        with self.feature(self.ASSIGNEE_SYNC_FEATURES):
            self._post_issue_event(self._assigned_event("bob", 12, "2023-01-01 00:00:03 UTC"))
            self._post_issue_event(self._assigned_event("alice", 11, "2023-01-01 00:00:00 UTC"))

        assignee = group.get_assignee()
        assert assignee is not None
        assert assignee.id == bob.id

    def test_unassignment_delivered_out_of_order_stays_unassigned(self) -> None:
        # GitLab unassigns via an empty `assignees` snapshot, on the same code path.
        group = self._linked_group_for_assignee_sync()
        self._create_gitlab_member("alice", 11)

        unassigned = orjson.loads(ISSUE_UNASSIGNED_EVENT)
        unassigned["object_attributes"]["updated_at"] = "2023-01-01 00:00:03 UTC"

        with self.feature(self.ASSIGNEE_SYNC_FEATURES):
            self._post_issue_event(unassigned)
            self._post_issue_event(self._assigned_event("alice", 11, "2023-01-01 00:00:00 UTC"))

        assert group.get_assignee() is None

    def test_assignment_checks_sync_settings_only_where_the_issue_is_linked(self) -> None:
        # Each organization that linked the issue gets its own pass over the event, so a pass
        # must look up sync settings for its own organization only, not for every install.
        group = self._linked_group_for_assignee_sync()
        alice = self._create_gitlab_member("alice", 11)
        self.install_on_other_organizations(3)

        should_sync = GitlabIntegration.should_sync
        with (
            self.feature(self.ASSIGNEE_SYNC_FEATURES),
            patch.object(
                GitlabIntegration, "should_sync", autospec=True, side_effect=should_sync
            ) as mock_should_sync,
        ):
            self._post_issue_event(self._assigned_event("alice", 11, "2023-01-01 00:00:00 UTC"))

        assignee = group.get_assignee()
        assert assignee is not None
        assert assignee.id == alice.id
        checked_org_ids = [
            call.args[0].organization_id
            for call in mock_should_sync.call_args_list
            if call.args[1] == "inbound_assignee"
        ]
        assert checked_org_ids == [self.organization.id]

    def test_issue_event_handled_only_by_organizations_that_linked_the_issue(self) -> None:
        self.link_issue()
        self.install_on_other_organizations(3)

        with patch.object(IssuesEventWebhook, "__call__", autospec=True) as handle:
            self._post_issue_event(orjson.loads(ISSUE_ASSIGNED_EVENT))

        handled_org_ids = [call.kwargs["organization"].id for call in handle.call_args_list]
        assert handled_org_ids == [self.organization.id]

    def test_unassignment_syncs_every_organization_that_linked_the_issue(self) -> None:
        group = self._linked_group_for_assignee_sync()
        other_org = self.create_organization(owner=self.user)
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.add_organization(other_org, self.user)
            OrganizationIntegration.objects.get(
                organization_id=other_org.id, integration_id=self.integration.id
            ).update(config={"sync_reverse_assignment": True})
        other_group = self.create_group(project=self.create_project(organization=other_org))
        self.create_integration_external_issue(
            group=other_group, integration=self.integration, key=ISSUE_KEY
        )
        GroupAssignee.objects.assign(group, self.user)
        GroupAssignee.objects.assign(other_group, self.user)

        with self.feature(self.ASSIGNEE_SYNC_FEATURES):
            self._post_issue_event(orjson.loads(ISSUE_UNASSIGNED_EVENT))

        assert group.get_assignee() is None
        assert other_group.get_assignee() is None


class TestIssuesEventWebhookStatusSync(GitLabWebhookTestCase):
    @patch("sentry.integrations.gitlab.integration.GitlabIntegration.sync_status_inbound")
    def test_close_event_triggers_sync(self, mock_sync_status: MagicMock) -> None:
        self.link_issue()
        response = self.client.post(
            self.url,
            data=ISSUE_CLOSED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

        assert mock_sync_status.called
        call_args = mock_sync_status.call_args
        assert call_args[0][0] == "example.gitlab.com/group-x:cool-group/sentry#23"
        assert call_args[0][1] == {
            "action": "close",
            "provider_event_time": "2023-01-01 00:00:00 UTC",
        }

    @patch("sentry.integrations.gitlab.integration.GitlabIntegration.sync_status_inbound")
    def test_reopen_event_triggers_sync(self, mock_sync_status: MagicMock) -> None:
        self.link_issue()
        response = self.client.post(
            self.url,
            data=ISSUE_REOPENED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

        assert mock_sync_status.called
        call_args = mock_sync_status.call_args
        assert call_args[0][0] == "example.gitlab.com/group-x:cool-group/sentry#23"
        assert call_args[0][1] == {
            "action": "reopen",
            "provider_event_time": "2023-01-01 00:00:00 UTC",
        }

    @patch("sentry.integrations.gitlab.integration.GitlabIntegration.sync_status_inbound")
    def test_open_event_does_not_trigger_sync(self, mock_sync_status: MagicMock) -> None:
        self.link_issue()
        response = self.client.post(
            self.url,
            data=ISSUE_OPENED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

        assert not mock_sync_status.called

    @patch("sentry.integrations.gitlab.integration.GitlabIntegration.sync_status_inbound")
    def test_sync_called_with_correct_params(self, mock_sync_status: MagicMock) -> None:
        self.link_issue()
        response = self.client.post(
            self.url,
            data=ISSUE_CLOSED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

        assert mock_sync_status.called
        call_args = mock_sync_status.call_args
        assert call_args[0][0] == "example.gitlab.com/group-x:cool-group/sentry#23"
        assert call_args[0][1]["action"] == "close"

    @patch(
        "sentry.integrations.gitlab.integration.GitlabIntegration.sync_status_inbound",
        autospec=True,
    )
    def test_close_event_syncs_only_organizations_that_linked_the_issue(
        self, mock_sync_status: MagicMock
    ) -> None:
        self.link_issue()
        self.install_on_other_organizations(3)

        response = self.client.post(
            self.url,
            data=ISSUE_CLOSED_EVENT,
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
            HTTP_X_GITLAB_EVENT="Issue Hook",
        )
        assert response.status_code == 204

        synced_org_ids = [call.args[0].organization_id for call in mock_sync_status.call_args_list]
        assert synced_org_ids == [self.organization.id]

    def test_close_delivered_after_reopen_does_not_resolve(self) -> None:
        # A close/reopen pair delivered in reverse order must not resolve the group.
        with assume_test_silo_mode(SiloMode.CONTROL):
            org_integration = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=self.integration.id
            )
            org_integration.update(config={"sync_status_reverse": True})

        group = self.link_issue()

        reopened = orjson.loads(ISSUE_REOPENED_EVENT)
        reopened["object_attributes"]["updated_at"] = "2023-01-01 00:00:03 UTC"
        closed = orjson.loads(ISSUE_CLOSED_EVENT)
        closed["object_attributes"]["updated_at"] = "2023-01-01 00:00:00 UTC"

        features = [
            "organizations:integrations-issue-sync",
            "organizations:integrations-gitlab-project-management",
        ]
        with self.feature(features), self.tasks():
            for payload in (reopened, closed):
                response = self.client.post(
                    self.url,
                    data=orjson.dumps(payload),
                    content_type="application/json",
                    HTTP_X_GITLAB_TOKEN=WEBHOOK_TOKEN,
                    HTTP_X_GITLAB_EVENT="Issue Hook",
                )
                assert response.status_code == 204

        assert Group.objects.get(id=group.id).status == GroupStatus.UNRESOLVED
        # The reopen was applied, so the close really did reach the guard.
        assert group.activity_set.filter(type=ActivityType.SET_UNRESOLVED.value).exists()
        assert not group.activity_set.filter(type=ActivityType.SET_RESOLVED.value).exists()
