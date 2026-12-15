from unittest.mock import MagicMock, patch

from django.test import override_settings

from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.features import with_feature


@override_settings(SENTRY_SELF_HOSTED=False)
@patch("sentry.seer.agent.client_utils.make_agent_diff_request")
class OrganizationSeerAgentDiffEndpointTest(APITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.organization.flags.allow_joinleave = True
        self.organization.save()
        self.login_as(user=self.user)
        self.url = f"/api/0/organizations/{self.organization.slug}/seer/explorer-chat/7/diff/"

    @with_feature("organizations:seer-explorer")
    def test_returns_the_diff(self, mock_request: MagicMock) -> None:
        file_patch = {"path": "app.py", "type": "M", "added": 1, "removed": 2}
        mock_request.return_value.status = 200
        mock_request.return_value.json.return_value = {
            "file_patches": [{"repo_name": "acme/web", "patch": file_patch, "diff": "the diff"}],
            "expired": False,
        }

        response = self.client.get(self.url)

        assert response.status_code == 200
        assert response.data["file_patches"][0]["diff"] == "the diff"
        assert mock_request.call_args.args == (
            {"run_id": 7, "organization_id": self.organization.id},
        )

    def test_needs_access_to_the_seer_agent(self, mock_request: MagicMock) -> None:
        assert self.client.get(self.url).status_code == 403
        mock_request.assert_not_called()
