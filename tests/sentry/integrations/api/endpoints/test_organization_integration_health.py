from datetime import UTC, datetime

from django.utils import timezone

from sentry.constants import ObjectStatus
from sentry.integrations.integration_health import record_access
from sentry.integrations.models.integration_health import INTEGRATION_HEALTH_TTL
from sentry.integrations.models.organization_integration import OrganizationIntegration
from sentry.silo.base import SiloMode
from sentry.testutils.cases import APITestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.testutils.silo import assume_test_silo_mode, cell_silo_test

START = datetime(2025, 1, 1, tzinfo=UTC)


@cell_silo_test
class OrganizationIntegrationHealthTest(APITestCase):
    endpoint = "sentry-api-0-organization-integration-health"

    def setUp(self) -> None:
        super().setUp()
        self.login_as(user=self.user)
        self.github = self.create_integration(
            organization=self.organization, provider="github", external_id="github:1"
        )
        self.gitlab = self.create_integration(
            organization=self.organization, provider="gitlab", external_id="gitlab:1"
        )

    def test_lists_each_integration(self) -> None:
        with freeze_time(START):
            record_access(
                organization_id=self.organization.id,
                integration_id=self.github.id,
                reason="ip_allow_list",
            )
            record_access(
                organization_id=self.organization.id, integration_id=self.gitlab.id, reason=None
            )

            response = self.get_success_response(self.organization.slug)

        assert sorted(response.data, key=lambda row: int(row["integrationId"])) == [
            {
                "integrationId": str(self.github.id),
                "requirement": "access",
                "reason": "ip_allow_list",
                "firstFailedAt": START,
                "lastFailedAt": START,
                "lastSuccessAt": None,
            },
            {
                "integrationId": str(self.gitlab.id),
                "requirement": "access",
                "reason": None,
                "firstFailedAt": None,
                "lastFailedAt": None,
                "lastSuccessAt": START,
            },
        ]

    def test_filters_by_integration(self) -> None:
        record_access(
            organization_id=self.organization.id, integration_id=self.github.id, reason=None
        )
        record_access(
            organization_id=self.organization.id, integration_id=self.gitlab.id, reason=None
        )

        response = self.get_success_response(
            self.organization.slug, qs_params={"integrationId": str(self.gitlab.id)}
        )

        assert [row["integrationId"] for row in response.data] == [str(self.gitlab.id)]

    def test_rejects_invalid_integration_id(self) -> None:
        for value in ["abc", "\u00b2", "9" * 30, "9" * 5000]:
            response = self.get_error_response(
                self.organization.slug, qs_params={"integrationId": value}, status_code=400
            )

            assert "integrationId" in response.data

    def test_unknown_integration_id_returns_nothing(self) -> None:
        response = self.get_success_response(
            self.organization.slug, qs_params={"integrationId": self.gitlab.id + 1000}
        )

        assert response.data == []

    def test_excludes_expired_results(self) -> None:
        with freeze_time(timezone.now() - INTEGRATION_HEALTH_TTL):
            record_access(
                organization_id=self.organization.id,
                integration_id=self.github.id,
                reason="unauthorized",
            )

        response = self.get_success_response(self.organization.slug)

        assert response.data == []

    def test_excludes_uninstalled_integrations(self) -> None:
        record_access(
            organization_id=self.organization.id, integration_id=self.github.id, reason=None
        )
        record_access(
            organization_id=self.organization.id,
            integration_id=self.gitlab.id,
            reason="unauthorized",
        )
        with assume_test_silo_mode(SiloMode.CONTROL):
            OrganizationIntegration.objects.filter(
                organization_id=self.organization.id, integration_id=self.gitlab.id
            ).update(status=ObjectStatus.PENDING_DELETION)

        response = self.get_success_response(self.organization.slug)

        assert [row["integrationId"] for row in response.data] == [str(self.github.id)]

    def test_excludes_integrations_uninstalled_on_the_provider(self) -> None:
        for integration in (self.github, self.gitlab):
            record_access(
                organization_id=self.organization.id, integration_id=integration.id, reason=None
            )
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.github.update(status=ObjectStatus.DISABLED)

        response = self.get_success_response(self.organization.slug)

        assert [row["integrationId"] for row in response.data] == [str(self.gitlab.id)]

    def test_excludes_other_organizations(self) -> None:
        other_org = self.create_organization()
        record_access(organization_id=other_org.id, integration_id=self.github.id, reason=None)

        response = self.get_success_response(self.organization.slug)

        assert response.data == []

    def test_members_can_read(self) -> None:
        member = self.create_user()
        self.create_member(user=member, organization=self.organization, role="member")
        record_access(
            organization_id=self.organization.id, integration_id=self.github.id, reason=None
        )
        self.login_as(user=member)

        response = self.get_success_response(self.organization.slug)

        assert len(response.data) == 1

    def test_accepts_the_scopes_of_the_integrations_list(self) -> None:
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.client.logout()
        for scope in ["org:integrations", "integration:read"]:
            with assume_test_silo_mode(SiloMode.CONTROL):
                token = self.create_user_auth_token(user=self.user, scope_list=[scope])

            self.get_success_response(
                self.organization.slug,
                extra_headers={"HTTP_AUTHORIZATION": f"Bearer {token.token}"},
            )
