from __future__ import annotations

from django.utils.translation import gettext_lazy as _

from sentry.integrations.base import FeatureDescription, IntegrationFeatures, IntegrationMetadata
from sentry.integrations.seer_context.integration import (
    SeerContextIntegration,
    SeerContextIntegrationProvider,
    SeerContextOrgMonitoringProvider,
)
from sentry.integrations.types import IntegrationProviderSlug
from sentry.integrations.vercelseer.client import VERCEL_SEER
from sentry.seer.agent.monitoring_providers import org_monitoring_provider_registry

metadata = IntegrationMetadata(
    description=(
        "Connect your Vercel team so Seer can read its projects, deployments, build and "
        "runtime logs, metrics and feature flags. The connection is read-only and shared "
        "with your Sentry organization."
    ),
    features=[
        FeatureDescription(
            "Give Seer access to deployments, logs, metrics and feature flags.",
            IntegrationFeatures.SEER_CONTEXT,
        )
    ],
    author="The Sentry Team",
    noun=_("Team"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=Vercel%20for%20Seer%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/vercelseer",
    aspects={},
)


class VercelSeerIntegration(SeerContextIntegration):
    app = VERCEL_SEER
    access_description = _(
        "Seer can read deployments, logs, metrics and feature flags across this Vercel "
        "team's projects."
    )


class VercelSeerIntegrationProvider(SeerContextIntegrationProvider):
    app = VERCEL_SEER
    metadata = metadata
    integration_cls = VercelSeerIntegration


@org_monitoring_provider_registry.register(IntegrationProviderSlug.VERCEL_SEER.value)
class VercelSeerOrgMonitoringProvider(SeerContextOrgMonitoringProvider):
    app = VERCEL_SEER
