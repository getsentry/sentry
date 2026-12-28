import logging
from typing import TypedDict

from django.db import router, transaction
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from sentry.api.api_owners import ApiOwner
from sentry.api.api_publish_status import ApiPublishStatus
from sentry.api.authentication import SessionNoAuthTokenAuthentication
from sentry.api.base import Endpoint, control_silo_endpoint
from sentry.api.exceptions import ResourceDoesNotExist, SsoRequired, TokenReplacementRequired
from sentry.api.helpers.token_sso import get_organizations_requiring_sso, must_replace_token
from sentry.api.permissions import (
    DisallowAgentToken,
    DisallowImpersonatedTokenCreation,
    SentryIsAuthenticated,
)
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.api.utils import to_valid_int_id
from sentry.auth.principal import require_user
from sentry.hybridcloud.models.outbox import OutboxFlushError, outbox_context
from sentry.models.apitoken import ApiToken

logger = logging.getLogger(__name__)


class TokenSsoAuthorization(TypedDict):
    organization_id: int


class TokenSsoAuthorizationSerializer(CamelSnakeSerializer[TokenSsoAuthorization]):
    organization_id = serializers.IntegerField()


@control_silo_endpoint
class ApiTokenSsoAuthorizationsEndpoint(Endpoint):
    publish_status = {"POST": ApiPublishStatus.PRIVATE}
    owner = ApiOwner.SECURITY
    authentication_classes = (SessionNoAuthTokenAuthentication,)
    permission_classes = (
        SentryIsAuthenticated,
        DisallowAgentToken,
        DisallowImpersonatedTokenCreation,
    )

    @method_decorator(never_cache)
    def post(self, request: Request, token_id: str) -> Response:
        """Authorize a personal token for an organization whose SSO this session completed."""
        user = require_user(request)
        token = ApiToken.objects.get_or_none(
            id=to_valid_int_id("token_id", token_id, raise_404=True),
            application__isnull=True,
            user_id=user.id,
        )
        if token is None:
            raise ResourceDoesNotExist(detail="Invalid token ID")

        serializer = TokenSsoAuthorizationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        organizations = get_organizations_requiring_sso(
            request,
            user.id,
            serializer.validated_data["organization_id"],
            allow_owner_exception=False,
        )
        if not organizations:
            raise ResourceDoesNotExist(detail="Organization doesn't require SSO")

        [sso] = organizations
        if must_replace_token(token):
            raise TokenReplacementRequired(sso.organization)
        if not sso.is_complete or sso.identity_id is None:
            raise SsoRequired(
                organization=sso.organization, request=request, link_identity=sso.is_exempt
            )

        try:
            with outbox_context(transaction.atomic(router.db_for_write(ApiToken))):
                # Lock the token so that authorizing two organizations at once keeps both.
                token = ApiToken.objects.select_for_update().get(id=token.id)
                if sso.identity_id not in token.sso_identity_ids:
                    token.update(sso_identity_ids=[*token.sso_identity_ids, sso.identity_id])
        except OutboxFlushError:
            # The authorization is saved, and its outbox reaches the cells on a later run.
            logger.warning(
                "token-sso.outbox-flush-failure", extra={"token_id": token.id}, exc_info=True
            )

        logger.info(
            "token-sso.authorized",
            extra={
                "token_id": token.id,
                "organization_id": sso.organization.id,
                "user_id": user.id,
            },
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
