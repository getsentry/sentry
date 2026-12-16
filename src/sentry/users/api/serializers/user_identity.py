from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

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


class UserIdentity(Protocol):
    """A user-shaped API response on control, with an already authorized subject."""

    def serialize_self(self) -> UserSerializerResponseSelf: ...

    def serialize_details(self) -> DetailedSelfUserSerializerResponse: ...


@dataclass(frozen=True)
class HumanIdentity:
    subject: User
    viewer: RequestPrincipal

    def serialize_self(self) -> UserSerializerResponseSelf:
        return serialize(self.subject, self.viewer)

    def serialize_details(self) -> DetailedSelfUserSerializerResponse:
        return serialize(self.subject, self.viewer, DetailedSelfUserSerializer())


@dataclass(frozen=True)
class ServiceAccountIdentity:
    subject: ServiceAccount

    def serialize_self(self) -> UserSerializerResponseSelf:
        return serialize_service_account_as_self(self.subject)

    def serialize_details(self) -> DetailedSelfUserSerializerResponse:
        return serialize_service_account_as_detailed_self(self.subject)


def user_identity(subject: User | ServiceAccount, *, viewer: RequestPrincipal) -> UserIdentity:
    """Adapt a subject that the caller has authorized for rendering."""
    if isinstance(subject, ServiceAccount):
        return ServiceAccountIdentity(subject)
    return HumanIdentity(subject, viewer=viewer)


def current_user_identity(request: Request) -> UserIdentity | None:
    if not request.user.is_authenticated:
        return None
    if has_user(request.user):
        user = promote_request_rpc_user(request)
        return user_identity(user, viewer=user)
    account = viewer_service_account()
    return user_identity(account, viewer=request.user) if account is not None else None
