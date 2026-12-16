from __future__ import annotations

from dataclasses import dataclass
from typing import Self

from rest_framework.request import Request

from sentry.api.serializers import serialize
from sentry.auth.principal import RequestPrincipal, has_user
from sentry.auth.services.auth.impl import promote_request_rpc_user
from sentry.service_accounts.identity import (
    serialize_service_account_as_detailed_self,
    serialize_service_account_as_self,
    viewer_service_account,
)
from sentry.service_accounts.models import ServiceAccount
from sentry.users.api.serializers.user import (
    DetailedSelfUserSerializer,
    DetailedSelfUserSerializerResponse,
    UserSerializerResponseSelf,
)
from sentry.users.models.user import User


@dataclass(frozen=True)
class UserIdentity:
    """A user-shaped API response on control. Callers authorize the subject before rendering it."""

    subject: User | ServiceAccount
    viewer: RequestPrincipal

    @classmethod
    def current(cls, request: Request) -> Self | None:
        if not request.user.is_authenticated:
            return None
        if has_user(request.user):
            user = promote_request_rpc_user(request)
            return cls(user, viewer=user)
        account = viewer_service_account()
        return cls(account, viewer=request.user) if account is not None else None

    def serialize_self(self) -> UserSerializerResponseSelf:
        if isinstance(self.subject, ServiceAccount):
            return serialize_service_account_as_self(self.subject)
        return serialize(self.subject, self.viewer)

    def serialize_details(self) -> DetailedSelfUserSerializerResponse:
        if isinstance(self.subject, ServiceAccount):
            return serialize_service_account_as_detailed_self(self.subject)
        return serialize(self.subject, self.viewer, DetailedSelfUserSerializer())
