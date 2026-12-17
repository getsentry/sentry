from sentry.integrations.services.organization_integration import (
    organization_integration_service,
)
from sentry.integrations.slack.default_channel import SLACK_DEFAULT_CHANNEL_OPTION
from sentry.models.options.organization_option import OrganizationOption
from sentry.models.options.project_option import ProjectOption
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode


@all_silo_test
class ClearIntegrationReferencesTest(TestCase):
    def test_clears_the_integration_default_channels(self) -> None:
        organization = self.create_organization()
        project = self.create_project(organization=organization)
        other_project = self.create_project(organization=organization)
        with assume_test_silo_mode(SiloMode.CELL):
            channel = {"integration_id": 1, "channel_id": "C1", "channel_name": "a"}
            organization.update_option(SLACK_DEFAULT_CHANNEL_OPTION, channel)
            project.update_option(SLACK_DEFAULT_CHANNEL_OPTION, channel)
            other_project.update_option(
                SLACK_DEFAULT_CHANNEL_OPTION,
                {"integration_id": 2, "channel_id": "C2", "channel_name": "b"},
            )

        for _ in range(2):
            organization_integration_service.clear_integration_references(
                organization_id=organization.id, integration_id=1
            )

        with assume_test_silo_mode(SiloMode.CELL):
            assert not OrganizationOption.objects.filter(
                organization_id=organization.id, key=SLACK_DEFAULT_CHANNEL_OPTION
            ).exists()
            assert list(
                ProjectOption.objects.filter(key=SLACK_DEFAULT_CHANNEL_OPTION).values_list(
                    "project_id", flat=True
                )
            ) == [other_project.id]

    def test_missing_organization_is_a_no_op(self) -> None:
        organization_integration_service.clear_integration_references(
            organization_id=0, integration_id=1
        )
