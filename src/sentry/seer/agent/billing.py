"""Billing attribution selected by trusted server entry points."""

from rest_framework.request import Request
from sentry_protos.billing.v1.common.v1 import seer_billing_feature_pb2 as billing

from sentry.issues.action_log.request import resolve_action_actor, resolve_action_source
from sentry.issues.action_log.types import ActionSource, GroupActorType


def require_concrete_billing_feature(feature: int | None) -> int:
    if (
        type(feature) is not int
        or feature == 0
        or feature not in billing.SeerBillingFeature.values()
    ):
        raise ValueError("Explorer continuations require a concrete billing feature")
    return feature


def autofix_billing_feature_for_request(request: Request) -> int:
    """Use the authenticated caller, never a client-supplied referrer."""
    if resolve_action_actor(request).actor_type == GroupActorType.SENTRY_APP:
        return billing.SEER_BILLING_FEATURE_AUTOFIX_INTEGRATIONS
    if resolve_action_source(request) == ActionSource.WEB:
        return billing.SEER_BILLING_FEATURE_AUTOFIX_WEB
    return billing.SEER_BILLING_FEATURE_AUTOFIX_HEADLESS
