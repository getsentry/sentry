from __future__ import annotations

from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from sentry.api.authentication import AuthenticationSiloLimit, HmacSignatureAuthentication
from sentry.silo.base import SiloMode

FIRETOWER_RPC_SHARED_SECRET_SETTING = "FIRETOWER_RPC_SHARED_SECRET"


@AuthenticationSiloLimit(SiloMode.CELL)
class FiretowerRpcSignatureAuthentication(HmacSignatureAuthentication):
    """
    Authentication for Firetower RPC requests.
    Requests are sent with an HMAC signed by a shared private key.
    """

    shared_secret_setting_name = FIRETOWER_RPC_SHARED_SECRET_SETTING
    service_name = "Firetower"
    sdk_tag_name = "firetower_rpc_auth"


class FiretowerRpcPermission(BasePermission):
    def has_permission(self, request: Request, view: object) -> bool:
        return bool(request.auth) and isinstance(
            request.successful_authenticator, FiretowerRpcSignatureAuthentication
        )
