from typing import Any
from unittest.mock import MagicMock, patch

import meteorjson as orjson
import pytest
import responses

from sentry.analytics.events.alert_sent import AlertSentEvent
from sentry.integrations.models.integration import Integration
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.opsgenie.actions import OpsgenieNotifyTeamAction, OpsgenieNotifyTeamForm
from sentry.integrations.opsgenie.analytics import OpsgenieIntegrationNotificationSent
from sentry.integrations.types import EventLifecycleOutcome
from sentry.shared_integrations.exceptions import ApiError
from sentry.silo.base import SiloMode
from sentry.testutils.asserts import assert_slo_metric
from sentry.testutils.cases import PerformanceIssueTestCase, RuleTestCase
from sentry.testutils.helpers.analytics import (
    assert_any_analytics_event,
    assert_last_analytics_event,
)
from sentry.testutils.silo import assume_test_silo_mode
from sentry.testutils.skips import requires_snuba

pytestmark = [requires_snuba]

METADATA = {
    "api_key": "1234-ABCD",
    "base_url": "https://api.opsgenie.com/",
    "domain_name": "test-app.app.opsgenie.com",
}


class OpsgenieNotifyTeamTest(RuleTestCase, PerformanceIssueTestCase):
    rule_cls = OpsgenieNotifyTeamAction

    def _create_integration(self, name: str) -> Integration:
        integration = self.create_provider_integration(
            provider="opsgenie", name=name, external_id=name, metadata=METADATA
        )
        integration.add_organization(self.organization, self.user)
        return integration

    def setUp(self) -> None:
        self.team1 = {"id": "123-id", "team": "cool-team", "integration_key": "1234-5678"}
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration = self._create_integration(name="test-app")
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.org_integration = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=self.integration.id
            )
            self.org_integration.config = {"team_table": [self.team1]}
            self.org_integration.save()
        self.installation = self.integration.get_installation(self.organization.id)

    def get_opsgenie_rule(self, **kwargs: Any) -> OpsgenieNotifyTeamAction:
        rule = self.get_rule(**kwargs)
        assert isinstance(rule, OpsgenieNotifyTeamAction)
        return rule

    @responses.activate
    @patch("sentry.analytics.record")
    def test_applies_correctly(self, mock_record: MagicMock) -> None:
        event = self.store_event(
            data={
                "message": "Hello world",
                "level": "warning",
                "platform": "python",
                "culprit": "foo.bar",
            },
            project_id=self.project.id,
        )
        assert event.group is not None
        group_event = event.for_group(event.group)

        rule = self.get_opsgenie_rule(
            data={"account": self.integration.id, "team": self.team1["id"]}
        )
        notification_uuid = "123e4567-e89b-12d3-a456-426614174000"
        results = list(rule.after(event=group_event, notification_uuid=notification_uuid))
        assert len(results) == 1

        responses.add(
            responses.POST,
            url="https://api.opsgenie.com/v2/alerts",
            json={},
            status=202,
        )

        results[0].callback(group_event, futures=[])
        data = orjson.loads(responses.calls[0].request.body)

        assert event.group is not None
        assert data["message"] == event.message
        assert data["details"]["Sentry ID"] == str(event.group.id)
        assert_last_analytics_event(
            mock_record,
            AlertSentEvent(
                provider="opsgenie",
                alert_id="",
                alert_type="issue_alert",
                organization_id=self.organization.id,
                project_id=self.project.id,
                external_id=self.team1["id"],
                notification_uuid=notification_uuid,
            ),
        )
        assert_any_analytics_event(
            mock_record,
            OpsgenieIntegrationNotificationSent(
                category="issue_alert",
                organization_id=self.organization.id,
                project_id=self.project.id,
                group_id=event.group_id,
                notification_uuid=notification_uuid,
                alert_id=None,
            ),
        )

    def test_render_label(self) -> None:
        rule = self.get_opsgenie_rule(
            data={"account": self.integration.id, "team": self.team1["id"], "priority": "P2"}
        )

        assert (
            rule.render_label()
            == "Send a notification to Opsgenie account test-app and team cool-team with P2 priority"
        )

    def test_render_label_without_integration(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.delete()

        rule = self.get_opsgenie_rule(
            data={"account": self.integration.id, "team": self.team1["id"], "priority": "P2"}
        )

        label = rule.render_label()
        assert (
            label
            == "Send a notification to Opsgenie account [removed] and team [removed] with P2 priority"
        )

    def test_render_label_no_priority(self) -> None:
        rule = self.get_opsgenie_rule(
            data={"account": self.integration.id, "team": self.team1["id"]}
        )

        assert (
            rule.render_label()
            == "Send a notification to Opsgenie account test-app and team cool-team with P3 priority"
        )

    def test_valid_team_options(self) -> None:
        new_org = self.create_organization(name="New Org", owner=self.user)

        new_project = self.create_project(name="new proj", organization=new_org)
        self.project = new_project

        team2 = {"id": "456-id", "team": "cooler-team", "integration_key": "1234-7890"}
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.add_organization(new_org, self.user)
            oi = OrganizationIntegration.objects.get(organization_id=new_org.id)
            oi.config = {"team_table": [team2]}
            oi.save()

        rule = self.get_opsgenie_rule(data={"account": self.integration.id})
        team_options = rule.get_teams()
        assert team_options == [(team2["id"], team2["team"])]
        team_field = rule.form_fields["team"]
        assert isinstance(team_field, dict)
        assert "choice" == team_field["type"]
        assert team_options == team_field["choices"]

    @responses.activate
    def test_valid_team_selected(self) -> None:
        rule = self.get_opsgenie_rule(
            data={"account": self.integration.id, "team": self.team1["id"]}
        )
        form = OpsgenieNotifyTeamForm(
            rule.data,
            org_id=rule.project.organization_id,
            integrations=rule.get_integrations(),
            teams=rule.get_teams(),
        )
        assert form.is_valid()

    def test_invalid_int_id(self) -> None:
        rule = self.get_opsgenie_rule(data={"account": "blah", "team": self.team1["id"]})
        form = OpsgenieNotifyTeamForm(
            rule.data,
            org_id=rule.project.organization_id,
            integrations=rule.get_integrations(),
            teams=rule.get_teams(),
        )
        assert not form.is_valid()

    @responses.activate
    def test_notifies_with_multiple_og_accounts(self) -> None:
        team2 = {"id": "456-id", "team": "cooler-team", "integration_key": "1234-7890"}
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self._create_integration("test-app-2")
            org_integration = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=integration.id
            )
            org_integration.config = {"team_table": [team2]}
            org_integration.save()
        self.installation = integration.get_installation(self.organization.id)
        event = self.get_group_event()

        rule = self.get_opsgenie_rule(data={"account": integration.id, "team": team2["id"]})

        results = list(rule.after(event=event))
        assert len(results) == 1

        responses.add(
            responses.POST,
            url="https://api.opsgenie.com/v2/alerts",
            json={},
            status=202,
        )

        results[0].callback(event, futures=[])
        data = orjson.loads(responses.calls[0].request.body)

        assert event.group is not None
        assert data["message"] == event.message
        assert data["details"]["Sentry ID"] == str(event.group.id)

    @responses.activate
    def test_invalid_team_selected(self) -> None:
        team2 = {"id": "456-id", "team": "cooler-team", "integration_key": "1234-7890"}
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self._create_integration("test-app-2")
            org_integration = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=integration.id
            )
            org_integration.config = {"team_table": [team2]}
            org_integration.save()
        self.installation = integration.get_installation(self.organization.id)

        rule = self.get_opsgenie_rule(data={"account": self.integration.id, "team": team2["id"]})

        form = OpsgenieNotifyTeamForm(
            rule.data,
            org_id=rule.project.organization_id,
            integrations=rule.get_integrations(),
            teams=rule.get_teams(),
        )
        assert not form.is_valid()
        assert len(form.errors) == 1

    @patch("sentry.integrations.opsgenie.actions.notification.logger")
    def test_team_deleted(self, mock_logger: MagicMock) -> None:
        team2 = {"id": "456-id", "team": "cooler-team", "integration_key": "1234-7890"}
        with assume_test_silo_mode(SiloMode.CONTROL):
            integration = self._create_integration("test-app-2")
            org_integration = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=integration.id
            )
            org_integration.config = {"team_table": [team2]}
            org_integration.save()
        self.installation = integration.get_installation(self.organization.id)
        event = self.get_group_event()
        rule = self.get_opsgenie_rule(data={"account": integration.id, "team": team2["id"]})

        results = list(rule.after(event=event))
        assert len(results) == 1

        with assume_test_silo_mode(SiloMode.CONTROL):
            org_integration.config = {"team_table": []}
            org_integration.save()
        event = self.get_group_event()
        rule = self.get_opsgenie_rule(data={"account": integration.id, "team": team2["id"]})

        results = list(rule.after(event=event))
        assert len(results) == 0
        assert (
            mock_logger.warning.call_args.args[0]
            == "The Opsgenie team no longer exists, or the team does not belong to the selected account."
        )

    @patch("sentry.integrations.opsgenie.actions.notification.logger")
    def test_integration_deleted(self, mock_logger: MagicMock) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.integration.delete()

        event = self.get_group_event()
        rule = self.get_opsgenie_rule(
            data={"account": self.integration.id, "team": self.team1["id"]}
        )

        results = list(rule.after(event=event))
        assert len(results) == 0
        assert (
            mock_logger.warning.call_args.args[0]
            == "Integration removed, but the rule still refers to it"
        )

    @patch("sentry.integrations.opsgenie.actions.notification.logger")
    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @responses.activate
    def test_api_error(self, mock_record: MagicMock, mock_logger: MagicMock) -> None:
        event = self.get_group_event()
        rule = self.get_opsgenie_rule(
            data={"account": self.integration.id, "team": self.team1["id"]}
        )
        results = list(rule.after(event=event))
        assert len(results) == 1

        responses.add(
            responses.POST,
            url="https://api.opsgenie.com/v2/alerts",
            status=400,
        )

        with pytest.raises(ApiError):
            results[0].callback(event, futures=[])
        assert mock_logger.info.call_args.args[0] == "rule.fail.opsgenie_notification"
        assert_slo_metric(mock_record, EventLifecycleOutcome.FAILURE)
