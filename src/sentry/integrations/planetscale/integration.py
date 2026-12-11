from __future__ import annotations

from django.utils.translation import gettext_lazy as _

from sentry.integrations.base import FeatureDescription, IntegrationFeatures, IntegrationMetadata
from sentry.integrations.planetscale.client import PLANETSCALE
from sentry.integrations.seer_context.integration import (
    SeerContextIntegration,
    SeerContextIntegrationProvider,
    SeerContextOrgMonitoringProvider,
)
from sentry.integrations.types import IntegrationProviderSlug
from sentry.seer.agent.monitoring_providers import org_monitoring_provider_registry

metadata = IntegrationMetadata(
    description=(
        "Connect your PlanetScale organization so Seer can read query insights, branch "
        "metrics and schemas for its databases. The connection is read-only and shared "
        "with your Sentry organization."
    ),
    features=[
        FeatureDescription(
            "Give Seer access to query insights, branch metrics and schemas.",
            IntegrationFeatures.SEER_CONTEXT,
        )
    ],
    author="The Sentry Team",
    noun=_("Organization"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=PlanetScale%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/planetscale",
    aspects={},
)


class PlanetScaleIntegration(SeerContextIntegration):
    app = PLANETSCALE
    access_description = _(
        "Seer can read query insights, metrics and schemas for the authorized databases."
    )


class PlanetScaleIntegrationProvider(SeerContextIntegrationProvider):
    app = PLANETSCALE
    metadata = metadata
    integration_cls = PlanetScaleIntegration
    setup_description = _(
        "Connect your PlanetScale organization so Seer can read query insights, branch metrics "
        "and schemas for its databases. Sentry requests read-only access. Select one "
        "organization when PlanetScale asks. The connection uses your PlanetScale access and "
        "stops working if you lose it. It is shared with your Sentry organization."
    )
    setup_canceled_message = _(
        "PlanetScale authorization was canceled. Authorize your organization to try again."
    )


@org_monitoring_provider_registry.register(IntegrationProviderSlug.PLANETSCALE.value)
class PlanetScaleOrgMonitoringProvider(SeerContextOrgMonitoringProvider):
    app = PLANETSCALE
