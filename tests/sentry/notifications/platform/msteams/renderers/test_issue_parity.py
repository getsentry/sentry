from __future__ import annotations

from typing import Any

from sentry.integrations.msteams.card_builder.block import (
    AdaptiveCard,
    TextSize,
    TextWeight,
    create_text_block,
)
from sentry.integrations.msteams.card_builder.issues import MSTeamsIssueMessageBuilder
from sentry.integrations.services.integration import integration_service
from sentry.models.group import GroupStatus
from sentry.models.groupassignee import GroupAssignee
from sentry.notifications.platform.msteams.renderers.issue import IssueMSTeamsRenderer
from sentry.notifications.platform.templates.issue import (
    IssueNotificationData,
    SerializableRuleProxy,
)
from sentry.notifications.platform.tracking import (
    TRACKING_KILLSWITCH_OPTION_KEY,
    NotificationLinkDecorator,
)
from sentry.notifications.platform.types import (
    NotificationProviderKey,
    NotificationRenderedTemplate,
    NotificationSource,
)
from sentry.notifications.types import NotificationOrigin
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options


def without_integration_id(card: Any) -> Any:
    """
    Strip `integrationId` from a card so the two builders can be compared. The platform renderer
    cannot emit it, since it has no access to the target the card is being sent to.
    """
    if isinstance(card, dict):
        return {k: without_integration_id(v) for k, v in card.items() if k != "integrationId"}
    if isinstance(card, list):
        return [without_integration_id(v) for v in card]
    return card


@override_options({TRACKING_KILLSWITCH_OPTION_KEY: [NotificationSource.ISSUE]})
class IssueCardLegacyParityTest(TestCase):
    """
    The platform renderer must produce the same card as the legacy issue alert card builder for
    every group state, so that the cutover is invisible to users and the webhook can keep
    handling action payloads from cards built by either path.
    """

    def setUp(self) -> None:
        super().setUp()
        self.integration = self.create_integration(
            organization=self.organization,
            provider="msteams",
            name="Fellowship of the Ring",
            external_id="f3ll0wsh1p",
            metadata={"service_url": "https://smba.trafficmanager.net/amer"},
        )
        self.event = self.store_event(
            data={"message": "oh no", "level": "error"},
            project_id=self.project.id,
        )
        assert self.event.group is not None
        self.issue_group = self.event.group
        workflow = self.create_workflow(organization=self.organization, name="Issue Stream")
        self.origin = NotificationOrigin(
            label=workflow.name,
            environment_id=workflow.environment_id,
            workflow_id=workflow.id,
            legacy_rule_id=None,
        )

    def legacy_card(self) -> AdaptiveCard:
        rpc_integration = integration_service.get_integration(integration_id=self.integration.id)
        assert rpc_integration is not None
        return MSTeamsIssueMessageBuilder(
            self.issue_group,
            self.event,
            [self.origin],
            rpc_integration,
        ).build_group_card()

    def platform_card(self) -> AdaptiveCard:
        data = IssueNotificationData(
            organization_id=1,
            group_id=self.issue_group.id,
            event_id=self.event.event_id,
            notification_uuid="",
            rule=SerializableRuleProxy.from_origin(
                self.origin,
                action_id=self.origin.workflow_id or 0,
                data={},
                project_id=self.project.id,
            ),
        )
        return IssueMSTeamsRenderer.render(
            data=data,
            rendered_template=NotificationRenderedTemplate(subject="Issue Alert", body=[]),
            link_decorator=NotificationLinkDecorator(
                data=data, provider=NotificationProviderKey.MSTEAMS
            ),
        )

    def assert_parity(self) -> None:
        self.issue_group.refresh_from_db()
        assert without_integration_id(self.legacy_card()) == without_integration_id(
            self.platform_card()
        )

    def test_parity_for_unresolved_issue(self) -> None:
        self.assert_parity()

    def test_parity_for_resolved_issue(self) -> None:
        self.issue_group.update(status=GroupStatus.RESOLVED, substatus=None)
        self.assert_parity()

    def test_parity_for_archived_issue(self) -> None:
        self.issue_group.update(status=GroupStatus.IGNORED, substatus=None)
        self.assert_parity()

    def test_parity_for_assigned_issue(self) -> None:
        GroupAssignee.objects.assign(self.issue_group, self.user)
        self.assert_parity()

    def test_parity_when_issue_metadata_moved_past_the_event(self) -> None:
        self.event = self.store_event(
            data={"exception": {"values": [{"type": "ValueError", "value": "triggering event"}]}},
            project_id=self.project.id,
        )
        assert self.event.group is not None
        self.issue_group = self.event.group
        self.issue_group.data["metadata"]["value"] = "later event"
        self.issue_group.save()

        self.assert_parity()
        assert self.legacy_card()["body"][1] == create_text_block(
            "triggering event", size=TextSize.MEDIUM, weight=TextWeight.BOLDER
        )

    def test_parity_for_issue_with_teams(self) -> None:
        self.create_team(organization=self.organization, slug="micro-team")
        self.project.add_team(self.create_team(organization=self.organization, slug="rivendell"))
        self.assert_parity()
