"""The bot scopes the Slack apps request on install, and the features that need them."""

from __future__ import annotations

from typing import NamedTuple

from sentry import options
from sentry.integrations.constants import SlackScope
from sentry.integrations.types import IntegrationProviderSlug


class SlackScopeFeature(NamedTuple):
    key: str
    description: str


# What reinstalling unlocks, shown in the upgrade modal when a required scope here is
# missing. Ordered as the modal lists them.
SLACK_SCOPE_FEATURES: dict[str, SlackScopeFeature] = {
    SlackScope.APP_MENTIONS_READ: SlackScopeFeature(
        key="seer_mentions",
        description="Mention @Sentry in Slack to ask any questions and investigate issues.",
    ),
    SlackScope.ASSISTANT_WRITE: SlackScopeFeature(
        key="seer_direct_messages",
        description="Message Sentry directly in Slack to ask questions and investigate issues.",
    ),
}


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


def get_missing_required_slack_scopes(
    *, provider_key: str, granted_scopes: list[str] | None
) -> frozenset[str]:
    """Required scopes an install lacks, so it has to reinstall to get them."""
    return get_required_slack_scopes(provider_key=provider_key) - set(granted_scopes or [])
