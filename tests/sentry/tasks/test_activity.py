from unittest import mock

from sentry.models.activity import Activity
from sentry.notifications.platform.target import GenericNotificationTarget
from sentry.notifications.platform.types import (
    NotificationProviderKey,
    NotificationSource,
    NotificationTargetResourceType,
)
from sentry.tasks.activity import send_activity_notifications
from sentry.testutils.cases import TestCase
from sentry.types.activity import ActivityType

NOTIFY_TARGET = "sentry.notifications.platform.service.NotificationService.notify_target"
HAS_ACCESS = "sentry.notifications.platform.service.NotificationService.has_access"


class ActivityNotificationsTest(TestCase):
    @mock.patch("sentry.tasks.activity.send_activity_notifications")
    def test_simple(self, mock_func: mock.MagicMock) -> None:
        group = self.create_group()
        Activity.objects.create_group_activity(
            group, ActivityType.ASSIGNED, user=self.user, data={"assignee": None}
        )
        assert mock_func.delay.call_count == 1


class SendActivityNotificationsTest(TestCase):
    @mock.patch(HAS_ACCESS)
    @mock.patch(NOTIFY_TARGET)
    def test_sends_generally_available_activity_without_rollout(
        self, mock_notify_target: mock.MagicMock, mock_has_access: mock.MagicMock
    ) -> None:
        subscriber = self.create_user()
        self.create_member(organization=self.organization, user=subscriber, teams=[self.team])
        self.create_group_subscription(user_id=subscriber.id, is_active=True)
        activity = self.create_group_activity(
            type=ActivityType.NOTE.value, user_id=self.user.id, data={"text": "hi"}
        )

        send_activity_notifications(activity.id)

        mock_has_access.assert_not_called()
        (target,) = [call.kwargs["target"] for call in mock_notify_target.call_args_list]
        assert target.provider_key == NotificationProviderKey.EMAIL
        assert target.specific_data == {"user_id": subscriber.id}

    @mock.patch(HAS_ACCESS, return_value=False)
    @mock.patch(NOTIFY_TARGET)
    def test_skips_rolling_out_activity_without_access(
        self, mock_notify_target: mock.MagicMock, mock_has_access: mock.MagicMock
    ) -> None:
        activity = self.create_group_activity(type=ActivityType.SEER_RCA_STARTED.value, data={})

        send_activity_notifications(activity.id)

        mock_has_access.assert_called_once_with(
            organization=self.organization, source=NotificationSource.ACTIVITY_SEER_RCA_STARTED
        )
        mock_notify_target.assert_not_called()

    @mock.patch(HAS_ACCESS)
    @mock.patch(NOTIFY_TARGET)
    @mock.patch(
        "sentry.notifications.platform.strategies.deploy_release.DeployReleaseStrategy.get_targets"
    )
    def test_sends_deploy_without_rollout(
        self,
        mock_get_targets: mock.MagicMock,
        mock_notify_target: mock.MagicMock,
        mock_has_access: mock.MagicMock,
    ) -> None:
        target = GenericNotificationTarget(
            provider_key=NotificationProviderKey.EMAIL,
            resource_type=NotificationTargetResourceType.EMAIL,
            resource_id="user@example.com",
        )
        mock_get_targets.return_value = [target]
        release = self.create_release(project=self.project)
        # The deploy is missing, so it sends with the default environment.
        activity = Activity.objects.create(
            project=self.project,
            type=ActivityType.DEPLOY.value,
            data={"version": release.version, "deploy_id": 0},
        )

        send_activity_notifications(activity.id)

        mock_has_access.assert_not_called()
        mock_notify_target.assert_called_once_with(target=target)

    @mock.patch(NOTIFY_TARGET)
    def test_skips_deploy_without_release(self, mock_notify_target: mock.MagicMock) -> None:
        activity = Activity.objects.create(
            project=self.project,
            type=ActivityType.DEPLOY.value,
            data={"version": "missing", "deploy_id": 0},
        )

        send_activity_notifications(activity.id)

        mock_notify_target.assert_not_called()
