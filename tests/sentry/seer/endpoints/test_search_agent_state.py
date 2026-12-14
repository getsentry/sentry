from unittest.mock import Mock, patch

from django.test import override_settings

from sentry.seer.models.run import SeerRunMirrorStatus, SeerRunType
from sentry.testutils.cases import APITestCase


@override_settings(SEER_AUTOFIX_URL="https://seer.example.com", SENTRY_SELF_HOSTED=False)
class SearchAgentStateEndpointTest(APITestCase):
    endpoint = "sentry-api-0-search-agent-state"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)

    @patch("sentry.seer.endpoints.search_agent_state.make_search_agent_state_request")
    def test_numeric_run_id_forwards_to_seer(self, mock_request: Mock) -> None:
        mock_request.return_value = Mock(
            status=200, json=Mock(return_value={"session": {"status": "completed"}})
        )
        run = self.create_seer_run(
            type=SeerRunType.ASSISTED_QUERY, seer_run_state_id=42, user_id=self.user.id
        )
        response = self.get_success_response(self.organization.slug, "42")
        assert response.data["session"]["status"] == "completed"
        assert response.data["sentry_run_id"] == str(run.uuid)
        assert mock_request.call_args[0][0]["run_id"] == 42

    def test_unmirrored_numeric_run_id_is_forbidden(self) -> None:
        response = self.get_response(self.organization.slug, "42")
        assert response.status_code == 403
        assert response.data == {"detail": "You do not have access to this run."}

    def test_uuid_returns_processing_when_outbox_not_drained(self) -> None:
        run = self.create_seer_run(type=SeerRunType.ASSISTED_QUERY, user_id=self.user.id)
        response = self.get_success_response(self.organization.slug, str(run.uuid))
        assert response.data == {"session": {"status": "processing"}}

    @patch("sentry.seer.endpoints.search_agent_state.make_search_agent_state_request")
    def test_uuid_forwards_to_seer_when_drained(self, mock_request: Mock) -> None:
        mock_request.return_value = Mock(
            status=200, json=Mock(return_value={"session": {"status": "completed"}})
        )
        run = self.create_seer_run(
            type=SeerRunType.ASSISTED_QUERY, seer_run_state_id=99, user_id=self.user.id
        )
        response = self.get_success_response(self.organization.slug, str(run.uuid))
        assert response.data["session"]["status"] == "completed"
        assert response.data["sentry_run_id"] == str(run.uuid)
        sent_body = mock_request.call_args[0][0]
        assert sent_body["run_id"] == 99

    def test_unknown_uuid_returns_404(self) -> None:
        response = self.get_response(self.organization.slug, "00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404

    def test_wrong_org_returns_404(self) -> None:
        other_org = self.create_organization()
        run = self.create_seer_run(
            type=SeerRunType.ASSISTED_QUERY, seer_run_state_id=99, user_id=self.user.id
        )
        response = self.get_response(other_org.slug, str(run.uuid))
        assert response.status_code in (403, 404)

    def test_uuid_returns_error_when_flush_failed(self) -> None:
        run = self.create_seer_run(
            type=SeerRunType.ASSISTED_QUERY,
            mirror_status=SeerRunMirrorStatus.FAILED,
            user_id=self.user.id,
        )
        response = self.get_success_response(self.organization.slug, str(run.uuid))
        assert response.data == {"session": {"status": "error"}}

    def test_garbage_string_returns_400(self) -> None:
        response = self.get_response(self.organization.slug, "not-valid")
        assert response.status_code == 400

    @patch("sentry.seer.assisted_query.harness_v2.make_agent_conversations_request")
    def test_harness_state_waits_for_the_terminal_run_result(self, mock_request: Mock) -> None:
        result = {"responses": [{"query": "is:unresolved"}], "unsupported_reason": None}
        provisional = {"responses": [], "unsupported_reason": "Retry."}
        messages = [
            {
                "content": [
                    {
                        "type": "tool_result",
                        "structuredContent": {"assisted_query_result": value},
                    }
                ]
            }
            for value in (provisional, result)
        ]
        detail = Mock(
            status=200, json=lambda: {"createdBy": {"type": "user", "actorId": self.user.id}}
        )
        mock_request.side_effect = [
            detail,
            Mock(status=200, json=lambda: {"messages": messages[:1]}),
            detail,
            Mock(
                status=200,
                json=lambda: {
                    "messages": messages,
                    "events": [{"type": "run_completed", "afterSequence": 2}],
                },
            ),
        ]

        pending = self.get_success_response(self.organization.slug, "conv_1")
        completed = self.get_success_response(self.organization.slug, "conv_1")

        assert pending.data == {"session": {"status": "processing"}, "sentry_run_id": "conv_1"}
        assert completed.data == {
            "session": {
                "status": "completed",
                "final_response": result,
                "final_query": "is:unresolved",
                "unsupported_reason": None,
            },
            "sentry_run_id": "conv_1",
        }
        mock_request.assert_called_with(
            "GET",
            "assisted_query",
            "conv_1",
            suffix="messages",
            timeout=10,
            viewer_context={"organization_id": self.organization.id, "user_id": self.user.id},
        )

    @patch("sentry.seer.assisted_query.harness_v2.make_agent_conversations_request")
    def test_harness_state_reports_failed_and_cancelled_runs(self, mock_request: Mock) -> None:
        detail = Mock(
            status=200, json=lambda: {"createdBy": {"type": "user", "actorId": self.user.id}}
        )
        for event, expected_session in (
            (
                {"type": "run_failed", "errorCode": "limit_exceeded"},
                {
                    "status": "error",
                    "unsupported_reason": "Seer couldn't finish this search. Try narrowing your query.",
                },
            ),
            ({"type": "run_failed", "errorCode": "execution_error"}, {"status": "error"}),
            ({"type": "run_failed"}, {"status": "error"}),
            ({"type": "run_cancelled"}, {"status": "error"}),
        ):
            with self.subTest(event=event):
                feed = {"messages": [], "events": [{**event, "afterSequence": 0}]}
                mock_request.side_effect = [detail, Mock(status=200, json=Mock(return_value=feed))]

                response = self.get_success_response(self.organization.slug, "conv_1")

                assert response.data == {"session": expected_session, "sentry_run_id": "conv_1"}

    @patch("sentry.seer.assisted_query.harness_v2.make_agent_conversations_request")
    def test_harness_state_propagates_missing_or_inaccessible_conversation(
        self, mock_request: Mock
    ) -> None:
        mock_request.return_value = Mock(status=404)

        response = self.get_response(self.organization.slug, "conv_1")

        assert response.status_code == 404
        assert response.data == {"session": None}

    @patch("sentry.seer.assisted_query.harness_v2.make_agent_conversations_request")
    def test_harness_state_does_not_fetch_messages_for_another_users_run(
        self, mock_request: Mock
    ) -> None:
        mock_request.return_value = Mock(
            status=200, json=lambda: {"createdBy": {"type": "user", "actorId": self.user.id + 1}}
        )

        response = self.get_response(self.organization.slug, "conv_1")

        assert response.status_code == 403
        assert response.data == {"detail": "You do not have access to this run."}
        mock_request.assert_called_once_with(
            "GET",
            "assisted_query",
            "conv_1",
            timeout=10,
            viewer_context={"organization_id": self.organization.id, "user_id": self.user.id},
        )

    @patch("sentry.seer.endpoints.search_agent_state.make_search_agent_state_request")
    def test_other_org_member_cannot_read_uuid_run(self, mock_request: Mock) -> None:
        run = self.create_seer_run(
            type=SeerRunType.ASSISTED_QUERY, seer_run_state_id=99, user_id=self.user.id
        )
        other_user = self.create_user()
        self.create_member(user=other_user, organization=self.organization)
        self.login_as(other_user)

        response = self.get_response(self.organization.slug, str(run.uuid))

        assert response.status_code == 403
        assert response.data == {"detail": "You do not have access to this run."}
        mock_request.assert_not_called()

    @patch("sentry.seer.endpoints.search_agent_state.make_search_agent_state_request")
    def test_other_org_member_cannot_read_numeric_run(self, mock_request: Mock) -> None:
        run = self.create_seer_run(
            type=SeerRunType.ASSISTED_QUERY, seer_run_state_id=99, user_id=self.user.id
        )
        other_user = self.create_user()
        self.create_member(user=other_user, organization=self.organization)
        self.login_as(other_user)

        response = self.get_response(self.organization.slug, str(run.seer_run_state_id))

        assert response.status_code == 403
        assert response.data == {"detail": "You do not have access to this run."}
        mock_request.assert_not_called()

    def test_other_org_member_cannot_observe_pending_run(self) -> None:
        run = self.create_seer_run(type=SeerRunType.ASSISTED_QUERY, user_id=self.user.id)
        other_user = self.create_user()
        self.create_member(user=other_user, organization=self.organization)
        self.login_as(other_user)

        response = self.get_response(self.organization.slug, str(run.uuid))

        assert response.status_code == 403
        assert response.data == {"detail": "You do not have access to this run."}
