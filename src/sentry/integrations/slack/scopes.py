"""The bot scopes the Slack apps request on install."""

from __future__ import annotations

from sentry import options
from sentry.integrations.types import IntegrationProviderSlug

_OPTION_PREFIXES = {
    IntegrationProviderSlug.SLACK.value: "slack",
    IntegrationProviderSlug.SLACK_STAGING.value: "slack-staging",
}


def get_required_slack_scopes(*, provider_key: str) -> frozenset[str]:
    """Bot scopes every install of the given Slack provider is granted."""
    return frozenset(options.get(f"{_OPTION_PREFIXES[provider_key]}.oauth-required-scopes"))


def get_optional_slack_scopes(*, provider_key: str) -> frozenset[str]:
    """Bot scopes the installer of the given Slack provider may decline."""
    return frozenset(options.get(f"{_OPTION_PREFIXES[provider_key]}.oauth-optional-scopes"))
