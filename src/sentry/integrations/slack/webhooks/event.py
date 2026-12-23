from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

import meteorjson as orjson
import sentry_sdk
from django.http.request import QueryDict
from rest_framework.request import Request
from rest_framework.response import Response
from slack_sdk.errors import SlackApiError
from slack_sdk.models.metadata import EventAndEntityMetadata

from sentry import analytics, features, options
from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.base import all_silo_endpoint
from sentry.integrations.messaging.metrics import (
    MessagingInteractionEvent,
    MessagingInteractionType,
    SeerSlackHaltReason,
)
from sentry.integrations.services.integration import integration_service
from sentry.integrations.slack.analytics import SlackIntegrationChartUnfurl
from sentry.integrations.slack.integration import SlackIntegration
from sentry.integrations.slack.message_builder.help import SlackHelpMessageBuilder
from sentry.integrations.slack.message_builder.prompt import (
    LINK_IDENTITY_MESSAGE,
    SlackPromptLinkMessageBuilder,
)
from sentry.integrations.slack.requests.base import SlackDMRequest, SlackRequestError
from sentry.integrations.slack.requests.event import COMMANDS, SlackEventRequest
from sentry.integrations.slack.sdk_client import SlackSdkClient
from sentry.integrations.slack.spec import SlackMessagingSpec
from sentry.integrations.slack.unfurl.handlers import link_handlers, match_link
from sentry.integrations.slack.unfurl.types import LinkType, UnfurlableUrl
from sentry.integrations.slack.views.link_identity import build_linking_url
from sentry.integrations.slack.work_objects.entities import (
    get_work_object_details,
    get_work_object_entities,
)
from sentry.organizations.services.organization import organization_service
from sentry.organizations.services.organization.model import RpcOrganization
from sentry.seer.entrypoints.slack.analytics import SlackSeerAgentConversation
from sentry.seer.entrypoints.slack.mention import has_prompt_content
from sentry.seer.entrypoints.slack.messaging import send_empty_prompt_message
from sentry.seer.entrypoints.slack.tasks import (
    process_mention_for_slack,
    process_reaction_for_slack,
)

from .base import SlackDMEndpoint
from .command import LINK_FROM_CHANNEL_MESSAGE

_logger = logging.getLogger(__name__)

_SEER_STARTING_PROMPTS = [
    {
        "title": "👾  What's breaking right now?",
        "message": "What are the most critical unresolved errors happening in my projects right now?",
    },
    {
        "title": "⚡️  Locate the bottlenecks",
        "message": "Find the slowest endpoints and biggest performance bottlenecks in the last 24 hours.",
    },
    {
        "title": "🛰  Run a diagnostics scan",
        "message": "Give me a full health summary of my projects — top errors, performance trends, and anything that needs attention.",
    },
    {
        "title": "🪐  Weekly mission debrief",
        "message": "Summarize what's broken, improved and any notable changes across my projects over the last 7 days.",
    },
]
_SEER_LOADING_MESSAGES = [
    "Digging through your errors...",
    "Sifting through stack traces...",
    "Blaming the right code...",
    "Following the breadcrumbs...",
    "Asking the stack trace nicely...",
    "Reading between the stack frames...",
    "Hold on, I've seen this one before...",
    "It worked on my machine...",
]
SEER_FEEDBACK_REACTION_PREFIXES = ("+1", "-1")


@all_silo_endpoint  # Only challenge verification is handled at control
class SlackEventEndpoint(SlackDMEndpoint):
    owner = ApiOwner.MESSAGING_INTEGRATIONS
    publish_status = {
        "POST": ApiPublishStatus.PRIVATE,
    }
    """
    XXX(dcramer): a lot of this is copied from sentry-plugins right now, and will need refactoring
    """

    authentication_classes = ()
    permission_classes = ()
    slack_request_class = SlackEventRequest

    def reply(self, slack_request: SlackDMRequest, message: str) -> Response:
        logger_params = {
            "integration_id": slack_request.integration.id,
            "team_id": slack_request.team_id,
            "channel_id": slack_request.channel_id,
            "user_id": slack_request.user_id,
            "channel": slack_request.channel_id,
            "message": message,
        }
        if slack_request.channel_id is None:
            _logger.info("reply.post-message-error", extra=logger_params)
        else:
            client = SlackSdkClient(integration_id=slack_request.integration.id)
            try:
                client.chat_postMessage(channel=slack_request.channel_id, text=message)
            except SlackApiError:
                _logger.info("reply.post-message-error", extra=logger_params)

        return self.respond()

    def link_team(self, slack_request: SlackDMRequest) -> Response:
        return self.reply(slack_request, LINK_FROM_CHANNEL_MESSAGE)

    def unlink_team(self, slack_request: SlackDMRequest) -> Response:
        return self.reply(slack_request, LINK_FROM_CHANNEL_MESSAGE)

    def on_url_verification(self, request: Request, data: Mapping[str, str]) -> Response:
        return self.respond({"challenge": data["challenge"]})

    def prompt_link(self, slack_request: SlackDMRequest) -> None:
        # Composer previews have no message to attach an ephemeral to ("COMPOSER" channel).
        # Slack sends a new link_shared event once the message is posted, and we prompt then.
        if slack_request.dm_data.get("source") == "composer":
            return

        associate_url = build_linking_url(
            integration=slack_request.integration,
            slack_id=slack_request.user_id,
            channel_id=slack_request.channel_id,
            response_url=slack_request.response_url,
        )
        if not slack_request.channel_id:
            return

        payload = {
            "channel": slack_request.channel_id,
            "user": slack_request.user_id,
            "text": LINK_IDENTITY_MESSAGE,
            **SlackPromptLinkMessageBuilder(associate_url).as_payload(),
        }

        logger_params = {
            "integration_id": slack_request.integration.id,
            "team_id": slack_request.team_id,
            "channel_id": slack_request.channel_id,
            "user_id": slack_request.user_id,
            "channel": slack_request.channel_id,
            **payload,
        }

        client = SlackSdkClient(integration_id=slack_request.integration.id)
        if slack_request.user_id is None:
            _logger.warning("prompt_link.post-ephemeral-error", extra=logger_params)
        else:
            try:
                client.chat_postEphemeral(
                    channel=slack_request.channel_id,
                    user=slack_request.user_id,
                    text=LINK_IDENTITY_MESSAGE,
                    **SlackPromptLinkMessageBuilder(associate_url).as_payload(),
                )
            except SlackApiError:
                _logger.warning("prompt_link.post-ephemeral-error", extra=logger_params)

    def on_message(self, request: Request, slack_request: SlackDMRequest) -> Response:
        command = request.data.get("event", {}).get("text", "").lower()
        if slack_request.is_bot() or not command:
            return self.respond()

        payload = {
            "channel": slack_request.channel_id,
            **SlackHelpMessageBuilder(
                command=command,
                integration_id=slack_request.integration.id,
                is_staging=slack_request.is_staging_request(),
            ).as_payload(),
        }
        logger_params = {
            "integration_id": slack_request.integration.id,
            "team_id": slack_request.team_id,
            "channel_id": slack_request.channel_id,
            "user_id": slack_request.user_id,
            "channel": slack_request.channel_id,
            **payload,
        }

        client = SlackSdkClient(integration_id=slack_request.integration.id)
        if slack_request.channel_id is None:
            _logger.warning("on_message.post-message-error", extra=logger_params)
        else:
            try:
                client.chat_postMessage(
                    channel=slack_request.channel_id,
                    **SlackHelpMessageBuilder(
                        command=command,
                        integration_id=slack_request.integration.id,
                        is_staging=slack_request.is_staging_request(),
                    ).as_payload(),
                )
            except SlackApiError:
                _logger.warning("on_message.post-message-error", extra=logger_params)

        return self.respond()

    def _get_unfurlable_links(
        self,
        request: Request,
        slack_request: SlackDMRequest,
        data: dict[str, Any],
        organization: RpcOrganization | None,
        logger_params: dict[str, Any],
    ) -> dict[LinkType, list[UnfurlableUrl]]:
        matches: dict[LinkType, list[UnfurlableUrl]] = defaultdict(list)
        links_seen = set()
        link_types: set[str] = set()
        prompted_link = False
        recorded_chart_prompt = False

        for item in data.get("links", []):
            with MessagingInteractionEvent(
                interaction_type=MessagingInteractionType.PROCESS_SHARED_LINK,
                spec=SlackMessagingSpec(),
            ).capture() as lifecycle:
                try:
                    url = item["url"]
                except Exception:
                    lifecycle.record_failure("Failed to parse link", extra={**logger_params})
                    continue

                link_type, args = match_link(url)

                # Link can't be unfurled
                if link_type is None or args is None:
                    continue

                feature_flag = {
                    LinkType.DISCOVER: "organizations:discover-basic",
                    LinkType.EXPLORE: "organizations:visibility-explore-view",
                }.get(link_type)

                is_chart_link = link_type == LinkType.DASHBOARDS or bool(
                    feature_flag
                    and organization
                    and features.has(feature_flag, organization, actor=request.user)
                )
                # Issue unfurls are rendered with the sharer's access, so an
                # unlinked user gets the linking prompt instead of a preview.
                if (
                    organization
                    and not slack_request.has_identity
                    and (is_chart_link or link_type == LinkType.ISSUES)
                ):
                    if is_chart_link and not recorded_chart_prompt:
                        try:
                            analytics.record(
                                SlackIntegrationChartUnfurl(
                                    organization_id=organization.id,
                                    unfurls_count=0,
                                )
                            )
                        except Exception as e:
                            sentry_sdk.capture_exception(e)
                        recorded_chart_prompt = True

                    # Prompt once per event, but keep unfurling links that don't need an identity.
                    if not prompted_link:
                        self.prompt_link(slack_request)
                        prompted_link = True
                    lifecycle.record_halt(
                        f"{link_type.value} link requires identity", extra={"url": url}
                    )
                    continue

                # `list(args)` only captures keys, so links sharing the same
                # arg shape (explore URLs, dashboard widgets on the same
                # dashboard, etc.) all collided to one marker and only the
                # first survived. Fold each value into the marker — QueryDicts
                # via .urlencode(), everything else as-is — so unique values
                # produce unique markers.
                marker_args = sorted(
                    (k, v.urlencode() if isinstance(v, QueryDict) else v) for k, v in args.items()
                )
                seen_marker = hash(orjson.dumps((link_type, marker_args)).decode())
                if seen_marker in links_seen:
                    continue

                links_seen.add(seen_marker)
                matches[link_type].append(UnfurlableUrl(url=url, args=args))
                link_types.add(getattr(link_type, "value", str(link_type)))

        if len(link_types) > 0:
            sentry_sdk.set_tag("slack.link_type", ",".join(sorted(link_types)))
            sentry_sdk.set_attribute("slack.link_type", ",".join(sorted(link_types)))

        return matches

    def _unfurl_links(
        self, slack_request: SlackDMRequest, matches: dict[LinkType, list[UnfurlableUrl]]
    ) -> dict[str, Any]:
        results: dict[str, Any] = {}
        for link_type, unfurl_data in matches.items():
            results.update(
                link_handlers[link_type].fn(
                    slack_request.integration, unfurl_data, slack_request.user
                )
            )

        # XXX(isabella): we use our message builders to create the blocks for each link to be
        # unfurled, so the original result will include the fallback text string, however, the
        # unfurl endpoint does not accept fallback text.
        for link_info in results.values():
            if "text" in link_info:
                del link_info["text"]

        return results

    def on_link_shared(self, request: Request, slack_request: SlackEventRequest) -> bool:
        """Returns true on success"""

        data = slack_request.data.get("event", {})

        ois = integration_service.get_organization_integrations(
            integration_id=slack_request.integration.id,
            using_replica=options.get("integration_service.get_integration.using_replica"),
            limit=1,
        )
        organization_id = ois[0].organization_id if len(ois) > 0 else None
        organization_context = (
            organization_service.get_organization_by_id(
                id=organization_id,
                user_id=None,
                include_projects=False,
                include_teams=False,
            )
            if organization_id
            else None
        )
        organization = organization_context.organization if organization_context else None

        if organization:
            sentry_sdk.set_tag("organization.slug", organization.slug)
            sentry_sdk.set_attribute("organization.slug", organization.slug)
        identity_user = slack_request.get_identity_user()
        if identity_user:
            sentry_sdk.set_user(
                {
                    "id": str(identity_user.id),
                    "email": identity_user.email,
                    "username": identity_user.username,
                }
            )

        logger_params = {
            "integration_id": slack_request.integration.id,
            "team_id": slack_request.team_id,
            "channel_id": slack_request.channel_id,
            "user_id": slack_request.user_id,
            "channel": slack_request.channel_id,
            "organization_id": organization_id,
            **data,
        }

        # An unfurl may have multiple links to unfurl
        matches = self._get_unfurlable_links(
            request, slack_request, data, organization, logger_params
        )
        # Unfurl each link type
        results = self._unfurl_links(slack_request, matches)
        entities = get_work_object_entities(slack_request=slack_request)
        if not results and not entities:
            return False

        client = SlackSdkClient(integration_id=slack_request.integration.id)
        if entities:
            with MessagingInteractionEvent(
                interaction_type=MessagingInteractionType.UNFURL_WORK_OBJECTS,
                spec=SlackMessagingSpec(),
            ).capture() as lifecycle:
                try:
                    client.chat_unfurl(
                        channel=data["channel"],
                        ts=data["message_ts"],
                        unfurls=results or None,
                        metadata=EventAndEntityMetadata(entities=list(entities)),
                    )
                    return True
                except SlackApiError as e:
                    lifecycle.add_extras(logger_params)
                    if options.get("slack.log-unfurl-payload", False):
                        lifecycle.add_extras(
                            {
                                "unfurls": results,
                                "entities": [entity.to_dict() for entity in entities],
                            }
                        )
                    lifecycle.record_failure(e)
            if not results:
                return False

        # TODO(Leander): Until we replace unfurls entirlely, fall back after a failed Work Object attempt
        with MessagingInteractionEvent(
            interaction_type=MessagingInteractionType.UNFURL_LINK,
            spec=SlackMessagingSpec(),
        ).capture() as lifecycle:
            try:
                client.chat_unfurl(channel=data["channel"], ts=data["message_ts"], unfurls=results)
            except SlackApiError as e:
                lifecycle.add_extras(logger_params)
                if options.get("slack.log-unfurl-payload", False):
                    lifecycle.add_extra("unfurls", results)
                lifecycle.record_failure(e)
                return False

        return True

    def on_entity_details_requested(self, slack_request: SlackEventRequest) -> Response:
        """Fill the Work Object flexpane a user opened from one of our unfurls."""
        with MessagingInteractionEvent(
            interaction_type=MessagingInteractionType.PRESENT_ENTITY_DETAILS,
            spec=SlackMessagingSpec(),
        ).capture() as lifecycle:
            data = slack_request.dm_data
            trigger_id = data.get("trigger_id")
            lifecycle.add_extras(
                {
                    "integration_id": slack_request.integration.id,
                    "external_ref": data.get("external_ref"),
                    "channel_id": slack_request.channel_id,
                }
            )
            if not trigger_id:
                lifecycle.record_halt(SeerSlackHaltReason.MISSING_EVENT_DATA)
                return self.respond()

            details = get_work_object_details(slack_request=slack_request)
            client = SlackSdkClient(integration_id=slack_request.integration.id)
            try:
                client.entity_presentDetails(trigger_id=trigger_id, **details)
            except SlackApiError as e:
                lifecycle.record_failure(e)
        return self.respond()

    def _handle_seer_prompt(
        self,
        slack_request: SlackEventRequest,
        conversation_type: SlackSeerAgentConversation,
    ) -> Response:
        """Shared handler for app mentions and DMs that trigger the Seer Agent."""
        if conversation_type == SlackSeerAgentConversation.DIRECT_MESSAGE:
            interaction_type = MessagingInteractionType.DIRECT_MESSAGE
        else:
            interaction_type = MessagingInteractionType.APP_MENTION

        with MessagingInteractionEvent(
            interaction_type=interaction_type,
            spec=SlackMessagingSpec(),
        ).capture() as lifecycle:
            data = slack_request.data.get("event", {})
            channel_id = data.get("channel")
            text = data.get("text")
            ts = data.get("ts") or data.get("message_ts")
            thread_ts = slack_request.thread_ts or None
            lifecycle.add_extras(
                {
                    "integration_id": slack_request.integration.id,
                    "thread_ts": thread_ts,
                    "channel_id": channel_id,
                    "text": text,
                    "ts": ts,
                }
            )

            organization_id, halt_reason = slack_request.resolve_seer_organization()
            if halt_reason:
                # The control parser route Seer events through `route_slack_seer_event`. It'll send
                # messages about re-installing, checking settings, or linking before proceeding.
                lifecycle.record_halt(halt_reason)
                return self.respond()

            if not organization_id:
                return self.respond()

            installation = slack_request.integration.get_installation(
                organization_id=organization_id
            )
            if not isinstance(installation, SlackIntegration):
                return self.respond()

            if not channel_id or not text or not ts or not slack_request.user_id:
                lifecycle.record_halt(SeerSlackHaltReason.MISSING_EVENT_DATA)
                return self.respond()

            authorizations = slack_request.data.get("authorizations") or []
            bot_user_id = authorizations[0].get("user_id", "") if authorizations else ""

            if not has_prompt_content(text):
                lifecycle.record_halt(SeerSlackHaltReason.EMPTY_PROMPT)
                send_empty_prompt_message(
                    integration_id=slack_request.integration.id,
                    slack_user_id=slack_request.user_id,
                    channel_id=channel_id,
                    thread_ts=thread_ts or ts,
                )
                return self.respond()

            try:
                installation.set_thread_status(
                    channel_id=channel_id,
                    thread_ts=thread_ts or ts,
                    status="is thinking...",
                    loading_messages=_SEER_LOADING_MESSAGES,
                )
            except Exception:
                _logger.exception(
                    "slack.assistant_threads_setStatus.failed",
                    extra={
                        "integration_id": slack_request.integration.id,
                        "channel_id": channel_id,
                        "thread_ts": thread_ts or ts,
                    },
                )

            process_mention_for_slack.apply_async(
                kwargs={
                    "integration_id": slack_request.integration.id,
                    "organization_id": organization_id,
                    "channel_id": channel_id,
                    "ts": ts,
                    "thread_ts": thread_ts,
                    "text": text,
                    "slack_user_id": slack_request.user_id,
                    "bot_user_id": bot_user_id,
                    "attachments": data.get("attachments"),
                    "conversation_type": conversation_type,
                }
            )
            return self.respond()

    def on_app_mention(self, slack_request: SlackEventRequest) -> Response:
        return self._handle_seer_prompt(
            slack_request,
            SlackSeerAgentConversation.APP_MENTION,
        )

    def on_direct_message(self, slack_request: SlackEventRequest) -> Response:
        return self._handle_seer_prompt(
            slack_request,
            SlackSeerAgentConversation.DIRECT_MESSAGE,
        )

    def on_assistant_thread_started(self, slack_request: SlackEventRequest) -> Response:
        """Handle assistant_thread_started events by sending suggested prompts."""
        with MessagingInteractionEvent(
            interaction_type=MessagingInteractionType.ASSISTANT_THREAD_STARTED,
            spec=SlackMessagingSpec(),
        ).capture() as lifecycle:
            lifecycle.add_extra("integration_id", slack_request.integration.id)
            organization_id, halt_reason = slack_request.resolve_seer_organization()
            if halt_reason:
                lifecycle.record_halt(halt_reason)
                return self.respond()

            if not organization_id:
                return self.respond()

            installation = slack_request.integration.get_installation(
                organization_id=organization_id
            )
            if not isinstance(installation, SlackIntegration):
                return self.respond()

            channel_id = slack_request.channel_id
            thread_ts = slack_request.thread_ts
            assistant_thread = slack_request.data.get("event", {}).get("assistant_thread", {})

            lifecycle.add_extras(
                {
                    "channel_id": channel_id,
                    "thread_ts": thread_ts,
                    "context": assistant_thread.get("context"),
                    "organization_id": organization_id,
                }
            )

            if not channel_id or not thread_ts:
                lifecycle.record_halt(SeerSlackHaltReason.MISSING_EVENT_DATA)
                return self.respond()

            try:
                installation.set_suggested_prompts(
                    channel_id=channel_id,
                    thread_ts=thread_ts,
                    title="Hi there! I'm Seer, Sentry's AI assistant. How can I help?",
                    prompts=_SEER_STARTING_PROMPTS,
                )
            except Exception:
                _logger.exception(
                    "slack.assistant_thread_started.set_suggested_prompts_failed",
                    extra={
                        "integration_id": slack_request.integration.id,
                        "channel_id": channel_id,
                        "thread_ts": thread_ts,
                    },
                )

            return self.respond()

    def on_reaction_added(self, slack_request: SlackEventRequest) -> Response:
        """Handle reaction_added events for Seer agent message feedback."""
        with MessagingInteractionEvent(
            interaction_type=MessagingInteractionType.REACTION_ADDED,
            spec=SlackMessagingSpec(),
        ).capture() as lifecycle:
            data = slack_request.data.get("event", {})
            item = data.get("item", {})
            reaction = data.get("reaction", "")
            item_user = data.get("item_user", "")
            channel_id = item.get("channel", "")
            message_ts = item.get("ts", "")

            if item.get("type") != "message":
                return self.respond()

            if not reaction.startswith(SEER_FEEDBACK_REACTION_PREFIXES):
                return self.respond()

            authorizations = slack_request.data.get("authorizations", [])
            if not authorizations:
                return self.respond()

            bot_user_id = authorizations[0].get("user_id", "")
            if not bot_user_id:
                return self.respond()

            if item_user != bot_user_id:
                return self.respond()

            lifecycle.add_extras(
                {
                    "integration_id": slack_request.integration.id,
                    "reaction": reaction,
                    "channel_id": channel_id,
                    "message_ts": message_ts,
                }
            )
            if not channel_id or not message_ts or not slack_request.user_id:
                lifecycle.record_halt(SeerSlackHaltReason.MISSING_EVENT_DATA)
                return self.respond()

            organization_id, halt_reason = slack_request.resolve_seer_organization()
            if halt_reason:
                lifecycle.record_halt(halt_reason)
                # We should consider telling the user to link their account for feedback to be it.
                return self.respond()

            if not organization_id:
                return self.respond()

            process_reaction_for_slack.apply_async(
                kwargs={
                    "integration_id": slack_request.integration.id,
                    "organization_id": organization_id,
                    "channel_id": channel_id,
                    "message_ts": message_ts,
                    "reaction": reaction,
                    "reactor_slack_user_id": slack_request.user_id,
                }
            )
            return self.respond()

    # TODO(dcramer): implement app_uninstalled and tokens_revoked
    def post(self, request: Request) -> Response:
        try:
            slack_request: SlackEventRequest = self.slack_request_class(request)
            slack_request.validate()
        except SlackRequestError as e:
            return self.respond(status=e.status)

        if slack_request.is_challenge():
            return self.on_url_verification(request, slack_request.data)

        sentry_sdk.set_tag("slack.event_type", slack_request.type)
        sentry_sdk.set_attribute("slack.event_type", slack_request.type)

        if slack_request.type == "reaction_added":
            return self.on_reaction_added(slack_request)

        if slack_request.type == "link_shared":
            if self.on_link_shared(request, slack_request):
                return self.respond()

        if slack_request.type == "entity_details_requested":
            return self.on_entity_details_requested(slack_request)

        if slack_request.type == "app_mention":
            return self.on_app_mention(slack_request)

        if slack_request.type == "assistant_thread_started":
            return self.on_assistant_thread_started(slack_request)

        if slack_request.type == "message":
            if slack_request.is_bot():
                return self.respond()

            command, _ = slack_request.get_command_and_args()

            resp: Response | None
            # If we have the assistant scope, we don't want to fallback to commands anymore.
            if slack_request.has_assistant_scope:
                resp = self.on_direct_message(slack_request)
            elif command in COMMANDS:
                resp = super().post_dispatcher(slack_request)
            else:
                resp = self.on_message(request, slack_request)
            if resp:
                return resp

        return self.respond()
