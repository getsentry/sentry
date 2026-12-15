import sys
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core import mail
from django.utils.functional import SimpleLazyObject

from sentry.notifications.class_manager import NotificationClassNotSetException, manager, register
from sentry.notifications.notifications import organization_request
from sentry.notifications.utils.tasks import (
    _send_notification,
    _serialize_value,
    async_send_notification,
    serialize_lazy_object_user,
    serialize_model,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.notifications import AnotherDummyNotification, DummyNotification
from sentry.users.services.user.serial import serialize_generic_user


class NotificationTaskTests(TestCase):
    def tearDown(self) -> None:
        manager.classes.pop("AnotherDummyNotification", None)

    @patch(
        "sentry.testutils.helpers.notifications.AnotherDummyNotification",
    )
    def test_end_to_end(self, notification: MagicMock) -> None:
        notification.__name__ = "AnotherDummyNotification"
        register()(notification)
        with self.tasks():
            async_send_notification(AnotherDummyNotification, self.organization, "some_value")

        assert notification.call_args.args == (self.organization, "some_value")
        notification.return_value.send.assert_called_once_with()

    @patch("sentry.notifications.utils.tasks._send_notification.delay")
    def test_call_task(self, mock_delay: MagicMock) -> None:
        register()(AnotherDummyNotification)
        async_send_notification(AnotherDummyNotification, self.organization, "some_value")
        mock_delay.assert_called_with(
            "AnotherDummyNotification",
            [
                {
                    "type": "model",
                    "app_label": "sentry",
                    "model_name": "organization",
                    "pk": self.organization.pk,
                    "key": None,
                },
                {"type": "other", "value": "some_value", "key": None},
            ],
        )

    @patch("sentry.notifications.utils.tasks._send_notification.delay")
    def test_call_task_with_kwargs(self, mock_delay: MagicMock) -> None:
        register()(AnotherDummyNotification)
        async_send_notification(
            AnotherDummyNotification, "some_value", organization=self.organization, foo="bar"
        )
        mock_delay.assert_called_with(
            "AnotherDummyNotification",
            [
                {"type": "other", "value": "some_value", "key": None},
                {
                    "type": "model",
                    "app_label": "sentry",
                    "model_name": "organization",
                    "pk": self.organization.pk,
                    "key": "organization",
                },
                {"type": "other", "value": "bar", "key": "foo"},
            ],
        )

    @patch("sentry.notifications.utils.tasks._send_notification.delay")
    def test_call_task_with_anonymous_user(self, mock_delay: MagicMock) -> None:
        register()(AnotherDummyNotification)
        async_send_notification(
            AnotherDummyNotification, "some_value", user=AnonymousUser(), key="value"
        )
        mock_delay.assert_called_with(
            "AnotherDummyNotification",
            [
                {"type": "other", "value": "some_value", "key": None},
                {
                    "type": "anonymoususer",
                    "data": {},
                    "key": "user",
                },
                {"type": "other", "value": "value", "key": "key"},
            ],
        )

    @patch("sentry.notifications.utils.tasks._send_notification.delay")
    def test_call_task_with_lazy_object_user(self, mock_delay: MagicMock) -> None:
        register()(AnotherDummyNotification)

        lazyuser = SimpleLazyObject(lambda: serialize_generic_user(self.user))
        async_send_notification(AnotherDummyNotification, user=lazyuser)
        rpc_user = serialize_generic_user(self.user)
        assert rpc_user
        expected_data = rpc_user.dict()
        expected_data["emails"] = list(expected_data["emails"])
        expected_data["useremails"] = list(expected_data["useremails"])
        expected_data["permissions"] = list(expected_data["permissions"])
        expected_data["last_active"] = expected_data["last_active"].isoformat()

        mock_delay.assert_called_with(
            "AnotherDummyNotification",
            [
                {
                    "type": "lazyobjectrpcuser",
                    "data": expected_data,
                    "key": "user",
                },
            ],
        )

    @patch(
        "sentry.testutils.helpers.notifications.AnotherDummyNotification",
    )
    def test_send_notification(self, notification: MagicMock) -> None:
        notification.__name__ = "AnotherDummyNotification"
        register()(notification)

        _send_notification(
            "AnotherDummyNotification",
            [
                {"type": "other", "value": "some_value", "key": None},
                {
                    "type": "model",
                    "app_label": "sentry",
                    "model_name": "organization",
                    "pk": self.organization.pk,
                    "key": "organization",
                },
                {"type": "other", "value": "bar", "key": "foo"},
            ],
        )
        assert notification.call_args.args == ("some_value",)
        assert list(notification.call_args.kwargs.keys()) == ["organization", "foo"]
        notification.return_value.send.assert_called_once_with()

    def test_send_notification_before_its_module_is_imported(self) -> None:
        owner = self.create_user("owner@example.com")
        organization = self.create_organization(owner=owner)
        requester = self.create_user()
        self.create_member(user=requester, organization=organization)

        # A taskworker may not have imported a request email's module yet, so its class isn't
        # registered. Forget both, as that taskworker would; the context puts them back after.
        package = "sentry.notifications.notifications.organization_request"
        with pytest.MonkeyPatch.context() as mp, self.tasks():
            mp.delitem(manager.classes, "IntegrationRequestNotification")
            mp.delitem(sys.modules, package)
            mp.delitem(sys.modules, f"{package}.integration_request")
            # Importing the package again replaces it in its parent package too.
            mp.setattr(package, organization_request)

            _send_notification(
                "IntegrationRequestNotification",
                [
                    serialize_model(organization),
                    # The endpoint's requester is the request's lazy RPC user.
                    serialize_lazy_object_user(
                        SimpleLazyObject(lambda: serialize_generic_user(requester))
                    ),
                    {"type": "other", "value": "first_party", "key": None},
                    {"type": "other", "value": "slack", "key": None},
                    {"type": "other", "value": "Slack", "key": None},
                ],
            )

        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == ["owner@example.com"]

    def test_invalid_notification(self) -> None:
        with pytest.raises(NotificationClassNotSetException):
            async_send_notification(DummyNotification, self.organization, "some_value")


class SerializeValueTests(TestCase):
    def test_serialize_datetime(self) -> None:
        dt = datetime(2024, 1, 15, 12, 30, 45, tzinfo=timezone.utc)
        assert _serialize_value(dt) == "2024-01-15T12:30:45+00:00"

    def test_serialize_nested_datetime_in_dict(self) -> None:
        dt = datetime(2024, 1, 15, 12, 30, 45, tzinfo=timezone.utc)
        data = {"created_at": dt, "name": "test"}
        result = _serialize_value(data)
        assert result == {"created_at": "2024-01-15T12:30:45+00:00", "name": "test"}

    def test_serialize_nested_datetime_in_list(self) -> None:
        dt = datetime(2024, 1, 15, 12, 30, 45, tzinfo=timezone.utc)
        data = [{"created_at": dt}, {"updated_at": dt}]
        result = _serialize_value(data)
        assert result == [
            {"created_at": "2024-01-15T12:30:45+00:00"},
            {"updated_at": "2024-01-15T12:30:45+00:00"},
        ]

    def test_serialize_deeply_nested_datetime(self) -> None:
        dt = datetime(2024, 1, 15, 12, 30, 45, tzinfo=timezone.utc)
        data = {"user": {"authenticators": [{"created_at": dt, "type": 1}]}}
        result = _serialize_value(data)
        assert result == {
            "user": {"authenticators": [{"created_at": "2024-01-15T12:30:45+00:00", "type": 1}]}
        }

    def test_serialize_frozenset(self) -> None:
        data = frozenset(["a", "b", "c"])
        result = _serialize_value(data)
        assert sorted(result) == ["a", "b", "c"]

    def test_serialize_primitive_passthrough(self) -> None:
        assert _serialize_value("string") == "string"
        assert _serialize_value(123) == 123
        assert _serialize_value(None) is None
        assert _serialize_value(True) is True
