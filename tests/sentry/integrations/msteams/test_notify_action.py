import time
from typing import Any

import responses
from django.forms import Form

from sentry.integrations.models.integration import Integration
from sentry.integrations.msteams.actions.form import MsTeamsNotifyServiceForm
from sentry.integrations.msteams.actions.notification import MsTeamsNotifyServiceAction
from sentry.testutils.cases import PerformanceIssueTestCase, RuleTestCase
from sentry.testutils.silo import assume_test_silo_mode_of
from sentry.testutils.skips import requires_snuba

pytestmark = [requires_snuba]


class MsTeamsNotifyActionTest(RuleTestCase, PerformanceIssueTestCase):
    rule_cls = MsTeamsNotifyServiceAction

    def get_msteams_rule(self, **kwargs: Any) -> MsTeamsNotifyServiceAction:
        rule = self.get_rule(**kwargs)
        assert isinstance(rule, MsTeamsNotifyServiceAction)
        return rule

    def setUp(self) -> None:
        event = self.get_event()

        self.integration, _ = self.create_provider_integration_for(
            event.project.organization,
            self.user,
            provider="msteams",
            name="Galactic Empire",
            external_id="D4r7h_Pl4gu315_th3_w153",
            metadata={
                "service_url": "https://smba.trafficmanager.net/amer",
                "access_token": "d4rk51d3",
                "expires_at": int(time.time()) + 86400,
            },
        )

    def assert_form_valid(
        self, form: Form, expected_channel_id: str, expected_channel: str
    ) -> None:
        assert form.is_valid()
        assert form.cleaned_data["channel_id"] == expected_channel_id
        assert form.cleaned_data["channel"] == expected_channel

    def test_render_label(self) -> None:
        rule = self.get_msteams_rule(data={"team": self.integration.id, "channel": "Tatooine"})

        assert rule.render_label() == "Send a notification to the Galactic Empire Team to Tatooine"

    def test_render_label_without_integration(self) -> None:
        with assume_test_silo_mode_of(Integration):
            self.integration.delete()

        rule = self.get_msteams_rule(data={"team": self.integration.id, "channel": "Coruscant"})

        assert rule.render_label() == "Send a notification to the [removed] Team to Coruscant"

    @responses.activate
    def test_valid_channel_selected(self) -> None:
        rule = self.get_msteams_rule(data={"team": self.integration.id, "channel": "Death Star"})

        channels = [{"id": "d_s", "name": "Death Star"}]

        responses.add(
            method=responses.GET,
            url="https://smba.trafficmanager.net/amer/v3/teams/D4r7h_Pl4gu315_th3_w153/conversations",
            json={"conversations": channels},
        )

        form = MsTeamsNotifyServiceForm(rule.data, integrations=rule.get_integrations())
        self.assert_form_valid(form, "d_s", "Death Star")

    @responses.activate
    def test_valid_member_selected(self) -> None:
        rule = self.get_msteams_rule(data={"team": self.integration.id, "channel": "Darth Vader"})

        channels = [{"id": "i_s_d", "name": "Imperial Star Destroyer"}]

        responses.add(
            method=responses.GET,
            url="https://smba.trafficmanager.net/amer/v3/teams/D4r7h_Pl4gu315_th3_w153/conversations",
            json={"conversations": channels},
        )

        members = [{"name": "Darth Vader", "id": "d_v", "tenantId": "1428-5714-2857"}]

        responses.add(
            method=responses.GET,
            url="https://smba.trafficmanager.net/amer/v3/conversations/D4r7h_Pl4gu315_th3_w153/pagedmembers?pageSize=500",
            json={"members": members},
        )

        responses.add(
            method=responses.POST,
            url="https://smba.trafficmanager.net/amer/v3/conversations",
            json={"id": "i_am_your_father"},
        )

        form = MsTeamsNotifyServiceForm(rule.data, integrations=rule.get_integrations())
        self.assert_form_valid(form, "i_am_your_father", "Darth Vader")

    @responses.activate
    def test_invalid_channel_selected(self) -> None:
        rule = self.get_msteams_rule(data={"team": self.integration.id, "channel": "Alderaan"})

        channels = [{"name": "Hoth", "id": "hh"}]

        responses.add(
            method=responses.GET,
            url="https://smba.trafficmanager.net/amer/v3/teams/D4r7h_Pl4gu315_th3_w153/conversations",
            json={"conversations": channels},
        )

        members = [{"name": "Darth Sidious", "id": "d_s", "tenantId": "0102-0304-0506"}]

        responses.add(
            method=responses.GET,
            url="https://smba.trafficmanager.net/amer/v3/conversations/D4r7h_Pl4gu315_th3_w153/pagedmembers?pageSize=500",
            json={"members": members},
        )

        form = MsTeamsNotifyServiceForm(rule.data, integrations=rule.get_integrations())

        assert not form.is_valid()
        assert len(form.errors) == 1
