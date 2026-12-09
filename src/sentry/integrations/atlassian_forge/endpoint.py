from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from rest_framework.request import Request
from rest_framework.response import Response
from sentry_sdk import Scope

from sentry.api.base import Endpoint
from sentry.integrations.atlassian_forge.invocation_token import ForgeRequestError


class ForgeRemoteEndpoint(Endpoint):
    """
    Base class for endpoints a Forge app calls through Forge Remote. They're authenticated
    by the Forge invocation token, not a Sentry session, and a ForgeRequestError raised
    while checking it becomes its response.
    """

    authentication_classes = ()
    permission_classes = ()

    def handle_exception_with_details(
        self,
        request: Request,
        exc: Exception,
        handler_context: Mapping[str, Any] | None = None,
        scope: Scope | None = None,
    ) -> Response:
        if isinstance(exc, ForgeRequestError):
            return self.respond({"detail": exc.detail}, status=exc.status)
        return super().handle_exception_with_details(request, exc, handler_context, scope)
