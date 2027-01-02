from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import timedelta

from django.utils.crypto import constant_time_compare, salted_hmac
from sentry_redis_tools.clients import RedisCluster, StrictRedis

from sentry.utils import redis

# No 0/O or 1/I, so a code read off an email can't be mistyped as another code.
SIGNUP_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
SIGNUP_CODE_LENGTH = 8
MAX_SIGNUP_CODE_ATTEMPTS = 5

count_signup_code_attempt = redis.load_redis_script("auth/count_signup_code_attempt.lua")


@dataclass(frozen=True)
class IssuedSignupCode:
    verification_id: str
    """Identifies this verification to whoever started the signup, through a session or response."""
    code: str = field(repr=False)


def _get_redis_client() -> RedisCluster[str] | StrictRedis[str]:
    # Signup verification runs in the control silo.
    return redis.redis_clusters.get("default")


def _code_key(verification_id: str) -> str:
    return f"signup-verification-code:v1:{verification_id}"


def _hash_code(verification_id: str, code: str) -> str:
    # Keyed with SECRET_KEY: 40 bits is easy to brute force from a plain hash
    # if the Redis contents leak.
    return salted_hmac(
        "sentry.auth.signup_verification_code", f"{verification_id}:{code}"
    ).hexdigest()


def _normalize_signup_code(code: str) -> str:
    """Accept codes typed in lowercase or pasted with spaces or dashes."""
    return "".join(code.split()).replace("-", "").upper()


def issue_signup_code(email: str, ttl: timedelta) -> IssuedSignupCode:
    verification_id = secrets.token_urlsafe(32)
    code = "".join(secrets.choice(SIGNUP_CODE_ALPHABET) for _ in range(SIGNUP_CODE_LENGTH))

    pipe = _get_redis_client().pipeline()
    key = _code_key(verification_id)
    pipe.hmset(
        key,
        {
            "email": email.lower(),
            "code_hash": _hash_code(verification_id, code),
            "attempts": 0,
        },
    )
    pipe.expire(key, int(ttl.total_seconds()))
    pipe.execute()

    return IssuedSignupCode(verification_id=verification_id, code=code)


def check_signup_code(verification_id: str, email: str, code: str) -> bool:
    """
    Check a code against the verification it was issued for.

    A correct code works once. After MAX_SIGNUP_CODE_ATTEMPTS attempts the
    verification is deleted, and the signup has to send a new code.
    """
    client = _get_redis_client()
    key = _code_key(verification_id)
    result = count_signup_code_attempt((key,), (), client)
    if result is None:
        return False

    attempts, stored_email, stored_hash = result
    if int(attempts) > MAX_SIGNUP_CODE_ATTEMPTS:
        client.delete(key)
        return False

    if not constant_time_compare(stored_email, email.lower()):
        return False
    if not constant_time_compare(
        stored_hash, _hash_code(verification_id, _normalize_signup_code(code))
    ):
        return False

    # Only one of two concurrent correct attempts deletes the key.
    return client.delete(key) == 1
