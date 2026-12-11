from typing import Any
from unittest.mock import MagicMock, patch

from slack_sdk.web import SlackResponse

from sentry.integrations.slack.utils.errors import TypedSlackApiError
from sentry.integrations.types import EventLifecycleOutcome
from sentry.testutils.asserts import assert_slo_metric_calls
from sentry.testutils.helpers.features import with_feature

from . import BaseEventTest

SLACK_USER_ID = "U0123456"


@with_feature(["organizations:investigations-first-class-slack", "organizations:investigations"])
@patch("slack_sdk.web.client.WebClient.entity_presentDetails")
class EntityDetailsRequestedEventTest(BaseEventTest):
    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.investigation = self.create_notebook(organization=self.organization, title="Spike")

    def request_details(self, external_ref: Any = None, **event: Any) -> None:
        resp = self.post_webhook(
            event_data={
                "type": "entity_details_requested",
                "user": SLACK_USER_ID,
                "channel": "C123ABC456",
                "trigger_id": "1234567890123.1234567890123.abcdef",
                "external_ref": external_ref
                or {
                    "id": f"{self.organization.id}:{self.investigation.id}",
                    "type": "investigation",
                },
                "entity_url": self.investigation.get_absolute_url(),
                **event,
            }
        )
        assert resp.status_code == 200, resp.content

    def test_presents_details_to_linked_member(self, mock_present: MagicMock) -> None:
        self.link_identity(SLACK_USER_ID)

        self.request_details()

        kwargs = mock_present.call_args.kwargs
        assert kwargs["trigger_id"] == "1234567890123.1234567890123.abcdef"
        assert kwargs["metadata"].to_dict()["external_ref"] == {
            "id": f"{self.organization.id}:{self.investigation.id}",
            "type": "investigation",
        }
        assert kwargs["metadata"].to_dict()["entity_payload"]["attributes"]["title"] == {
            "text": "Spike"
        }

    def test_presents_the_alert_details(self, mock_present: MagicMock) -> None:
        self.investigation.update(summary="A deploy slowed checkout.")
        self.link_identity(SLACK_USER_ID)

        self.request_details()

        payload = mock_present.call_args.kwargs["metadata"].to_dict()["entity_payload"]
        assert payload["display_order"] == ["summary"]

    def test_asks_unlinked_user_to_link(self, mock_present: MagicMock) -> None:
        self.request_details()

        kwargs = mock_present.call_args.kwargs
        assert kwargs["user_auth_required"] is True
        assert "/extensions/slack/link-identity/" in kwargs["user_auth_url"]
        assert "metadata" not in kwargs

    def test_restricts_non_members(self, mock_present: MagicMock) -> None:
        self.link_identity(SLACK_USER_ID, user=self.create_user())

        self.request_details()

        assert mock_present.call_args.kwargs["error"] == {"status": "restricted"}
        assert "metadata" not in mock_present.call_args.kwargs

    def test_unknown_investigation(self, mock_present: MagicMock) -> None:
        self.link_identity(SLACK_USER_ID)

        self.request_details(
            external_ref={"id": f"{self.organization.id}:0", "type": "investigation"}
        )

        assert mock_present.call_args.kwargs["error"] == {"status": "not_found"}

    def test_foreign_external_ref(self, mock_present: MagicMock) -> None:
        self.link_identity(SLACK_USER_ID)

        self.request_details(external_ref={"id": "123", "type": "document"})

        assert mock_present.call_args.kwargs["error"] == {"status": "not_found"}

    def test_org_without_flag(self, mock_present: MagicMock) -> None:
        self.link_identity(SLACK_USER_ID)

        with self.feature({"organizations:investigations-first-class-slack": False}):
            self.request_details()

        assert mock_present.call_args.kwargs["error"] == {"status": "not_found"}

    def test_missing_trigger_id(self, mock_present: MagicMock) -> None:
        self.request_details(trigger_id="")

        assert not mock_present.called

    @patch("sentry.integrations.utils.metrics.EventLifecycle.record_event")
    def test_records_slack_failure(self, mock_record: MagicMock, mock_present: MagicMock) -> None:
        self.link_identity(SLACK_USER_ID)
        mock_present.side_effect = TypedSlackApiError(
            message="expired_trigger_id",
            response=SlackResponse(
                client=None,
                http_verb="POST",
                api_url="https://slack.com/api/entity.presentDetails",
                req_args={},
                data={"ok": False, "error": "expired_trigger_id"},
                headers={},
                status_code=200,
            ),
        )

        self.request_details()

        assert_slo_metric_calls(mock_record.mock_calls[-2:], EventLifecycleOutcome.FAILURE)
