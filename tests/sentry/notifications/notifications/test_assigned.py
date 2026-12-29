import re
from collections.abc import Sequence
from unittest.mock import MagicMock, patch

from django.core import mail
from django.core.mail.message import EmailMessage, EmailMultiAlternatives
from slack_sdk.web import SlackResponse

from sentry.models.activity import Activity
from sentry.models.group import Group
from sentry.models.project import Project
from sentry.models.team import Team
from sentry.testutils.cases import APITestCase
from sentry.testutils.skips import requires_snuba
from sentry.types.activity import ActivityType
from sentry.users.models.user import User

pytestmark = [requires_snuba]

# Test addresses have no Gravatar, so the real lookup returns 404 and the email
# falls back to a letter avatar.
GRAVATAR_AVATAR_URL = re.compile(r"https://gravatar\.com/avatar/")


@patch(
    "slack_sdk.web.client.WebClient.chat_postMessage",
    return_value=SlackResponse(
        client=None,
        http_verb="POST",
        api_url="https://slack.com/api/chat.postMessage",
        req_args={},
        data={"ok": True},
        headers={},
        status_code=200,
    ),
)
class AssignedNotificationAPITest(APITestCase):
    def validate_email(
        self,
        outbox: Sequence[EmailMessage | EmailMultiAlternatives],
        index: int,
        email: str,
        group: Group,
        subject: str,
    ) -> None:
        msg = outbox[index]
        assert msg.to == [email]
        assert isinstance(msg, EmailMultiAlternatives)
        assert subject in msg.subject
        assert subject in msg.body
        html = msg.alternatives[0][0]
        assert isinstance(html, str)
        assert f">{group.qualified_short_id}</a>" in html

    def validate_slack_message(
        self,
        text: str,
        group: Group,
        project: Project,
        user_id: int,
        mock_post: MagicMock,
        index: int = 0,
    ) -> None:
        kwargs = mock_post.call_args_list[index].kwargs
        assert kwargs["channel"] == str(user_id)
        assert text in kwargs["text"]
        blocks = [block.to_dict() for block in kwargs["blocks"]]
        assert group.title in blocks[0]["text"]["text"]
        assert project.slug in blocks[-1]["elements"][0]["text"]

    def validate_notifications(
        self,
        group: Group,
        project: Project,
        subject: str,
        users: Sequence[User],
        mock_post: MagicMock,
        start: int,
    ) -> None:
        # The platform sends to each recipient in no particular order.
        index_by_email = {msg.to[0]: i for i, msg in enumerate(mail.outbox) if i >= start}
        index_by_channel = {
            call.kwargs["channel"]: i
            for i, call in enumerate(mock_post.call_args_list)
            if i >= start
        }
        assert set(index_by_email) == {user.email for user in users}
        for user in users:
            self.validate_email(mail.outbox, index_by_email[user.email], user.email, group, subject)
            self.validate_slack_message(
                subject, group, project, user.id, mock_post, index=index_by_channel[str(user.id)]
            )

    def setup_user(self, user: User, team: Team) -> None:
        member = self.create_member(user=user, organization=self.organization, role="member")
        self.create_team_membership(team, member, role="admin")
        self.create_user_option(user=user, key="self_notifications", value="1")

        self.access_token = "xoxb-access-token"
        self.identity = self.create_identity(
            user=user, identity_provider=self.provider, external_id=user.id
        )

    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization,
            external_id="TXXXXXXX1",
            metadata={
                "access_token": "xoxb-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx",
                "domain_name": "sentry.slack.com",
                "installation_type": "born_as_bot",
            },
            name="Awesome Team",
            provider="slack",
        )
        self.provider = self.create_identity_provider(integration=self.integration)

        self.login_as(self.user)

    def test_sends_assignment_notification(self, mock_post: MagicMock) -> None:
        """
        Test that an email AND Slack notification are sent with
        the expected values when an issue is assigned.
        """
        user = self.create_user()
        self.setup_user(user, self.team)
        self.login_as(user)

        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/"
        with self.tasks():
            response = self.client.put(url, format="json", data={"assignedTo": user.username})
        assert response.status_code == 200, response.content

        subject = f"was assigned to {user.get_display_name()} by themselves"
        self.validate_email(mail.outbox, 0, user.email, self.group, subject)
        self.validate_slack_message(subject, self.group, self.project, user.id, mock_post)

    def test_sends_reassignment_notification_user(self, mock_post: MagicMock) -> None:
        """Test that if a user is assigned to an issue and then the issue is reassigned to a different user
        that the original assignee receives an unassignment notification as well as the new assignee
        receiving an assignment notification"""
        user1 = self.create_user(email="user1@foo.com")
        user2 = self.create_user(email="user2@foo.com")
        self.setup_user(user1, self.team)
        self.setup_user(user2, self.team)
        self.login_as(user1)

        url = f"/api/0/organizations/{self.organization.slug}/issues/{self.group.id}/"

        # assign to user 1
        with self.tasks():
            response = self.client.put(
                url,
                format="json",
                data={"assignedTo": user1.username, "assignedBy": user1.username},
            )
        assert response.status_code == 200, response.content
        data = {
            "assignee": str(user1.id),
            "assigneeEmail": user1.email,
            "assigneeName": user1.name,
            "assigneeType": "user",
        }
        assert Activity.objects.filter(
            group_id=self.group.id, type=ActivityType.ASSIGNED.value, user_id=user1.id, data=data
        ).exists()

        assert len(mail.outbox) == 1
        subject = f"was assigned to {user1.get_display_name()} by themselves"
        self.validate_email(mail.outbox, 0, user1.email, self.group, subject)
        self.validate_slack_message(subject, self.group, self.project, user1.id, mock_post, index=0)

        # re-assign to user 2
        with self.tasks():
            response = self.client.put(
                url,
                format="json",
                data={"assignedTo": user2.username, "assignedBy": user1.username},
            )
        assert response.status_code == 200, response.content
        data = {
            "assignee": str(user2.id),
            "assigneeEmail": user2.email,
            "assigneeName": user2.name,
            "assigneeType": "user",
        }
        assert Activity.objects.filter(
            group_id=self.group.id, type=ActivityType.ASSIGNED.value, user_id=user1.id, data=data
        ).exists()

        assert len(mail.outbox) == 3
        subject = f"was assigned to {user2.get_display_name()} by {user1.get_display_name()}"
        self.validate_notifications(self.group, self.project, subject, [user1, user2], mock_post, 1)

    def test_sends_reassignment_notification_team(self, mock_post: MagicMock) -> None:
        """Test that if a team is assigned to an issue and then the issue is reassigned to a different team
        that the originally assigned team receives an unassignment notification as well as the new assigned
        team receiving an assignment notification"""
        user1 = self.create_user("foo@example.com")
        user2 = self.create_user("bar@example.com")
        user3 = self.create_user("baz@example.com")
        user4 = self.create_user("boo@example.com")
        team1 = self.create_team()
        team2 = self.create_team()
        project = self.create_project(teams=[team1, team2])
        group = self.create_group(project=project)
        self.setup_user(user1, team1)
        self.setup_user(user2, team1)
        self.setup_user(user3, team2)
        self.setup_user(user4, team2)

        self.login_as(user1)

        url = f"/api/0/organizations/{group.organization.slug}/issues/{group.id}/"

        # assign to team1
        with self.tasks():
            response = self.client.put(
                url,
                format="json",
                data={"assignedTo": f"team:{team1.id}", "assignedBy": self.user.username},
            )
        assert response.status_code == 200, response.content
        data = {
            "assignee": str(team1.id),
            "assigneeEmail": None,
            "assigneeName": team1.name,
            "assigneeType": "team",
        }
        assert Activity.objects.filter(
            group_id=group.id, user_id=user1.id, type=ActivityType.ASSIGNED.value, data=data
        ).exists()

        assert len(mail.outbox) == 2
        subject = f"was assigned to the {team1.slug} team by {user1.get_display_name()}"
        self.validate_notifications(group, project, subject, [user1, user2], mock_post, 0)

        # reassign to team2
        with self.tasks():
            response = self.client.put(
                url,
                format="json",
                data={"assignedTo": f"team:{team2.id}", "assignedBy": self.user.username},
            )
        assert response.status_code == 200, response.content
        data = {
            "assignee": str(team2.id),
            "assigneeEmail": None,
            "assigneeName": team2.name,
            "assigneeType": "team",
        }
        assert Activity.objects.filter(
            group_id=group.id, user_id=user1.id, type=ActivityType.ASSIGNED.value, data=data
        ).exists()

        assert len(mail.outbox) == 6
        subject = f"was assigned to the {team2.slug} team by {user1.get_display_name()}"
        self.validate_notifications(
            group, project, subject, [user1, user2, user3, user4], mock_post, 2
        )
