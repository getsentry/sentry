from django.urls import re_path

from .descriptor import BitbucketDescriptorEndpoint
from .forge.configure_link_endpoint import BitbucketForgeConfigureLinkEndpoint
from .forge.installation_endpoint import BitbucketForgeInstallationEndpoint
from .forge.push_endpoint import BitbucketForgePushEndpoint
from .installed import BitbucketInstalledEndpoint
from .search import BitbucketSearchEndpoint
from .uninstalled import BitbucketUninstalledEndpoint
from .webhook import BitbucketWebhookEndpoint

urlpatterns = [
    re_path(
        r"^descriptor/$",
        BitbucketDescriptorEndpoint.as_view(),
        name="sentry-extensions-bitbucket-descriptor",
    ),
    re_path(
        r"^installed/$",
        BitbucketInstalledEndpoint.as_view(),
        name="sentry-extensions-bitbucket-installed",
    ),
    re_path(
        r"^uninstalled/$",
        BitbucketUninstalledEndpoint.as_view(),
        name="sentry-extensions-bitbucket-uninstalled",
    ),
    re_path(
        r"^organizations/(?P<organization_id>[^/]+)/webhook/$",
        BitbucketWebhookEndpoint.as_view(),
        name="sentry-extensions-bitbucket-webhook",
    ),
    re_path(
        r"^forge/installation/$",
        BitbucketForgeInstallationEndpoint.as_view(),
        name="sentry-extensions-bitbucket-forge-installation",
    ),
    re_path(
        r"^forge/configure-link/$",
        BitbucketForgeConfigureLinkEndpoint.as_view(),
        name="sentry-extensions-bitbucket-forge-configure-link",
    ),
    re_path(
        r"^forge/push/$",
        BitbucketForgePushEndpoint.as_view(),
        name="sentry-extensions-bitbucket-forge-push",
    ),
    re_path(
        r"^search/(?P<organization_id_or_slug>[^/]+)/(?P<integration_id>\d+)/$",
        BitbucketSearchEndpoint.as_view(),
        name="sentry-extensions-bitbucket-search",
    ),
]
