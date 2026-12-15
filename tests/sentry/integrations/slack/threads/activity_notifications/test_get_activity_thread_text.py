import uuid
from typing import Any
from unittest import mock

from sentry.integrations.slack.threads.activity_notifications import get_activity_thread_text
from sentry.models.activity import Activity
from sentry.testutils.cases import TestCase
from sentry.types.activity import ActivityType

NOTIFICATION_UUID = uuid.UUID("12345678-1234-5678-1234-567812345678")


@mock.patch("uuid.uuid4", return_value=NOTIFICATION_UUID)
class GetActivityThreadTextTest(TestCase):
    def setUp(self) -> None:
        super().setUp()
        url = self.group.get_absolute_url(
            params={
                "referrer": "activity_notification",
                "notification_uuid": str(NOTIFICATION_UUID),
            }
        )
        self.issue = f"<{url}|{self.group.qualified_short_id}>"

    def text(self, activity_type: ActivityType, data: dict[str, Any] | None = None) -> str | None:
        activity = Activity(
            group=self.group,
            project=self.project,
            type=activity_type.value,
            user_id=self.user.id,
            data=data or {},
        )
        return get_activity_thread_text(activity)

    def test_unsupported(self, mock_uuid: mock.MagicMock) -> None:
        assert self.text(ActivityType.FIRST_SEEN) is None

    def test_assigned(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.ASSIGNED, {"assignee": self.user.id})
            == f"admin@localhost assigned {self.issue} to themselves"
        )

    def test_assigned_to_team(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.ASSIGNED, {"assignee": self.team.id, "assigneeType": "team"})
            == f"admin@localhost assigned {self.issue} to the {self.team.slug} team"
        )

    def test_unassigned(self, mock_uuid: mock.MagicMock) -> None:
        assert self.text(ActivityType.UNASSIGNED) == f"admin@localhost unassigned {self.issue}"

    def test_resolved(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.SET_RESOLVED)
            == f"admin@localhost marked {self.issue} as resolved"
        )
        assert (
            self.text(ActivityType.SET_RESOLVED_BY_AGE)
            == f"admin@localhost marked {self.issue} as resolved"
        )

    def test_resolved_in_commit(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.SET_RESOLVED_IN_COMMIT)
            == f"admin@localhost marked {self.issue} as resolved in a commit"
        )

    def test_referenced_in_commit(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.REFERENCED_IN_COMMIT)
            == f"admin@localhost referenced {self.issue} in a commit"
        )

    def test_resolved_in_pull_request(self, mock_uuid: mock.MagicMock) -> None:
        repo = self.create_repo(
            name="acme/repo", provider="integrations:github", url="https://github.com/acme/repo"
        )
        pull_request = self.create_pull_request(
            repository_id=repo.id, organization_id=self.organization.id, key="1"
        )
        assert (
            self.text(ActivityType.SET_RESOLVED_IN_PULL_REQUEST, {"pull_request": pull_request.id})
            == "admin@localhost made a <https://github.com/acme/repo/pull/1| pull request> that "
            f"will resolve {self.issue}"
        )

    def test_resolved_in_missing_pull_request(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.SET_RESOLVED_IN_PULL_REQUEST, {"pull_request": 0})
            == f"admin@localhost made a pull request that will resolve {self.issue}"
        )

    def test_resolved_in_release(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.SET_RESOLVED_IN_RELEASE, {"version": "backend@1.2.0"})
            == f"admin@localhost marked {self.issue} as resolved in 1.2.0"
        )
        assert (
            self.text(ActivityType.SET_RESOLVED_IN_RELEASE)
            == f"admin@localhost marked {self.issue} as resolved in an upcoming release"
        )

    def test_regression(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.SET_REGRESSION, {"version": "backend@1.2.0"})
            == f"admin@localhost marked {self.issue} as a regression in 1.2.0"
        )
        assert (
            self.text(ActivityType.SET_REGRESSION)
            == f"admin@localhost marked {self.issue} as a regression"
        )

    def test_escalating(self, mock_uuid: mock.MagicMock) -> None:
        assert (
            self.text(ActivityType.SET_ESCALATING, {"forecast": 100})
            == "Sentry flagged this issue as escalating because over 100 events happened in an hour."
        )
        assert (
            self.text(ActivityType.SET_ESCALATING, {"expired_snooze": True})
            == "Sentry flagged this issue as escalating because your archive condition has expired."
        )
        assert self.text(ActivityType.SET_ESCALATING) == "Sentry flagged this issue as escalating."

    def test_archived(self, mock_uuid: mock.MagicMock) -> None:
        assert self.text(ActivityType.SET_IGNORED) == f"admin@localhost archived {self.issue}"

    def test_unresolved(self, mock_uuid: mock.MagicMock) -> None:
        assert self.text(ActivityType.SET_UNRESOLVED) == f"admin@localhost unresolved {self.issue}"

    def test_external_issue(self, mock_uuid: mock.MagicMock) -> None:
        data = {"provider": "Github", "label": "ABC-123", "location": "www.example.com"}
        assert (
            self.text(ActivityType.CREATE_ISSUE, data)
            == "admin@localhost created <www.example.com|a GitHub issue ABC-123>"
        )
        assert (
            self.text(ActivityType.CREATE_ISSUE, {**data, "new": False})
            == "admin@localhost linked <www.example.com|a GitHub issue ABC-123>"
        )
        assert (
            self.text(ActivityType.CREATE_ISSUE, {"provider": "", "label": "ABC-123"})
            == "admin@localhost created an external provider issue ABC-123"
        )
        assert (
            self.text(
                ActivityType.CREATE_ISSUE, {"provider": "Jira", "location": "www.example.com"}
            )
            == "admin@localhost created <www.example.com|a Jira issue>"
        )

    def test_without_user(self, mock_uuid: mock.MagicMock) -> None:
        activity = Activity(
            group=self.group, project=self.project, type=ActivityType.SET_RESOLVED.value, data={}
        )
        assert get_activity_thread_text(activity) == f"Sentry marked {self.issue} as resolved"

    def test_escapes_user_text(self, mock_uuid: mock.MagicMock) -> None:
        user = self.create_user(name="<!channel> <https://example.com|Click> & co")
        activity = Activity(
            group=self.group,
            project=self.project,
            type=ActivityType.ASSIGNED.value,
            user_id=user.id,
            data={"assignee": user.id},
        )
        assert get_activity_thread_text(activity) == (
            "&lt;!channel&gt; &lt;https://example.com|Click&gt; &amp; co assigned "
            f"{self.issue} to themselves"
        )
