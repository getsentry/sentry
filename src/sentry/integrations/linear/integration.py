from __future__ import annotations

from django.utils.translation import gettext_lazy as _

from sentry.integrations.base import FeatureDescription, IntegrationFeatures, IntegrationMetadata
from sentry.integrations.linear.client import LINEAR
from sentry.integrations.seer_context.integration import (
    SeerContextIntegration,
    SeerContextIntegrationProvider,
    SeerContextOrgMonitoringProvider,
)
from sentry.integrations.types import IntegrationProviderSlug
from sentry.seer.agent.monitoring_providers import org_monitoring_provider_registry

metadata = IntegrationMetadata(
    description=(
        "Connect your Linear workspace so Seer can work with your issues, projects, and "
        "comments while investigating issues — shared across everyone in your organization. "
        "Sentry requests read and write access to your Linear workspace.\n\n"
        "See the [installation docs](https://docs.sentry.io/integrations/debugging/linear-seer/) for setup steps."
    ),
    features=[
        FeatureDescription(
            "Give Seer read and write access to your Linear issues, projects, and comments "
            "while investigating issues.",
            IntegrationFeatures.SEER_CONTEXT,
        )
    ],
    author="The Sentry Team",
    noun=_("Workspace"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=Linear%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/linear",
    aspects={},
)


class LinearIntegration(SeerContextIntegration):
    app = LINEAR
    access_description = _("Seer has read and write access to this Linear workspace.")


class LinearIntegrationProvider(SeerContextIntegrationProvider):
    app = LINEAR
    metadata = metadata
    integration_cls = LinearIntegration


@org_monitoring_provider_registry.register(IntegrationProviderSlug.LINEAR.value)
class LinearOrgMonitoringProvider(SeerContextOrgMonitoringProvider):
    app = LINEAR
