from rest_framework import status

from sentry.integrations.types import ExternalProviderEnum
from sentry.notifications.models.notificationsettingprovider import NotificationSettingProvider
from sentry.notifications.types import (
    NotificationScopeEnum,
    NotificationSettingEnum,
    NotificationSettingsOptionEnum,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test


class UserNotificationSettingsProvidersBaseTest(APITestCase):
    endpoint = "sentry-api-0-user-notification-providers"


@control_silo_test
class UserNotificationSettingsProvidersGetTest(UserNotificationSettingsProvidersBaseTest):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_simple(self) -> None:
        other_user = self.create_user()
        NotificationSettingProvider.objects.create(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.ISSUE_ALERTS.value,
            provider=ExternalProviderEnum.SLACK.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )
        NotificationSettingProvider.objects.create(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.ISSUE_ALERTS.value,
            provider=ExternalProviderEnum.EMAIL.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )
        NotificationSettingProvider.objects.create(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.WORKFLOW.value,
            provider=ExternalProviderEnum.EMAIL.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )
        NotificationSettingProvider.objects.create(
            user_id=other_user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.ISSUE_ALERTS.value,
            provider=ExternalProviderEnum.SLACK.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )

        response = self.get_success_response("me", type="alerts").data
        assert len(response) == 2
        slack_item = next(item for item in response if item["provider"] == "slack")
        email_item = next(item for item in response if item["provider"] == "email")

        assert slack_item["scopeType"] == "organization"
        assert slack_item["scopeIdentifier"] == str(self.organization.id)
        assert slack_item["user_id"] == str(self.user.id)
        assert slack_item["team_id"] is None
        assert slack_item["value"] == "always"
        assert slack_item["type"] == "alerts"
        assert slack_item["provider"] == "slack"

        assert email_item["provider"] == "email"

        response = self.get_success_response("me").data
        assert len(response) == 3

        # check for all the provider options
        alert_slack_item = next(
            item for item in response if item["provider"] == "slack" and item["type"] == "alerts"
        )
        assert alert_slack_item["value"] == "always"

        workflow_email_item = next(
            item for item in response if item["provider"] == "email" and item["type"] == "workflow"
        )
        assert workflow_email_item["value"] == "always"

        alert_slack_item = next(
            item for item in response if item["provider"] == "email" and item["type"] == "alerts"
        )
        assert alert_slack_item["value"] == "always"

    def test_invalid_type(self) -> None:
        response = self.get_error_response(
            "me",
            type="invalid",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        assert response.data["type"] == ["Invalid type"]


@control_silo_test
class UserNotificationSettingsProvidersPutTest(UserNotificationSettingsProvidersBaseTest):
    method = "PUT"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_simple(self) -> None:
        response = self.get_success_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=self.organization.id,
            type="alerts",
            status_code=status.HTTP_201_CREATED,
            value="always",
            providers=["slack"],
        )
        assert NotificationSettingProvider.objects.filter(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.ISSUE_ALERTS.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
            provider=ExternalProviderEnum.SLACK.value,
        ).exists()
        assert len(response.data) == 4

    def test_invalid_scope_type(self) -> None:
        response = self.get_error_response(
            "me",
            user_id=self.user.id,
            scope_type="project",
            scope_identifier=self.project.id,
            type="alerts",
            status_code=status.HTTP_400_BAD_REQUEST,
            providers=["slack"],
        )
        assert response.data["scopeType"] == ["Invalid scope type"]

    def test_invalid_provider(self) -> None:
        response = self.get_error_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=self.organization.id,
            type="alerts",
            status_code=status.HTTP_400_BAD_REQUEST,
            providers=["github"],
        )
        assert response.data["providers"] == ["Invalid provider"]

    def test_inbox_user_scope(self) -> None:
        self.get_success_response(
            "me",
            user_id=self.user.id,
            scope_type="user",
            scope_identifier=self.user.id,
            type=NotificationSettingEnum.INBOX.value,
            status_code=status.HTTP_201_CREATED,
            providers=["email"],
        )
        values = dict(
            NotificationSettingProvider.objects.filter(
                user_id=self.user.id,
                scope_type=NotificationScopeEnum.USER.value,
                scope_identifier=self.user.id,
                type=NotificationSettingEnum.INBOX.value,
            ).values_list("provider", "value")
        )
        assert (
            values[ExternalProviderEnum.EMAIL.value] == NotificationSettingsOptionEnum.ALWAYS.value
        )
        assert (
            values[ExternalProviderEnum.SLACK.value] == NotificationSettingsOptionEnum.NEVER.value
        )

    def _save_inbox_providers(self, **data: list[str]) -> None:
        self.get_success_response(
            "me",
            scope_type="user",
            scope_identifier=self.user.id,
            type=NotificationSettingEnum.INBOX.value,
            status_code=status.HTTP_201_CREATED,
            **data,
        )

    def test_client_that_does_not_know_push_leaves_it_unchanged(self) -> None:
        self._save_inbox_providers(providers=["email"])
        assert "push" not in self._inbox_providers()

        self._save_inbox_providers(providers=["push"])
        assert self._inbox_providers()["push"] == "always"
        self._save_inbox_providers(providers=["email"])
        assert self._inbox_providers()["push"] == "always"

        self._save_inbox_providers(providers=["email"], disabledProviders=["push"])
        assert self._inbox_providers()["push"] == "never"
        self._save_inbox_providers(providers=["email", "slack"])
        assert self._inbox_providers() == {
            "email": "always",
            "slack": "always",
            "slack_staging": "never",
            "msteams": "never",
            "push": "never",
        }

    def test_workflow_save_leaves_inbox_push_alone(self) -> None:
        self._save_inbox_providers(providers=[], disabledProviders=["push"])

        self._save_workflow_providers(["email"])

        assert self._inbox_providers()["email"] == "always"
        assert self._inbox_providers()["push"] == "never"

    def test_push_is_only_for_inbox(self) -> None:
        for setting in NotificationSettingEnum:
            if setting == NotificationSettingEnum.INBOX:
                continue
            for data in ({"providers": ["push"]}, {"providers": [], "disabledProviders": ["push"]}):
                self.get_error_response(
                    "me",
                    scope_type="user",
                    scope_identifier=self.user.id,
                    type=setting.value,
                    status_code=status.HTTP_400_BAD_REQUEST,
                    **data,
                )
        assert not NotificationSettingProvider.objects.exists()

    def test_invalid_disabled_providers(self) -> None:
        for disabled_providers in (["email"], ["github"]):
            self.get_error_response(
                "me",
                scope_type="user",
                scope_identifier=self.user.id,
                type=NotificationSettingEnum.INBOX.value,
                status_code=status.HTTP_400_BAD_REQUEST,
                providers=["email"],
                disabledProviders=disabled_providers,
            )

    def _inbox_providers(self) -> dict[str, str]:
        return dict(
            NotificationSettingProvider.objects.filter(
                user_id=self.user.id, type=NotificationSettingEnum.INBOX.value
            ).values_list("provider", "value")
        )

    def _save_workflow_providers(self, providers: list[str]) -> None:
        self.get_success_response(
            "me",
            user_id=self.user.id,
            scope_type="user",
            scope_identifier=self.user.id,
            type=NotificationSettingEnum.WORKFLOW.value,
            status_code=status.HTTP_201_CREATED,
            providers=providers,
        )

    def test_workflow_save_copies_to_inbox(self) -> None:
        self.create_organization(owner=self.user)
        self._save_workflow_providers(["email"])
        assert self._inbox_providers() == {
            "email": "always",
            "slack": "never",
            "slack_staging": "never",
            "msteams": "never",
        }

        self._save_workflow_providers(["slack"])
        assert self._inbox_providers()["email"] == "never"
        assert self._inbox_providers()["slack"] == "always"

    def test_workflow_save_leaves_inbox_alone_once_inbox_is_visible(self) -> None:
        self.create_organization(owner=self.user)
        NotificationSettingProvider.objects.create(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.USER.value,
            scope_identifier=self.user.id,
            type=NotificationSettingEnum.INBOX.value,
            provider=ExternalProviderEnum.EMAIL.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )
        with self.feature("organizations:universal-inbox"):
            self._save_workflow_providers(["slack"])
        assert self._inbox_providers() == {"email": "always"}

    def test_org_workflow_save_leaves_inbox_alone(self) -> None:
        self.get_success_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.WORKFLOW.value,
            status_code=status.HTTP_201_CREATED,
            providers=["email"],
        )
        assert self._inbox_providers() == {}

    def test_inbox_rejects_non_user_scope(self) -> None:
        response = self.get_error_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.INBOX.value,
            status_code=status.HTTP_400_BAD_REQUEST,
            providers=["email"],
        )
        assert response.data["nonFieldErrors"] == ["Inbox settings only allow user scope"]
        assert not NotificationSettingProvider.objects.filter(user_id=self.user.id).exists()
