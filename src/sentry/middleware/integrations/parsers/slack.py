from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from typing import Any, TypeGuard
from urllib.parse import parse_qs

import meteorjson as orjson
import sentry_sdk
from django.core.cache import cache
from django.http import HttpRequest
from django.http.response import HttpResponse, HttpResponseBase
from rest_framework import status
from rest_framework.request import Request
from slack_sdk.errors import SlackApiError

from sentry.hybridcloud.mailbox import MailboxName
from sentry.hybridcloud.outbox.category import WebhookProviderIdentifier
from sentry.hybridcloud.services.organization_mapping.model import RpcOrganizationMapping
from sentry.integrations.messaging import commands
from sentry.integrations.middleware.hybrid_cloud.parser import (
    BaseRequestParser,
    create_async_request_payload,
)
from sentry.integrations.models.integration import Integration
from sentry.integrations.slack.message_builder.routing import SlackRoutingData, decode_action_id
from sentry.integrations.slack.message_builder.types import SlackAction
from sentry.integrations.slack.requests.action import SlackActionRequest
from sentry.integrations.slack.requests.base import SlackRequest, SlackRequestError
from sentry.integrations.slack.requests.command import SlackCommandRequest
from sentry.integrations.slack.requests.event import SlackEventRequest, is_event_challenge
from sentry.integrations.slack.sdk_client import SlackSdkClient
from sentry.integrations.slack.views import SALT
from sentry.integrations.slack.views.link_identity import SlackLinkIdentityView
from sentry.integrations.slack.views.link_team import SlackLinkTeamView
from sentry.integrations.slack.views.unlink_identity import SlackUnlinkIdentityView
from sentry.integrations.slack.views.unlink_team import SlackUnlinkTeamView
from sentry.integrations.slack.webhooks.action import (
    NOTIFICATION_SETTINGS_ACTION_OPTIONS,
    UNFURL_ACTION_OPTIONS,
    SlackActionEndpoint,
)
from sentry.integrations.slack.webhooks.base import SlackDMEndpoint
from sentry.integrations.slack.webhooks.command import SlackCommandsEndpoint
from sentry.integrations.slack.webhooks.event import SlackEventEndpoint
from sentry.integrations.slack.webhooks.options_load import SlackOptionsLoadEndpoint
from sentry.integrations.slack.work_objects.base import parse_external_ref, parse_work_object_url
from sentry.integrations.types import EXTERNAL_PROVIDERS, ExternalProviders
from sentry.middleware.integrations.tasks import (
    convert_to_async_slack_response,
    route_slack_seer_event,
)
from sentry.types.cell import Cell
from sentry.utils import json, metrics
from sentry.utils.signing import unsign

logger = logging.getLogger(__name__)

ACTIONS_ENDPOINT_ALL_SILOS_ACTIONS = UNFURL_ACTION_OPTIONS + NOTIFICATION_SETTINGS_ACTION_OPTIONS

SLACK_WEBHOOK_METRIC_EVENT_TYPES = frozenset(
    [
        "app_mention",
        "assistant_thread_started",
        "entity_details_requested",
        "link_shared",
        "message",
        "reaction_added",
    ]
)

# Slack retries for ~5 minutes after http_timeout; keep keys long enough to cover that window.
SEER_SLACK_EVENT_DEDUP_TTL = 60 * 60


class SlackRequestParser(BaseRequestParser):
    provider = EXTERNAL_PROVIDERS[ExternalProviders.SLACK]  # "slack"
    webhook_identifier = WebhookProviderIdentifier.SLACK
    response_url: str | None = None
    action_option: str | None = None
    slack_request: SlackRequest | None = None

    control_classes = [
        SlackLinkIdentityView,
        SlackUnlinkIdentityView,
    ]

    webhook_endpoints = [
        SlackCommandsEndpoint,
        SlackActionEndpoint,
        SlackEventEndpoint,
        SlackOptionsLoadEndpoint,
    ]
    """
    Endpoints which provide integration info in the request headers.
    See: `src/sentry/integrations/slack/webhooks`
    """

    django_views = [
        SlackLinkTeamView,
        SlackUnlinkTeamView,
        SlackLinkIdentityView,
        SlackUnlinkIdentityView,
    ]
    """
    Views which contain integration info in query params
    See: `src/sentry/integrations/slack/views`
    """

    def build_loading_modal(self, external_id: str, title: str) -> dict[str, Any]:
        return {
            "type": "modal",
            "external_id": external_id,
            "title": {"type": "plain_text", "text": title},
            "blocks": [
                {
                    "type": "section",
                    "block_id": "loading_block",
                    "text": {"type": "mrkdwn", "text": "Loading..."},
                }
            ],
        }

    def parse_slack_payload(self, request: HttpRequest) -> tuple[dict[str, str], str]:
        try:
            decoded_body = parse_qs(request.body.decode(encoding="utf-8"))
            payload_list = decoded_body.get("payload")

            if not payload_list or not isinstance(payload_list, list) or len(payload_list) != 1:
                raise ValueError(
                    "Error parsing Slack payload: 'payload' not found or not a list of length 1"
                )

            payload = json.loads(payload_list[0])

            # Extract action_ts from the payload
            # we need to grab the action_ts to use as the external_id for the loading modal
            # https://api.slack.com/reference/interaction-payloads/block-actions
            actions = payload.get("actions", None)
            if not actions or not isinstance(actions, list):
                raise ValueError("Error parsing Slack payload: 'actions' not found")
            if len(actions) != 1:
                raise ValueError("Error parsing Slack payload: 'actions' not a list of length 1")

            (action,) = actions  # we only expect one action in the list
            action_ts = action.get("action_ts")
            if action_ts is None:
                raise ValueError("Error parsing Slack payload: 'action_ts' not found in 'actions'")
            return payload, action_ts

        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
            raise ValueError(f"Error parsing Slack payload: {str(e)}")

    def handle_dialog(self, request: HttpRequest, action: str, title: str) -> None:
        payload, action_ts = self.parse_slack_payload(request)

        integration = self.integration_for_request()
        if not integration:
            raise ValueError("integration not found")

        slack_client = SlackSdkClient(integration_id=integration.id)
        loading_modal = self.build_loading_modal(action_ts, title)

        try:
            slack_client.views_open(
                trigger_id=payload["trigger_id"],
                view=loading_modal,
            )
        except SlackApiError:
            logger_params = {
                "integration_id": integration.id,
                "action": action,
            }
            logger.info("slack.control.view.open.failure", extra=logger_params)

    def get_async_cell_response(self, cells: Sequence[Cell]) -> HttpResponseBase:
        if self.response_url is None:
            return self.get_response_from_control_silo()

        CONTROL_RESPONSE_ACTIONS = {
            "resolve_dialog": lambda request, action: self.handle_dialog(
                request, action, "Resolve Issue"
            ),
            "archive_dialog": lambda request, action: self.handle_dialog(
                request, action, "Archive Issue"
            ),
            # Add more actions here, ie for buttons in modal
        }

        integration = self.integration_for_request()

        # if we are able to  send a response to Slack from control itself to beat the 3 second timeout, we should do so
        try:
            if self.action_option in CONTROL_RESPONSE_ACTIONS:
                CONTROL_RESPONSE_ACTIONS[self.action_option](self.request, self.action_option)
        except ValueError:
            logger.warning(
                "slack.control.response.error",
                extra={
                    "integration_id": integration and integration.id,
                    "action": self.action_option,
                },
            )

        convert_to_async_slack_response.apply_async(
            kwargs={
                "cell_names": [r.name for r in cells],
                "payload": create_async_request_payload(self.request),
                "response_url": self.response_url,
            }
        )

        # Return a 200 OK response to Slack even if we rendered the modal b/c we are sending an async response
        return HttpResponse(status=status.HTTP_200_OK)

    def get_integration_from_request(self) -> Integration | None:
        if self.view_class in self.webhook_endpoints:
            # We need convert the raw Django request to a Django Rest Framework request
            # since that's the type the SlackRequest expects
            drf_request: Request = SlackDMEndpoint().initialize_request(self.request)
            slack_request = self.view_class.slack_request_class(drf_request)
            try:
                slack_request.authorize()
                slack_request.validate_integration()
            except SlackRequestError as error:
                logger.info(
                    "slack.validation_error", extra={"path": self.request.path, "error": error}
                )
                return None
            self.slack_request = slack_request
            self.response_url = slack_request.response_url
            return Integration.objects.get_or_none(id=slack_request.integration.id)

        elif self.view_class in self.django_views:
            # Parse the signed params to identify the associated integration
            params = unsign(self.match.kwargs["signed_params"], salt=SALT)
            return Integration.objects.get_or_none(id=params["integration_id"])

        return None

    @staticmethod
    def _filter_to_seer_organization(
        slack_request: SlackCommandRequest, organizations: list[RpcOrganizationMapping]
    ) -> list[RpcOrganizationMapping]:
        """The organization a Seer conversation the user starts would run in, so a command about
        Seer reaches that organization's cell."""
        # With one cell there's nothing to choose, so skip lookups that delay Slack's reply.
        if len({org.cell_name for org in organizations}) <= 1:
            return organizations
        try:
            organization_id, _ = slack_request.resolve_seer_organization()
        except Exception:
            logger.exception("slack.control.seer_organization_failed")
            return organizations
        seer_organization = next((org for org in organizations if org.id == organization_id), None)
        return [seer_organization] if seer_organization else organizations

    def filter_organizations_from_request(
        self,
        organizations: list[RpcOrganizationMapping],
    ) -> list[RpcOrganizationMapping]:
        """
        For linking/unlinking teams, we can target specific organizations if the user provides it
        as an additional argument. If not, we'll pick from all the organizations, which might fail.
        """

        if not self.slack_request:
            return organizations

        if self.view_class == SlackCommandsEndpoint and isinstance(
            self.slack_request, SlackCommandRequest
        ):
            cmd_input = self.slack_request.get_command_input()

            # For both linking/unlinking teams, the organization slug is found in the same place
            org_input = None
            if commands.LINK_TEAM.command_slug.does_match(cmd_input):
                org_input = cmd_input.adjust(commands.LINK_TEAM.command_slug)
            elif commands.UNLINK_TEAM.command_slug.does_match(cmd_input):
                org_input = cmd_input.adjust(commands.UNLINK_TEAM.command_slug)
            elif commands.SET_DEFAULT_ORG.command_slug.does_match(cmd_input):
                org_input = cmd_input.adjust(commands.SET_DEFAULT_ORG.command_slug)
            elif commands.SEER_CHAT_MODEL.command_slug.does_match(cmd_input):
                return self._filter_to_seer_organization(self.slack_request, organizations)
            if not org_input or not org_input.arg_values:
                return organizations

            linking_organization_slug = org_input.arg_values[0]
            linking_organization = next(
                (org for org in organizations if org.slug == linking_organization_slug), None
            )
            if linking_organization:
                logger.info(
                    "slack.control.routed_to_organization",
                    extra={"view_class": self.view_class},
                )
                return [linking_organization]

        elif self.view_class in [SlackActionEndpoint, SlackOptionsLoadEndpoint]:
            if self.view_class == SlackActionEndpoint:
                actions = self.slack_request.data.get("actions", [])
                action_ids: list[str] = [
                    action["action_id"] for action in actions if action.get("action_id")
                ]
            elif self.view_class == SlackOptionsLoadEndpoint:
                action_ids = [self.slack_request.data.get("action_id", "")]

            decoded_actions: list[SlackRoutingData] = [
                decode_action_id(action_id) for action_id in action_ids
            ]
            decoded_organization_ids = {
                action.organization_id for action in decoded_actions if action.organization_id
            }
            if len(decoded_organization_ids) > 1:
                # We shouldn't be encoding multiple organizations into the actions within a single
                # message, but if we do -- log it so we can look into it.
                logger.info(
                    "slack.control.multiple_organizations",
                    extra={
                        "integration_id": self.slack_request.integration.id,
                        "organization_ids": list(decoded_organization_ids),
                        "action_ids": action_ids,
                    },
                )

            action_organization = next(
                (org for org in organizations if org.id in decoded_organization_ids), None
            )
            if action_organization:
                logger.info(
                    "slack.control.routed_to_organization",
                    extra={"view_class": self.view_class},
                )
                return [action_organization]

        elif self.view_class == SlackEventEndpoint and isinstance(
            self.slack_request, SlackEventRequest
        ):
            work_object_organization = self._get_work_object_organization(
                self.slack_request, organizations
            )
            if work_object_organization:
                logger.info(
                    "slack.control.routed_to_organization",
                    extra={"view_class": self.view_class, "event_type": self.slack_request.type},
                )
                return [work_object_organization]

        return organizations

    def _get_work_object_organization(
        self, slack_request: SlackEventRequest, organizations: list[RpcOrganizationMapping]
    ) -> RpcOrganizationMapping | None:
        """
        A Work Object flexpane is filled by the cell holding its organization, which may not be
        the first cell the integration is installed in.
        """
        if slack_request.type != "entity_details_requested":
            return None
        parsed_ref = parse_external_ref(slack_request.dm_data.get("external_ref"))
        if parsed_ref is None:
            return None
        return next((org for org in organizations if org.id == parsed_ref["organization_id"]), None)

    def _queue_work_object_unfurls(
        self, slack_request: SlackEventRequest, first_cell: Cell
    ) -> None:
        """
        Work Object links for orgs in other cells are unfurled by a copy of the event sent to
        those cells. Each cell only unfurls links for orgs it holds, and Slack keeps the unfurls
        from each `chat.unfurl` call, so the cells don't overwrite each other.
        """
        slugs = {
            parsed["organization_slug"]
            for url in slack_request.links
            if (parsed := parse_work_object_url(url)) is not None
        }
        if not slugs:
            return
        organizations = [
            org for org in self.get_organizations_from_integration() if org.slug in slugs
        ]
        if not organizations:
            return
        other_cells = [
            cell
            for cell in self.get_cells_from_organizations(organizations)
            if cell.name != first_cell.name
        ]
        if not other_cells:
            return
        logger.info(
            "slack.control.work_object_unfurls_queued",
            extra={
                "integration_id": slack_request.integration.id,
                "cells": [cell.name for cell in other_cells],
            },
        )
        self.get_response_from_webhookpayload(
            cells=other_cells,
            mailbox=MailboxName(provider=self.provider, subject=str(slack_request.integration.id)),
            integration_id=slack_request.integration.id,
        )

    def _is_seer_agent_request(
        self, slack_request: SlackRequest | None
    ) -> TypeGuard[SlackEventRequest]:
        return (
            self.view_class == SlackEventEndpoint
            and isinstance(slack_request, SlackEventRequest)
            and slack_request.is_seer_agent_request
        )

    @staticmethod
    def _seer_slack_event_cache_key(event_id: str) -> str:
        return f"slack.control.seer_event:{event_id}"

    def _claim_seer_slack_event(self, slack_request: SlackEventRequest) -> bool:
        """Atomically claim a Slack event_id so Seer routing runs at most once.

        Uses ``cache.add`` (Redis ``SET key NX EX`` / test-and-set). Concurrent
        redeliveries of the same event_id race here: exactly one caller gets
        True and schedules routing; the rest get False and ACK without work.
        A get-then-set would race — do not replace this with ``cache.get`` /
        ``cache.set``.

        Returns True if this delivery should schedule routing. Missing event_ids
        cannot be deduped, so they always proceed (and are logged — Slack's
        ``event_callback`` envelope always includes ``event_id``; only
        ``url_verification`` omits it, and that is handled earlier).
        """
        event_id = slack_request.data.get("event_id")
        log_extra = {
            "integration_id": slack_request.integration.id,
            "event_type": slack_request.type,
            "event_id": event_id,
        }

        if not event_id:
            logger.info("slack.control.seer_event.missing_event_id", extra=log_extra)
            return True

        if not cache.add(
            self._seer_slack_event_cache_key(event_id),
            1,
            timeout=SEER_SLACK_EVENT_DEDUP_TTL,
        ):
            logger.info("slack.control.seer_event.duplicate_skipped", extra=log_extra)
            metrics.incr(
                "hybrid_cloud.integration_control.slack.seer_event.duplicate_skipped",
                sample_rate=1.0,
            )
            return False

        return True

    def _release_seer_slack_event_claim(self, slack_request: SlackEventRequest) -> None:
        """Drop the dedupe claim so a Slack retry can re-schedule routing.

        Only deletes when the claim key would have been written (event_id
        present). Call after ``apply_async`` fails — otherwise the TTL window
        ACKs retries as duplicates and Seer never runs.
        """
        event_id = slack_request.data.get("event_id")
        if not event_id:
            return

        cache.delete(self._seer_slack_event_cache_key(event_id))

    def _get_metric_event_type(self) -> str:
        """Slack event type behind this request, or "none" when it carries no type.

        SlackRequest itself defines no `type`, and options-load requests don't add one.
        """
        event_type = getattr(self.slack_request, "type", None)
        if event_type is None:
            return "none"

        return event_type if event_type in SLACK_WEBHOOK_METRIC_EVENT_TYPES else "other"

    def _record_response_time(self, status_code: int | str) -> None:
        """
        Record how long Slack waited on us, measured from the timestamp Slack stamped
        on the request to the moment we finish handling it. Unlike an in-app timer this
        includes transit time, so it's comparable to Slack's 3 second timeout.
        """
        raw_timestamp = self.request.META.get("HTTP_X_SLACK_REQUEST_TIMESTAMP")
        if raw_timestamp is None:
            return

        try:
            # Slack sends whole Unix seconds, so this delta has ~1s of granularity.
            sent_at = int(raw_timestamp)
        except ValueError:
            logger.info(
                "slack.control.invalid_request_timestamp",
                extra={"path": self.request.path, "timestamp": raw_timestamp},
            )
            return

        elapsed = time.time() - sent_at
        metrics.timing(
            "hybrid_cloud.integration_control.slack.response_time",
            elapsed,
            tags={
                # SlackStagingRequestParser inherits this, so keep the two apart.
                "provider": self.provider,
                "url_name": self.match.url_name,
                "status_code": status_code,
                "event_type": self._get_metric_event_type(),
            },
            sample_rate=1.0,
        )

    def get_response(self) -> HttpResponseBase:
        try:
            response = self._get_response()
        except Exception:
            # The final status code is decided further up the stack.
            self._record_response_time("error")
            raise

        self._record_response_time(response.status_code)

        return response

    def _get_response(self) -> HttpResponseBase:
        """
        Slack Webhook Requests all require synchronous responses.
        """
        if self.view_class in self.control_classes:
            return self.get_response_from_control_silo()

        # Handle event interactions challenge request
        data = None
        try:
            data = orjson.loads(self.request.body)
        except orjson.JSONDecodeError:
            pass
        if data and is_event_challenge(data):
            return self.get_response_from_control_silo()

        try:
            cells = self.get_cells_from_organizations()
        except Integration.DoesNotExist:
            # Alert, as there may be a misconfiguration issue
            sentry_sdk.capture_exception()
            return self.get_default_missing_integration_response()

        if len(cells) == 0:
            # Swallow this exception, as this is likely due to a user removing
            # their org's slack integration, and slack will continue to retry
            # this request until it succeeds.
            return HttpResponse(status=status.HTTP_202_ACCEPTED)

        if self._is_seer_agent_request(self.slack_request):
            # Claim late — after validation/cell resolution, immediately before the
            # side-effect of scheduling — so Slack http_timeout redeliveries of the
            # same event_id don't trigger duplicate Seer replies.
            if not self._claim_seer_slack_event(self.slack_request):
                return HttpResponse(status=status.HTTP_200_OK)

            log_extra = {
                "integration_id": self.slack_request.integration.id,
                "event_type": self.slack_request.type,
                "event_id": self.slack_request.data.get("event_id"),
            }
            try:
                route_slack_seer_event.apply_async(
                    kwargs={
                        "payload": create_async_request_payload(self.request),
                        "integration_id": self.slack_request.integration.id,
                        "slack_user_id": self.slack_request.user_id,
                        "channel_id": self.slack_request.channel_id,
                        "thread_ts": self.slack_request.thread_ts,
                        "message_ts": self.slack_request.dm_data.get("ts", ""),
                        "event_type": self.slack_request.dm_data.get("type", ""),
                        "message_text": self.slack_request.text,
                    }
                )
            except Exception:
                # Claim committed but enqueue didn't — release so Slack's retry can
                # re-claim rather than ACKing as a duplicate for the TTL window.
                self._release_seer_slack_event_claim(self.slack_request)
                metrics.incr(
                    "hybrid_cloud.integration_control.slack.seer_event.enqueue_failed",
                    sample_rate=1.0,
                )
                logger.exception("slack.control.seer_event.enqueue_failed", extra=log_extra)
                raise

            logger.info("slack.control.seer_event.routing_scheduled", extra=log_extra)
            return HttpResponse(status=status.HTTP_200_OK)

        if self.view_class == SlackActionEndpoint and isinstance(
            self.slack_request, SlackActionRequest
        ):
            self.response_url = self.slack_request.response_url
            # Resolve/archive modal submissions omit the top-level response_url. When opening
            # the modal, we retain the original message's URL in callback_data. Recover it so
            # the routing below queues cell processing and returns a response to Slack immediately,
            # rather than waiting for the resolve/archive process to complete.
            if not self.response_url and self.slack_request.type == "view_submission":
                callback_data = self.slack_request.callback_data
                if callback_data.get("issue"):
                    self.response_url = callback_data.get("orig_response_url")
            self.action_option, self.action_id = SlackActionEndpoint.get_action_option(
                slack_request=self.slack_request
            )

            if self.action_id == SlackAction.LINK_IDENTITY.value:
                return self.get_response_from_control_silo()

            # All actions other than those below are sent to every cell
            if self.action_option not in ACTIONS_ENDPOINT_ALL_SILOS_ACTIONS:
                return (
                    self.get_async_cell_response(cells=cells)
                    if self.response_url
                    else self.get_response_from_all_cells()
                )

        if (
            self.view_class == SlackEventEndpoint
            and isinstance(self.slack_request, SlackEventRequest)
            and self.slack_request.type == "link_shared"
        ):
            self._queue_work_object_unfurls(self.slack_request, first_cell=cells[0])

        # Slack webhooks can only receive one synchronous call/response, as there are many
        # places where we post to slack on their webhook request. This would cause multiple
        # calls back to slack for every cell we forward to.
        # By convention, we use the first integration organization/cell
        return (
            self.get_async_cell_response(cells=[cells[0]])
            if self.response_url
            else self.get_response_from_first_cell()
        )
