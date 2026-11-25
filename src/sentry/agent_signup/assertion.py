"""
Service-signed identity assertions for anonymous agents (auth.md).

Registration returns an identity_assertion. The agent exchanges it at the token
endpoint (jwt-bearer grant) for a short-lived access token, and exchanges it
again when that token expires.

POC shortcut: HS256 with a key derived from SECRET_KEY, because Sentry is both
the issuer and the only verifier. Production would sign with an asymmetric key
published in a JWKS so other parties can verify assertions too.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime

import jwt as pyjwt
from django.conf import settings
from django.utils import timezone

from sentry.agent_signup.constants import PRE_CLAIM_SCOPES
from sentry.models.agentregistration import AgentRegistration
from sentry.utils import jwt
from sentry.utils.http import absolute_uri

ASSERTION_TYP = "oauth-id-jag+jwt"
ALGORITHM = "HS256"


class InvalidAssertion(Exception):
    pass


def _signing_key() -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(), b"sentry.agent_signup.assertion", hashlib.sha256
    ).hexdigest()


def issuer() -> str:
    return absolute_uri("/").rstrip("/")


def issue_assertion(registration: AgentRegistration) -> tuple[str, datetime]:
    """Sign an assertion for a pending registration. It lives as long as the registration."""
    now = timezone.now()
    expires_at = registration.expires_at
    payload = {
        "iss": issuer(),
        "aud": issuer(),
        "sub": registration.registration_id,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": secrets.token_urlsafe(16),
        "registration_type": "anonymous",
        "scope": " ".join(PRE_CLAIM_SCOPES),
    }
    token = jwt.encode(payload, _signing_key(), algorithm=ALGORITHM, headers={"typ": ASSERTION_TYP})
    return token, expires_at


def verify_assertion(token: str) -> str:
    """Return the registration_id the assertion names, or raise InvalidAssertion."""
    if not isinstance(token, str) or not token:
        raise InvalidAssertion("missing")
    try:
        header = jwt.peek_header(token)
        if header.get("typ") != ASSERTION_TYP or header.get("alg") != ALGORITHM:
            raise InvalidAssertion("wrong type")
        claims = jwt.decode(token, _signing_key(), audience=issuer(), algorithms=[ALGORITHM])
    except (pyjwt.PyJWTError, ValueError) as exc:
        raise InvalidAssertion(str(exc)) from exc
    if claims.get("iss") != issuer() or not isinstance(claims.get("sub"), str):
        raise InvalidAssertion("wrong issuer")
    return claims["sub"]
