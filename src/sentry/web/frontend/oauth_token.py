from __future__ import annotations

import base64
import logging
from datetime import datetime, timedelta
from typing import Literal, NotRequired, TypedDict

from django.conf import settings
from django.db import router, transaction
from django.http import HttpRequest, HttpResponse, HttpResponseBase
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.generic.base import View
from rest_framework.request import Request

from sentry import analytics, options
from sentry.analytics.events.oauth_setup_code import OAuthSetupCodeRedeemedEvent
from sentry.db.models.utils import fits_ascii_column
from sentry.hybridcloud.models.outbox import OutboxDatabaseError, OutboxFlushError, outbox_context
from sentry.locks import locks
from sentry.models.apiapplication import ApiApplication, ApiApplicationStatus
from sentry.models.apidevicecode import DEFAULT_INTERVAL, ApiDeviceCode, DeviceCodeStatus
from sentry.models.apigrant import ApiGrant, ExpiredGrantError, InvalidGrantError
from sentry.models.apisetupcode import ApiSetupCode, hash_setup_code
from sentry.models.apitoken import (
    DEFAULT_EXPIRATION,
    ApiToken,
    TokenRefreshError,
    exchange_grant,
)
from sentry.ratelimits import backend as ratelimiter
from sentry.sentry_apps.token_exchange.util import GrantTypes
from sentry.service_accounts.identity import serialize_service_account_as_user
from sentry.service_accounts.oauth import IssuedOAuthToken, issue_oauth_token, refresh_oauth_token
from sentry.service_accounts.tokens import SERVICE_ACCOUNT_TOKEN_PREFIX
from sentry.silo.safety import unguarded_write
from sentry.users.api.serializers.user import UserKind
from sentry.utils import json, metrics
from sentry.utils.locking import UnableToAcquireLock
from sentry.web.decorators import ai_machine_readable
from sentry.web.frontend.base import control_silo_view
from sentry.web.frontend.openidtoken import OpenIDToken

logger = logging.getLogger("sentry.oauth")

# Max allowed length (in bytes/characters) of the Base64 section of a Basic
# Authorization header to prevent excessive memory allocation on decode.
# Client credentials (client_id:client_secret) should be small; 4KB is generous.
MAX_BASIC_AUTH_B64_LEN = 4096


class _TokenInformationUser(TypedDict):
    id: str
    name: str
    email: str
    kind: UserKind


class _TokenInformation(TypedDict):
    access_token: str
    refresh_token: str | None
    expires_in: int | None
    expires_at: datetime | None
    token_type: Literal["Bearer"]
    scope: str
    user: _TokenInformationUser
    id_token: NotRequired[str]
    organization_id: NotRequired[str]


class _ServiceAccountTokenInformation(TypedDict):
    access_token: str
    refresh_token: str
    expires_in: int | None
    expires_at: datetime | None
    token_type: Literal["Bearer"]
    scope: str
    # The account, not the person who approved it, in the user shape clients already read.
    user: _TokenInformationUser
    service_account_id: str
    organization_id: str


class _TokenGrantResult(TypedDict, total=False):
    token: ApiToken
    service_account_token: IssuedOAuthToken
    id_token: str
    error: str
    reason: str


@control_silo_view
@ai_machine_readable
class OAuthTokenView(View):
    # Token responses must not be cached per RFC 6749 §5.1/§5.2. We apply
    # never_cache at dispatch so every response from this endpoint is marked
    # appropriately without repeating headers across handlers.
    @csrf_exempt
    @method_decorator(never_cache)
    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponseBase:
        return super().dispatch(request, *args, **kwargs)

    # Note: the reason parameter is for internal use only
    def error(
        self,
        request: HttpRequest | Request,
        name: str,
        reason: str | None = None,
        status: int = 400,
    ) -> HttpResponse:
        client_id = request.POST.get("client_id")

        logger.error(
            "oauth.token-error",
            extra={
                "error_name": name,
                "status": status,
                "client_id": client_id,
                "reason": reason,
            },
        )
        resp = HttpResponse(
            json.dumps({"error": name}), content_type="application/json", status=status
        )
        # RFC 6749 §5.2 invalid_client requires WWW-Authenticate header
        if name == "invalid_client":
            resp["WWW-Authenticate"] = 'Basic realm="oauth"'
        return resp

    def post(self, request: Request) -> HttpResponse:
        """OAuth 2.0 token endpoint (RFC 6749 §3.2).

        Purpose
        - Exchanges an authorization code for tokens, or uses a refresh token to
          obtain a new access token, or exchanges a device code for tokens.

        Supported grant types
        - `authorization_code` (RFC 6749 §4.1): requires `code` and, if bound,
          a matching `redirect_uri` (§4.1.3). If `openid` scope was granted and
          signing is configured, an `id_token` (OIDC Core 1.0) is included.
        - `refresh_token` (RFC 6749 §6): requires `refresh_token`. Supplying `scope`
          is not supported here and returns `invalid_request`.
        - `urn:ietf:params:oauth:grant-type:device_code` (RFC 8628 §3.4): requires
          `device_code`. Used by headless clients to poll for authorization.
        - `urn:sentry:params:oauth:grant-type:setup_code`: requires `setup_code`, a
          single-use code minted for a user and this application. Only
          available to applications listed in `oauth.setup-code.allowed-client-ids`.

        Access token lifetime
        - Every grant type accepts an optional `expires_in`, in seconds, to ask
          for an access token that expires sooner than the default 30 days.
          Longer values are capped at the default; a value that is not a
          positive integer returns `invalid_request`. Service account tokens
          ignore it.

        Client authentication
        - Either Authorization header (Basic) or form fields `client_id`/`client_secret`
          (RFC 6749 §2.3.1). Only one method may be used per request.
        - For device_code and setup_code grants: supports public clients per RFC 8628
          §5.6, which only require `client_id`. If `client_secret` is provided, it will
          be validated.

        Request format
        - Requests are `application/x-www-form-urlencoded` as defined in RFC 6749 §3.2.

        Responses
        - Success (RFC 6749 §5.1): 200 JSON with `access_token`, `refresh_token`,
          `expires_in`/`expires_at`, `token_type` (Bearer), `scope`, `user`, and
          optionally `id_token` and `organization_id`.
        - Errors (RFC 6749 §5.2): 400 JSON for `invalid_request`, `invalid_grant`,
          `unsupported_grant_type`; 401 JSON for `invalid_client` (with
          `WWW-Authenticate: Basic realm="oauth"`).
        - Device flow errors (RFC 8628 §3.5): `authorization_pending`, `slow_down`,
          `expired_token`, `access_denied`.
        """
        grant_type = request.POST.get("grant_type")

        # Validate grant_type first (needed to determine auth requirements)
        if not grant_type:
            return self.error(request=request, name="invalid_request", reason="missing grant_type")
        if grant_type not in [
            GrantTypes.AUTHORIZATION,
            GrantTypes.REFRESH,
            GrantTypes.DEVICE_CODE,
            GrantTypes.SETUP_CODE,
        ]:
            return self.error(request=request, name="unsupported_grant_type")

        # Determine client credentials from header or body (mutually exclusive).
        (client_id, client_secret), cred_error = self._extract_basic_auth_credentials(request)
        if cred_error is not None:
            return cred_error

        metrics.incr(
            "oauth_token.post.start",
            sample_rate=1.0,
            tags={
                "client_id_exists": bool(client_id),
                "client_secret_exists": bool(client_secret),
                "grant_type": grant_type,
            },
        )

        if not client_id:
            return self.error(
                request=request,
                name="invalid_client",
                reason="missing client_id",
                status=401,
            )

        if client_secret:
            try:
                application = ApiApplication.objects.get(
                    client_id=client_id,
                    client_secret=client_secret,
                )
                is_public_client = False
            except ApiApplication.DoesNotExist:
                metrics.incr("oauth_token.post.invalid", sample_rate=1.0)
                logger.warning(
                    "Invalid client_id / secret pair",
                    extra={"client_id": client_id},
                )
                return self.error(
                    request=request,
                    name="invalid_client",
                    reason="invalid client_id or client_secret",
                    status=401,
                )
        else:
            try:
                application = ApiApplication.objects.get(client_id=client_id)
            except ApiApplication.DoesNotExist:
                metrics.incr("oauth_token.post.invalid", sample_rate=1.0)
                logger.warning("Invalid client_id", extra={"client_id": client_id})
                return self.error(
                    request=request,
                    name="invalid_client",
                    reason="invalid client_id or client_secret",
                    status=401,
                )

            is_public_client = application.is_public

            if not is_public_client:
                metrics.incr("oauth_token.post.invalid", sample_rate=1.0)
                logger.warning(
                    "Confidential client missing secret",
                    extra={"client_id": client_id},
                )
                return self.error(
                    request=request,
                    name="invalid_client",
                    reason="invalid client_id or client_secret",
                    status=401,
                )

        if is_public_client and grant_type not in [
            GrantTypes.AUTHORIZATION,
            GrantTypes.DEVICE_CODE,
            GrantTypes.SETUP_CODE,
            GrantTypes.REFRESH,
        ]:
            return self.error(
                request=request,
                name="unauthorized_client",
                reason="public clients cannot use this grant type",
            )

        # Check application status separately from credential validation.
        # This preserves metric clarity and provides consistent error handling.
        if application.status != ApiApplicationStatus.active:
            metrics.incr(
                "oauth_token.post.inactive_application",
                sample_rate=1.0,
            )
            logger.warning(
                "Token request for inactive application",
                extra={"client_id": client_id, "application_id": application.id},
            )
            # For authorization_code, invalidate the grant per RFC 6749 §10.5
            if grant_type == GrantTypes.AUTHORIZATION:
                code = request.POST.get("code")
                if code and fits_ascii_column(ApiGrant, "code", code):
                    # Use unguarded_write because deleting the grant triggers SET_NULL on
                    # SentryAppInstallation.api_grant, which is a cross-model write
                    with unguarded_write(using=router.db_for_write(ApiGrant)):
                        ApiGrant.objects.filter(application=application, code=code).delete()
            # For device_code, invalidate the device code
            elif grant_type == GrantTypes.DEVICE_CODE:
                device_code_value = request.POST.get("device_code")
                if device_code_value and fits_ascii_column(
                    ApiDeviceCode, "device_code", device_code_value
                ):
                    ApiDeviceCode.objects.filter(
                        application=application, device_code=device_code_value
                    ).delete()
            elif grant_type == GrantTypes.SETUP_CODE:
                setup_code_value = request.POST.get("setup_code")
                if setup_code_value:
                    ApiSetupCode.objects.filter(
                        application=application, hashed_code=hash_setup_code(setup_code_value)
                    ).delete()
            # Use invalid_grant per RFC 6749 §5.2: grants/tokens are effectively "revoked"
            # when the application is deactivated. invalid_client would be incorrect here
            # since client authentication succeeded (we verified the credentials).
            return self.error(
                request=request,
                name="invalid_grant",
                reason="application not active",
            )

        # Defense-in-depth: verify the application's client_id matches the request.
        # This should always be true given the query above, but protects against
        # potential logic bugs or database inconsistencies.
        if application.client_id != client_id:
            logger.error(
                "Application client_id mismatch",
                extra={
                    "requested_client_id": client_id,
                    "application_client_id": application.client_id,
                    "application_id": application.id,
                },
            )
            return self.error(
                request=request,
                name="invalid_client",
                reason="client_id mismatch",
                status=401,
            )

        token_lifetime = DEFAULT_EXPIRATION
        requested_expires_in = request.POST.get("expires_in")
        if requested_expires_in is not None:
            try:
                expires_in = int(requested_expires_in)
            except ValueError:
                expires_in = 0
            if expires_in <= 0:
                return self.error(
                    request=request, name="invalid_request", reason="invalid expires_in"
                )
            token_lifetime = timedelta(
                seconds=min(expires_in, int(DEFAULT_EXPIRATION.total_seconds()))
            )

        if grant_type == GrantTypes.AUTHORIZATION:
            token_data = self.get_access_tokens(
                request=request, application=application, token_lifetime=token_lifetime
            )
        elif grant_type == GrantTypes.DEVICE_CODE:
            return self.handle_device_code_grant(
                request=request, application=application, token_lifetime=token_lifetime
            )
        elif grant_type == GrantTypes.SETUP_CODE:
            return self.handle_setup_code_grant(
                request=request, application=application, token_lifetime=token_lifetime
            )
        elif grant_type == GrantTypes.REFRESH:
            token_data = self.get_refresh_token(
                request=request, application=application, token_lifetime=token_lifetime
            )
        else:
            # Should not reach here due to earlier grant_type validation
            return self.error(request=request, name="unsupported_grant_type")
        if "error" in token_data:
            return self.error(
                request=request,
                name=token_data["error"],
                reason=token_data.get("reason"),
            )
        if "service_account_token" in token_data:
            return self.process_service_account_token_details(token_data["service_account_token"])
        return self.process_token_details(
            token=token_data["token"],
            id_token=token_data.get("id_token"),
        )

    def _extract_basic_auth_credentials(
        self, request: Request
    ) -> tuple[tuple[str | None, str | None], HttpResponse | None]:
        """
        Extract client credentials from the request.

        Supported mechanisms (mutually exclusive):
        - HTTP Authorization header with the Basic scheme
          (RFC 6749 §2.3.1; Basic syntax per RFC 7617: base64(client_id:client_secret)).
        - Form body fields: `client_id` and `client_secret` (RFC 6749 §2.3.1).

        Returns ((client_id, client_secret), error_response).
        - If both mechanisms are present, returns `invalid_request` (client MUST NOT
          use more than one authentication method; RFC 6749 §2.3).
        - If the Basic header is malformed, returns `invalid_client` with 401
          (error semantics per RFC 6749 §5.2; Basic auth per §2.3.1).
        - If neither mechanism is present, returns (None, None), None and the
          caller enforces `invalid_client` as appropriate (RFC 6749 §5.2).

        Note: This helper enforces a conservative upper bound on Basic header
        payload size for robustness; this limit is an implementation detail and
        not dictated by the RFCs.
        """
        # Check for Basic auth header first
        auth_header = request.META.get("HTTP_AUTHORIZATION", "")
        has_auth_header = isinstance(auth_header, str) and bool(auth_header)

        body_client_id = request.POST.get("client_id")
        body_client_secret = request.POST.get("client_secret")
        has_body_credentials = bool(body_client_id) or bool(body_client_secret)

        # If both mechanisms are present, this is an invalid request per spec.
        if has_auth_header:
            scheme, _, param = auth_header.partition(" ")
            if scheme and scheme.lower() == "basic" and param:
                if has_body_credentials:
                    logger.info(
                        "oauth.basic-and-body-credentials",
                        extra={
                            "client_id": body_client_id,
                            "reason": "conflict",
                        },
                    )
                    return (None, None), self.error(
                        request=request,
                        name="invalid_request",
                        reason="credential conflict",
                    )

                # Enforce a reasonable upper bound on the Base64 payload to
                # avoid excessive memory use on decode.
                b64 = param.strip()
                if len(b64) > MAX_BASIC_AUTH_B64_LEN:
                    logger.warning("Invalid Basic auth header: too long", extra={"client_id": None})
                    return (None, None), self.error(
                        request=request,
                        name="invalid_client",
                        reason="invalid basic auth (too long)",
                        status=401,
                    )
                try:
                    decoded = base64.b64decode(b64.encode("ascii"), validate=True).decode("utf-8")
                    # format: client_id:client_secret (client_secret may be empty)
                    if ":" not in decoded:
                        raise ValueError("missing colon in basic credentials")
                    client_id, client_secret = decoded.split(":", 1)
                    return (client_id, client_secret), None
                except Exception:
                    logger.warning("Invalid Basic auth header", extra={"client_id": None})
                    return (None, None), self.error(
                        request=request,
                        name="invalid_client",
                        reason="invalid basic auth",
                        status=401,
                    )

        # No usable Basic header; fall back to body credentials if provided.
        if has_body_credentials:
            return (body_client_id, body_client_secret), None

        # Neither header nor body provided credentials.
        return (None, None), None

    def get_access_tokens(
        self, request: Request, application: ApiApplication, token_lifetime: timedelta
    ) -> _TokenGrantResult:
        code = request.POST.get("code")
        if code is None or not fits_ascii_column(ApiGrant, "code", code):
            return {"error": "invalid_grant", "reason": "invalid grant"}

        try:
            grant = ApiGrant.objects.get(application=application, code=code)
        except ApiGrant.DoesNotExist:
            return {"error": "invalid_grant", "reason": "invalid grant"}

        if grant.service_account_id is not None:
            return self.get_service_account_tokens(request=request, grant=grant)

        # Save data needed for OpenID before from_grant deletes the grant
        grant_has_openid = grant.has_scope("openid")
        grant_user_id = grant.user_id

        try:
            api_token = ApiToken.from_grant(
                grant=grant,
                redirect_uri=request.POST.get("redirect_uri", ""),
                code_verifier=request.POST.get("code_verifier"),
                expires_at=timezone.now() + token_lifetime,
            )
        except InvalidGrantError as e:
            return {
                "error": "invalid_grant",
                "reason": str(e) if str(e) else "invalid grant",
            }
        except ExpiredGrantError as e:
            return {
                "error": "invalid_grant",
                "reason": str(e) if str(e) else "grant expired",
            }

        token_data: _TokenGrantResult = {"token": api_token}

        # OpenID token generation (stays in endpoint)
        if grant_has_openid and settings.SENTRY_CODECOV_SIGNING_SECRET:
            open_id_token = OpenIDToken(
                application.client_id,
                grant_user_id,
                settings.SENTRY_CODECOV_SIGNING_SECRET,
                nonce=request.POST.get("nonce"),
            )
            # Use api_token.user instead of grant since grant is deleted
            from types import SimpleNamespace

            grant_data = SimpleNamespace(
                user_id=grant_user_id,
                has_scope=lambda s: s in api_token.get_scopes(),
                user=api_token.user,
            )
            token_data["id_token"] = open_id_token.get_signed_id_token(grant=grant_data)

        return token_data

    def get_service_account_tokens(self, request: Request, grant: ApiGrant) -> _TokenGrantResult:
        """Exchange a grant an approver issued to a service account. No ID token: it would
        describe the approver, and the token doesn't act as them."""

        def issue(grant: ApiGrant) -> IssuedOAuthToken:
            assert grant.service_account_id is not None
            if grant.organization_id is None:
                raise InvalidGrantError("invalid grant")
            return issue_oauth_token(
                service_account_id=grant.service_account_id,
                organization_id=grant.organization_id,
                application=grant.application,
                scope_list=grant.get_scopes(),
                approved_by_id=grant.user_id,
            )

        try:
            issued = exchange_grant(
                grant,
                redirect_uri=request.POST.get("redirect_uri", ""),
                code_verifier=request.POST.get("code_verifier"),
                issue=issue,
            )
        except InvalidGrantError as e:
            return {"error": "invalid_grant", "reason": str(e) or "invalid grant"}
        except ExpiredGrantError as e:
            return {"error": "invalid_grant", "reason": str(e) or "grant expired"}
        return {"service_account_token": issued}

    def get_refresh_token(
        self, request: Request, application: ApiApplication, token_lifetime: timedelta
    ) -> _TokenGrantResult:
        refresh_token_code = request.POST.get("refresh_token")
        scope = request.POST.get("scope")

        if not refresh_token_code:
            return {"error": "invalid_request"}

        # TODO(dcramer): support scope
        if scope:
            return {"error": "invalid_request"}

        if refresh_token_code.startswith(SERVICE_ACCOUNT_TOKEN_PREFIX):
            try:
                issued = refresh_oauth_token(application, refresh_token_code)
            except TokenRefreshError:
                return {"error": "invalid_grant", "reason": "invalid request"}
            return {"service_account_token": issued}

        if not fits_ascii_column(ApiToken, "refresh_token", refresh_token_code):
            return {"error": "invalid_grant", "reason": "invalid request"}

        try:
            refresh_token = ApiToken.objects.get(
                application=application, refresh_token=refresh_token_code
            )
        except ApiToken.DoesNotExist:
            return {"error": "invalid_grant", "reason": "invalid request"}

        try:
            refresh_token.refresh(expires_at=timezone.now() + token_lifetime)
        except TokenRefreshError as e:
            return {"error": "invalid_grant", "reason": str(e)}

        return {"token": refresh_token}

    def handle_device_code_grant(
        self, request: Request, application: ApiApplication, token_lifetime: timedelta
    ) -> HttpResponse:
        """
        Handle device code grant type (RFC 8628 §3.4).

        This is used by headless clients to poll for authorization status after
        initiating a device authorization flow.

        Returns:
        - On success (approved): Access token response
        - authorization_pending: User hasn't completed authorization yet
        - slow_down: Client is polling too fast
        - expired_token: Device code has expired
        - access_denied: User denied the authorization
        """
        device_code_value = request.POST.get("device_code")

        if not device_code_value:
            return self.error(
                request=request,
                name="invalid_request",
                reason="missing device_code",
            )

        if not fits_ascii_column(ApiDeviceCode, "device_code", device_code_value):
            return self.error(
                request=request,
                name="invalid_grant",
                reason="invalid device_code",
            )

        # Rate limit polling per device_code (RFC 8628 §3.5)
        # Allow 1 request per interval (default 5 seconds) = 12 requests/minute
        rate_limit_key = f"oauth:device_poll:{device_code_value}"
        if ratelimiter.is_limited(rate_limit_key, limit=1, window=DEFAULT_INTERVAL):
            return self.error(
                request=request,
                name="slow_down",
                reason="polling too fast",
            )

        # Look up the device code
        try:
            device_code = ApiDeviceCode.objects.get(
                device_code=device_code_value,
                application=application,
            )
        except ApiDeviceCode.DoesNotExist:
            return self.error(
                request=request,
                name="invalid_grant",
                reason="invalid device_code",
            )

        # Check if expired (RFC 8628 §3.5)
        if device_code.is_expired():
            device_code.delete()
            return self.error(
                request=request,
                name="expired_token",
                reason="device code expired",
            )

        # Check authorization status (RFC 8628 §3.5)
        if device_code.status == DeviceCodeStatus.PENDING:
            # User hasn't completed authorization yet
            return self.error(
                request=request,
                name="authorization_pending",
                reason="user authorization pending",
            )
        elif device_code.status == DeviceCodeStatus.DENIED:
            # User denied the authorization
            device_code.delete()
            return self.error(
                request=request,
                name="access_denied",
                reason="user denied authorization",
            )
        elif device_code.status == DeviceCodeStatus.APPROVED:
            # Use locking to prevent race condition where multiple requests
            # could create tokens for the same device code (TOCTOU)
            lock = locks.get(
                ApiDeviceCode.get_lock_key(device_code.id),
                duration=10,
                name="api_device_code",
            )

            try:
                lock_context = lock.acquire()
            except UnableToAcquireLock:
                # Another request is currently processing this device code
                return self.error(
                    request=request,
                    name="invalid_grant",
                    reason="device code already in use",
                )

            with lock_context:
                # Re-fetch inside lock to prevent TOCTOU race condition
                try:
                    device_code = ApiDeviceCode.objects.get(id=device_code.id)
                except ApiDeviceCode.DoesNotExist:
                    # Another request already processed this device code
                    return self.error(
                        request=request,
                        name="invalid_grant",
                        reason="invalid device_code",
                    )

                # Re-check status inside lock
                if device_code.status != DeviceCodeStatus.APPROVED:
                    return self.error(
                        request=request,
                        name="invalid_grant",
                        reason="device code in invalid state",
                    )

                # Re-check expiration inside lock (could have expired during lock wait)
                if device_code.is_expired():
                    device_code.delete()
                    return self.error(
                        request=request,
                        name="expired_token",
                        reason="device code expired",
                    )

                # User approved - issue tokens
                if device_code.user is None:
                    # This shouldn't happen, but handle it gracefully
                    logger.error(
                        "Device code approved but no user set",
                        extra={
                            "device_code_id": device_code.id,
                            "application_id": application.id,
                        },
                    )
                    device_code.delete()
                    return self.error(
                        request=request,
                        name="invalid_grant",
                        reason="device code in invalid state",
                    )

                if device_code.service_account_id is not None:
                    return self.exchange_service_account_device_code(
                        request=request, application=application, device_code=device_code
                    )

                token: ApiToken | None = None
                try:
                    # Use a transaction to ensure token creation and device code deletion
                    # are atomic. This prevents duplicate tokens if delete fails after
                    # token creation succeeds. The outbox_context is just to flag
                    # that this is an outbox-producing operation.
                    with outbox_context(transaction.atomic(router.db_for_write(ApiToken))):
                        # The user can revoke the application at any time, which deletes the
                        # code.
                        if not (
                            ApiDeviceCode.objects.select_for_update()
                            .filter(id=device_code.id)
                            .exists()
                        ):
                            raise InvalidGrantError("invalid device_code")

                        # Create the access token for the device flow
                        token = ApiToken.objects.create(
                            application=application,
                            user_id=device_code.user.id,
                            scope_list=device_code.scope_list,
                            scoping_organization_id=device_code.organization_id,
                            expires_at=timezone.now() + token_lifetime,
                        )

                        # Delete the device code (one-time use)
                        device_code.delete()
                except InvalidGrantError as e:
                    return self.error(request=request, name="invalid_grant", reason=str(e))
                except (OutboxDatabaseError, OutboxFlushError):
                    if token is None:
                        raise

                    # Guard against replication fanout failures. The token has been
                    # minted, and its outbox has been committed alongside it,
                    # guaranteeing that it will eventually be valid in all regions.
                    logger.warning(
                        "oauth.device-code-exchanged.outbox-flush-failure",
                        extra={"token_id": token.id, "device_code_id": device_code.id},
                        exc_info=True,
                    )

                metrics.incr("oauth_device.token_exchange", sample_rate=1.0)
                logger.info(
                    "oauth.device-code-exchanged",
                    extra={
                        "device_code_id": device_code.id,
                        "application_id": application.id,
                        "user_id": device_code.user.id,
                        "token_id": token.id,
                    },
                )

            return self.process_token_details(token=token)

        # Unknown status - shouldn't happen
        logger.error(
            "Device code has unknown status",
            extra={
                "device_code_id": device_code.id,
                "status": device_code.status,
            },
        )
        device_code.delete()
        return self.error(
            request=request,
            name="invalid_grant",
            reason="device code in invalid state",
        )

    def exchange_service_account_device_code(
        self, request: Request, application: ApiApplication, device_code: ApiDeviceCode
    ) -> HttpResponse:
        """Issue the token for a device code approved for a service account. Call it holding
        the device code's lock, after its status and expiry checks."""
        assert device_code.service_account_id is not None
        if device_code.organization_id is None:
            device_code.delete()
            return self.error(
                request=request, name="invalid_grant", reason="device code in invalid state"
            )

        issued: IssuedOAuthToken | None = None
        try:
            with outbox_context(transaction.atomic(router.db_for_write(ApiDeviceCode))):
                issued = issue_oauth_token(
                    service_account_id=device_code.service_account_id,
                    organization_id=device_code.organization_id,
                    application=application,
                    scope_list=device_code.scope_list,
                    approved_by_id=device_code.user_id,
                )
                device_code.delete()
        except InvalidGrantError as e:
            device_code.delete()
            return self.error(request=request, name="invalid_grant", reason=str(e))
        except (OutboxDatabaseError, OutboxFlushError):
            if issued is None:
                raise
            # The token and its outbox are committed, so it reaches the cell when the outbox
            # drains.
            logger.warning(
                "oauth.device-code-exchanged.outbox-flush-failure",
                extra={"token_id": issued.token.id, "device_code_id": device_code.id},
                exc_info=True,
            )
        assert issued is not None

        metrics.incr("oauth_device.token_exchange", sample_rate=1.0)
        logger.info(
            "oauth.device-code-exchanged",
            extra={
                "device_code_id": device_code.id,
                "application_id": application.id,
                "user_id": device_code.user_id,
                "service_account_id": device_code.service_account_id,
                "token_id": issued.token.id,
            },
        )
        return self.process_service_account_token_details(issued)

    def handle_setup_code_grant(
        self, request: Request, application: ApiApplication, token_lifetime: timedelta
    ) -> HttpResponse:
        """Exchange a single-use setup code for tokens."""
        setup_code_value = request.POST.get("setup_code")
        if not setup_code_value:
            return self.error(request=request, name="invalid_request", reason="missing setup_code")

        if application.client_id not in options.get("oauth.setup-code.allowed-client-ids"):
            return self.error(
                request=request,
                name="unauthorized_client",
                reason="setup codes are not enabled for this application",
            )

        with transaction.atomic(router.db_for_write(ApiToken)):
            # Lock the row so concurrent requests with the same code can't both
            # issue tokens; the loser finds the row deleted.
            try:
                setup_code = ApiSetupCode.objects.select_for_update().get(
                    hashed_code=hash_setup_code(setup_code_value),
                    application=application,
                )
            except ApiSetupCode.DoesNotExist:
                return self.error(
                    request=request, name="invalid_grant", reason="invalid setup_code"
                )

            # The code is consumed by any redemption attempt, including an expired one.
            setup_code_id = setup_code.id
            setup_code.delete()
            analytics_args = {
                "user_id": setup_code.user_id,
                "organization_id": setup_code.organization_id,
                "application_id": application.id,
                "setup_code_id": setup_code_id,
            }
            if setup_code.is_expired():
                analytics.record(OAuthSetupCodeRedeemedEvent(**analytics_args, outcome="expired"))
                return self.error(
                    request=request, name="invalid_grant", reason="setup code expired"
                )

            token = ApiToken.objects.create(
                application=application,
                user_id=setup_code.user_id,
                scope_list=setup_code.scope_list,
                scoping_organization_id=setup_code.organization_id,
                expires_at=timezone.now() + token_lifetime,
            )

        analytics.record(OAuthSetupCodeRedeemedEvent(**analytics_args, outcome="exchanged"))
        metrics.incr("oauth_setup_code.token_exchange", sample_rate=1.0)
        logger.info(
            "oauth.setup-code-exchanged",
            extra={
                "setup_code_id": setup_code_id,
                "application_id": application.id,
                "user_id": setup_code.user_id,
                "token_id": token.id,
            },
        )
        return self.process_token_details(token=token)

    def process_token_details(self, token: ApiToken, id_token: str | None = None) -> HttpResponse:
        token_information: _TokenInformation = {
            "access_token": token.token,
            "refresh_token": token.refresh_token,
            "expires_in": (
                int((token.expires_at - timezone.now()).total_seconds())
                if token.expires_at
                else None
            ),
            "expires_at": token.expires_at,
            "token_type": "Bearer",
            "scope": " ".join(token.get_scopes()),
            "user": {
                "id": str(token.user.id),
                # we might need these to become scope based
                "name": token.user.name,
                "email": token.user.email,
                "kind": "user",
            },
        }
        if id_token:
            token_information["id_token"] = id_token
        if token.scoping_organization_id:
            token_information["organization_id"] = str(token.scoping_organization_id)
        return HttpResponse(
            json.dumps(token_information),
            content_type="application/json",
        )

    def process_service_account_token_details(self, issued: IssuedOAuthToken) -> HttpResponse:
        token = issued.token
        account = serialize_service_account_as_user(token.service_account)
        token_information: _ServiceAccountTokenInformation = {
            "access_token": issued.access_token,
            "refresh_token": issued.refresh_token,
            "expires_in": (
                int((token.date_expires - timezone.now()).total_seconds())
                if token.date_expires
                else None
            ),
            "expires_at": token.date_expires,
            "token_type": "Bearer",
            "scope": " ".join(token.scope_list),
            "user": {
                "id": account["id"],
                "name": account["name"],
                "email": account["email"],
                "kind": "service_account",
            },
            "service_account_id": str(token.service_account_id),
            "organization_id": str(token.organization_id),
        }
        return HttpResponse(json.dumps(token_information), content_type="application/json")
