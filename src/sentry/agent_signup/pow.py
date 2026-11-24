"""
Proof of work for anonymous agent signup.

A challenge is a signed, IP-bound, single-use token. The agent computes a
sequential SHA-256 hash chain from it and reports evenly spaced checkpoints.
The server re-computes a random sample of segments, so verification costs a
fraction of solving while skipping work is caught with high probability.

    h_0 = sha256(challenge)
    h_i = sha256(h_{i-1})
    checkpoints[j] = hex(h_{(j + 1) * iterations / segments})
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.core import signing
from django.core.cache import cache
from django.utils import timezone

from sentry import options

ALGORITHM = "sha256-chain-v1"
CHALLENGE_LIFETIME = timedelta(minutes=10)
_SALT = "sentry.agent_signup.pow"
_USED_KEY = "agent-signup:pow-used:{}"


class InvalidProofOfWork(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Challenge:
    token: str
    iterations: int
    segments: int
    expires_at: datetime


def _ip_tag(ip_address: str | None) -> str:
    return hashlib.sha256(f"pow:{ip_address or ''}".encode()).hexdigest()[:32]


def issue_challenge(ip_address: str | None) -> Challenge:
    iterations = options.get("agent-signup.pow-iterations")
    segments = options.get("agent-signup.pow-segments")
    iterations -= iterations % segments
    token = signing.dumps(
        {"n": secrets.token_hex(16), "ip": _ip_tag(ip_address), "it": iterations, "k": segments},
        salt=_SALT,
    )
    return Challenge(
        token=token,
        iterations=iterations,
        segments=segments,
        expires_at=timezone.now() + CHALLENGE_LIFETIME,
    )


def _chain(start: bytes, steps: int) -> bytes:
    value = start
    for _ in range(steps):
        value = hashlib.sha256(value).digest()
    return value


def solve(token: str, iterations: int, segments: int) -> list[str]:
    """Reference solver, used by tests and documented in auth.md."""
    value = hashlib.sha256(token.encode()).digest()
    step = iterations // segments
    checkpoints = []
    for _ in range(segments):
        value = _chain(value, step)
        checkpoints.append(value.hex())
    return checkpoints


def verify(solution: object, ip_address: str | None) -> None:
    """Raise InvalidProofOfWork unless `solution` is a fresh, valid solution for this IP."""
    if not isinstance(solution, dict):
        raise InvalidProofOfWork("pow_required")
    token = solution.get("challenge")
    checkpoints = solution.get("checkpoints")
    if not isinstance(token, str) or not isinstance(checkpoints, list):
        raise InvalidProofOfWork("pow_required")

    try:
        payload = signing.loads(token, salt=_SALT, max_age=int(CHALLENGE_LIFETIME.total_seconds()))
    except signing.SignatureExpired:
        raise InvalidProofOfWork("pow_expired")
    except signing.BadSignature:
        raise InvalidProofOfWork("pow_invalid")

    if not hmac.compare_digest(payload["ip"], _ip_tag(ip_address)):
        raise InvalidProofOfWork("pow_wrong_ip")

    iterations, segments = payload["it"], payload["k"]
    if len(checkpoints) != segments or not all(
        isinstance(c, str) and len(c) == 64 for c in checkpoints
    ):
        raise InvalidProofOfWork("pow_invalid")
    try:
        values = [bytes.fromhex(c) for c in checkpoints]
    except ValueError:
        raise InvalidProofOfWork("pow_invalid")

    # Consume before the expensive check so a challenge can never be verified twice.
    if not cache.add(_USED_KEY.format(payload["n"]), 1, int(CHALLENGE_LIFETIME.total_seconds())):
        raise InvalidProofOfWork("pow_reused")

    step = iterations // segments
    samples = min(options.get("agent-signup.pow-sampled-segments"), segments)
    rng = secrets.SystemRandom()
    for index in rng.sample(range(segments), samples):
        start = hashlib.sha256(token.encode()).digest() if index == 0 else values[index - 1]
        if not hmac.compare_digest(_chain(start, step), values[index]):
            raise InvalidProofOfWork("pow_invalid")
