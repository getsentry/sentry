"""The bot scopes the Slack apps request on install."""

from __future__ import annotations

from sentry import options
from sentry.integrations.types import IntegrationProviderSlug


def get_required_slack_scopes(*, provider_key: str) -> frozenset[str]:
    """Bot scopes every install of the given Slack provider is granted."""
    scopes = frozenset(options.get("slack.oauth-required-scopes"))
    if provider_key == IntegrationProviderSlug.SLACK_STAGING.value:
        scopes |= frozenset(options.get("slack-staging.additional-oauth-required-scopes"))
    return scopes


def get_optional_slack_scopes(*, provider_key: str) -> frozenset[str]:
    """Bot scopes the installer of the given Slack provider may decline."""
    scopes = frozenset(options.get("slack.oauth-optional-scopes"))
    if provider_key == IntegrationProviderSlug.SLACK_STAGING.value:
        scopes |= frozenset(options.get("slack-staging.additional-oauth-optional-scopes"))
    return scopes
