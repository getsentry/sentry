from __future__ import annotations

import logging
from collections import namedtuple
from collections.abc import Mapping, Sequence
from typing import Any, Optional

from django.utils.translation import gettext_lazy as _
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from slack_sdk.web import SlackResponse

from sentry.identity.slack.provider import SlackIdentityProvider
from sentry.integrations.base import (
    FeatureDescription,
    IntegrationData,
    IntegrationFeatures,
    IntegrationInstallation,
    IntegrationMetadata,
    IntegrationProvider,
)
from sentry.integrations.mixins import NotifyBasicMixin
from sentry.integrations.models.integration import Integration
from sentry.integrations.pipeline import IntegrationPipeline
from sentry.integrations.slack import workspace
from sentry.integrations.slack.metrics import translate_slack_api_error
from sentry.integrations.slack.sdk_client import SlackSdkClient
from sentry.integrations.slack.tasks.link_slack_user_identities import link_slack_user_identities
from sentry.integrations.slack.utils.constants import SlackScope
from sentry.integrations.slack.utils.errors import SLACK_SDK_MESSAGE_GONE_ERROR_CATEGORIES
from sentry.integrations.types import IntegrationProviderSlug
from sentry.notifications.platform.provider import (
    IntegrationNotificationClient,
    ProviderThreadingContext,
)
from sentry.notifications.platform.slack.provider import (
    SlackProviderThreadingContext,
    SlackRenderable,
)
from sentry.notifications.platform.target import IntegrationNotificationTarget
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.pipeline.views.base import ApiPipelineSteps
from sentry.shared_integrations.exceptions import IntegrationError
from sentry.utils.http import absolute_uri

_logger = logging.getLogger("sentry.integrations.slack")

Channel = namedtuple("Channel", ["name", "id"])

DESCRIPTION = """
Connect your Sentry organization to one or more Slack workspaces, and start
getting errors right in front of you where all the action happens in your
office!
"""

FEATURES = [
    FeatureDescription(
        """
        Unfurls Sentry URLs directly within Slack, providing you context and
        actionability on issues right at your fingertips. Resolve, ignore, and assign issues with minimal context switching.
        """,
        IntegrationFeatures.CHAT_UNFURL,
    ),
    FeatureDescription(
        """
        Configure rule based Slack notifications to automatically be posted into a
        specific channel. Want any error that's happening more than 100 times a
        minute to be posted in `#critical-errors`? Setup a rule for it!
        """,
        IntegrationFeatures.ALERT_RULE,
    ),
]

metadata = IntegrationMetadata(
    description=_(DESCRIPTION.strip()),
    features=FEATURES,
    author="The Sentry Team",
    noun=_("Workspace"),
    issue_url="https://github.com/getsentry/sentry/issues/new?assignees=&labels=Component:%20Integrations&template=bug.yml&title=Slack%20Integration%20Problem",
    source_url="https://github.com/getsentry/sentry/tree/master/src/sentry/integrations/slack",
    aspects={},
)


class SlackIntegration(
    NotifyBasicMixin,
    IntegrationInstallation,
    IntegrationNotificationClient[SlackRenderable, dict[str, Any]],
):
    def get_client(self) -> SlackSdkClient:
        return SlackSdkClient(integration_id=self.model.id)

    def get_config_data(self) -> Mapping[str, str]:
        metadata_ = self.model.metadata
        # Classic bots had a user_access_token in the metadata.
        default_installation = (
            "classic_bot" if "user_access_token" in metadata_ else "workspace_app"
        )
        return {"installationType": metadata_.get("installation_type", default_installation)}

    def _get_debug_metadata_keys(self) -> list[str]:
        return ["domain_name", "installation_type", "scopes"]

    def send_message(self, channel_id: str, message: str) -> None:
        client = self.get_client()

        try:
            client.chat_postMessage(channel=channel_id, text=message)
        except SlackApiError:
            pass

    def send_notification(
        self, target: IntegrationNotificationTarget, payload: SlackRenderable
    ) -> dict[str, Any]:
        client = self.get_client()
        try:
            response = client.chat_postMessage(
                channel=target.resource_id,
                blocks=payload["blocks"] if len(payload["blocks"]) > 0 else None,
                text=payload["text"],
                attachments=payload.get("attachments"),
                metadata=payload.get("metadata"),
                unfurl_links=False,
                unfurl_media=False,
            )
            return dict(response.data) if isinstance(response.data, dict) else {}
        except SlackApiError as e:
            translate_slack_api_error(e)
            return {}

    def send_notification_with_response(
        self,
        target: IntegrationNotificationTarget,
        payload: SlackRenderable,
        threading_context: ProviderThreadingContext,
    ) -> dict[str, Any]:
        client = self.get_client()

        assert isinstance(threading_context, SlackProviderThreadingContext), (
            "ProviderThreadingContext must be a SlackProviderThreadingContext"
        )
        kwargs: dict[str, Any] = dict(
            channel=target.resource_id,
            blocks=payload["blocks"] if len(payload["blocks"]) > 0 else None,
            text=payload["text"],
            attachments=payload.get("attachments"),
            unfurl_links=False,
            unfurl_media=False,
        )

        if threading_context.thread_ts is not None:
            kwargs["thread_ts"] = threading_context.thread_ts
            if threading_context.reply_broadcast:
                kwargs["reply_broadcast"] = True

        try:
            response = client.chat_postMessage(**kwargs)
            return dict(response.data) if isinstance(response.data, dict) else {}
        except SlackApiError as e:
            translate_slack_api_error(e)
            return {}

    def send_threaded_message(
        self,
        *,
        channel_id: str,
        renderable: SlackRenderable,
        thread_ts: str,
    ) -> SlackResponse | None:
        """Post a message in a thread. Returns the posted message's ts, or None on failure."""
        client = self.get_client()
        try:
            return client.chat_postMessage(
                channel=channel_id,
                blocks=renderable["blocks"] if len(renderable["blocks"]) > 0 else None,
                text=renderable["text"],
                attachments=renderable.get("attachments"),
                thread_ts=thread_ts,
            )
        except SlackApiError as e:
            translate_slack_api_error(e)
            return None

    def send_threaded_ephemeral_message(
        self,
        *,
        slack_user_id: str,
        channel_id: str,
        renderable: SlackRenderable,
        thread_ts: str,
    ) -> SlackResponse | None:
        return workspace.send_threaded_ephemeral_message(
            integration_id=self.model.id,
            channel_id=channel_id,
            renderable=renderable,
            slack_user_id=slack_user_id,
            thread_ts=thread_ts,
        )

    def update_message(
        self,
        *,
        channel_id: str,
        message_ts: str,
        renderable: SlackRenderable,
    ) -> None:
        client = self.get_client()
        metadata = renderable.get("metadata")
        try:
            client.chat_update(
                channel=channel_id,
                ts=message_ts,
                text=renderable["text"],
                blocks=renderable["blocks"] if len(renderable["blocks"]) > 0 else None,
                attachments=renderable.get("attachments"),
                # slack_sdk serializes EventAndEntityMetadata itself, but chat_update's type hint
                # omits it (unlike chat_postMessage's), so it's passed as a dict.
                metadata=metadata.to_dict() if metadata else None,
                unfurl_links=False,
                unfurl_media=False,
            )
        except SlackApiError as e:
            translate_slack_api_error(e, not_found=SLACK_SDK_MESSAGE_GONE_ERROR_CATEGORIES)

    def has_scope(self, scope: SlackScope) -> bool:
        """Check whether this integration was granted the given OAuth scope.

        Logs a warning and returns ``False`` when the scope is missing.
        """
        has_scope = scope in self.model.metadata.get("scopes", [])
        if not has_scope:
            _logger.warning(
                "slack.missing_scope",
                extra={"integration_id": self.model.id, "scope": scope},
            )
        return has_scope

    def has_history_scope(self, channel_id: str) -> bool:
        return workspace.has_history_scope(
            integration_id=self.model.id,
            channel_id=channel_id,
            scopes=self.model.metadata.get("scopes"),
        )

    def get_conversations_info(self, *, channel_id: str) -> dict[str, Any]:
        return workspace.get_conversations_info(integration_id=self.model.id, channel_id=channel_id)

    def get_thread_history(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        latest: str | None = None,
        oldest: str | None = None,
        inclusive: bool | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        return workspace.get_thread_history(
            integration_id=self.model.id,
            channel_id=channel_id,
            thread_ts=thread_ts,
            scopes=self.model.metadata.get("scopes"),
            latest=latest,
            oldest=oldest,
            inclusive=inclusive,
            limit=limit,
        )

    def set_thread_status(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        status: str,
        loading_messages: Optional[list[str]] = None,
    ) -> None:
        """
        Set a status indicator in a Slack assistant thread (e.g. "Thinking...").
        The status auto-clears when the bot sends a reply, or after 2 minutes.

        Sending an empty status message will clear the status indicator.
        """
        client = self.get_client()
        try:
            client.assistant_threads_setStatus(
                channel_id=channel_id,
                thread_ts=thread_ts,
                status=status,
                loading_messages=loading_messages,
            )
        except SlackApiError:
            _logger.warning(
                "slack.set_thread_status.error",
                extra={"channel_id": channel_id, "thread_ts": thread_ts},
            )

    def _can_react(self) -> bool:
        # Staging app only.
        return (
            self.model.provider == IntegrationProviderSlug.SLACK_STAGING.value
            and self.has_scope(SlackScope.REACTIONS_WRITE)
        )

    def add_reaction(self, *, channel_id: str, message_ts: str, name: str) -> None:
        """Add a reaction to a message. Staging app only, and only with reactions:write."""
        if not self._can_react():
            return
        try:
            self.get_client().reactions_add(channel=channel_id, timestamp=message_ts, name=name)
        except SlackApiError:
            _logger.warning(
                "slack.add_reaction.error",
                extra={"channel_id": channel_id, "message_ts": message_ts, "reaction": name},
            )

    def remove_reaction(self, *, channel_id: str, message_ts: str, name: str) -> None:
        """Remove the bot's reaction from a message. Staging app only, and only with reactions:write."""
        if not self._can_react():
            return
        try:
            self.get_client().reactions_remove(channel=channel_id, timestamp=message_ts, name=name)
        except SlackApiError:
            _logger.warning(
                "slack.remove_reaction.error",
                extra={"channel_id": channel_id, "message_ts": message_ts, "reaction": name},
            )

    def set_suggested_prompts(
        self,
        *,
        channel_id: str,
        thread_ts: str,
        prompts: Sequence[dict[str, str]],
        title: str = "",
    ) -> None:
        """
        Set suggested prompts in a Slack assistant thread.

        Each prompt is a dict with ``title`` (display label) and ``message``
        (the text sent when clicked).  Slack allows a maximum of 4 prompts.
        """
        client = self.get_client()
        try:
            client.assistant_threads_setSuggestedPrompts(
                channel_id=channel_id,
                thread_ts=thread_ts,
                title=title,
                prompts=list(prompts),
            )
        except SlackApiError:
            _logger.warning(
                "slack.set_suggested_prompts.error",
                extra={"channel_id": channel_id, "thread_ts": thread_ts},
            )


class SlackIntegrationProvider(IntegrationProvider):
    key = IntegrationProviderSlug.SLACK.value
    name = "Slack"
    metadata = metadata
    features = frozenset([IntegrationFeatures.CHAT_UNFURL, IntegrationFeatures.ALERT_RULE])
    integration_cls = SlackIntegration

    # some info here: https://api.slack.com/authentication/quickstart
    # If you're adding a new scope to perform an action,
    # you must check whether the user's app installation has the appropriate scope.
    # This is because they may have an outdated installation of the Slack App without the new scope.
    identity_oauth_scopes = frozenset(
        [
            "channels:read",
            SlackScope.CHANNELS_HISTORY,
            "groups:read",
            SlackScope.GROUPS_HISTORY,
            "users:read",
            "chat:write",
            "links:read",
            "links:write",
            "team:read",
            "im:read",
            "im:history",
            "chat:write.public",
            "chat:write.customize",
            "commands",
            SlackScope.APP_MENTIONS_READ,
        ]
    )
    # Stage new scopes here to test them via SlackStagingIntegrationProvider
    # (which unions these into its install scopes) before promoting to
    # identity_oauth_scopes. Empty in steady state.
    staging_oauth_scopes: frozenset[str] = frozenset([SlackScope.REACTIONS_WRITE])
    user_scopes = frozenset(
        [
            "links:read",
            "users:read",
            "users:read.email",
        ]
    )

    def _get_oauth_scopes(self) -> frozenset[str]:
        """
        Returns the OAuth scopes to request during installation.
        """
        return self.identity_oauth_scopes

    setup_url_path = "/extensions/slack/setup/"

    def _make_identity_provider(self) -> SlackIdentityProvider:
        return SlackIdentityProvider(
            oauth_scopes=self._get_oauth_scopes(),
            redirect_url=absolute_uri(self.setup_url_path),
        )

    def get_pipeline_api_steps(self) -> ApiPipelineSteps[IntegrationPipeline]:
        provider = self._make_identity_provider()
        return [
            provider.make_oauth_api_step(
                bind_key="oauth_data",
                extra_authorize_params={"user_scope": " ".join(self.user_scopes)},
            ),
        ]

    def _get_team_info(self, access_token: str) -> Any:
        # Manually add authorization since this method is part of slack installation

        # first try with new SDK client (not attached to integration)
        try:
            client = WebClient(token=access_token)
            sdk_response = client.team_info()

            return sdk_response.get("team")
        except SlackApiError:
            _logger.warning("slack.install.team-info.error")
            raise IntegrationError("Could not retrieve Slack team information.")

    def build_integration(self, state: Mapping[str, Any]) -> IntegrationData:
        data = state["oauth_data"]
        assert data["ok"]

        access_token = data["access_token"]
        # bot apps have a different response format
        # see: https://api.slack.com/authentication/quickstart#installing
        user_id_slack = data["authed_user"]["id"]
        team_name = data["team"]["name"]
        team_id = data["team"]["id"]

        # Use actual granted scopes from Slack's OAuth response
        granted_scopes_str = data.get("scope")  # "channels:read,links:write,..."
        # If we did not get scopes from data, be conservative and use only the old permissions without extensions
        scopes = granted_scopes_str.split(",") if granted_scopes_str else self.identity_oauth_scopes
        team_data = self._get_team_info(access_token)

        metadata = {
            "access_token": access_token,
            "scopes": sorted(scopes),
            "icon": team_data["icon"]["image_132"],
            "domain_name": team_data["domain"] + ".slack.com",
            "installation_type": "born_as_bot",
        }

        return {
            "name": team_name,
            "external_id": team_id,
            "metadata": metadata,
            "user_identity": {
                "type": IntegrationProviderSlug.SLACK.value,
                "external_id": user_id_slack,
                "scopes": [],
                "data": {},
            },
        }

    def post_install(
        self,
        integration: Integration,
        organization: RpcOrganization,
        *,
        extra: dict[str, Any],
    ) -> None:
        """
        Create Identity records for an organization's users if their emails match in Sentry and Slack
        """
        run_args = {
            "integration_id": integration.id,
            "organization_id": organization.id,
        }
        link_slack_user_identities.apply_async(kwargs=run_args)
