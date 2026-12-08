import logging

from django.db import router, transaction
from django.utils import timezone

from sentry.api.helpers.oauth_authorize.request import AuthorizationRequest
from sentry.api.helpers.oauth_authorize.response import authorization_error, build_redirect_url
from sentry.api.helpers.oauth_consent import (
    InvalidOrganizationSelection,
    OrganizationSelectionError,
    persist_authorization,
    resolve_organization,
)
from sentry.api.helpers.oauth_service_account import (
    InvalidServiceAccountSelection,
    resolve_service_account_selection,
)
from sentry.hybridcloud.models.outbox import OutboxDatabaseError, OutboxFlushError, outbox_context
from sentry.models.apigrant import ApiGrant
from sentry.models.apitoken import ApiToken
from sentry.utils import metrics

logger = logging.getLogger("sentry.oauth")

ORGANIZATION_SELECTION_OAUTH_ERRORS = {
    OrganizationSelectionError.REQUIRED: "invalid_request",
    OrganizationSelectionError.INVALID: "unauthorized_client",
    OrganizationSelectionError.NOT_ACCESSIBLE: "unauthorized_client",
}


def approve_authorization(
    authorization: AuthorizationRequest,
    user_id: int,
    selected_organization_id: str | None = None,
    selected_service_account_id: str | None = None,
) -> str:
    try:
        organization_id = resolve_organization(
            authorization.application, user_id, selected_organization_id
        )
        service_account_id = resolve_service_account_selection(
            authorization.application,
            user_id,
            organization_id,
            selected_service_account_id,
            authorization.scopes,
        )
    except InvalidOrganizationSelection as exc:
        raise authorization_error(
            response_type=authorization.response_type,
            redirect_uri=authorization.redirect_uri,
            name=ORGANIZATION_SELECTION_OAUTH_ERRORS[exc.reason],
            state=authorization.state,
            client_id=authorization.application.client_id,
        ) from exc
    except InvalidServiceAccountSelection as exc:
        raise authorization_error(
            response_type=authorization.response_type,
            redirect_uri=authorization.redirect_uri,
            name="access_denied",
            state=authorization.state,
            client_id=authorization.application.client_id,
        ) from exc
    persist_authorization(authorization.application, user_id, authorization.scopes, organization_id)
    metrics.incr(
        "oauth_authorize.get.approve",
        sample_rate=1.0,
        tags={"response_type": authorization.response_type},
    )

    if authorization.response_type == "code":
        return issue_authorization_code(authorization, user_id, organization_id, service_account_id)

    return issue_implicit_token(authorization, user_id, organization_id, service_account_id)


def issue_authorization_code(
    authorization: AuthorizationRequest,
    user_id: int,
    organization_id: int | None,
    service_account_id: int | None,
) -> str:
    grant = ApiGrant.objects.create(
        user_id=user_id,
        application=authorization.application,
        redirect_uri=authorization.redirect_uri,
        scope_list=authorization.scopes,
        organization_id=organization_id,
        service_account_id=service_account_id,
        code_challenge=authorization.code_challenge,
        code_challenge_method=authorization.code_challenge_method,
    )
    logger.info(
        "approve.grant",
        extra={
            "response_type": authorization.response_type,
            "redirect_uri": authorization.redirect_uri,
            "scope": authorization.scopes,
        },
    )
    return build_redirect_url(
        authorization.response_type,
        authorization.redirect_uri,
        {"code": grant.code, "state": authorization.state},
    )


def issue_implicit_token(
    authorization: AuthorizationRequest,
    user_id: int,
    organization_id: int | None,
    service_account_id: int | None,
) -> str:
    token: ApiToken | None = None
    try:
        # This transaction is required to bind the token to a variable
        # when replication fails. The outbox_context is just to flag
        # that this is an outbox-producing operation.
        with outbox_context(transaction.atomic(router.db_for_write(ApiToken))):
            token = ApiToken.objects.create(
                application=authorization.application,
                user_id=user_id,
                refresh_token=None,
                scope_list=authorization.scopes,
                scoping_organization_id=organization_id,
                service_account_id=service_account_id,
            )
    except (OutboxDatabaseError, OutboxFlushError):
        if token is None:
            raise

        # Guard against replication fanout failures. The token has been
        # minted, and its outbox has been committed alongside it,
        # guaranteeing that it will eventually be valid in all regions.
        logger.warning(
            "approve.token.outbox-flush-failure",
            extra={"token_id": token.id, "user_id": user_id},
            exc_info=True,
        )

    logger.info(
        "approve.token",
        extra={
            "response_type": authorization.response_type,
            "redirect_uri": authorization.redirect_uri,
            "scope": " ".join(token.get_scopes()),
            "state": authorization.state,
        },
    )
    assert token.expires_at, "expires_at is required"

    return build_redirect_url(
        authorization.response_type,
        authorization.redirect_uri,
        {
            "access_token": token.token,
            "expires_in": int((token.expires_at - timezone.now()).total_seconds()),
            "expires_at": token.expires_at.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "token_type": "Bearer",
            "scope": " ".join(token.get_scopes()),
            "state": authorization.state,
        },
    )
