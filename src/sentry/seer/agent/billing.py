"""Origin hints for legacy runs whose saved billing attribution is missing."""

from typing import Literal, TypedDict

from rest_framework.request import Request

from sentry.issues.action_log.request import resolve_action_actor, resolve_action_source
from sentry.issues.action_log.types import ActionSource, GroupActorType

LegacyBillingOrigin = Literal["web", "integration", "background", "slack"]


class LegacyBillingHint(TypedDict, total=False):
    legacy_billing_origin: LegacyBillingOrigin


def autofix_legacy_origin(request: Request) -> LegacyBillingOrigin:
    if resolve_action_actor(request).actor_type == GroupActorType.SENTRY_APP:
        return "integration"
    if resolve_action_source(request) == ActionSource.WEB:
        return "web"
    return "background"
