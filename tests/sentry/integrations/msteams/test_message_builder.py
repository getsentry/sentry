from __future__ import annotations

import re
from typing import TypeGuard

import meteorjson as orjson

from sentry.integrations.msteams.card_builder.base import MSTeamsMessageBuilder
from sentry.integrations.msteams.card_builder.block import (
    ActionSet,
    ActionType,
    ColumnSetBlock,
    ContainerBlock,
    ImageBlock,
    ImageSize,
    OpenUrlAction,
    ShowCardAction,
    TextBlock,
    TextSize,
    TextWeight,
    create_column_block,
    create_column_set_block,
    create_text_block,
)
from sentry.integrations.msteams.card_builder.help import (
    build_help_command_card,
    build_mentioned_card,
    build_missing_installation_card,
    build_unrecognized_command_card,
)
from sentry.integrations.msteams.card_builder.identity import (
    build_already_linked_identity_command_card,
    build_link_identity_command_card,
    build_linked_card,
    build_linking_card,
    build_unlink_identity_card,
    build_unlinked_card,
)
from sentry.integrations.msteams.card_builder.installation import (
    build_personal_installation_message,
    build_team_installation_confirmation_message,
    build_team_installation_message,
)
from sentry.integrations.msteams.card_builder.issues import MSTeamsIssueMessageBuilder
from sentry.integrations.msteams.card_builder.notifications import (
    MSTeamsNotificationsMessageBuilder,
)
from sentry.integrations.msteams.utils import ACTION_TYPE
from sentry.integrations.services.integration import RpcIntegration
from sentry.integrations.services.integration.serial import serialize_integration
from sentry.models.group import GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.models.organization import Organization
from sentry.monitors.grouptype import MonitorIncidentType
from sentry.notifications.types import NotificationOrigin
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.notifications import (
    DummyNotification,
    DummyNotificationWithMoreFields,
    create_workflow_notification_origin_for_rule,
)
from sentry.testutils.skips import requires_snuba
from sentry.types.actor import Actor

pytestmark = [requires_snuba]


def _is_text_block(o: object) -> TypeGuard[TextBlock]:
    return isinstance(o, dict) and o.get("type") == "TextBlock"


def _is_image_block(o: object) -> TypeGuard[ImageBlock]:
    return isinstance(o, dict) and o.get("type") == "Image"


def _is_action_set(o: object) -> TypeGuard[ActionSet]:
    return isinstance(o, dict) and o.get("type") == "ActionSet"


def _is_column_set_block(o: object) -> TypeGuard[ColumnSetBlock]:
    return isinstance(o, dict) and o.get("type") == "ColumnSet"


def _is_container_block(o: object) -> TypeGuard[ContainerBlock]:
    return isinstance(o, dict) and o.get("type") == "Container"


def _is_open_url_action(o: object) -> TypeGuard[OpenUrlAction]:
    return isinstance(o, dict) and o.get("type") == ActionType.OPEN_URL


def _is_show_card_action(o: object) -> TypeGuard[ShowCardAction]:
    return isinstance(o, dict) and o.get("type") == ActionType.SHOW_CARD


class MSTeamsMessageBuilderTest(TestCase):
    """
    Tests to ensure these cards can be created without errors.
    These tests do NOT test all visual aspects of the card.
    """

    def setUp(self) -> None:
        self.user = self.create_user(is_superuser=False)
        owner = self.create_user()
        self.org = self.create_organization(owner=owner)

        self.integration = self.create_provider_integration(
            provider="msteams",
            name="Fellowship of the Ring",
            external_id="f3ll0wsh1p",
            metadata={},
        )
        self.rpc_integration: RpcIntegration = serialize_integration(self.integration)
        self.create_organization_integration(
            organization_id=self.org.id, integration=self.integration
        )

        self.project1 = self.create_project(organization=self.org)
        self.event1 = self.store_event(
            data={"message": "oh no"},
            project_id=self.project1.id,
        )
        assert self.event1.group is not None
        self.group1 = self.event1.group

        self.rules = [
            self.create_project_rule(name="rule1"),
            self.create_project_rule(name="rule2"),
        ]
        self.origins = [create_workflow_notification_origin_for_rule(rule) for rule in self.rules]

    def test_simple(self) -> None:
        card = MSTeamsMessageBuilder().build(
            title=create_text_block("title"),
            text="text",
            fields=[create_text_block("fields")],
            actions=[OpenUrlAction(type=ActionType.OPEN_URL, title="button", url="url")],
        )

        assert "body" in card
        assert 3 == len(card["body"])
        assert _is_text_block(card["body"][0])
        assert "title" == card["body"][0]["text"]

        assert "actions" in card
        assert 1 == len(card["actions"])
        assert _is_open_url_action(card["actions"][0])
        assert card["actions"][0]["type"] == ActionType.OPEN_URL
        assert card["actions"][0]["title"] == "button"

    def test_special_chars(self) -> None:
        card = MSTeamsMessageBuilder().build(
            text="in __init__.py ... return 1 < 2",
        )

        assert _is_text_block(card["body"][0])
        assert "in \\_\\_init\\_\\_.py ... return 1 &lt; 2" == card["body"][0]["text"]

    def test_columns(self) -> None:
        card = MSTeamsMessageBuilder().build(
            text=create_column_set_block(
                create_column_block("column1"),
                create_column_block(create_text_block("column2")),
            )
        )

        body = card["body"]
        assert 1 == len(body)

        column_set = body[0]
        assert _is_column_set_block(column_set)
        assert 2 == len(column_set["columns"])

        column = column_set["columns"][0]
        assert _is_text_block(column["items"][0])
        assert "column1" == column["items"][0]["text"]

    def test_help_messages(self) -> None:
        help_card = build_help_command_card()

        assert 2 == len(help_card["body"])

        expected_available_commands = ["link", "unlink", "help"]
        assert _is_text_block(help_card["body"][1])
        actual_available_commands = help_card["body"][1]["text"]
        assert all(
            [command in actual_available_commands for command in expected_available_commands]
        )

    def test_unrecognized_command(self) -> None:
        invalid_command = "xyz"
        unrecognized_command_card = build_unrecognized_command_card(invalid_command)

        assert 2 == len(unrecognized_command_card["body"])

        assert _is_text_block(unrecognized_command_card["body"][0])
        assert invalid_command in unrecognized_command_card["body"][0]["text"]

    def test_mentioned_message(self) -> None:
        mentioned_card = build_mentioned_card("Example Team")

        assert 2 == len(mentioned_card["body"])
        assert 2 == len(mentioned_card["actions"])
        assert _is_text_block(mentioned_card["body"][0])
        assert _is_text_block(mentioned_card["body"][1])
        assert "already installed" in mentioned_card["body"][0]["text"]
        assert "Example Team" in mentioned_card["body"][1]["text"]
        assert "To unlink your Microsoft Teams identity" in mentioned_card["body"][1]["text"]
        installation_action = mentioned_card["actions"][0]
        assert _is_open_url_action(installation_action)
        assert installation_action["title"] == "Installation"
        assert installation_action["url"].endswith("/settings/integrations/msteams/")
        alerts_action = mentioned_card["actions"][1]
        assert _is_open_url_action(alerts_action)
        assert alerts_action["title"] == "Alerts"
        assert alerts_action["url"].endswith("/alerts/")

    def test_missing_installation_message(self) -> None:
        missing_installation_card = build_missing_installation_card()

        assert 2 == len(missing_installation_card["body"])
        assert 1 == len(missing_installation_card["actions"])
        assert _is_text_block(missing_installation_card["body"][0])
        assert (
            missing_installation_card["body"][0]["text"]
            == "Sentry installation is incomplete for this team."
        )
        guide_action = missing_installation_card["actions"][0]
        assert _is_open_url_action(guide_action)
        assert guide_action["title"] == "View Guide"
        assert (
            guide_action["url"]
            == "https://docs.sentry.io/integrations/notification-incidents/msteams/"
        )

    def test_insallation_confirmation_message(self) -> None:
        organization = Organization(name="test-org", slug="test-org")
        confirmation_card = build_team_installation_confirmation_message(organization)

        assert 2 == len(confirmation_card["body"])
        assert 1 == len(confirmation_card["actions"])
        assert _is_column_set_block(confirmation_card["body"][0])
        assert _is_text_block(confirmation_card["body"][0]["columns"][1]["items"][0])
        assert "test-org" in confirmation_card["body"][0]["columns"][1]["items"][0]["text"]

        assert _is_open_url_action(confirmation_card["actions"][0])
        url = confirmation_card["actions"][0]["url"]
        assert "test-org" in url
        assert url.startswith("http")

    def test_personal_installation_message(self) -> None:
        signed_params = "signed_params"
        personal_installation_card = build_personal_installation_message(signed_params)

        body = personal_installation_card["body"]

        assert 3 == len(body)
        assert 1 == len(personal_installation_card["actions"])

        assert _is_column_set_block(body[0])
        assert _is_text_block(body[0]["columns"][1]["items"][0])
        assert "Personal Installation of Sentry" in body[0]["columns"][1]["items"][0]["text"]

        assert _is_open_url_action(personal_installation_card["actions"][0])
        url = personal_installation_card["actions"][0]["url"]
        assert "signed_params" in url
        assert url.startswith("http")

    def test_team_installation_message(self) -> None:
        signed_params = "signed_params"
        team_installation_card = build_team_installation_message(signed_params)

        assert 3 == len(team_installation_card["body"])
        assert _is_column_set_block(team_installation_card["body"][0])
        assert _is_text_block(team_installation_card["body"][0]["columns"][1]["items"][0])
        assert (
            "Welcome to Sentry"
            in team_installation_card["body"][0]["columns"][1]["items"][0]["text"]
        )
        assert 1 == len(team_installation_card["actions"])
        assert "Complete Setup" in team_installation_card["actions"][0]["title"]

        assert _is_open_url_action(team_installation_card["actions"][0])
        url = team_installation_card["actions"][0]["url"]
        assert "signed_params" in url
        assert url.startswith("http")

    def test_already_linked_message(self) -> None:
        already_linked_card = build_already_linked_identity_command_card()

        assert 1 == len(already_linked_card["body"])
        assert _is_text_block(already_linked_card["body"][0])
        assert "already linked" in already_linked_card["body"][0]["text"]

    def test_link_command_message(self) -> None:
        link_command_card = build_link_identity_command_card()

        assert 1 == len(link_command_card["body"])
        assert _is_text_block(link_command_card["body"][0])
        assert "interact with alerts" in link_command_card["body"][0]["text"]

    def test_linked_message(self) -> None:
        linked_card = build_linked_card()

        assert 1 == len(linked_card["body"])
        assert _is_column_set_block(linked_card["body"][0])
        columns = linked_card["body"][0]["columns"]
        assert "Image" == columns[0]["items"][0]["type"]
        assert ImageSize.LARGE == columns[0]["items"][0]["size"]

    def test_link_identity_message(self) -> None:
        url = "test-url"
        link_identity_card = build_linking_card(url)

        assert 1 == len(link_identity_card["body"])
        assert 1 == len(link_identity_card["actions"])

        assert _is_open_url_action(link_identity_card["actions"][0])
        assert "test-url" == link_identity_card["actions"][0]["url"]

    def test_unlinked_message(self) -> None:
        unlinked_card = build_unlinked_card()

        assert 1 == len(unlinked_card["body"])
        assert _is_text_block(unlinked_card["body"][0])
        assert "unlinked" in unlinked_card["body"][0]["text"]

    def test_unlink_indentity_message(self) -> None:
        url = "test-url"
        unlink_identity_card = build_unlink_identity_card(url)

        assert 1 == len(unlink_identity_card["body"])
        assert 1 == len(unlink_identity_card["actions"])
        assert _is_open_url_action(unlink_identity_card["actions"][0])
        assert "test-url" == unlink_identity_card["actions"][0]["url"]

    def test_issue_message_builder(self) -> None:
        self.event1.data["metadata"].update({"value": "some error"})
        self.group1.data["metadata"].update({"value": "some error"})
        self.event1.data["type"] = self.group1.data["type"] = "error"

        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=self.origins,
            integration=self.rpc_integration,
        ).build_group_card()

        body = issue_card["body"]
        assert 4 == len(body)

        title = body[0]
        assert _is_text_block(title)
        assert "oh no" in title["text"]
        assert TextSize.LARGE == title["size"]
        assert TextWeight.BOLDER == title["weight"]

        description = body[1]
        assert _is_text_block(description)
        assert "some error" == description["text"]
        assert TextWeight.BOLDER == description["weight"]

        footer = body[2]
        assert _is_column_set_block(footer)
        assert 3 == len(footer["columns"])

        logo = footer["columns"][0]["items"][0]
        assert _is_image_block(logo)
        assert "20px" == logo["height"]

        issue_id_and_rule = footer["columns"][1]["items"][0]
        assert _is_text_block(issue_id_and_rule)
        assert self.group1.qualified_short_id is not None
        assert self.group1.qualified_short_id in issue_id_and_rule["text"]
        assert "rule1" in issue_id_and_rule["text"]
        assert "+1 other" in issue_id_and_rule["text"]

        date = footer["columns"][2]["items"][0]
        assert _is_text_block(date)
        assert (
            re.match(
                r"""\{\{                # {{
                DATE\(                  # DATE(
                    [0-9T+:\-]+,\ SHORT #   2022-07-14T19:30:34, SHORT
                \)                      # )
                \}\}                    # }}
                \                       # whitespace
                at                      # at
                \                       # whitespace
                \{\{                    # {{
                TIME\([0-9T+:\-]+\)     # TIME(2022-07-14T19:30:34)
                \}\}                    # }}""",
                date["text"],
                re.VERBOSE,
            )
            is not None
        )

        actions_container = body[3]
        assert "Container" == actions_container["type"]

        action_set = actions_container["items"][0]
        assert "ActionSet" == action_set["type"]

        actions = action_set["actions"]
        for action in actions:
            assert ActionType.SHOW_CARD == action["type"]
            card_body = action["card"]["body"]
            assert 2 == len(card_body)
            assert "Input.ChoiceSet" == card_body[-1]["type"]

        resolve_action, archive_action, assign_action = actions
        assert "Resolve" == resolve_action["title"]
        assert "Archive" == archive_action["title"]
        assert "Assign" == assign_action["title"]

        assert _is_show_card_action(archive_action)
        body = archive_action["card"]["body"]
        assert 2 == len(body)
        assert _is_text_block(body[0])
        assert "Archive until this happens again..." == body[0]["text"]
        assert "Archive" == archive_action["card"]["actions"][0]["title"]

        assert _is_show_card_action(assign_action)
        body = assign_action["card"]["body"]
        assert 2 == len(body)
        assert _is_text_block(body[0])
        assert "Assign to..." == body[0]["text"]
        assert "Assign" == assign_action["card"]["actions"][0]["title"]

        # Check if card is serializable to json
        card_json = orjson.dumps(issue_card).decode()
        assert card_json[0] == "{" and card_json[-1] == "}"

    def test_issue_action_payload_includes_workflow_ids_only(self) -> None:
        origin = self.origins[0]
        rule = NotificationOrigin(
            label=origin.label,
            environment_id=origin.environment_id,
            legacy_rule_id=origin.legacy_rule_id,
            workflow_id=123,
        )

        payload = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=[rule],
            integration=self.rpc_integration,
        ).generate_action_payload(ACTION_TYPE.RESOLVE)["payload"]

        assert "rules" not in payload
        assert payload["workflows"] == [123]

    def test_issue_description_uses_event(self) -> None:
        self.event1.data["metadata"].update({"value": "event error"})
        self.group1.data["metadata"].update({"value": "group error"})
        self.event1.data["type"] = self.group1.data["type"] = "error"

        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=self.origins,
            integration=self.rpc_integration,
        ).build_group_card()

        description = issue_card["body"][1]
        assert _is_text_block(description)
        assert "event error" == description["text"]

    def test_issue_description_falls_back_to_group(self) -> None:
        self.group1.data["metadata"].update({"value": "group error"})
        self.group1.data["type"] = "error"

        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=self.origins,
            integration=self.rpc_integration,
        ).build_group_card()

        description = issue_card["body"][1]
        assert _is_text_block(description)
        assert "group error" == description["text"]

    def test_issue_without_description(self) -> None:
        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=self.origins,
            integration=self.rpc_integration,
        ).build_group_card()

        assert 3 == len(issue_card["body"])

    def test_issue_with_only_one_rule(self) -> None:
        one_rule = self.origins[:1]
        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1, event=self.event1, rules=one_rule, integration=self.rpc_integration
        ).build_group_card()

        assert _is_column_set_block(issue_card["body"][1])
        issue_id_and_rule = issue_card["body"][1]["columns"][1]["items"][0]

        assert _is_text_block(issue_id_and_rule)
        assert "rule1" in issue_id_and_rule["text"]
        assert "+1 other" not in issue_id_and_rule["text"]

    def test_resolved_issue_message(self) -> None:
        self.group1.status = GroupStatus.RESOLVED
        self.group1.substatus = None
        self.group1.save()

        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=self.origins,
            integration=self.rpc_integration,
        ).build_group_card()

        assert _is_container_block(issue_card["body"][2])
        action_set = issue_card["body"][2]["items"][0]

        assert _is_action_set(action_set)
        resolve_action = action_set["actions"][0]
        assert ActionType.SUBMIT == resolve_action["type"]
        assert "Unresolve" == resolve_action["title"]

    def test_no_resolve_button_for_cron_issue(self) -> None:
        self.group1.update(type=MonitorIncidentType.type_id)

        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=self.origins,
            integration=self.rpc_integration,
        ).build_group_card()

        assert _is_container_block(issue_card["body"][2])
        action_set = issue_card["body"][2]["items"][0]
        assert _is_action_set(action_set)
        assert [action["title"] for action in action_set["actions"]] == ["Archive", "Assign"]

    def test_archived_issue_message(self) -> None:
        self.group1.status = GroupStatus.IGNORED
        self.group1.substatus = None

        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=self.origins,
            integration=self.rpc_integration,
        ).build_group_card()

        assert _is_container_block(issue_card["body"][2])
        action_set = issue_card["body"][2]["items"][0]

        assert _is_action_set(action_set)
        archive_action = action_set["actions"][1]
        assert ActionType.SUBMIT == archive_action["type"]
        assert "Unarchive" == archive_action["title"]

    def test_assigned_issue_message(self) -> None:
        GroupAssignee.objects.assign(self.group1, self.user)

        issue_card = MSTeamsIssueMessageBuilder(
            group=self.group1,
            event=self.event1,
            rules=self.origins,
            integration=self.rpc_integration,
        ).build_group_card()

        body = issue_card["body"]
        assert 4 == len(body)

        assignee_note = body[2]
        assert _is_text_block(assignee_note)
        user_name = self.user.get_display_name()
        assert f"**Assigned to {user_name}**" == assignee_note["text"]

        assert _is_container_block(body[3])
        action_set = body[3]["items"][0]
        assert _is_action_set(action_set)

        assign_action = action_set["actions"][2]
        assert ActionType.SUBMIT == assign_action["type"]
        assert "Unassign" == assign_action["title"]


class MSTeamsNotificationMessageBuilderTest(TestCase):
    def setUp(self) -> None:
        owner = self.create_user()
        self.org = self.create_organization(owner=owner)

        self.notification = DummyNotificationWithMoreFields(self.org)
        self.project1 = self.create_project(organization=self.org)
        self.group1 = self.create_group(project=self.project1)

        self.notification.group = self.group1
        self.context = {"some_field": "some_value"}
        self.recipient = owner

    def test_simple(self) -> None:
        notification_card = MSTeamsNotificationsMessageBuilder(
            self.notification,
            self.context,
            Actor.from_object(self.recipient),
        ).build_notification_card()

        body = notification_card["body"]
        assert 4 == len(body)

        title = body[0]
        assert _is_text_block(title)
        assert "Notification Title with some\\_value" == title["text"]

        group_title = body[1]
        assert _is_text_block(group_title)
        assert "[My Title]" in group_title["text"]
        assert TextSize.LARGE == group_title["size"]
        assert TextWeight.BOLDER == group_title["weight"]

        description = body[2]
        assert _is_text_block(description)
        assert "Message Description" in description["text"]
        assert TextSize.MEDIUM == description["size"]

        footer = body[3]
        assert _is_column_set_block(footer)
        assert 2 == len(footer["columns"])

        logo = footer["columns"][0]["items"][0]
        assert _is_image_block(logo)
        assert "Image" == logo["type"]
        assert "20px" == logo["height"]

        footer_text = footer["columns"][1]["items"][0]
        assert _is_text_block(footer_text)
        assert "Notification Footer" in footer_text["text"]
        assert TextSize.SMALL == footer_text["size"]

    def test_without_footer(self) -> None:
        dummy_notification = DummyNotification(self.org)
        dummy_notification.group = self.group1

        notification_card = MSTeamsNotificationsMessageBuilder(
            dummy_notification,
            self.context,
            Actor.from_object(self.recipient),
        ).build_notification_card()

        assert 2 == len(notification_card["body"])
