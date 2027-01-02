from unittest.mock import MagicMock, patch

from django.test import override_settings
from urllib3.exceptions import TimeoutError

from sentry.seer.models import SeerApiError
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature

PAYLOAD = {
    "route": "/issues/:groupId/",
    "page_context": '{"version": 1, "nodes": []}',
}


@with_feature(
    [
        "organizations:seer-explorer",
        "organizations:seer-chat-suggestions",
    ]
)
@override_settings(SENTRY_SELF_HOSTED=False)
class OrganizationSeerChatSuggestionsEndpointTest(APITestCase):
    endpoint = "sentry-api-0-organization-seer-chat-suggestions"
    method = "post"

    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.login_as(user=self.user)

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_suggestions(self, mock_run_oneshot: MagicMock) -> None:
        mock_run_oneshot.return_value = {
            "suggestions": [{"text": "What's causing this TypeError?", "kind": "question"}],
            "dropped": {"unknown_type": 1},
        }
        project = self.create_project(
            organization=self.organization, slug="frontend-web", platform="javascript-react"
        )

        response = self.get_success_response(
            self.organization.slug, **PAYLOAD, project_ids=[project.id]
        )

        assert response.data == {
            "suggestions": [
                {"text": "What's causing this TypeError?", "kind": "question", "action_type": None}
            ]
        }
        oneshot_id, payload, organization = mock_run_oneshot.call_args.args
        assert oneshot_id == "chat_suggestions"
        assert organization == self.organization
        assert payload == {
            **PAYLOAD,
            "projects": [{"slug": "frontend-web", "platform": "javascript-react"}],
            "code_mode": True,
            "actions_enabled": False,
        }

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_empty_suggestions_when_none_pass(self, mock_run_oneshot: MagicMock) -> None:
        mock_run_oneshot.return_value = {"suggestions": []}

        response = self.get_success_response(self.organization.slug, **PAYLOAD)

        assert response.data == {"suggestions": []}

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_502_when_generation_fails(self, mock_run_oneshot: MagicMock) -> None:
        mock_run_oneshot.return_value = {}

        self.get_error_response(self.organization.slug, status_code=502, **PAYLOAD)

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_502_when_seer_errors(self, mock_run_oneshot: MagicMock) -> None:
        for seer_status in (400, 500):
            with self.subTest(seer_status=seer_status):
                mock_run_oneshot.side_effect = SeerApiError("Seer request failed", seer_status)

                self.get_error_response(self.organization.slug, status_code=502, **PAYLOAD)

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_502_when_seer_times_out(self, mock_run_oneshot: MagicMock) -> None:
        mock_run_oneshot.side_effect = TimeoutError()

        self.get_error_response(self.organization.slug, status_code=502, **PAYLOAD)

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_502_when_result_is_invalid(self, mock_run_oneshot: MagicMock) -> None:
        mock_run_oneshot.return_value = {"suggestions": [{"text": "Hi", "kind": "other"}]}

        self.get_error_response(self.organization.slug, status_code=502, **PAYLOAD)

    def test_returns_400_when_page_context_is_missing(self) -> None:
        self.get_error_response(self.organization.slug, status_code=400, route="/issues/")

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_passes_no_projects_for_my_or_all_projects(self, mock_run_oneshot: MagicMock) -> None:
        mock_run_oneshot.return_value = {"suggestions": []}
        self.create_project(organization=self.organization, teams=[self.team], slug="mine")

        for project_ids in ([], [-1]):
            with self.subTest(project_ids=project_ids):
                self.get_success_response(
                    self.organization.slug, **PAYLOAD, project_ids=project_ids
                )

                assert mock_run_oneshot.call_args.args[1]["projects"] == []
                mock_run_oneshot.reset_mock()

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_403_for_another_orgs_project(self, mock_run_oneshot: MagicMock) -> None:
        project = self.create_project(organization=self.create_organization())

        self.get_error_response(
            self.organization.slug, status_code=403, **PAYLOAD, project_ids=[project.id]
        )
        mock_run_oneshot.assert_not_called()

    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_403_when_ai_features_are_hidden(self, mock_run_oneshot: MagicMock) -> None:
        self.organization.update_option("sentry:hide_ai_features", True)

        self.get_error_response(self.organization.slug, status_code=403, **PAYLOAD)
        mock_run_oneshot.assert_not_called()

    @with_feature({"organizations:seer-chat-suggestions": False})
    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_403_when_flag_is_off(self, mock_run_oneshot: MagicMock) -> None:
        self.get_error_response(self.organization.slug, status_code=403, **PAYLOAD)
        mock_run_oneshot.assert_not_called()

    @with_feature({"organizations:seer-explorer": False})
    @patch("sentry.seer.endpoints.organization_seer_chat_suggestions.run_oneshot")
    def test_returns_403_without_agent_access(self, mock_run_oneshot: MagicMock) -> None:
        self.get_error_response(self.organization.slug, status_code=403, **PAYLOAD)
        mock_run_oneshot.assert_not_called()
