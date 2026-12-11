from typing import Any

import meteorjson as orjson

from sentry.constants import ObjectStatus
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.silo.base import SiloMode
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.helpers.slack import install_slack
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba

from . import BaseEventTest

pytestmark = [requires_snuba]


class DynamicAssignmentDropdownTest(BaseEventTest):
    def setUp(self) -> None:
        super().setUp()
        self.event_data = {
            "event_id": "a" * 32,
            "message": "IntegrationError",
            "fingerprint": ["group-1"],
            "exception": {
                "values": [
                    {
                        "type": "IntegrationError",
                        "value": "Identity not found.",
                    }
                ]
            },
        }
        self.original_message: dict[str, Any] = {
            "type": "message",
            "text": "[internal] IntegrationError",
            "blocks": [
                {
                    "block_id": "",
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "IntegrationError", "verbatim": False},
                },
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "action_id": "resolve_dialog",
                            "text": {"type": "plain_text", "text": "Resolve", "emoji": True},
                            "value": "resolve_dialog",
                        },
                        {
                            "type": "button",
                            "action_id": "archive_dialog",
                            "text": {"type": "plain_text", "text": "Archive", "emoji": True},
                            "value": "archive_dialog",
                        },
                        {
                            "type": "external_select",
                            "action_id": "assign",
                            "placeholder": {
                                "type": "plain_text",
                                "text": "Select Assignee...",
                                "emoji": True,
                            },
                        },
                    ],
                },
            ],
        }

    @freeze_time("2021-01-14T12:27:28.303Z")
    def test_simple(self) -> None:
        self.team1 = self.create_team(name="aaaa", slug="aaaa")
        self.team2 = self.create_team(name="aaab", slug="eeee")
        self.team3 = self.create_team(name="xyz", slug="aaac")
        self.team4 = self.create_team(
            name="zzaaazz", slug="zzaaazz"
        )  # name nor slug doesn't start with substring
        self.team5 = self.create_team(name="aaad", slug="aaad")  # not in project

        self.project = self.create_project(teams=[self.team1, self.team2, self.team3, self.team4])
        self.group = self.create_group(project=self.project)
        self.original_message["blocks"][0]["block_id"] = orjson.dumps(
            {"issue": self.group.id}
        ).decode()

        self.user1 = self.create_user(email="aaa@testing.com", name="Alice")
        self.create_member(organization=self.organization, user=self.user1, teams=[self.team4])
        self.user2 = self.create_user(email="blah@testing.com", name="AaA")
        self.create_member(organization=self.organization, user=self.user2, teams=[self.team4])
        self.user3 = self.create_user(email="bbb@testing.com", name="aaa")
        self.create_member(organization=self.organization, user=self.user3, teams=[self.team4])
        self.user4 = self.create_user(
            email="baaa@testing.com", name="Baaa"
        )  # name nor email doesn't start with substring
        self.create_member(organization=self.organization, user=self.user4, teams=[self.team4])
        self.user5 = self.create_user(email="aaaa@testing.com", name="aaa")
        self.create_member(
            organization=self.organization, user=self.user5, teams=[self.team5]
        )  # not in project

        self.store_event(data=self.event_data, project_id=self.project.id)

        resp = self.post_webhook(substring="aaa", original_message=self.original_message)

        assert resp.status_code == 200
        assert len(resp.data["option_groups"][0]["options"]) == 3
        assert len(resp.data["option_groups"][1]["options"]) == 3

    @freeze_time("2021-01-14T12:27:28.303Z")
    def test_escapes_special_characters(self) -> None:
        self.team1 = self.create_team(name="aaaa", slug="aaaa")
        self.project = self.create_project(teams=[self.team1])
        self.group = self.create_group(project=self.project)
        self.original_message["blocks"][0]["block_id"] = orjson.dumps(
            {"issue": self.group.id}
        ).decode()

        self.user1 = self.create_user(email="aaa@testing.com", name="Alice")
        self.create_member(organization=self.organization, user=self.user1, teams=[self.team1])
        self.store_event(data=self.event_data, project_id=self.project.id)

        # shouldn't fail
        resp = self.post_webhook(substring="Al[", original_message=self.original_message)

        assert resp.status_code == 200
        assert len(resp.data["option_groups"]) == 0

    def test_non_existent_group(self) -> None:
        self.original_message["blocks"][0]["block_id"] = orjson.dumps({"issue": 1}).decode()
        resp = self.post_webhook(substring="bbb", original_message=self.original_message)

        assert resp.status_code == 400

    def test_returns_400_when_integration_not_linked_to_group_org(self) -> None:
        self.team1 = self.create_team(name="aaaa", slug="aaaa")
        self.project = self.create_project(teams=[self.team1])
        self.group = self.create_group(project=self.project)
        self.original_message["blocks"][0]["block_id"] = orjson.dumps(
            {"issue": self.group.id}
        ).decode()

        # Slack integration installed in a different organization (different
        # workspace_id). It must not be able to look up teams or members of
        # this victim organization's group.
        attacker_org = self.create_organization()
        install_slack(attacker_org, workspace_id="TXXXXXXX2")

        resp = self.post_webhook(
            substring="aaa",
            original_message=self.original_message,
            team_id="TXXXXXXX2",
        )

        assert resp.status_code == 400

    def test_returns_400_when_organization_integration_is_not_active(self) -> None:
        self.team1 = self.create_team(name="aaaa", slug="aaaa")
        self.project = self.create_project(teams=[self.team1])
        self.group = self.create_group(project=self.project)
        self.original_message["blocks"][0]["block_id"] = orjson.dumps(
            {"issue": self.group.id}
        ).decode()

        # The OrganizationIntegration linking the workspace to this org has
        # been marked for deletion. The link check must reject it as a stale
        # row rather than treat it as a valid bond between the workspace and
        # the group's organization.
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.filter(
                organization_id=self.organization.id,
                integration=self.integration,
            ).update(status=ObjectStatus.PENDING_DELETION)

        resp = self.post_webhook(substring="aaa", original_message=self.original_message)

        assert resp.status_code == 400

    @freeze_time("2021-01-14T12:27:28.303Z")
    def test_escapes_characters_in_substring_but_not_string(self) -> None:
        self.team1 = self.create_team(name="aaaa", slug="aaaa")
        self.project = self.create_project(teams=[self.team1])
        self.group = self.create_group(project=self.project)
        self.original_message["blocks"][0]["block_id"] = orjson.dumps(
            {"issue": self.group.id}
        ).decode()

        self.user1 = self.create_user(email="aaa@testing.com", name="Alice")
        self.create_member(organization=self.organization, user=self.user1, teams=[self.team1])
        self.store_event(data=self.event_data, project_id=self.project.id)

        # shouldn't fail even though substring has special characters
        resp = self.post_webhook(
            substring="aaa@testing.com", original_message=self.original_message
        )

        assert resp.status_code == 200
        assert len(resp.data["option_groups"]) == 1
        assert len(resp.data["option_groups"][0]["options"]) == 1
