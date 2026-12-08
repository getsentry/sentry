from __future__ import annotations

import hashlib
import hmac
import logging
import time
from collections.abc import Callable, Iterable
from typing import Any, ClassVar, NoReturn

import sentry_sdk
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.http import HttpHeaders, HttpRequest
from django.urls import Resolver404, resolve
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.encoding import force_str
from jwt import MissingRequiredClaimError, PyJWTError
from rest_framework.authentication import (
    BaseAuthentication,
    BasicAuthentication,
    SessionAuthentication,
    get_authorization_header,
)
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request
from sentry_relay.exceptions import UnpackError

from sentry import features, options
from sentry.auth.services.auth import AuthenticatedToken
from sentry.auth.superuser import resolve_superuser_access
from sentry.auth.system import SystemToken, is_internal_ip
from sentry.hybridcloud.models import ApiKeyReplica, ApiTokenReplica, OrgAuthTokenReplica
from sentry.hybridcloud.rpc.service import RpcAuthenticationSetupException, compare_signature
from sentry.models.apiapplication import ApiApplication
from sentry.models.apikey import ApiKey
from sentry.models.apitoken import ApiToken
from sentry.models.orgauthtoken import (
    OrgAuthToken,
    is_org_auth_token_auth,
    update_org_auth_token_last_used,
)
from sentry.models.projectkey import ProjectKey
from sentry.models.relay import Relay
from sentry.organizations.services.organization import organization_service
from sentry.relay.utils import get_header_relay_id, get_header_relay_signature
from sentry.seer import agent_token
from sentry.sentry_apps.models.sentry_app import SentryApp
from sentry.sentry_apps.models.sentry_app_installation import SentryAppInstallation
from sentry.sentry_apps.token_exchange.util import GrantTypes
from sentry.service_accounts.auth import authenticate_service_account, resolve_service_account
from sentry.service_accounts.models import ServiceAccountToken, ServiceAccountTokenReplica
from sentry.service_accounts.outbox import record_token_use
from sentry.service_accounts.principal import ServiceAccountPrincipal
from sentry.service_accounts.tokens import SERVICE_ACCOUNT_TOKEN_PREFIX
from sentry.silo.base import SiloLimit, SiloMode
from sentry.types.superuser import from_viewer_context_superuser
from sentry.users.models.user import User
from sentry.users.services.user import RpcUser
from sentry.users.services.user.service import user_service
from sentry.utils import jwt, metrics
from sentry.utils.auth import record_suspended_user_rejection
from sentry.utils.linksign import process_signature
from sentry.utils.security.orgauthtoken_token import SENTRY_ORG_AUTH_TOKEN_PREFIX, hash_token

logger = logging.getLogger("sentry.api.authentication")


class AuthenticationSiloLimit(SiloLimit):
    def handle_when_unavailable(
        self,
        original_method: Callable[..., Any],
        current_mode: SiloMode,
        available_modes: Iterable[SiloMode],
    ) -> Callable[..., Any]:
        def handle(obj: Any, *args: Any, **kwargs: Any) -> Any:
            mode_str = ", ".join(str(m) for m in available_modes)
            message = (
                f"{type(obj)} used for an endpoint in {current_mode} mode."
                f"This authenticator is available only in: {mode_str}"
            )
            raise self.AvailabilityError(message)

        return handle

    def __call__(self, decorated_obj: Any) -> Any:
        if isinstance(decorated_obj, type):
            if issubclass(decorated_obj, BaseAuthentication):
                constructor_override = self.create_override(decorated_obj.__init__)
                new_class = type(
                    decorated_obj.__name__,
                    (decorated_obj,),
                    {
                        "__init__": constructor_override,
                        "silo_limit": self,
                    },
                )
                new_class.__module__ = decorated_obj.__module__
                return new_class

        raise ValueError(
            "`@AuthenticationSiloLimit` can decorate only BaseAuthentication subclasses"
        )


def is_internal_relay(request: HttpRequest, public_key: str) -> bool:
    """
    Checks if the relay is trusted (authorized for all project configs)
    """

    # check legacy whitelisted public_key settings
    # (we can't check specific relays but we can check public keys)
    if settings.DEBUG:
        return True

    if public_key in settings.SENTRY_RELAY_WHITELIST_PK:
        metrics.incr(
            "relay.is_internal_relay",
            tags={"reason": "whitelist_pk"},
            sample_rate=1.0,
        )
        return True

    if is_internal_ip(request) and options.get("relay.allow_internal_ip_auth"):
        metrics.incr(
            "relay.is_internal_relay",
            tags={"reason": "internal_ip"},
            sample_rate=1.0,
        )
        return True

    return False


def is_static_relay(request: HttpRequest) -> bool:
    """
    Checks if the request comes from a statically configured relay

    Note: Only checks the relay_id (no public key validation is done).
    """
    relay_id = get_header_relay_id(request)
    static_relays = settings.SENTRY_RELAY_STATIC_AUTH
    relay_info = static_relays.get(relay_id) if relay_id is not None else None

    if relay_info is not None:
        metrics.incr(
            "relay.is_internal_relay",
            tags={"reason": "static_relay"},
            sample_rate=1.0,
        )
        return True

    return False


def relay_from_id(request: Request, relay_id: str) -> tuple[Relay | None, bool]:
    """
    Tries to find a Relay for a given id
    If the id is statically registered than no DB access will be done.
    If the id is not among the statically registered relays a lookup in the DB will be performed
    :return: A tuple (Relay,bool) containing the Relay model and a flag True for statically configured
    relays and False for Relays configured in the DB.
    """

    # first see if we have a statically configured relay and therefore we don't
    # need to go to the database for it
    static_relays = settings.SENTRY_RELAY_STATIC_AUTH
    relay_info = static_relays.get(relay_id)

    if relay_info is not None:
        # we have a statically configured Relay
        relay = Relay(
            relay_id=relay_id,
            public_key=relay_info.get("public_key"),
            is_internal=relay_info.get("internal") is True,
        )
        return relay, True  # a statically configured Relay
    else:
        try:
            relay = Relay.objects.get(relay_id=relay_id)
            return relay, False  # a Relay from the database
        except Relay.DoesNotExist:
            return None, False  # no Relay found


def update_token_access_record(auth: object) -> None:
    """
    Perform updates to token models for security purposes (i.e. 'date_last_used')
    """
    if is_org_auth_token_auth(auth):
        update_org_auth_token_last_used(auth, [])


class QuietBasicAuthentication(BasicAuthentication):
    def authenticate_header(self, request: Request) -> str:
        return 'xBasic realm="%s"' % self.www_authenticate_realm

    def transform_auth(
        self,
        user: int | User | RpcUser | None | AnonymousUser,
        request_auth: Any,
        entity_id_tag: str | None = None,
        **tags: Any,
    ) -> tuple[RpcUser | AnonymousUser, AuthenticatedToken | None]:
        if isinstance(user, int):
            user = user_service.get_user(user_id=user)
        elif isinstance(user, User):
            user = user_service.get_user(user_id=user.id)
        if user is None:
            user = AnonymousUser()

        auth_token = AuthenticatedToken.from_token(request_auth)
        if auth_token and entity_id_tag:
            scope = sentry_sdk.get_isolation_scope()
            scope.set_tag(entity_id_tag, auth_token.entity_id)
            if auth_token.entity_id is not None:
                scope.set_attribute(entity_id_tag, auth_token.entity_id)
            for k, v in tags.items():
                scope.set_tag(k, v)
                scope.set_attribute(k, v.decode() if isinstance(v, bytes) else v)

        return (user, auth_token)


class StandardAuthentication(QuietBasicAuthentication):
    token_name: ClassVar[bytes]

    def accepts_auth(self, auth: list[bytes]) -> bool:
        return bool(auth) and auth[0].lower() == self.token_name

    def authenticate_header(self, request: Request) -> str:
        """Return WWW-Authenticate header value for 401 responses per RFC 6750 Section 3."""
        return f'{self.token_name.decode().title()} realm="api"'

    def authenticate_token(self, request: Request, token_str: str) -> tuple[Any, Any]:
        raise NotImplementedError

    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        auth = get_authorization_header(request).split()

        if not self.accepts_auth(auth):
            return None

        if len(auth) == 1:
            msg = "Invalid token header. No credentials provided."
            raise AuthenticationFailed(msg)
        elif len(auth) > 2:
            msg = "Invalid token header. Token string should not contain spaces."
            raise AuthenticationFailed(msg)

        return self.authenticate_token(request, force_str(auth[1]))


@AuthenticationSiloLimit(SiloMode.CELL)
class RelayAuthentication(BasicAuthentication):
    def authenticate(self, request: Request) -> tuple[AnonymousUser, None]:
        relay_id = get_header_relay_id(request)
        relay_sig = get_header_relay_signature(request)
        if not relay_id:
            raise AuthenticationFailed("Invalid relay ID")
        if not relay_sig:
            raise AuthenticationFailed("Missing relay signature")
        return self.authenticate_credentials(relay_id, relay_sig, request)

    def authenticate_credentials(
        self, relay_id: str, relay_sig: str, request: Request | None = None
    ) -> tuple[AnonymousUser, None]:
        sentry_sdk.get_isolation_scope().set_tag("relay_id", relay_id)
        sentry_sdk.get_isolation_scope().set_attribute("relay_id", relay_id)

        if request is None:
            raise AuthenticationFailed("missing request")

        relay, static = relay_from_id(request, relay_id)

        if relay is None:
            raise AuthenticationFailed("Unknown relay")

        if not static:
            relay.is_internal = is_internal_relay(request, relay.public_key)

        try:
            data = relay.public_key_object.unpack(request.body, relay_sig, max_age=60 * 5)
            request.relay = relay
            request.relay_request_data = data
        except UnpackError:
            raise AuthenticationFailed("Invalid relay signature")

        # TODO(mitsuhiko): can we return the relay here?  would be nice if we
        # could find some common interface for it
        return (AnonymousUser(), None)


@AuthenticationSiloLimit(SiloMode.CONTROL, SiloMode.CELL)
class ApiKeyAuthentication(QuietBasicAuthentication):
    token_name = b"basic"

    def accepts_auth(self, auth: list[bytes]) -> bool:
        return bool(auth) and auth[0].lower() == self.token_name

    def authenticate_credentials(
        self, userid: str, password: str | None, request: HttpRequest | None = None
    ) -> Any:
        # We don't use request, but it needs to be passed through to DRF 3.7+.
        if password:
            return None

        key: ApiKeyReplica | ApiKey
        if SiloMode.get_current_mode() == SiloMode.CELL:
            key_replica = ApiKeyReplica.objects.filter(key=userid).last()
            if key_replica is None:
                raise AuthenticationFailed("API key is not valid")
            else:
                key = key_replica
        else:
            try:
                key = ApiKey.objects.get_from_cache(key=userid)
            except ApiKey.DoesNotExist:
                raise AuthenticationFailed("API key is not valid")

        if not key.is_active:
            raise AuthenticationFailed("Key is disabled")

        return self.transform_auth(None, key, "api_key")


@AuthenticationSiloLimit(SiloMode.CONTROL, SiloMode.CELL)
class SessionNoAuthTokenAuthentication(SessionAuthentication):
    """
    Authentication that only allows session-based authentication.
    Rejects any token-based authentication (Bearer, Basic, etc.).
    """

    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        # Check if there's any authorization header - if so, reject it
        auth = get_authorization_header(request)
        if auth:
            return None

        # Use session authentication
        return super().authenticate(request)


@AuthenticationSiloLimit(SiloMode.CONTROL)
class ClientIdSecretAuthentication(QuietBasicAuthentication):
    """
    Authenticates a Sentry Application using its Client ID and Secret

    This will be the method by which we identify which Sentry Application is
    making the request, for any requests not scoped to an installation.

    For example, the request to exchange a Grant Code for an Api Token.
    """

    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        if not request.data:
            raise AuthenticationFailed("Invalid request")

        client_id = request.data.get("client_id")
        client_secret = request.data.get("client_secret")

        invalid_pair_error = AuthenticationFailed("Invalid Client ID / Secret pair")

        if not client_id or not client_secret:
            raise invalid_pair_error

        try:
            application = ApiApplication.objects.get(client_id=client_id)
        except ApiApplication.DoesNotExist:
            raise invalid_pair_error

        if application.client_secret is None or not constant_time_compare(
            application.client_secret, client_secret
        ):
            raise invalid_pair_error

        try:
            user_id = application.sentry_app.proxy_user_id
        except SentryApp.DoesNotExist:
            raise invalid_pair_error
        if user_id is None:
            raise invalid_pair_error
        return self.transform_auth(user_id, None)


# Client-secret JWTs are single-use assertions, so they only need to live long enough to be sent.
MAX_CLIENT_SECRET_JWT_LIFETIME_SECONDS = 5 * 60


def get_payload_from_client_secret_jwt(
    headers: HttpHeaders, installation: SentryAppInstallation
) -> dict[str, Any]:
    auth_header = headers.get("Authorization")
    if auth_header is None:
        raise AuthenticationFailed("Header is in invalid form")

    tokens = auth_header.split(" ")  # Should be Bearer <token>
    if tokens[0].lower() != "bearer":
        raise AuthenticationFailed("Bearer not present in token")

    application = installation.sentry_app.application
    if application is None:
        raise AuthenticationFailed("Application not found")

    client_secret = application.client_secret
    if client_secret is None:
        raise AuthenticationFailed("Application does not have a client secret")

    try:
        encoded_jwt = tokens[1]
    except IndexError:
        raise AuthenticationFailed("Invalid Authorization header, should be Bearer <token>")

    try:
        payload = jwt.decode(encoded_jwt, client_secret, algorithms=["HS256"])
    except MissingRequiredClaimError as e:
        logger.warning(
            "client_secret_jwt_auth.missing_required_claim",
            extra={
                "sentry_app_id": installation.sentry_app_id,
                "installation_id": installation.id,
                "claim": e.claim,
            },
        )
        raise AuthenticationFailed("Could not validate JWT") from e
    except Exception as e:
        raise AuthenticationFailed("Could not validate JWT") from e

    return payload


class JWTClientSecretAuthentication(QuietBasicAuthentication):
    """
    Authenticates a Sentry App by validating given JWT was issued by the Sentry App

    Currently used for authenticating requests to manually refresh an installation's API token.
    Expects the URL to contain a `uuid` in the path
    """

    def _create_cache_key(self, sentry_app_id: int, jti: str) -> str:
        jti_digest = hashlib.sha256(jti.encode()).hexdigest()
        return f"jwt_client_secret:{sentry_app_id}:{jti_digest}"

    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        if not request.data:
            raise AuthenticationFailed("Invalid request")

        if request.data.get("grant_type") != GrantTypes.CLIENT_SECRET_JWT:
            return None

        path_params = request.resolver_match
        installation_uuid = path_params.kwargs.get("uuid") if path_params else None
        if not installation_uuid:
            raise AuthenticationFailed("Installation UUID not found")

        try:
            installation = SentryAppInstallation.objects.get(uuid=installation_uuid)
        except SentryAppInstallation.DoesNotExist:
            raise AuthenticationFailed("Installation not found")

        application = installation.sentry_app.application
        if application is None:
            raise AuthenticationFailed("Application not found")
        payload = get_payload_from_client_secret_jwt(request.headers, installation)
        # Store the JWT payload on the request object for later use
        setattr(request, "jwt_payload", payload)

        valid_client_id = payload.get("iss") is not None and constant_time_compare(
            payload["iss"], application.client_id
        )
        if not valid_client_id:
            raise AuthenticationFailed("JWT is not valid for this application")

        jti = payload.get("jti")
        if not jti:
            raise AuthenticationFailed("JWT is missing a jti claim")

        seconds_until_expiry = int(payload["exp"]) - int(time.time())
        if seconds_until_expiry > MAX_CLIENT_SECRET_JWT_LIFETIME_SECONDS:
            logger.warning(
                "client_secret_jwt_auth.exp_too_far_in_future",
                extra={
                    "sentry_app_id": installation.sentry_app_id,
                    "installation_id": installation.id,
                    "seconds_until_expiry": seconds_until_expiry,
                },
            )
            raise AuthenticationFailed("JWT expiration is too far in the future")

        cache_key = self._create_cache_key(installation.sentry_app_id, jti)
        # Atomically remember the jti until the JWT expires so it can't be reused while still valid.
        if not cache.add(cache_key, True, timeout=max(seconds_until_expiry, 1)):
            logger.warning(
                "client_secret_jwt_auth.jti_reused",
                extra={
                    "sentry_app_id": installation.sentry_app_id,
                    "installation_id": installation.id,
                },
            )
            raise AuthenticationFailed("JWT has already been used")

        return self.transform_auth(installation.sentry_app.proxy_user_id, None)


def _check_organization_url(request: Request, organization_id: int) -> None:
    """
    Fail a service account request whose URL names another org. Access already denies other
    orgs, but failing here gives a clear 401 and covers endpoints that never build access.
    """
    try:
        target = resolve(request.path_info).kwargs.get("organization_id_or_slug")
    except Resolver404:
        return
    if target is None or str(target) == str(organization_id):
        return
    org_context = organization_service.get_organization_by_id(
        id=organization_id, include_projects=False, include_teams=False
    )
    if org_context is None or org_context.organization.slug != target:
        raise AuthenticationFailed("Unauthorized organization access.")


@AuthenticationSiloLimit(SiloMode.CELL, SiloMode.CONTROL)
class UserAuthTokenAuthentication(StandardAuthentication):
    token_name = b"bearer"

    def _find_or_update_token_by_hash(self, token_str: str) -> ApiToken | ApiTokenReplica:
        """
        Find token by hash or update token's hash value if only found via plaintext.

        1. Hash provided plaintext token.
        2. Perform lookup based on hashed value.
        3. If found, return the token.
        4. If not found, search for the token based on its plaintext value.
        5. If found, update the token's hashed value and return the token.
        6. If not found via hash or plaintext value, raise AuthenticationFailed

        Returns `ApiTokenReplica` if running in CELL silo or
        `ApiToken` if running in CONTROL silo.
        """

        hashed_token = hashlib.sha256(token_str.encode()).hexdigest()

        if SiloMode.get_current_mode() == SiloMode.CELL:
            try:
                # Try to find the token by its hashed value first
                return ApiTokenReplica.objects.get(hashed_token=hashed_token)
            except ApiTokenReplica.DoesNotExist:
                try:
                    # If we can't find it by hash, use the plaintext string
                    return ApiTokenReplica.objects.get(token=token_str)
                except ApiTokenReplica.DoesNotExist:
                    # If the token does not exist by plaintext either, it is not a valid token
                    raise AuthenticationFailed("Invalid token")
        else:
            try:
                # Try to find the token by its hashed value first
                return ApiToken.objects.select_related("user", "application").get(
                    hashed_token=hashed_token
                )
            except ApiToken.DoesNotExist:
                try:
                    # If we can't find it by hash, use the plaintext string
                    api_token = ApiToken.objects.select_related("user", "application").get(
                        token=token_str
                    )
                except ApiToken.DoesNotExist:
                    # If the token does not exist by plaintext either, it is not a valid token
                    raise AuthenticationFailed("Invalid token")
                else:
                    # Update it with the hashed value if found by plaintext
                    api_token.hashed_token = hashed_token
                    api_token.save(update_fields=["hashed_token"])

                    return api_token

    def accepts_auth(self, auth: list[bytes]) -> bool:
        if not super().accepts_auth(auth):
            return False

        # Technically, this will not match if auth length is not 2
        # However, we want to run into `authenticate()` in this case, as this throws a more helpful error message
        if len(auth) != 2:
            return True

        token_str = force_str(auth[1])
        if token_str.startswith((SENTRY_ORG_AUTH_TOKEN_PREFIX, SERVICE_ACCOUNT_TOKEN_PREFIX)):
            return False

        return not agent_token.is_agent_token_string(token_str)

    def authenticate_token(self, request: Request, token_str: str) -> tuple[Any, Any]:
        user: AnonymousUser | User | RpcUser | None = AnonymousUser()

        token: SystemToken | ApiTokenReplica | ApiToken | None = SystemToken.from_request(
            request, token_str
        )

        application_is_inactive = False

        if not token:
            token = self._find_or_update_token_by_hash(token_str)
            if token.service_account_id is not None:
                # These carry the service account prefix and authenticate as the account
                # in ServiceAccountTokenAuthentication. They never act as the approver.
                raise AuthenticationFailed("Invalid token")
            if isinstance(token, ApiTokenReplica):  # we're running as a CELL silo
                user = user_service.get_user(user_id=token.user_id)
                application_is_inactive = not token.application_is_active
            else:  # the token returned is an ApiToken from the CONTROL silo
                user = token.user
                application_is_inactive = (
                    token.application is not None and not token.application.is_active
                )

        elif isinstance(token, SystemToken):
            user = token.user

        if not token:
            raise AuthenticationFailed("Invalid token")

        if token.is_expired():
            raise AuthenticationFailed("Token expired")

        if not isinstance(token, SystemToken) and user and not user.is_active:
            raise AuthenticationFailed("User inactive or deleted")

        if not isinstance(token, SystemToken) and user and getattr(user, "is_suspended", False):
            logger.info(
                "api.token.suspended-user",
                extra={
                    "user_id": user.id,
                    "token_id": getattr(token, "id", None),
                    "ip_address": request.META.get("REMOTE_ADDR"),
                },
            )
            record_suspended_user_rejection("token_auth")
            raise AuthenticationFailed("User account is suspended")

        if application_is_inactive:
            raise AuthenticationFailed("UserApplication inactive or deleted")

        if token.scoping_organization_id:
            # We need to make sure the organization to which the token has access is the same as the one in the URL
            organization = None
            organization_context = organization_service.get_organization_by_id(
                id=token.organization_id, include_projects=False, include_teams=False
            )
            if organization_context:
                organization = organization_context.organization

            if organization:
                resolved_url = resolve(request.path_info)
                target_org_id_or_slug = resolved_url.kwargs.get("organization_id_or_slug")
                if target_org_id_or_slug:
                    if (
                        organization.slug != target_org_id_or_slug
                        and organization.id != target_org_id_or_slug
                    ):
                        raise AuthenticationFailed("Unauthorized organization access.")
                # We want to limit org scoped tokens access to org level endpoints only
                # Except some none-org level endpoints that we added special treatments for
                elif resolved_url.url_name not in ["sentry-api-0-organizations"]:
                    raise AuthenticationFailed(
                        "This token access is limited to organization endpoints."
                    )
            else:
                raise AuthenticationFailed("Cannot resolve organization from token.")

        return self.transform_auth(
            user,
            token,
            "api_token",
            api_token_type=self.token_name,
            api_token_is_sentry_app=getattr(user, "is_sentry_app", False),
        )


@AuthenticationSiloLimit(SiloMode.CELL, SiloMode.CONTROL)
class AgentTokenAuthentication(StandardAuthentication):
    """Authenticates the Seer agent's typed capability JWT.

    The agent credential remains the authorization authority. A non-authoritative,
    ephemeral copy of the delegating user is returned only for compatibility with
    callsites that still require ``request.user``; API access is derived from the
    delegating member or approved superuser context, capped by the token."""

    token_name = b"bearer"

    def accepts_auth(self, auth: list[bytes]) -> bool:
        if not super().accepts_auth(auth) or len(auth) != 2:
            return False
        return agent_token.is_agent_token_string(force_str(auth[1]))

    def authenticate_token(self, request: Request, token_str: str) -> tuple[Any, Any]:
        def fail(reason: str, **extra: Any) -> NoReturn:
            # TODO(jstanley): Temporary logging to disambiguate agent-token 401s. Every
            # rejection below returns the same opaque message, so a rejected credential
            # is indistinguishable from no credential at all -- and because the scope
            # challenge (403 insufficient_scope) lives downstream of authentication, a
            # failure here silently forecloses the write-approval flow rather than
            # prompting for it. Mirrors viewer_context_auth.failed below.
            # Remove once the auth issue is resolved.
            #
            # Deliberately free of request-derived strings. `request.path` carries the
            # org and project slugs, and a JWT library's message can quote the token it
            # failed on -- neither belongs in a production log. Numeric ids and the
            # exception's class name say which of the seven rejections fired, which is
            # the whole diagnostic need.
            logger.warning(
                "agent_token_auth.failed",
                extra={"reason": reason, **extra},
            )
            raise AuthenticationFailed("Invalid agent token")

        try:
            claims = agent_token.decode_agent_token(token_str)
            # Building the token casts org and scopes too, so any missing/mis-typed claim
            # in a signed token is a clean 401 here, not a 500 downstream.
            auth_token = agent_token.build_authenticated_token(claims)
            user_id = auth_token.user_id
        except (PyJWTError, KeyError, ValueError, TypeError) as exc:
            fail("decode_failed", error_type=type(exc).__name__)

        if user_id is None:
            fail("no_user_principal", org_id=auth_token.organization_id)

        # The delegating user must still be valid even though they are not the request user.
        if auth_token.superuser is not None:
            # Non-members do not necessarily receive this cell's user-cache invalidations.
            users = user_service.get_many(filter={"user_ids": [user_id]})
            user = users[0] if users else None
        else:
            user = user_service.get_user(user_id=user_id)
        if user is None:
            fail("user_not_found", user_id=user_id)
        if not user.is_active:
            fail("user_inactive", user_id=user_id)
        if getattr(user, "is_suspended", False):
            fail("user_suspended", user_id=user_id)

        org_context = organization_service.get_organization_by_id(
            id=auth_token.organization_id,
            user_id=user_id,
            include_projects=False,
            include_teams=False,
        )
        if org_context is None:
            fail("org_context_missing", user_id=user_id, org_id=auth_token.organization_id)
        if auth_token.superuser is not None:
            if resolve_superuser_access(auth_token.superuser, user, org_context) is None:
                fail("superuser_access_invalid", user_id=user_id)
        elif org_context.member is None:
            fail("org_membership_missing", user_id=user_id, org_id=auth_token.organization_id)
        if not features.has(
            agent_token.FEATURE_FLAG,
            org_context.organization,
            actor=user,
            skip_experiment_exposure=True,
        ):
            fail("feature_flag_off", user_id=user_id, org_id=auth_token.organization_id)

        compatibility_user = user.copy(
            update={
                "is_staff": False,
                "is_superuser": False,
                "permissions": frozenset(),
            }
        )
        return self.transform_auth(compatibility_user, auth_token)


@AuthenticationSiloLimit(SiloMode.CONTROL, SiloMode.CELL)
class OrgAuthTokenAuthentication(StandardAuthentication):
    token_name = b"bearer"

    def accepts_auth(self, auth: list[bytes]) -> bool:
        if not super().accepts_auth(auth) or len(auth) != 2:
            return False

        token_str = force_str(auth[1])
        return token_str.startswith(SENTRY_ORG_AUTH_TOKEN_PREFIX)

    def authenticate_token(self, request: Request, token_str: str) -> tuple[Any, Any]:
        token_hashed = hash_token(token_str)

        token: OrgAuthTokenReplica | OrgAuthToken
        if SiloMode.get_current_mode() == SiloMode.CELL:
            try:
                token = OrgAuthTokenReplica.objects.get(
                    token_hashed=token_hashed,
                    date_deactivated__isnull=True,
                )
            except OrgAuthTokenReplica.DoesNotExist:
                raise AuthenticationFailed("Invalid org token")
        else:
            try:
                token = OrgAuthToken.objects.get(
                    token_hashed=token_hashed, date_deactivated__isnull=True
                )
            except OrgAuthToken.DoesNotExist:
                raise AuthenticationFailed("Invalid org token")

        return self.transform_auth(
            None,
            token,
            "api_token",
            api_token_type=self.token_name,
            api_token_is_org_token=True,
        )


@AuthenticationSiloLimit(SiloMode.CONTROL, SiloMode.CELL)
class ServiceAccountTokenAuthentication(StandardAuthentication):
    """
    Authenticates a service account token, minted by hand or issued to the account by an
    OAuth approval. The request acts as the token's service account, never as the person
    who created or approved the token, with the token's scopes capped by the account's
    current scopes.
    """

    token_name = b"bearer"

    def accepts_auth(self, auth: list[bytes]) -> bool:
        if not super().accepts_auth(auth) or len(auth) != 2:
            return False
        return force_str(auth[1]).startswith(SERVICE_ACCOUNT_TOKEN_PREFIX)

    def _authenticate_oauth_token(
        self, request: Request, token_str: str
    ) -> tuple[ServiceAccountPrincipal, AuthenticatedToken]:
        """
        An OAuth token issued to a service account acts as the account, never as the person
        who approved it, with its scopes capped by the account's current scopes. It skips the
        user checks, so it doesn't depend on the approver staying active.
        """
        hashed_token = hashlib.sha256(token_str.encode()).hexdigest()
        token: ApiToken | ApiTokenReplica | None
        if SiloMode.get_current_mode() == SiloMode.CELL:
            token = ApiTokenReplica.objects.get_or_none(
                hashed_token=hashed_token, service_account_id__isnull=False
            )
        else:
            token = ApiToken.objects.select_related("application").get_or_none(
                hashed_token=hashed_token, service_account_id__isnull=False
            )
        # Approval only issues these for org-scoped applications.
        if (
            token is None
            or token.service_account_id is None
            or token.scoping_organization_id is None
        ):
            raise AuthenticationFailed("Invalid service account token")
        organization_id = token.scoping_organization_id

        if token.is_expired():
            raise AuthenticationFailed("Token expired")

        if isinstance(token, ApiTokenReplica):
            application_is_active = token.application_is_active
        else:
            application_is_active = token.application is None or token.application.is_active
        if not application_is_active:
            raise AuthenticationFailed("UserApplication inactive or deleted")

        resolved = resolve_service_account(token.service_account_id, organization_id)
        if resolved is None:
            raise AuthenticationFailed("Invalid service account token")
        principal, account_auth = resolved

        _check_organization_url(request, organization_id)
        scopes = sorted(set(token.get_scopes()) & set(account_auth.scopes))
        return principal, account_auth.copy(update={"scopes": scopes})

    def authenticate_token(self, request: Request, token_str: str) -> tuple[Any, Any]:
        token_hashed = hash_token(token_str)

        token: ServiceAccountToken | ServiceAccountTokenReplica
        if SiloMode.get_current_mode() == SiloMode.CONTROL:
            try:
                token = ServiceAccountToken.objects.get(
                    token_hashed=token_hashed, date_deactivated__isnull=True
                )
            except ServiceAccountToken.DoesNotExist:
                return self._authenticate_oauth_token(request, token_str)
            service_account_id = token.service_account_id
            token_id = token.id
        else:
            try:
                token = ServiceAccountTokenReplica.objects.select_related("service_account").get(
                    token_hashed=token_hashed, date_deactivated__isnull=True
                )
            except ServiceAccountTokenReplica.DoesNotExist:
                return self._authenticate_oauth_token(request, token_str)
            service_account_id = token.service_account.service_account_id
            token_id = token.token_id

        if token.date_expires is not None and token.date_expires <= timezone.now():
            raise AuthenticationFailed("Token expired")

        resolved = resolve_service_account(service_account_id, token.organization_id)
        if resolved is None:
            raise AuthenticationFailed("Invalid service account token")
        principal, account_auth = resolved

        _check_organization_url(request, token.organization_id)

        # Token scopes are fixed at creation, so narrowing the account narrows the token,
        # but widening the account doesn't widen it.
        scopes = sorted(set(token.scope_list) & set(account_auth.scopes))
        record_token_use(organization_id=token.organization_id, token_id=token_id)
        return principal, account_auth.copy(update={"scopes": scopes})


@AuthenticationSiloLimit(SiloMode.CELL)
class DSNAuthentication(StandardAuthentication):
    token_name = b"dsn"

    def authenticate_token(self, request: Request, token: str) -> tuple[Any, Any]:
        try:
            key = ProjectKey.from_dsn(token)
        except ProjectKey.DoesNotExist:
            raise AuthenticationFailed("Invalid dsn")

        if not key.is_active:
            raise AuthenticationFailed("Invalid dsn")

        scope = sentry_sdk.get_isolation_scope()
        scope.set_tag("api_token_type", self.token_name)
        scope.set_attribute("api_token_type", self.token_name.decode())
        scope.set_tag("api_project_key", key.id)
        scope.set_attribute("api_project_key", key.id)

        return (AnonymousUser(), AuthenticatedToken.from_token(key))


@AuthenticationSiloLimit(SiloMode.CELL)
class SignedRequestAuthentication(BaseAuthentication):
    def authenticate(self, request: Request) -> tuple[Any, Any]:
        user = process_signature(request)
        if not user:
            return (AnonymousUser(), None)

        setattr(request, "user_from_signed_request", True)
        return (user, None)


@AuthenticationSiloLimit(SiloMode.CONTROL, SiloMode.CELL)
class RpcSignatureAuthentication(StandardAuthentication):
    """
    Authentication for cross-region RPC requests.
    Requests are sent with an HMAC signed by a shared private key.
    """

    token_name = b"rpcsignature"

    def accepts_auth(self, auth: list[bytes]) -> bool:
        if not auth or len(auth) < 2:
            return False
        return auth[0].lower() == self.token_name

    def authenticate_token(self, request: Request, token: str) -> tuple[Any, Any]:
        if not compare_signature(request.path_info, request.body, token):
            raise AuthenticationFailed("Invalid signature")

        sentry_sdk.get_isolation_scope().set_tag("rpc_auth", True)
        sentry_sdk.get_isolation_scope().set_attribute("rpc_auth", True)

        return (AnonymousUser(), token)


def compare_service_signature(
    url: str,
    body: bytes,
    signature: str,
    shared_secret_setting: list[str],
    service_name: str,
    signature_prefix: str = "rpc0",
    include_url_in_signature: bool = False,
) -> bool:
    """
    Generic function to compare request data + signature signed by one of the shared secrets.

    Once a key has been able to validate the signature other keys will
    not be attempted. We should only have multiple keys during key rotations.

    Args:
        url: The request URL path
        body: The request body
        signature: The signature to validate
        shared_secret_setting: List of shared secrets from settings
        service_name: Name of the service for logging (e.g., "Seer", "Launchpad")
        signature_prefix: Expected prefix for the signature (e.g., "rpc0", "service0"). The colon will be added automatically. Defaults to "rpc0" for backward compatibility.
        include_url_in_signature: If True, signs "url:body". If False, signs only "body". Defaults to False for backward compatibility.
    """

    if not shared_secret_setting:
        raise RpcAuthenticationSetupException(
            f"Cannot validate {service_name} request signatures without shared secret"
        )

    # Ensure no empty secrets
    if any(not secret.strip() for secret in shared_secret_setting):
        raise RpcAuthenticationSetupException(
            f"Cannot validate {service_name} request signatures with empty shared secret"
        )

    if not signature.startswith(f"{signature_prefix}:"):
        logger.error(
            "%s signature validation failed: invalid signature prefix (expected %s)",
            service_name,
            signature_prefix,
        )
        return False

    try:
        # We aren't using the version bits currently.
        _, signature_data = signature.split(":", 2)

        if include_url_in_signature:
            signature_input = b"%s:%s" % (
                url.encode("utf8"),
                body,
            )
        else:
            signature_input = body

        for key in shared_secret_setting:
            computed = hmac.new(key.encode(), signature_input, hashlib.sha256).hexdigest()
            is_valid = constant_time_compare(computed.encode(), signature_data.encode())
            if is_valid:
                return True
    except Exception:
        logger.exception("%s signature validation failed", service_name)
        return False

    logger.error("%s signature validation failed", service_name)

    return False


class HmacSignatureAuthentication(StandardAuthentication):
    """
    HMAC authentication for service-to-service requests.
    Requests are sent with an HMAC signed by a shared private key.

    Subclasses should define:
    - shared_secret_setting_name: str - name of the settings attribute (e.g., "SEER_RPC_SHARED_SECRET")
    - service_name: str - name of the service for logging (e.g., "Seer", "Launchpad")
    - sdk_tag_name: str - name for the SDK tag (e.g., "seer_rpc_auth", "launchpad_rpc_auth")
    - signature_prefix: str - prefix for the signature format (e.g., "rpc0", "service0"). The colon will be added automatically. Defaults to "rpc0" for backward compatibility.
    - include_url_in_signature: bool - If True, signs "url:body". If False, signs only "body". Defaults to False for backward compatibility.
    """

    token_name = b"rpcsignature"
    shared_secret_setting_name: str
    service_name: str
    sdk_tag_name: str
    signature_prefix: str = "rpc0"
    include_url_in_signature: bool = False

    def accepts_auth(self, auth: list[bytes]) -> bool:
        if not auth or len(auth) < 2:
            return False
        return auth[0].lower() == self.token_name

    def authenticate_token(self, request: Request, token: str) -> tuple[Any, Any]:
        shared_secret_setting = getattr(settings, self.shared_secret_setting_name, None)

        if shared_secret_setting is None:
            raise RpcAuthenticationSetupException(
                f"Cannot validate {self.service_name} request signatures without shared secret"
            )

        if not compare_service_signature(
            request.path_info,
            request.body,
            token,
            shared_secret_setting,
            self.service_name,
            self.signature_prefix,
            self.include_url_in_signature,
        ):
            raise AuthenticationFailed("Invalid signature")

        sentry_sdk.get_isolation_scope().set_tag(self.sdk_tag_name, True)
        sentry_sdk.get_isolation_scope().set_attribute(self.sdk_tag_name, True)

        return (AnonymousUser(), token)


class ViewerContextAuthentication(BaseAuthentication):
    """Authenticate requests using X-Viewer-Context headers.

    Accepts JWT (HS256) ``X-Viewer-Context`` headers.
    Used by trusted services (e.g., Seer) that echo back the viewer context
    originally signed by Sentry.

    Identity-only contexts derive access from organization membership. An optional
    Sentry-signed superuser context instead produces an org-bound credential;
    shared access checks validate it again and cap it to read-only scopes.
    A service account context produces a ``ServiceAccountPrincipal`` and a credential
    bound to the account's organization and current scopes.
    """

    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        from sentry.viewer_context import (
            ActorType,
            _get_verification_keys,
            get_acting_user_id,
            viewer_context_from_header,
        )

        header = request.META.get("HTTP_X_VIEWER_CONTEXT")
        if not header:
            return None

        verification_keys = _get_verification_keys()
        vc = viewer_context_from_header(header)

        if vc is not None and vc.actor.type == ActorType.SERVICE_ACCOUNT:
            service_account_auth = authenticate_service_account(vc)
            if service_account_auth is None:
                return None
            sentry_sdk.get_isolation_scope().set_tag("viewer_context_auth", True)
            sentry_sdk.get_isolation_scope().set_attribute("viewer_context_auth", True)
            return service_account_auth

        user_id = get_acting_user_id(vc)
        superuser = from_viewer_context_superuser(vc.actor.superuser) if vc is not None else None

        if vc is None or user_id is None:
            # TODO(jstanley): Temporary logging for debugging non-public prod 401s
            # during X-Viewer-Context propagation (Seer code mode callbacks).
            # Remove once the auth issue is resolved.
            logger.warning(
                "viewer_context_auth.failed",
                extra={
                    "reason": "vc_not_resolved" if vc is None else "no_user_id",
                    "header_length": len(header),
                    "header_is_jwt": "." in header and header.count(".") == 2,
                    "verification_key_count": len(verification_keys),
                    "path": request.path,
                },
            )
            return None

        user = user_service.get_user(user_id=user_id)
        if user is None or not user.is_active or getattr(user, "is_suspended", False):
            # TODO(jstanley): Temporary logging for debugging non-public prod 401s
            # during X-Viewer-Context propagation (Seer code mode callbacks).
            # Remove once the auth issue is resolved.
            logger.warning(
                "viewer_context_auth.failed",
                extra={
                    "reason": "user_not_found"
                    if user is None
                    else "user_suspended"
                    if getattr(user, "is_suspended", False)
                    else "user_inactive",
                    "vc_user_id": user_id,
                    "path": request.path,
                },
            )
            if user is not None and getattr(user, "is_suspended", False):
                record_suspended_user_rejection("viewer_context_auth")
            return None

        sentry_sdk.get_isolation_scope().set_tag("viewer_context_auth", True)
        sentry_sdk.get_isolation_scope().set_attribute("viewer_context_auth", True)
        # Viewer context comes from a trusted first-party service. Keep auth
        # session-like for permission derivation, but mark it so org access can
        # avoid requiring browser-session SSO state on service callbacks.
        setattr(request, "user_from_viewer_context", True)

        if superuser is not None:
            org_context = (
                organization_service.get_organization_by_id(
                    id=vc.organization_id,
                    user_id=user.id,
                    include_projects=False,
                    include_teams=False,
                )
                if vc.organization_id is not None
                else None
            )
            delegated = (
                resolve_superuser_access(superuser, user, org_context)
                if org_context is not None
                else None
            )
            if delegated is None:
                raise AuthenticationFailed("Invalid superuser access")
            scopes, _ = delegated
            credential = AuthenticatedToken(
                kind="viewer_context",
                user_id=user.id,
                organization_id=vc.organization_id,
                scopes=sorted(scopes),
                superuser=superuser,
            )
            # Org-bound access must not enable global staff/superuser bypasses.
            user = user.copy(
                update={"is_staff": False, "is_superuser": False, "permissions": frozenset()}
            )
            return (user, credential)

        # Return None for auth to match session behavior —
        # determine_access will derive scopes from org membership role.
        return (user, None)
