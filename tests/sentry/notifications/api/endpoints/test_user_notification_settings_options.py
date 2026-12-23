from rest_framework import status

from sentry.notifications.models.notificationsettingoption import NotificationSettingOption
from sentry.notifications.types import (
    NotificationScopeEnum,
    NotificationSettingEnum,
    NotificationSettingsOptionEnum,
)
from sentry.testutils.cases import APITestCase
from sentry.testutils.silo import control_silo_test


class UserNotificationSettingsOptionsBaseTest(APITestCase):
    endpoint = "sentry-api-0-user-notification-options"


@control_silo_test
class UserNotificationSettingsOptionsGetTest(UserNotificationSettingsOptionsBaseTest):
    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    def test_simple(self) -> None:
        other_user = self.create_user()
        NotificationSettingOption.objects.create(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.ISSUE_ALERTS.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )
        NotificationSettingOption.objects.create(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.WORKFLOW.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )
        NotificationSettingOption.objects.create(
            user_id=other_user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.ISSUE_ALERTS.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )

        response = self.get_success_response("me", type="alerts").data
        assert len(response) == 1
        assert response[0]["scopeType"] == "organization"
        assert response[0]["scopeIdentifier"] == str(self.organization.id)
        assert response[0]["user_id"] == str(self.user.id)
        assert response[0]["team_id"] is None
        assert response[0]["value"] == "always"
        assert response[0]["type"] == "alerts"

        response = self.get_success_response("me").data
        assert len(response) == 2

    def test_invalid_type(self) -> None:
        response = self.get_error_response(
            "me",
            type="invalid",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
        assert response.data["type"] == ["Invalid type"]


@control_silo_test
class UserNotificationSettingsOptionsPutTest(UserNotificationSettingsOptionsBaseTest):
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
        )
        row = NotificationSettingOption.objects.get(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.ISSUE_ALERTS.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )
        assert response.data["id"] == str(row.id)

    def test_user_scope(self) -> None:
        notification_settings = [
            NotificationSettingEnum.QUOTA,
            NotificationSettingEnum.QUOTA_WARNINGS,
            NotificationSettingEnum.QUOTA_THRESHOLDS,
            NotificationSettingEnum.QUOTA_ERRORS,
            NotificationSettingEnum.QUOTA_TRANSACTIONS,
            NotificationSettingEnum.QUOTA_ATTACHMENTS,
            NotificationSettingEnum.QUOTA_REPLAYS,
            NotificationSettingEnum.QUOTA_MONITOR_SEATS,
            NotificationSettingEnum.QUOTA_SPANS,
            NotificationSettingEnum.QUOTA_LOG_BYTES,
            NotificationSettingEnum.QUOTA_TRACE_METRIC_BYTES,
            NotificationSettingEnum.QUOTA_SEER_USERS,
            NotificationSettingEnum.QUOTA_SIZE_ANALYSIS,
            NotificationSettingEnum.INBOX,
            NotificationSettingEnum.INBOX_ASSIGNMENTS,
            NotificationSettingEnum.INBOX_TEAM_ASSIGNMENTS,
            NotificationSettingEnum.INBOX_MENTIONS,
            NotificationSettingEnum.INBOX_PULL_REQUESTS_READY,
            NotificationSettingEnum.INBOX_INVESTIGATIONS,
        ]

        # turn on notification settings
        for setting in notification_settings:
            response = self.get_success_response(
                "me",
                user_id=self.user.id,
                scope_type="user",
                scope_identifier=self.user.id,
                type=setting.value,
                status_code=status.HTTP_201_CREATED,
                value="always",
            )
            record = NotificationSettingOption.objects.filter(
                user_id=self.user.id,
                scope_type=NotificationScopeEnum.USER.value,
                scope_identifier=self.user.id,
                type=setting.value,
                value=NotificationSettingsOptionEnum.ALWAYS.value,
            ).get()
            assert response.data == {
                "id": str(record.id),
                "scopeType": "user",
                "scopeIdentifier": str(self.user.id),
                "type": setting.value,
                "value": "always",
                "user_id": str(self.user.id),
                "team_id": None,
            }

        # turn off notification settings
        for setting in notification_settings:
            response = self.get_success_response(
                "me",
                user_id=self.user.id,
                scope_type="user",
                scope_identifier=self.user.id,
                type=setting.value,
                status_code=status.HTTP_201_CREATED,
                value="never",
            )
            record = NotificationSettingOption.objects.filter(
                user_id=self.user.id,
                scope_type=NotificationScopeEnum.USER.value,
                scope_identifier=self.user.id,
                type=setting.value,
                value=NotificationSettingsOptionEnum.NEVER.value,
            ).get()
            assert response.data == {
                "id": str(record.id),
                "scopeType": "user",
                "scopeIdentifier": str(self.user.id),
                "type": setting.value,
                "value": "never",
                "user_id": str(self.user.id),
                "team_id": None,
            }

    def _inbox_assignments(self) -> str | None:
        return (
            NotificationSettingOption.objects.filter(
                user_id=self.user.id, type=NotificationSettingEnum.INBOX_ASSIGNMENTS.value
            )
            .values_list("value", flat=True)
            .first()
        )

    def _save_workflow(self, value: str) -> None:
        self.get_success_response(
            "me",
            user_id=self.user.id,
            scope_type="user",
            scope_identifier=self.user.id,
            type=NotificationSettingEnum.WORKFLOW.value,
            status_code=status.HTTP_201_CREATED,
            value=value,
        )

    def test_workflow_save_copies_to_inbox_assignments(self) -> None:
        self.create_organization(owner=self.user)
        self._save_workflow("never")
        assert self._inbox_assignments() == "never"

        self._save_workflow("always")
        assert self._inbox_assignments() is None

    def test_workflow_save_leaves_inbox_alone_once_inbox_is_visible(self) -> None:
        self.create_organization(owner=self.user)
        with self.feature("organizations:universal-inbox"):
            self._save_workflow("never")
        assert self._inbox_assignments() is None

    def test_invalid_scope_type(self) -> None:
        response = self.get_error_response(
            "me",
            user_id=self.user.id,
            scope_type="invalid",
            scope_identifier=self.organization.id,
            type="alerts",
            status_code=status.HTTP_400_BAD_REQUEST,
            value="always",
        )
        assert response.data["scopeType"] == ["Invalid scope type"]

    def test_string_scope_identifier(self) -> None:
        # The settings UI sends scope identifiers as strings
        response = self.get_success_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=str(self.organization.id),
            type="alerts",
            status_code=status.HTTP_201_CREATED,
            value="always",
        )
        row = NotificationSettingOption.objects.get(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.ISSUE_ALERTS.value,
        )
        assert response.data["id"] == str(row.id)
        assert response.data["scopeIdentifier"] == str(self.organization.id)

    def test_invalid_value(self) -> None:
        response = self.get_error_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=self.organization.id,
            type="alerts",
            status_code=status.HTTP_400_BAD_REQUEST,
            value="hello",
        )
        assert response.data["value"] == ["Invalid value"]

    def test_invalid_value_for_option(self) -> None:
        response = self.get_error_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=self.organization.id,
            type="alerts",
            status_code=status.HTTP_400_BAD_REQUEST,
            value=NotificationSettingsOptionEnum.SUBSCRIBE_ONLY.value,
        )
        assert response.data["nonFieldErrors"] == ["Invalid type for value"]

    def test_inbox_rejects_non_user_scope(self) -> None:
        response = self.get_error_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.INBOX_MENTIONS.value,
            status_code=status.HTTP_400_BAD_REQUEST,
            value="never",
        )
        assert response.data["nonFieldErrors"] == ["Inbox settings only allow user scope"]
        assert not NotificationSettingOption.objects.filter(user_id=self.user.id).exists()

    def test_inbox_invalid_value(self) -> None:
        response = self.get_error_response(
            "me",
            user_id=self.user.id,
            scope_type="user",
            scope_identifier=self.user.id,
            type=NotificationSettingEnum.INBOX_ASSIGNMENTS.value,
            status_code=status.HTTP_400_BAD_REQUEST,
            value=NotificationSettingsOptionEnum.SUBSCRIBE_ONLY.value,
        )
        assert response.data["nonFieldErrors"] == ["Invalid type for value"]

    def test_reports(self) -> None:
        response = self.get_success_response(
            "me",
            user_id=self.user.id,
            scope_type="organization",
            scope_identifier=self.organization.id,
            type="reports",
            status_code=status.HTTP_201_CREATED,
            value="always",
        )
        row = NotificationSettingOption.objects.get(
            user_id=self.user.id,
            scope_type=NotificationScopeEnum.ORGANIZATION.value,
            scope_identifier=self.organization.id,
            type=NotificationSettingEnum.REPORTS.value,
            value=NotificationSettingsOptionEnum.ALWAYS.value,
        )
        assert response.data["id"] == str(row.id)
