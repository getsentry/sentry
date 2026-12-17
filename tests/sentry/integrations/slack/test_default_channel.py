from sentry.integrations.slack.default_channel import (
    SLACK_DEFAULT_CHANNEL_OPTION,
    SlackDefaultChannel,
    get_slack_default_channel,
)
from sentry.testutils.cases import TestCase

ORG_CHANNEL: SlackDefaultChannel = {"integration_id": 1, "channel_id": "C1", "channel_name": "a"}
PROJECT_CHANNEL: SlackDefaultChannel = {
    "integration_id": 1,
    "channel_id": "C2",
    "channel_name": "b",
}


class GetSlackDefaultChannelTest(TestCase):
    def test_project_falls_back_to_the_organization(self) -> None:
        assert (
            get_slack_default_channel(organization=self.organization, project=self.project) is None
        )

        self.organization.update_option(SLACK_DEFAULT_CHANNEL_OPTION, ORG_CHANNEL)
        assert get_slack_default_channel(organization=self.organization) == ORG_CHANNEL
        assert (
            get_slack_default_channel(organization=self.organization, project=self.project)
            == ORG_CHANNEL
        )

        self.project.update_option(SLACK_DEFAULT_CHANNEL_OPTION, PROJECT_CHANNEL)
        assert (
            get_slack_default_channel(organization=self.organization, project=self.project)
            == PROJECT_CHANNEL
        )
