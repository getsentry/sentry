from sentry.integrations.slack.default_channel import SLACK_DEFAULT_CHANNEL_OPTION
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers import with_feature


class OrganizationSlackDefaultChannelsTest(APITestCase):
    endpoint = "sentry-api-0-organization-slack-default-channels"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(self.user)
        self.projects = [self.create_project(organization=self.organization) for _ in range(3)]
        for index, project in enumerate(self.projects[:2]):
            project.update_option(
                SLACK_DEFAULT_CHANNEL_OPTION,
                {"integration_id": 1, "channel_id": f"C{index}", "channel_name": f"c{index}"},
            )

    def expected(self, index: int) -> dict[str, str]:
        return {
            "projectId": str(self.projects[index].id),
            "integrationId": "1",
            "channelId": f"C{index}",
            "channelName": f"c{index}",
        }

    @with_feature("organizations:investigations-first-class-slack")
    def test_lists_overriding_projects(self) -> None:
        response = self.get_success_response(self.organization.slug)

        assert response.data == [self.expected(0), self.expected(1)]

    @with_feature("organizations:investigations-first-class-slack")
    def test_filters_and_paginates(self) -> None:
        response = self.get_success_response(
            self.organization.slug, project=[self.projects[1].id, self.projects[2].id]
        )
        assert response.data == [self.expected(1)]

        response = self.get_success_response(self.organization.slug, per_page=1)
        assert response.data == [self.expected(0)]
        assert 'rel="next"; results="true"' in response["Link"]

    def test_needs_the_feature(self) -> None:
        self.get_error_response(self.organization.slug, status_code=404)
