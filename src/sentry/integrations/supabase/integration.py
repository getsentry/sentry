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
        "with your Sentry organization."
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
    setup_description = _(
        "Connect your Supabase organization so Seer can read project logs and current "
        "infrastructure and database metrics. Sentry requests read-only access, which a "
        "Supabase organization owner must authorize. This connection is shared with your "
        "Sentry organization."
    )
    setup_canceled_message = _(
        "Supabase authorization was canceled. Authorize your organization to try again."
    )


@org_monitoring_provider_registry.register(IntegrationProviderSlug.SUPABASE.value)
class SupabaseOrgMonitoringProvider(SeerContextOrgMonitoringProvider):
    app = SUPABASE
