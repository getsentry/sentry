from smtplib import SMTPServerDisconnected
from typing import Any
from unittest.mock import MagicMock, call, patch

import pytest
from django.core.mail import EmailMultiAlternatives

from sentry.testutils.cases import TestCase
from sentry.testutils.silo import cell_silo_test, control_silo_test
from sentry.utils import json
from sentry.utils.email import send_mail
from sentry.utils.email.send import send_messages, tag_sender_region


@control_silo_test
class SendMail(TestCase):
    @patch("django.core.mail.EmailMessage", autospec=True)
    @patch("django.core.mail.get_connection", return_value="connection")
    def test_send_mail_with_kwargs(
        self, get_connection: MagicMock, MockEmailMessage: MagicMock
    ) -> None:
        patch.object(MockEmailMessage.return_value, "send")
        send_mail(
            "subject", "my_message", "fake@example.com", ["a@b.com"], reply_to=["emusk@tesla.com"]
        )
        MockEmailMessage.assert_called_once_with(
            "subject",
            "my_message",
            "fake@example.com",
            ["a@b.com"],
            connection="connection",
            reply_to=["emusk@tesla.com"],
        )
        MockEmailMessage.return_value.send.assert_called_once_with(fail_silently=False)


def _message() -> EmailMultiAlternatives:
    return EmailMultiAlternatives(
        "subject",
        "body",
        "from@example.com",
        ["to@example.com"],
        headers={"Message-Id": "<test@example.com>"},
    )


@control_silo_test
class SendMessagesTest(TestCase):
    @patch("sentry.utils.email.send.metrics.incr")
    def test_records_success(self, incr: MagicMock) -> None:
        assert send_messages([_message(), _message()]) == 2

        assert incr.call_args_list == [
            call("email.sent", 2, skip_internal=False, tags={"success": True}),
        ]

    @patch("sentry.utils.email.send.metrics.incr")
    @patch("sentry.utils.email.send.get_connection")
    def test_records_failure_when_send_raises(
        self, get_connection: MagicMock, incr: MagicMock
    ) -> None:
        get_connection.return_value.send_messages.side_effect = SMTPServerDisconnected(
            "Connection unexpectedly closed"
        )

        with pytest.raises(SMTPServerDisconnected):
            send_messages([_message(), _message()])

        assert incr.call_args_list == [
            call(
                "email.sent",
                2,
                skip_internal=False,
                tags={"success": False, "error_type": "SMTPServerDisconnected"},
            ),
        ]

    @patch("sentry.utils.email.send.metrics.incr")
    @patch("sentry.utils.email.send.get_connection")
    def test_records_partial_failure(self, get_connection: MagicMock, incr: MagicMock) -> None:
        get_connection.return_value.send_messages.return_value = 1

        assert send_messages([_message(), _message()], fail_silently=True) == 1

        assert incr.call_args_list == [
            call("email.sent", 1, skip_internal=False, tags={"success": True}),
            call("email.sent", 1, skip_internal=False, tags={"success": False}),
        ]


def _smtpapi(message: EmailMultiAlternatives) -> dict[str, Any]:
    return json.loads(message.extra_headers["X-SMTPAPI"])


@control_silo_test
class TagSenderRegionTest(TestCase):
    def test_adds_header_when_missing(self) -> None:
        message = _message()
        tag_sender_region(message, "control")
        assert _smtpapi(message) == {"unique_args": {"sender_region": "control"}}

    def test_merges_with_existing_category(self) -> None:
        message = _message()
        message.extra_headers["X-SMTPAPI"] = json.dumps(
            {"category": "metric_alert_email", "unique_args": {"other": "value"}}
        )
        tag_sender_region(message, "us")
        assert _smtpapi(message) == {
            "category": "metric_alert_email",
            "unique_args": {"other": "value", "sender_region": "us"},
        }

    def test_keeps_existing_sender_region(self) -> None:
        message = _message()
        message.extra_headers["X-SMTPAPI"] = json.dumps({"unique_args": {"sender_region": "de"}})
        tag_sender_region(message, "us")
        assert _smtpapi(message) == {"unique_args": {"sender_region": "de"}}

    def test_leaves_invalid_header_alone(self) -> None:
        message = _message()
        message.extra_headers["X-SMTPAPI"] = "not json"
        tag_sender_region(message, "us")
        assert message.extra_headers["X-SMTPAPI"] == "not json"


@control_silo_test
class SendMessagesSenderRegionControlTest(TestCase):
    @patch("sentry.utils.email.send.get_connection")
    def test_tags_control(self, get_connection: MagicMock) -> None:
        get_connection.return_value.send_messages.return_value = 1
        message = _message()
        send_messages([message])
        assert _smtpapi(message)["unique_args"]["sender_region"] == "control"


@cell_silo_test
class SendMessagesSenderRegionCellTest(TestCase):
    @patch("sentry.utils.email.send.get_connection")
    def test_tags_local_cell(self, get_connection: MagicMock) -> None:
        get_connection.return_value.send_messages.return_value = 1
        message = _message()
        with self.settings(SENTRY_LOCAL_CELL="us"):
            send_messages([message])
        assert _smtpapi(message)["unique_args"]["sender_region"] == "us"

    @patch("sentry.utils.email.send.get_connection")
    def test_tags_customer_id_without_local_cell(self, get_connection: MagicMock) -> None:
        get_connection.return_value.send_messages.return_value = 1
        message = _message()
        with self.settings(SENTRY_LOCAL_CELL=None, CUSTOMER_ID="example-customer"):
            send_messages([message])
        assert _smtpapi(message)["unique_args"]["sender_region"] == "example-customer"

    @patch("sentry.utils.email.send.get_connection")
    def test_prefers_local_cell_over_customer_id(self, get_connection: MagicMock) -> None:
        get_connection.return_value.send_messages.return_value = 1
        message = _message()
        with self.settings(SENTRY_LOCAL_CELL="us", CUSTOMER_ID="example-customer"):
            send_messages([message])
        assert _smtpapi(message)["unique_args"]["sender_region"] == "us"

    @patch("sentry.utils.email.send.get_connection")
    def test_tags_unknown_without_local_cell(self, get_connection: MagicMock) -> None:
        get_connection.return_value.send_messages.return_value = 1
        message = _message()
        with self.settings(SENTRY_LOCAL_CELL=None, CUSTOMER_ID=None):
            send_messages([message])
        assert _smtpapi(message)["unique_args"]["sender_region"] == "unknown"
