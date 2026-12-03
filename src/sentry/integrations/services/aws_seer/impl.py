from __future__ import annotations

from uuid import uuid4

from sentry.integrations.aws.client import get_sentry_principal_arn
from sentry.integrations.models.aws_seer_external_id import AwsSeerExternalId
from sentry.integrations.services.aws_seer.service import AwsSeerService
from sentry.integrations.services.integration import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.shared_integrations.exceptions import IntegrationConfigurationError


class CellAwsSeerService(AwsSeerService):
    def get_principal_arn(self, *, organization_id: int) -> str | None:
        try:
            return get_sentry_principal_arn()
        except IntegrationConfigurationError:
            return None

    def get_or_create_external_id(self, *, organization_id: int) -> str:
        existing = AwsSeerExternalId.objects.get_or_none(organization_id=organization_id)
        if existing is not None:
            return existing.external_id

        # Preserve the trust policy for an already installed integration if the
        # provisioning record is missing. Otherwise allocate a new ID before setup
        # returns a template. The unique org constraint resolves concurrent setup.
        installed = integration_service.organization_context(
            organization_id=organization_id, provider=IntegrationProviderSlug.AWS.value
        ).organization_integration
        installed_id = installed.config.get("external_id") if installed else None
        record, _ = AwsSeerExternalId.objects.get_or_create(
            organization_id=organization_id,
            defaults={"external_id": installed_id or str(uuid4())},
        )
        return record.external_id
