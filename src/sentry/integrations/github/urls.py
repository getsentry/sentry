from django.urls import re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from sentry.web.frontend.react_page import GenericReactPageView

from .install_session_views import GithubInstallSessionConfirmView
from .installation import GitHubIntegrationsInstallationEndpoint
from .search import GithubSharedSearchEndpoint
from .webhook import GitHubIntegrationsWebhookEndpoint

urlpatterns = [
    re_path(
        r"^webhook/$",
        GitHubIntegrationsWebhookEndpoint.as_view(),
        name="sentry-integration-github-webhook",
    ),
    re_path(
        r"^installation/(?P<installation_id>\d+)/$",
        GitHubIntegrationsInstallationEndpoint.as_view(),
        name="sentry-integration-github-installation",
    ),
    re_path(
        r"^search/(?P<organization_id_or_slug>[^/]+)/(?P<integration_id>\d+)/$",
        GithubSharedSearchEndpoint.as_view(),
        name="sentry-integration-github-search",
    ),
    re_path(
        r"^install-sessions/(?P<session_id>[^/]+)/$",
        never_cache(require_safe(GenericReactPageView.as_view(auth_required=False))),
        name="sentry-github-install-session",
    ),
    re_path(
        r"^install-sessions/(?P<session_id>[^/]+)/confirm/$",
        GithubInstallSessionConfirmView.as_view(),
        name="sentry-github-install-session-confirm",
    ),
]
