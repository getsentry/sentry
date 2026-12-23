# Please do not use
#     from __future__ import annotations
# in modules such as this one where hybrid cloud data models or service classes are
# defined, because we want to reflect on type annotations and avoid forward references.

from pydantic import Field

from sentry.hybridcloud.rpc import RpcModel


class RpcSubscriptionStatus(RpcModel):
    is_disabled: bool
    is_active: bool
    has_only_inactive_subscriptions: bool


class RpcPushDevice(RpcModel):
    id: int
    user_id: int
    platform: str
    bundle_id: str
    environment: str


class RpcPushDeviceWithToken(RpcPushDevice):
    token: str = Field(repr=False)
