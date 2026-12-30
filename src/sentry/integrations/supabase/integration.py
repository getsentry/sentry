from __future__ import annotations

from django.utils.translation import gettext_lazy as _

from sentry.integrations.base import FeatureDescription, IntegrationFeatures, IntegrationMetadata
from sentry.integrations.seer_context.integration import (
    SeerContextIntegration,
    SeerContextIntegrationProvider,
    SeerContextOrgMonitoringProvider,
)
from sentry.integrations.supabase.client import SUPABASE
from sentry.integrations.types import IntegrationProviderSlug
from sentry.seer.agent.monitoring_providers import org_monitoring_provider_registry

metadata = IntegrationMetadata(
    description=(
        "Connect your Supabase organization so Seer can read project logs and current "
        "infrastructure and database metrics. The connection is read-only and shared "
        "with your Sentry organization.\n\n"
        "See the [installation docs](https://docs.sentry.io/integrations/debugging/supabase-seer/) for setup steps."
    ),
    features=[
        FeatureDescription(
            "Give Seer access to project logs and current infrastructure and database metrics.",
            IntegrationFeatures.SEER_CONTEXT,
        )
    ],
    author="The Sentry Team",
    noun=_("Organization"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=Supabase%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/supabase",
    aspects={},
)


class SupabaseIntegration(SeerContextIntegration):
    app = SUPABASE
    access_description = _(
        "Seer can read logs and current metrics across this Supabase organization's projects."
    )


class SupabaseIntegrationProvider(SeerContextIntegrationProvider):
    app = SUPABASE
    metadata = metadata
    integration_cls = SupabaseIntegration


@org_monitoring_provider_registry.register(IntegrationProviderSlug.SUPABASE.value)
class SupabaseOrgMonitoringProvider(SeerContextOrgMonitoringProvider):
    app = SUPABASE
