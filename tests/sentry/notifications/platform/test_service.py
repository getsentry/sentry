from unittest import mock

import pytest
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

from sentry.integrations.types import EventLifecycleOutcome
from sentry.notifications.models.notificationthread import NotificationThread
from sentry.notifications.platform.email.provider import EmailNotificationProvider
from sentry.notifications.platform.provider import (
    SendFailure,
    SendFailureStatus,
    SendSuccessResult,
)
from sentry.notifications.platform.service import (
    KILLSWITCH_OPTION_KEY,
    NotificationKillswitchedError,
    NotificationRenderError,
    NotificationService,
    NotificationServiceError,
    deserialize_notification_data,
    notify_target_async,
    serialize_notification_data,
)
from sentry.notifications.platform.target import (
    GenericNotificationTarget,
    IntegrationNotificationTarget,
    serialize_target,
)
from sentry.notifications.platform.templates.data_export import DataExportFailure
from sentry.notifications.platform.threading import ThreadingOptions, ThreadKey
from sentry.notifications.platform.tracking import NotificationLink, NotificationTrackingContext
from sentry.notifications.platform.types import (
    NotificationCategory,
    NotificationProviderKey,
    NotificationSource,
    NotificationTargetResourceType,
)
from sentry.shared_integrations.exceptions import IntegrationConfigurationError, IntegrationError
from sentry.testutils.asserts import assert_count_of_metric
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.options import override_options
from sentry.testutils.notifications.platform import (
    MockNotification,
    MockNotificationTemplate,
    MockStrategy,
)


class NotificationServiceTest(TestCase):
    def setUp(self) -> None:
        self.target = GenericNotificationTarget(
            provider_key=NotificationProviderKey.EMAIL,
            resource_type=NotificationTargetResourceType.EMAIL,
            resource_id="test@example.com",
        )

        self.slack_integration = self.create_integration(
            organization=self.organization, provider="slack", external_id="ext-123"
        )
        self.integration_target = IntegrationNotificationTarget(
            provider_key=NotificationProviderKey.SLACK,
            resource_type=NotificationTargetResourceType.CHANNEL,
            resource_id="C1234567890",
            integration_id=self.slack_integration.id,
            organization_id=self.organization.id,
        )
        self.template = MockNotificationTemplate()

    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_new_thread_keeps_provider_data(self, mock_send: mock.MagicMock) -> None:
        mock_send.return_value = SendSuccessResult(
            provider_message_id="msg-1", thread_provider_data={"channel_id": "D1"}
        )
        thread_key = ThreadKey(key_type=NotificationSource.TEST, key_data={"id": 1})

        NotificationService(data=MockNotification(message="test")).notify_target(
            target=self.target, threading_options=ThreadingOptions(thread_key=thread_key)
        )

        thread = NotificationThread.objects.get(target_id=self.target.resource_id)
        assert thread.thread_identifier == "msg-1"
        assert thread.provider_data == {"channel_id": "D1"}

    def test_basic_notify(self) -> None:
        service = NotificationService(data=MockNotification(message="this is a test notification"))
        service.notify_sync(targets=[self.target])

    @mock.patch("sentry.notifications.platform.service.logger")
    def test_validation_on_notify(self, mock_logger: mock.MagicMock) -> None:
        service = NotificationService(data=MockNotification(message="this is a test notification"))
        with pytest.raises(
            NotificationServiceError,
            match="Must provide either a strategy or targets. Strategy is preferred.",
        ):
            service.notify_sync()

        strategy = MockStrategy(targets=[])
        with pytest.raises(
            NotificationServiceError,
            match="Cannot provide both strategy and targets, only one is permitted. Strategy is preferred.",
        ):
            service.notify_sync(strategy=strategy, targets=[self.target])

        service.notify_sync(strategy=strategy)
        mock_logger.warning.assert_called_once_with(
            "Strategy '%s' did not yield targets", strategy.__class__.__name__
        )

    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_notify_target_calls_provider_correctly(
        self, mock_send: mock.MagicMock, mock_record: mock.MagicMock
    ) -> None:
        service = NotificationService(data=MockNotification(message="test"))
        service.notify_target(target=self.target)

        mock_send.assert_called_once()

        # SLO assertions
        assert_count_of_metric(mock_record, EventLifecycleOutcome.STARTED, outcome_count=1)
        assert_count_of_metric(mock_record, EventLifecycleOutcome.SUCCESS, outcome_count=1)

    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_notify_sync_collects_errors(self, mock_send: mock.MagicMock) -> None:
        mock_send.return_value = SendFailure(
            status=SendFailureStatus.HALT,
            exception=IntegrationConfigurationError(message="Provider error"),
            error_code=400,
        )

        service = NotificationService(data=MockNotification(message="test"))
        errors = service.notify_sync(targets=[self.target])

        assert len(errors[NotificationProviderKey.EMAIL]) == 1
        assert errors[NotificationProviderKey.EMAIL][0].status == SendFailureStatus.HALT
        assert str(errors[NotificationProviderKey.EMAIL][0].exception) == "Provider error"

    def test_render_template_classmethod(self) -> None:
        data = MockNotification(message="test")
        template = MockNotificationTemplate()

        result, links = NotificationService.render_template(
            data=data, template=template, provider=EmailNotificationProvider
        )

        assert isinstance(result, EmailMultiAlternatives)
        assert links == set()

    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_basic_notify_target_async(self, mock_record: mock.MagicMock) -> None:
        service = NotificationService(data=MockNotification(message="this is a test notification"))
        with self.tasks():
            service.notify_async(targets=[self.target])

        # slo asserts
        assert_count_of_metric(mock_record, EventLifecycleOutcome.STARTED, 1)
        assert_count_of_metric(mock_record, EventLifecycleOutcome.SUCCESS, 1)

    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_notify_target_async_with_failure(
        self, mock_record: mock.MagicMock, mock_send: mock.MagicMock
    ) -> None:
        mock_send.return_value = SendFailure(
            status=SendFailureStatus.FAILURE,
            exception=IntegrationError(message="API request failed"),
            error_code=400,
        )
        service = NotificationService(data=MockNotification(message="this is a test notification"))
        with self.tasks():
            service.notify_async(targets=[self.target])

        # slo asserts
        assert_count_of_metric(mock_record, EventLifecycleOutcome.STARTED, 1)
        assert_count_of_metric(mock_record, EventLifecycleOutcome.FAILURE, 1)

    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @mock.patch("sentry.notifications.platform.slack.provider.SlackNotificationProvider.send")
    def test_basic_notify_integration_target_async(
        self, mock_slack_send: mock.MagicMock, mock_record: mock.MagicMock
    ) -> None:
        service = NotificationService(data=MockNotification(message="this is a test notification"))
        with self.tasks():
            service.notify_async(targets=[self.integration_target])

        # slo asserts
        assert_count_of_metric(mock_record, EventLifecycleOutcome.STARTED, 1)
        assert_count_of_metric(mock_record, EventLifecycleOutcome.SUCCESS, 1)

    @mock.patch("sentry.notifications.platform.slack.provider.SlackNotificationProvider.send")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_notify_integration_target_async_with_failure(
        self, mock_record: mock.MagicMock, mock_send: mock.MagicMock
    ) -> None:
        mock_send.return_value = SendFailure(
            status=SendFailureStatus.FAILURE,
            exception=IntegrationError(message="Slack API request failed"),
            error_code=400,
        )
        service = NotificationService(data=MockNotification(message="this is a test notification"))
        with self.tasks():
            service.notify_async(targets=[self.integration_target])

        # slo asserts
        assert_count_of_metric(mock_record, EventLifecycleOutcome.STARTED, 1)
        assert_count_of_metric(mock_record, EventLifecycleOutcome.FAILURE, 1)

    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    @mock.patch("sentry.notifications.platform.slack.provider.SlackNotificationProvider.send")
    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_notify_mixed_targets_async(
        self,
        mock_email_send: mock.MagicMock,
        mock_slack_send: mock.MagicMock,
        mock_record: mock.MagicMock,
    ) -> None:
        """Test sending notifications to both generic and integration targets"""
        service = NotificationService(data=MockNotification(message="this is a test notification"))
        with self.tasks():
            service.notify_async(targets=[self.target, self.integration_target])

        # slo asserts - should have 2 notifications sent
        assert_count_of_metric(mock_record, EventLifecycleOutcome.STARTED, 2)
        assert_count_of_metric(mock_record, EventLifecycleOutcome.SUCCESS, 2)

    @mock.patch.object(MockNotificationTemplate, "render")
    @mock.patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_render_error_records_failure_and_raises(
        self, mock_record: mock.MagicMock, mock_render: mock.MagicMock
    ) -> None:
        mock_render.side_effect = ValueError("missing occurrence")
        service = NotificationService(data=MockNotification(message="test"))

        with pytest.raises(NotificationRenderError) as exc_info:
            with self.tasks():
                service.notify_async(targets=[self.target])

        assert "missing occurrence" in str(exc_info.value.__cause__)
        assert_count_of_metric(mock_record, EventLifecycleOutcome.FAILURE, 1)

    @override_options({KILLSWITCH_OPTION_KEY: ["test"]})
    @mock.patch("sentry.notifications.platform.service.logger")
    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_notify_target_blocked_by_killswitch(
        self, mock_send: mock.MagicMock, mock_logger: mock.MagicMock
    ) -> None:
        service = NotificationService(data=MockNotification(message="test"))
        result = service.notify_target(target=self.target)

        mock_send.assert_not_called()
        assert isinstance(result, SendFailure)
        assert result.status == SendFailureStatus.HALT
        assert isinstance(result.exception, NotificationKillswitchedError)
        mock_logger.info.assert_called_with(
            "notifications.platform.killswitch.blocked",
            extra={"source": "test", "method": "notify_target"},
        )

    @override_options({KILLSWITCH_OPTION_KEY: ["test"]})
    @mock.patch("sentry.notifications.platform.service.logger")
    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_notify_sync_blocked_by_killswitch(
        self, mock_send: mock.MagicMock, mock_logger: mock.MagicMock
    ) -> None:
        service = NotificationService(data=MockNotification(message="test"))
        errors = service.notify_sync(targets=[self.target])

        mock_send.assert_not_called()
        assert len(errors[NotificationProviderKey.EMAIL]) == 1
        failure = errors[NotificationProviderKey.EMAIL][0]
        assert failure.status == SendFailureStatus.HALT
        assert isinstance(failure.exception, NotificationKillswitchedError)
        mock_logger.info.assert_called_with(
            "notifications.platform.killswitch.blocked",
            extra={"source": "test", "method": "notify_target"},
        )

    @override_options({KILLSWITCH_OPTION_KEY: ["test"]})
    @mock.patch("sentry.notifications.platform.service.logger")
    @mock.patch("sentry.notifications.platform.service.notify_target_async.delay")
    def test_notify_async_blocked_by_killswitch_does_not_enqueue(
        self, mock_delay: mock.MagicMock, mock_logger: mock.MagicMock
    ) -> None:
        service = NotificationService(data=MockNotification(message="test"))
        service.notify_async(targets=[self.target])

        mock_delay.assert_not_called()
        mock_logger.info.assert_called_with(
            "notifications.platform.killswitch.blocked",
            extra={"source": "test", "method": "notify_async"},
        )

    @mock.patch("sentry.notifications.platform.service.logger")
    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_notify_target_async_task_blocked_by_killswitch(
        self, mock_send: mock.MagicMock, mock_logger: mock.MagicMock
    ) -> None:
        """
        Even when the killswitch is added after the task is enqueued, the task
        itself must short-circuit before sending.
        """
        service = NotificationService(data=MockNotification(message="test"))
        with override_options({KILLSWITCH_OPTION_KEY: ["test"]}):
            with self.tasks():
                # Enqueue the task directly to simulate a task that was
                # scheduled before the killswitch was activated.
                notify_target_async.delay(
                    data=serialize_notification_data(service.data),
                    nested_target=serialize_target(self.target),
                )

        mock_send.assert_not_called()
        mock_logger.info.assert_called_with(
            "notifications.platform.killswitch.blocked",
            extra={"source": "test", "method": "notify_target_async"},
        )

    @override_options({KILLSWITCH_OPTION_KEY: ["data-export-success"]})
    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_killswitch_only_blocks_listed_sources(self, mock_send: mock.MagicMock) -> None:
        service = NotificationService(data=MockNotification(message="test"))
        service.notify_sync(targets=[self.target])

        mock_send.assert_called_once()


@mock.patch("sentry.notifications.platform.service.record_sent")
class NotificationServiceRecordSentTest(TestCase):
    def setUp(self) -> None:
        self.target = GenericNotificationTarget(
            provider_key=NotificationProviderKey.EMAIL,
            resource_type=NotificationTargetResourceType.EMAIL,
            resource_id="test@example.com",
        )
        self.data = MockNotification(message="test", organization_id=self.organization.id)

    def expected_context(self) -> NotificationTrackingContext:
        return NotificationTrackingContext(
            source=NotificationSource.TEST,
            provider=NotificationProviderKey.EMAIL,
            category=NotificationCategory.DEBUG,
            notification_uuid=self.data.notification_uuid,
            organization_id=self.organization.id,
        )

    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_records_successful_send(
        self, mock_send: mock.MagicMock, mock_record_sent: mock.MagicMock
    ) -> None:
        mock_send.return_value = SendSuccessResult()

        NotificationService(data=self.data).notify_target(target=self.target)

        mock_record_sent.assert_called_once_with(self.expected_context(), links=set())

    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_records_successful_async_send(
        self, mock_send: mock.MagicMock, mock_record_sent: mock.MagicMock
    ) -> None:
        mock_send.return_value = SendSuccessResult()

        with self.tasks():
            NotificationService(data=self.data).notify_async(targets=[self.target])

        mock_record_sent.assert_called_once_with(self.expected_context(), links=set())

    @override_options({"system.url-prefix": "https://sentry.io"})
    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_tracked_send_decorates_and_records_links(
        self, mock_send: mock.MagicMock, mock_record_sent: mock.MagicMock
    ) -> None:
        mock_send.return_value = SendSuccessResult()

        NotificationService(data=self.data).notify_target(target=self.target)

        email = mock_send.call_args.kwargs["renderable"]
        assert (
            "https://sentry.io/issue/1?referrer=test-email&amp;notification_uuid="
            f"{self.data.notification_uuid}"
        ) in email.alternatives[0][0]
        mock_record_sent.assert_called_once_with(
            self.expected_context(), links={NotificationLink.OTHER}
        )

    @mock.patch(
        "sentry.notifications.platform.email.provider.EmailNotificationProvider.track_actions",
        return_value={"tracked_action"},
    )
    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_records_tracked_actions(
        self,
        mock_send: mock.MagicMock,
        mock_track_actions: mock.MagicMock,
        mock_record_sent: mock.MagicMock,
    ) -> None:
        mock_send.return_value = SendSuccessResult()

        NotificationService(data=self.data).notify_target(target=self.target)
        with self.tasks():
            NotificationService(data=self.data).notify_async(targets=[self.target])

        assert mock_track_actions.call_count == 2
        for track_call in mock_track_actions.call_args_list:
            assert track_call.kwargs["context"] == self.expected_context()
        assert mock_record_sent.call_args_list == [
            mock.call(self.expected_context(), links={"tracked_action"}),
            mock.call(self.expected_context(), links={"tracked_action"}),
        ]

    @mock.patch("sentry.notifications.platform.email.provider.EmailNotificationProvider.send")
    def test_does_not_record_failed_send(
        self, mock_send: mock.MagicMock, mock_record_sent: mock.MagicMock
    ) -> None:
        mock_send.return_value = SendFailure(
            status=SendFailureStatus.FAILURE, exception=IntegrationError(message="failed")
        )

        NotificationService(data=self.data).notify_target(target=self.target)

        mock_record_sent.assert_not_called()


class NotificationDataSerializationTest(TestCase):
    def test_deserialize_raises_error_without_source(self) -> None:
        serialized = {
            "data": {
                "message": "test",
            },
        }

        with pytest.raises(NotificationServiceError, match="Source is required"):
            deserialize_notification_data(serialized)

    def test_roundtrip_serialization(self) -> None:
        original_notification = MockNotification(message="roundtrip test")

        serialized = serialize_notification_data(original_notification)
        reconstructed = deserialize_notification_data(serialized)

        assert isinstance(reconstructed, MockNotification)
        assert reconstructed.source == original_notification.source
        assert reconstructed.message == original_notification.message
        assert reconstructed.notification_uuid == original_notification.notification_uuid

    def test_notification_uuid_is_unique_per_notification(self) -> None:
        first = MockNotification(message="test")
        second = MockNotification(message="test")

        assert first.notification_uuid
        assert first.notification_uuid != second.notification_uuid

    def test_roundtrip_with_complex_data_types(self) -> None:
        now = timezone.now()
        data = DataExportFailure(
            organization_id=1,
            error_message="Export failed",
            error_payload={"export_type": "Issues", "project": [123]},
            creation_date=now,
        )
        serialized = serialize_notification_data(data)
        reconstructed = deserialize_notification_data(serialized)

        assert reconstructed.source == "data-export-failure"
        assert isinstance(reconstructed, DataExportFailure)
        assert reconstructed.error_message == "Export failed"
        assert reconstructed.error_payload == {"export_type": "Issues", "project": [123]}
        assert reconstructed.creation_date == now
