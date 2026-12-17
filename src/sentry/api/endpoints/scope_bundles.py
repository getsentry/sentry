from typing import TypedDict

from django.conf import settings
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.helpers.oauth_consent import OAuthPermissionGroup, get_permission_groups
from sentry.api.permissions import SentryIsAuthenticated


class ScopeBundlePermission(TypedDict):
    label: str
    description: str
    scopes: list[str]


class ScopeBundleResponse(TypedDict):
    label: str
    description: str
    permissions: list[ScopeBundlePermission]


def _describe_permission(group: OAuthPermissionGroup) -> ScopeBundlePermission:
    descriptions = group["accessDescriptions"]
    return {
        "label": group["label"],
        "description": group["description"]
        or " ".join(descriptions[action] for action in group["actions"] if action in descriptions),
        "scopes": group["scopes"],
    }


def serialize_scope_bundle(bundle: str) -> ScopeBundleResponse:
    [summary] = get_permission_groups([bundle])
    return {
        "label": summary["label"],
        "description": summary["description"] or "",
        "permissions": [
            _describe_permission(group)
            for group in get_permission_groups(sorted(settings.SENTRY_SCOPE_BUNDLES[bundle]))
        ],
    }


@control_silo_endpoint
class ScopeBundlesEndpoint(Endpoint):
    """List the scope bundles Sentry manages and the permissions each one includes today."""

    owner = ApiOwner.OWNERS_API
    publish_status = {"GET": ApiPublishStatus.PRIVATE}
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (SentryIsAuthenticated,)

    def get(self, request: Request) -> Response[dict[str, ScopeBundleResponse]]:
        return Response(
            {
                bundle: serialize_scope_bundle(bundle)
                for bundle in sorted(settings.SENTRY_SCOPE_BUNDLES)
            }
        )
