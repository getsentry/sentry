from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from functools import cached_property
from typing import Any

import meteorjson as orjson
import sentry_sdk
from django.http.response import HttpResponseBase

from sentry.hybridcloud.mailbox import MailboxName
from sentry.hybridcloud.outbox.category import WebhookProviderIdentifier
from sentry.integrations.middleware.hybrid_cloud.parser import BaseRequestParser
from sentry.integrations.models.integration import Integration
from sentry.integrations.msteams import parsing
from sentry.integrations.msteams.webhook import MsTeamsEvents, MsTeamsWebhookEndpoint
from sentry.integrations.types import EXTERNAL_PROVIDERS, ExternalProviders
from sentry.silo.base import control_silo_function
from sentry.types.cell import Cell, CellResolutionError

logger = logging.getLogger(__name__)


class MsTeamsRequestParser(BaseRequestParser):
    provider = EXTERNAL_PROVIDERS[ExternalProviders.MSTEAMS]
    webhook_identifier = WebhookProviderIdentifier.MSTEAMS

    cell_view_classes = [MsTeamsWebhookEndpoint]

    _synchronous_events = [MsTeamsEvents.INSTALLATION_UPDATE]

    @cached_property
    def request_data(self) -> Mapping[str, Any]:
        data: Mapping[str, Any] = {}
        body = self.request.body
        if not body:
            # Requests such as GET /extensions/msteams/configure/ legitimately carry no body.
            return data
        try:
            data = orjson.loads(body)
        except orjson.JSONDecodeError as err:
            with sentry_sdk.isolation_scope() as scope:
                scope.set_extra("request_method", self.request.method)
                scope.set_extra("request_path", self.request.path)
                scope.set_extra("body_length", len(body))
                sentry_sdk.capture_exception(err)
        return data

    @control_silo_function
    def get_integration_from_request(self) -> Integration | None:
        integration = parsing.get_integration_from_request_data(data=self.request_data)
        if integration:
            return Integration.objects.get_or_none(id=integration.id)
        return None

    @classmethod
    def _check_if_event_should_be_sync(cls, data: Mapping[str, Any]) -> bool:
        """
        Determine if an event should be handled synchronously, or if we can defer to async.
        """
        raw_event_type = data.get("type", None)
        if raw_event_type is None:
            return True

        event_type = MsTeamsEvents.get_from_value(value=raw_event_type)
        return event_type in cls._synchronous_events

    def get_response(self) -> HttpResponseBase:
        if self.view_class not in self.cell_view_classes:
            logger.info(
                "View class not in cell, sending to webhook handler",
                extra={"request_data": self.request_data},
            )
            return self.get_response_from_control_silo()

        if not parsing.can_infer_integration(data=self.request_data):
            logger.info(
                "Could not infer integration, sending to webhook handler",
                extra={"request_data": self.request_data},
            )
            return self.get_response_from_control_silo()

        if parsing.is_new_integration_installation_event(data=self.request_data):
            logger.info(
                "New installation event detected, sending to webhook handler",
                extra={"request_data": self.request_data},
            )
            return self.get_response_from_control_silo()

        if self._check_if_event_should_be_sync(data=self.request_data):
            logger.info(
                "MSTeams event should be handled synchronously, sending to webhook handler",
                extra={"request_data": self.request_data},
            )
            return self.get_response_from_control_silo()

        # Shed before the lookups: provider-wide conditions do not need the integration.
        shed_response = self.get_shed_response()
        if shed_response is not None:
            return shed_response

        cells: Sequence[Cell] = []
        try:
            integration = self.integration_for_request()
            if not integration:
                logger.info(
                    "Could not get integration from request",
                    extra={"request_data": self.request_data},
                )
                return self.get_default_missing_integration_response()

            cells = self.get_cells_from_organizations()
        except Integration.DoesNotExist as err:
            logger.info(
                "Error in handling",
                exc_info=err,
                extra={"request_data": self.request_data},
            )
            return self.get_default_missing_integration_response()

        if len(cells) == 0:
            with sentry_sdk.isolation_scope() as scope:
                scope.set_extra("view_class", self.view_class)
                scope.set_extra("request_method", self.request.method)
                scope.set_extra("request_path", self.request.path)
                # Since self.can_infer_integration is True, we should be able to resolve a non-empty set of cells.
                # If the list of cells is empty, then we need to investigate.
                sentry_sdk.capture_exception(
                    CellResolutionError(f"Cells list is empty for {self.provider}.request_parser.")
                )
            logger.info("%s.no_cells", self.provider, extra={"path": self.request.path})
            return self.get_default_missing_integration_response()

        logger.info(
            "Scheduling event for request",
            extra={"request_data": self.request_data},
        )
        return self.get_response_from_webhookpayload(
            cells=cells,
            mailbox=MailboxName(self.provider, str(integration.id)),
            integration_id=integration.id,
        )
