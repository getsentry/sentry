import pytest
from django.test import RequestFactory

from sentry import audit_log
from sentry.identity.services.identity.serial import serialize_identity
from sentry.integrations.base import IntegrationInstallation
from sentry.integrations.errors import OrganizationIntegrationNotFound
from sentry.integrations.example import ExampleIntegrationProvider
from sentry.models.auditlogentry import AuditLogEntry
from sentry.organizations.services.organization.serial import serialize_rpc_organization
from sentry.silo.base import SiloMode
from sentry.testutils.cases import TestCase
from sentry.testutils.silo import all_silo_test, assume_test_silo_mode, control_silo_test
from sentry.users.models.identity import Identity


class ExampleIntegration(IntegrationInstallation):
    def get_client(self) -> None:
        raise NotImplementedError


@all_silo_test
class IntegrationTestCase(TestCase):
    def setUp(self) -> None:
        self.user = self.create_user()
        self.organization = self.create_organization()
        self.project = self.create_project()
        (
            self.model,
            self.org_integration,
            self.identity,
            identity_provider,
        ) = self.create_identity_integration(
            user=self.user,
            organization=self.organization,
            integration_params={
                "provider": "integrations:base",
                "external_id": "base_external_id",
                "name": "base_name",
            },
            identity_params={"external_id": "base_id", "data": {"access_token": "11234567"}},
        )

    def test_with_context(self) -> None:
        integration = ExampleIntegration(self.model, self.organization.id)
        assert integration.model.id == self.model.id
        assert integration.org_integration is not None
        assert integration.org_integration.id == self.org_integration.id
        assert integration.default_identity == serialize_identity(self.identity)

    def test_missing_org_integration(self) -> None:
        with pytest.raises(OrganizationIntegrationNotFound):
            ExampleIntegration(self.model, -1).org_integration

        with pytest.raises(Identity.DoesNotExist):
            ExampleIntegration(self.model, -1).default_identity

    def test_model_default_fields(self) -> None:
        # These fields are added through the DefaultFieldsModel
        # and date_updated should get automatically updated any
        # time the model is saved
        assert self.model.date_added
        assert self.model.date_updated

        initial_value = self.model.date_updated
        with assume_test_silo_mode(SiloMode.CONTROL):
            self.model.name = "cooler_name"
            self.model.save()
            self.model.refresh_from_db()
        assert initial_value < self.model.date_updated


@control_silo_test
class CreateAuditLogEntryTest(TestCase):
    def test_extra_data_is_merged_without_replacing_provider_or_name(self) -> None:
        integration = self.create_provider_integration(
            provider="example", external_id="123", name="Name"
        )
        with assume_test_silo_mode(SiloMode.CELL):
            organization = serialize_rpc_organization(self.organization)
        request = RequestFactory().post("/")
        request.user = self.user

        ExampleIntegrationProvider().create_audit_log_entry(
            integration,
            organization,
            request,
            "install",
            extra_data={"source": "cli", "provider": "other", "name": "Other"},
        )

        entry = AuditLogEntry.objects.get(
            organization_id=organization.id,
            event=audit_log.get_event_id("INTEGRATION_ADD"),
        )
        assert entry.data == {"source": "cli", "provider": "example", "name": "Name"}
