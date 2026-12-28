from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence

import requests
from django.http import HttpRequest
from jwt import (
    DecodeError,
    ExpiredSignatureError,
    InvalidAlgorithmError,
    InvalidSignatureError,
    MissingRequiredClaimError,
)

from sentry.integrations.models.integration import Integration
from sentry.integrations.services.integration.model import RpcIntegration
from sentry.integrations.services.integration.service import integration_service
from sentry.integrations.types import IntegrationProviderSlug
from sentry.silo.base import control_silo_function
from sentry.utils import jwt
from sentry.utils.http import absolute_uri, percent_encode

INSTALL_KEY_FETCH_TIMEOUT = 10


class AtlassianConnectValidationError(Exception):
    pass


class AtlassianConnectTokenExpiredError(AtlassianConnectValidationError):
    pass


def get_query_hash(
    uri: str, method: str, query_params: Mapping[str, str | Sequence[str]] | None = None
) -> str:
    # see
    # https://developer.atlassian.com/static/connect/docs/latest/concepts/understanding-jwt.html#qsh
    uri = uri.rstrip("/")
    method = method.upper()
    if query_params is None:
        query_params = {}

    sorted_query = []
    for k, v in sorted(query_params.items()):
        # don't include jwt query param
        if k != "jwt":
            if isinstance(v, str):
                param_val = percent_encode(v)
            else:
                param_val = ",".join(percent_encode(val) for val in sorted(v))
            sorted_query.append(f"{percent_encode(k)}={param_val}")

    query_string = "{}&{}&{}".format(method, uri, "&".join(sorted_query))
    return hashlib.sha256(query_string.encode("utf8")).hexdigest()


def get_token(request: HttpRequest) -> str:
    try:
        # request.headers = {"Authorization": "JWT abc123def456"}
        auth_header: str = request.META["HTTP_AUTHORIZATION"]
        return auth_header.split(" ", 1)[1]
    except (KeyError, IndexError):
        raise AtlassianConnectValidationError("Missing/Invalid authorization header")


EXPECTED_ALG_FORMAT = "HS256"


def get_integration_from_jwt(
    token: str | None,
    path: str,
    provider: str,
    query_params: Mapping[str, str] | None,
    method: str = "GET",
) -> RpcIntegration:
    # https://developer.atlassian.com/static/connect/docs/latest/concepts/authentication.html
    # Extract the JWT token from the request's jwt query
    # parameter or the authorization header.
    if token is None:
        raise AtlassianConnectValidationError("No token parameter")
    # Decode the JWT token, without verification. This gives
    # you a header JSON object, a claims JSON object, and a signature.
    try:
        claims = jwt.peek_claims(token)
        headers = jwt.peek_header(token)
    except DecodeError as e:
        raise AtlassianConnectValidationError("Malformed token") from e

    # Extract the issuer ('iss') claim from the decoded, unverified
    # claims object. This is the clientKey for the tenant - an identifier
    # for the Atlassian application making the call
    issuer = claims.get("iss")
    # Look up the sharedSecret for the clientKey, as stored
    # by the add-on during the installation handshake
    if provider == IntegrationProviderSlug.JIRA.value:
        # Jira integrations are moving from clientKey to cloud ID keys, and a rekeyed
        # one is still named by its clientKey here.
        integration = integration_service.get_jira_integration_by_client_key(client_key=issuer)
    else:
        integration = integration_service.get_integration(provider=provider, external_id=issuer)
    if not integration:
        raise AtlassianConnectValidationError("No integration found")
    # Verify the signature with the sharedSecret and the algorithm specified in the header's
    # alg field.  We only need the token + shared secret and do not want to provide an
    # audience to the JWT validation that is require to match.  Bitbucket does give us an
    # audience claim however, so disable verification of this.
    key_id = headers.get("kid")
    alg = headers.get("alg")

    # Reject JWTs that specify an algorithm other than HS256 for symmetric validation.
    # This prevents algorithm confusion attacks where an attacker could specify "none"
    # or an asymmetric algorithm to bypass signature verification.
    if not key_id and alg != EXPECTED_ALG_FORMAT:
        raise AtlassianConnectValidationError("Invalid algorithm in JWT header")

    shared_secret = integration.metadata.get("shared_secret")

    try:
        # We only authenticate asymmetrically (through the CDN) if the event provides a key ID
        # in its JWT headers. This should only appear for install/uninstall events.
        # authenticate_asymmetric_jwt hardcodes algorithms=["RS256"], so the algorithm-confusion
        # attack (forcing an asymmetric public key to be used as an HMAC secret) is not possible.
        if key_id:
            decoded_claims = authenticate_asymmetric_jwt(token, key_id)
        elif shared_secret:
            decoded_claims = jwt.decode(token, shared_secret, audience=False)
        else:
            # Forge-only integrations have no Connect secret, so no Connect JWT can name them.
            raise AtlassianConnectValidationError("No Connect secret for this integration")
    except InvalidSignatureError as e:
        raise AtlassianConnectValidationError("Signature is invalid") from e
    except ExpiredSignatureError as e:
        raise AtlassianConnectTokenExpiredError("Signature is expired") from e
    except InvalidAlgorithmError as e:
        raise AtlassianConnectValidationError("Algorithm is invalid") from e
    except MissingRequiredClaimError as e:
        raise AtlassianConnectValidationError("Required claim is missing") from e

    verify_claims(decoded_claims, path, query_params, method)

    return integration


def verify_claims(
    claims: Mapping[str, str],
    path: str,
    query_params: Mapping[str, str] | None,
    method: str,
) -> None:
    # Verify the query has not been tampered by Creating a Query Hash
    # and comparing it against the qsh claim on the verified token.
    qsh = get_query_hash(path, method, query_params)
    if qsh != claims["qsh"]:
        raise AtlassianConnectValidationError("Query hash mismatch")


def authenticate_asymmetric_jwt(token: str | None, key_id: str) -> dict[str, str]:
    """
    Allows for Atlassian Connect installation lifecycle security improvements (i.e. verified senders)
    See: https://community.developer.atlassian.com/t/action-required-atlassian-connect-installation-lifecycle-security-improvements/49046
    """
    if token is None:
        raise AtlassianConnectValidationError("No token parameter")
    key_response = requests.get(
        f"https://connect-install-keys.atlassian.com/{key_id}", timeout=INSTALL_KEY_FETCH_TIMEOUT
    )
    public_key = key_response.content.decode("utf-8").strip()
    decoded_claims = jwt.decode(token, public_key, audience=absolute_uri(), algorithms=["RS256"])
    if not decoded_claims:
        raise AtlassianConnectValidationError("Unable to verify asymmetric installation JWT")
    return decoded_claims


def get_integration_from_request(request: HttpRequest, provider: str) -> RpcIntegration:
    return get_integration_from_jwt(request.GET.get("jwt"), request.path, provider, request.GET)


@control_silo_function
def parse_integration_from_request(request: HttpRequest, provider: str) -> Integration | None:
    token = (
        get_token(request=request)
        if request.META.get("HTTP_AUTHORIZATION") is not None
        else request.GET.get("jwt")
    )
    rpc_integration = get_integration_from_jwt(
        token=token,
        path=request.path,
        provider=provider,
        query_params=request.GET,
        method=request.method if request.method else "POST",
    )
    return Integration.objects.get_or_none(id=rpc_integration.id)
