from dataclasses import dataclass
from unittest.mock import MagicMock, patch

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from sentry.constants import SentryAppStatus
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.integrations.pagerduty.utils import add_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.models.organization import Organization
from sentry.notifications.notification_action.action_handler_registry.base import (
    IntegrationActionHandler,
)
from sentry.notifications.notification_action.action_handler_registry.email_handler import (
    EmailActionHandler,
)
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers import with_feature
from sentry.testutils.helpers.features import Feature
from sentry.testutils.pytest.fixtures import django_db_all
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test
from sentry.users.models.user import User
from sentry.utils.registry import Registry
from sentry.workflow_engine.models.action import Action
from sentry.workflow_engine.types import ActionHandler


@django_db_all
@cell_silo_test
@pytest.mark.parametrize("automation_enabled", [False, True], ids=["disabled", "enabled"])
def test_internal_actions_hidden_from_action_picker(
    default_organization: Organization, default_user: User, automation_enabled: bool
) -> None:
    registry = Registry[type[ActionHandler]](enable_reverse_lookup=False)
    registry.register(Action.Type.SEER_INVESTIGATION)(ActionHandler)
    registry.register(Action.Type.ADD_TO_INBOX)(ActionHandler)
    client = APIClient()
    client.force_authenticate(user=default_user)

    with (
        patch(
            "sentry.workflow_engine.endpoints.organization_available_action_index.action_handler_registry",
            new=registry,
        ),
        Feature({"organizations:seer-automations": automation_enabled}),
    ):
        response = client.get(
            reverse(
                "sentry-api-0-organization-available-action-index", args=[default_organization.slug]
            )
        )

    assert response.status_code == 200
    assert response.data == []


@cell_silo_test
class OrganizationAvailableActionAPITestCase(APITestCase):
    endpoint = "sentry-api-0-organization-available-action-index"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)

        self.registry = Registry[type[ActionHandler]](enable_reverse_lookup=False)
        self.registry_patcher = patch(
            "sentry.workflow_engine.endpoints.organization_available_action_index.action_handler_registry",
            new=self.registry,
        )
        self.registry_patcher.start()

    def tearDown(self) -> None:
        super().tearDown()
        self.registry_patcher.stop()

    def setup_email(self) -> None:
        @self.registry.register(Action.Type.EMAIL)
        @dataclass(frozen=True)
        class EmailActionHandler(ActionHandler):
            group = ActionHandler.Group.NOTIFICATION
            config_schema = {}
            data_schema = {}

    def setup_integrations(self) -> None:
        @self.registry.register(Action.Type.SLACK)
        @dataclass(frozen=True)
        class SlackActionHandler(IntegrationActionHandler):
            group = ActionHandler.Group.NOTIFICATION
            provider_slug = IntegrationProviderSlug.SLACK
            config_schema = {}
            data_schema = {}

        token = "xoxp-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"
        self.slack_integration = self.create_integration(
            organization=self.organization,
            external_id="1",
            name="My Slack Integration",
            provider="slack",
            metadata={"access_token": token, "installation_type": "born_as_bot"},
        )

        @self.registry.register(Action.Type.GITHUB)
        @dataclass(frozen=True)
        class GithubActionHandler(IntegrationActionHandler):
            group = ActionHandler.Group.TICKET_CREATION
            provider_slug = IntegrationProviderSlug.GITHUB
            config_schema = {}
            data_schema = {}

        token = "xoxp-xxxxxxxxx-xxxxxxxxxx-xxxxxxxxxxxx"
        self.github_integration = self.create_integration(
            organization=self.organization,
            external_id="1",
            name="My GitHub Integration",
            provider="github",
            metadata={"access_token": token, "installation_type": "born_as_bot"},
        )

        # should not return integrations that are not installed
        @self.registry.register(Action.Type.MSTEAMS)
        @dataclass(frozen=True)
        class MSTeamsActionHandler(IntegrationActionHandler):
            group = ActionHandler.Group.NOTIFICATION
            provider_slug = IntegrationProviderSlug.MSTEAMS
            config_schema = {}
            data_schema = {}

    def setup_integrations_with_services(self) -> None:
        @self.registry.register(Action.Type.PAGERDUTY)
        @dataclass(frozen=True)
        class PagerdutyActionHandler(IntegrationActionHandler):
            group = ActionHandler.Group.TICKET_CREATION
            provider_slug = IntegrationProviderSlug.PAGERDUTY
            config_schema = {}
            data_schema = {}

        services = [
            {
                "type": "service",
                "integration_key": "PND4F9",
                "service_id": "123",
                "service_name": "moo-deng",
            },
            {
                "type": "service",
                "integration_key": "PND4F98",
                "service_id": "234",
                "service_name": "moo-waan",
            },
        ]
        self.pagerduty_integration, org_integration = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="pagerduty",
            name="Example PagerDuty",
            external_id="example-pagerduty",
            metadata={"services": services},
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.pagerduty_service_1 = add_service(
                org_integration,
                service_name=services[0]["service_name"],
                integration_key=services[0]["integration_key"],
            )
            self.pagerduty_service_2 = add_service(
                org_integration,
                service_name=services[1]["service_name"],
                integration_key=services[1]["integration_key"],
            )

        @self.registry.register(Action.Type.OPSGENIE)
        @dataclass(frozen=True)
        class OpsgenieActionHandler(IntegrationActionHandler):
            group = ActionHandler.Group.TICKET_CREATION
            provider_slug = IntegrationProviderSlug.OPSGENIE
            config_schema = {}
            data_schema = {}

        metadata = {
            "api_key": "1234-ABCD",
            "base_url": "https://api.opsgenie.com/",
            "domain_name": "test-app.app.opsgenie.com",
        }
        self.og_team = {"id": "123-id", "team": "cool-team", "integration_key": "1234-5678"}
        self.opsgenie_integration, _ = self.create_provider_integration_for(
            self.organization,
            self.user,
            provider="opsgenie",
            name="test-app",
            external_id="test-app",
            metadata=metadata,
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.opsgenie_integration.add_organization(self.organization, self.user)
            self.org_integration = OrganizationIntegration.objects.get(
                organization_id=self.organization.id, integration_id=self.opsgenie_integration.id
            )
            self.org_integration.config = {"team_table": [self.og_team]}
            self.org_integration.save()

    def setup_sentry_apps(self) -> None:
        @self.registry.register(Action.Type.SENTRY_APP)
        @dataclass(frozen=True)
        class SentryAppActionHandler(ActionHandler):
            group = ActionHandler.Group.OTHER
            config_schema = {}
            data_schema = {}

        self.no_component_sentry_app = self.create_sentry_app(
            name="Poppy's Fire Sentry App",
            organization=self.organization,
            is_alertable=True,
        )
        self.no_component_sentry_app_installation = self.create_sentry_app_installation(
            slug=self.no_component_sentry_app.slug, organization=self.organization
        )

        self.sentry_app_settings_schema = self.create_alert_rule_action_schema()
        self.sentry_app = self.create_sentry_app(
            name="Moo Deng's Fire Sentry App",
            organization=self.organization,
            schema={
                "elements": [
                    self.sentry_app_settings_schema,
                ]
            },
            is_alertable=True,
        )
        self.sentry_app_installation = self.create_sentry_app_installation(
            slug=self.sentry_app.slug, organization=self.organization
        )

        # should not return sentry apps that are not alertable
        self.not_alertable_sentry_app = self.create_sentry_app(
            name="Not Alertable Sentry App",
            organization=self.organization,
            is_alertable=False,
        )
        self.not_alertable_sentry_app_installation = self.create_sentry_app_installation(
            slug=self.not_alertable_sentry_app.slug, organization=self.organization
        )

        self.not_alertable_sentry_app = self.create_sentry_app(
            name="Not Alertable Sentry App With Component",
            organization=self.organization,
            schema={
                "elements": [
                    self.sentry_app_settings_schema,
                ]
            },
            is_alertable=False,
        )
        self.not_alertable_sentry_app_with_component_installation = (
            self.create_sentry_app_installation(
                slug=self.not_alertable_sentry_app.slug, organization=self.organization
            )
        )

        # should not return sentry apps that are not installed
        self.create_sentry_app(
            name="Bad Sentry App",
            organization=self.organization,
            is_alertable=True,
        )

    def setup_webhooks(self) -> None:
        @self.registry.register(Action.Type.WEBHOOK)
        @dataclass(frozen=True)
        class WebhookActionHandler(ActionHandler):
            group = ActionHandler.Group.OTHER
            config_schema = {}
            data_schema = {}

        # Webhook services now only include alertable sentry apps without components
        self.webhook_sentry_app = self.create_sentry_app(
            name="Webhook Test App",
            organization=self.organization,
            is_alertable=True,
        )
        self.create_sentry_app_installation(
            slug=self.webhook_sentry_app.slug, organization=self.organization
        )

    def test_simple(self) -> None:
        self.setup_email()

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert len(response.data) == 1
        assert response.data == [
            {
                "type": Action.Type.EMAIL,
                "handlerGroup": ActionHandler.Group.NOTIFICATION.value,
                "configSchema": {},
                "dataSchema": {},
            }
        ]

    def test_handler_schemas_are_returned_unchanged(self) -> None:
        self.registry.register(Action.Type.EMAIL)(EmailActionHandler)

        response = self.get_success_response(self.organization.slug, status_code=200)

        action = response.data[0]
        assert action["configSchema"] == EmailActionHandler.config_schema
        assert action["dataSchema"] == EmailActionHandler.data_schema

    def test_simple_integrations(self) -> None:
        self.setup_integrations()

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert len(response.data) == 2
        assert response.data == [
            # notification actions first
            {
                "type": Action.Type.SLACK,
                "handlerGroup": ActionHandler.Group.NOTIFICATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {"id": str(self.slack_integration.id), "name": self.slack_integration.name}
                ],
            },
            # then ticket creation actions
            {
                "type": Action.Type.GITHUB,
                "handlerGroup": ActionHandler.Group.TICKET_CREATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {"id": str(self.github_integration.id), "name": self.github_integration.name}
                ],
            },
        ]

    def test_filter_by_type(self) -> None:
        self.setup_integrations()
        self.setup_email()

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"type": Action.Type.SLACK},
            status_code=200,
        )
        assert response.data == [
            {
                "type": Action.Type.SLACK,
                "handlerGroup": ActionHandler.Group.NOTIFICATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {"id": str(self.slack_integration.id), "name": self.slack_integration.name}
                ],
            }
        ]

    def test_filter_by_multiple_types(self) -> None:
        self.setup_integrations()
        self.setup_email()

        response = self.get_success_response(
            self.organization.slug,
            qs_params={"type": [Action.Type.EMAIL, Action.Type.GITHUB]},
            status_code=200,
        )
        assert [action["type"] for action in response.data] == [
            Action.Type.EMAIL,
            Action.Type.GITHUB,
        ]

    def test_invalid_type_filter(self) -> None:
        response = self.get_error_response(
            self.organization.slug,
            qs_params={"type": "carrier_pigeon"},
            status_code=400,
        )
        assert response.data == {"type": ["Invalid action type: carrier_pigeon"]}

    @with_feature({"organizations:integrations-ticket-rules": False})
    def test_does_not_return_ticket_actions_without_feature(self) -> None:
        self.setup_integrations()

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert len(response.data) == 1
        assert response.data == [
            # only notification actions are returned
            {
                "type": Action.Type.SLACK,
                "handlerGroup": ActionHandler.Group.NOTIFICATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {"id": str(self.slack_integration.id), "name": self.slack_integration.name}
                ],
            }
        ]

    @with_feature({"organizations:integrations-alert-rule": False})
    def test_flags_alert_rule_actions_without_feature(self) -> None:
        self.setup_integrations()
        self.create_integration(
            organization=self.organization,
            external_id="2",
            name="My MS Teams Integration",
            provider="msteams",
        )

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert {action["type"]: action.get("disabledReason") for action in response.data} == {
            Action.Type.SLACK: "plan",
            Action.Type.GITHUB: None,
            Action.Type.MSTEAMS: "plan",
        }

    @with_feature({"organizations:integrations-issue-basic": False})
    def test_flags_ticket_actions_without_feature(self) -> None:
        self.setup_integrations()

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert {action["type"]: action.get("disabledReason") for action in response.data} == {
            Action.Type.SLACK: None,
            Action.Type.GITHUB: "plan",
        }

    def test_integrations_with_services(self) -> None:
        self.setup_integrations_with_services()
        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert len(response.data) == 2
        assert response.data == [
            {
                "type": Action.Type.OPSGENIE,
                "handlerGroup": ActionHandler.Group.TICKET_CREATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {
                        "id": str(self.opsgenie_integration.id),
                        "name": self.opsgenie_integration.name,
                        "services": [
                            {
                                "id": str(self.og_team["id"]),
                                "name": self.og_team["team"],
                            },
                        ],
                    }
                ],
            },
            {
                "type": Action.Type.PAGERDUTY,
                "handlerGroup": ActionHandler.Group.TICKET_CREATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {
                        "id": str(self.pagerduty_integration.id),
                        "name": self.pagerduty_integration.name,
                        "services": [
                            {
                                "id": str(self.pagerduty_service_1["id"]),
                                "name": self.pagerduty_service_1["service_name"],
                            },
                            {
                                "id": str(self.pagerduty_service_2["id"]),
                                "name": self.pagerduty_service_2["service_name"],
                            },
                        ],
                    },
                ],
            },
        ]

    @patch("sentry.sentry_apps.components.SentryAppComponentPreparer.run")
    def test_sentry_apps(self, mock_sentry_app_component_preparer: MagicMock) -> None:
        self.setup_sentry_apps()

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )

        # should only return the sentry app with a component
        assert len(response.data) == 1
        assert response.data == [
            {
                "type": Action.Type.SENTRY_APP,
                "handlerGroup": ActionHandler.Group.OTHER.value,
                "configSchema": {},
                "dataSchema": {},
                "sentryApp": {
                    "id": str(self.sentry_app.id),
                    "name": self.sentry_app.name,
                    "installationId": str(self.sentry_app_installation.id),
                    "installationUuid": str(self.sentry_app_installation.uuid),
                    "status": SentryAppStatus.as_str(self.sentry_app.status),
                    "settings": self.sentry_app_settings_schema["settings"],
                    "title": self.sentry_app_settings_schema["title"],
                },
            },
        ]

    @patch(
        "sentry.workflow_engine.endpoints.organization_available_action_index.prepare_ui_component"
    )
    def test_sentry_apps_filters_failed_component_preparation(
        self, mock_prepare_ui_component: MagicMock
    ) -> None:
        """Test that sentry apps whose components fail to prepare are filtered out"""
        self.setup_sentry_apps()

        # make prepare_ui_component return None to simulate a broken app
        mock_prepare_ui_component.return_value = None

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )

        # verify prepare_ui_component was called
        assert mock_prepare_ui_component.called
        # should return no sentry apps since component preparation failed
        assert len(response.data) == 0

    def test_webhooks(self) -> None:
        self.setup_webhooks()

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert len(response.data) == 1
        assert response.data == [
            {
                "type": Action.Type.WEBHOOK,
                "handlerGroup": ActionHandler.Group.OTHER.value,
                "configSchema": {},
                "dataSchema": {},
                "services": [
                    {
                        "slug": self.webhook_sentry_app.slug,
                        "name": self.webhook_sentry_app.name,
                        "sentryAppId": str(self.webhook_sentry_app.id),
                    },
                ],
            }
        ]

    @patch("sentry.sentry_apps.components.SentryAppComponentPreparer.run")
    def test_actions_sorting(self, mock_sentry_app_component_preparer: MagicMock) -> None:
        self.setup_sentry_apps()
        self.setup_integrations()
        self.setup_integrations_with_services()
        self.setup_webhooks()
        self.setup_email()

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert len(response.data) == 7
        assert response.data == [
            # notification actions, sorted alphabetically with email first
            {
                "type": Action.Type.EMAIL,
                "handlerGroup": ActionHandler.Group.NOTIFICATION.value,
                "configSchema": {},
                "dataSchema": {},
            },
            {
                "type": Action.Type.SLACK,
                "handlerGroup": ActionHandler.Group.NOTIFICATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {"id": str(self.slack_integration.id), "name": self.slack_integration.name}
                ],
            },
            # other actions, non sentry app actions first then sentry apps sorted alphabetically by name
            # webhook action should include sentry apps without components
            {
                "type": Action.Type.WEBHOOK,
                "handlerGroup": ActionHandler.Group.OTHER.value,
                "configSchema": {},
                "dataSchema": {},
                "services": [
                    {
                        "slug": self.no_component_sentry_app.slug,
                        "name": self.no_component_sentry_app.name,
                        "sentryAppId": str(self.no_component_sentry_app.id),
                    },
                    {
                        "slug": self.webhook_sentry_app.slug,
                        "name": self.webhook_sentry_app.name,
                        "sentryAppId": str(self.webhook_sentry_app.id),
                    },
                ],
            },
            {
                "type": Action.Type.SENTRY_APP,
                "handlerGroup": ActionHandler.Group.OTHER.value,
                "configSchema": {},
                "dataSchema": {},
                "sentryApp": {
                    "id": str(self.sentry_app.id),
                    "name": self.sentry_app.name,
                    "installationId": str(self.sentry_app_installation.id),
                    "installationUuid": str(self.sentry_app_installation.uuid),
                    "status": SentryAppStatus.as_str(self.sentry_app.status),
                    "settings": self.sentry_app_settings_schema["settings"],
                    "title": self.sentry_app_settings_schema["title"],
                },
            },
            # ticket creation actions, sorted alphabetically
            {
                "type": Action.Type.GITHUB,
                "handlerGroup": ActionHandler.Group.TICKET_CREATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {"id": str(self.github_integration.id), "name": self.github_integration.name}
                ],
            },
            {
                "type": Action.Type.OPSGENIE,
                "handlerGroup": ActionHandler.Group.TICKET_CREATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {
                        "id": str(self.opsgenie_integration.id),
                        "name": self.opsgenie_integration.name,
                        "services": [
                            {
                                "id": str(self.og_team["id"]),
                                "name": self.og_team["team"],
                            },
                        ],
                    }
                ],
            },
            {
                "type": Action.Type.PAGERDUTY,
                "handlerGroup": ActionHandler.Group.TICKET_CREATION.value,
                "configSchema": {},
                "dataSchema": {},
                "integrations": [
                    {
                        "id": str(self.pagerduty_integration.id),
                        "name": self.pagerduty_integration.name,
                        "services": [
                            {
                                "id": str(self.pagerduty_service_1["id"]),
                                "name": self.pagerduty_service_1["service_name"],
                            },
                            {
                                "id": str(self.pagerduty_service_2["id"]),
                                "name": self.pagerduty_service_2["service_name"],
                            },
                        ],
                    }
                ],
            },
        ]

    def test_plugin_not_in_available_actions(self) -> None:
        @self.registry.register(Action.Type.PLUGIN)
        @dataclass(frozen=True)
        class PluginActionHandler(ActionHandler):
            group = ActionHandler.Group.OTHER
            config_schema = {}
            data_schema = {}

        response = self.get_success_response(
            self.organization.slug,
            status_code=200,
        )
        assert len(response.data) == 0
