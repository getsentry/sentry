from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from django.http import HttpRequest, HttpResponse, HttpResponseRedirect

from sentry.api.helpers.oauth_authorize.request import build_authorization_request
from sentry.api.helpers.oauth_authorize.response import (
    InvalidAuthorizationRequest,
    OAuthRedirectError,
)
from sentry.api.serializers.rest_framework.oauth_authorize import OAuthAuthorizeQuerySerializer
from sentry.utils.auth import construct_link_with_query, initiate_login
from sentry.utils.sdk import capture_exception
from sentry.web.frontend.base import control_silo_view
from sentry.web.frontend.react_page import GenericReactPageView

logger = logging.getLogger("sentry.oauth")

IDP_HINT_PARAM = "idp_hint"

# Returns the login path for the hinted identity provider, or None when the
# hint is inactive for this request.
IdpHintResolver = Callable[[HttpRequest], str | None]


class IdpHintResolvers:
    def __init__(self) -> None:
        self._resolvers: dict[str, IdpHintResolver] = {}

    def register(self, hint: str, resolver: IdpHintResolver) -> None:
        self._resolvers[hint] = resolver

    def unregister(self, hint: str) -> None:
        # Only for tests:
        # lets tests remove a resolver they registered, since the registry is module-global.
        self._resolvers.pop(hint, None)

    def resolve(self, hint: str, request: HttpRequest) -> str | None:
        resolver = self._resolvers.get(hint)
        if resolver is None:
            return None
        try:
            return resolver(request)
        except Exception:
            # A broken resolver must not take down the authorize page.
            capture_exception()
            return None


idp_hint_resolvers = IdpHintResolvers()


def get_idp_hint_redirect(request: HttpRequest) -> HttpResponseRedirect | None:
    if request.user.is_authenticated:
        return None

    hints = request.GET.getlist(IDP_HINT_PARAM)
    if len(hints) != 1:
        return None

    login_path = idp_hint_resolvers.resolve(hints[0], request)
    if login_path is None:
        return None

    # Only a request that the consent page would accept is worth a login.
    serializer = OAuthAuthorizeQuerySerializer(data=request.GET)
    if not serializer.is_valid():
        return None
    try:
        build_authorization_request(serializer.validated_data)
    except (InvalidAuthorizationRequest, OAuthRedirectError):
        return None

    # Without the hint, so the return trip lands on the consent page instead of
    # starting another identity provider login.
    query = request.GET.copy()
    del query[IDP_HINT_PARAM]
    authorize_url = f"{request.path}?{query.urlencode()}"

    initiate_login(request, authorize_url)
    logger.info("oauth.authorize.idp-hint-redirect", extra={"idp_hint": hints[0]})
    return HttpResponseRedirect(construct_link_with_query(login_path, {"next": authorize_url}))


@control_silo_view
class OAuthAuthorizePageView(GenericReactPageView):
    """
    The OAuth consent page. An unauthenticated request whose `idp_hint` has a
    registered resolver goes straight to that identity provider's login,
    which returns to this page afterward.
    """

    auth_required = False

    def handle(self, request: HttpRequest, **kwargs: Any) -> HttpResponse:
        redirect = get_idp_hint_redirect(request)
        if redirect is not None:
            return redirect
        return super().handle(request, **kwargs)
