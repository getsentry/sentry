"""
Short-lived sessions that let a caller with an API token ask for GitHub to be connected to an
organization, and a person approve it in their browser.

Each session is one JSON value in Redis. Every change replaces the whole value with a
compare-and-set, so when two requests race to move a session forward only one succeeds.
"""

from __future__ import annotations

import dataclasses
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TypedDict, Unpack

from django.conf import settings
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from pydantic import SecretStr
from redis.client import StrictRedis
from sentry_redis_tools.clients import RedisCluster

from sentry.integrations.models.integration import Integration
from sentry.models.apidevicecode import generate_user_code
from sentry.utils import json, redis
from sentry.utils.hashlib import sha256_text

INSTALL_SESSION_LIFETIME = timedelta(minutes=30)
"""Time available to finish a session, counted from its creation. It is never extended."""

EXPIRED_INSTALL_SESSION_RETENTION = timedelta(minutes=10)
"""Time a session is kept past its expiry, so that polling can report that it expired."""

OUTCOME_UNKNOWN = (
    "The request ran out of time while GitHub was being connected, so the outcome is unknown. "
    "Check the integrations of your Sentry organization before starting again."
)

_TOKEN_BYTES = 32
# What secrets.token_urlsafe(32) returns. Session ids and states both have this shape.
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")

_compare_and_set = redis.load_redis_script("utils/compare_and_set.lua")


class InstallSessionStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    DENIED = "denied"
    NEEDS_OWNER_APPROVAL = "needs_owner_approval"
    FAILED = "failed"
    EXPIRED = "expired"


class InstallSessionStep(StrEnum):
    CONFIRM = "confirm"
    OAUTH = "oauth"
    INSTALL = "install"
    LINKING = "linking"
    DONE = "done"


@dataclass(frozen=True)
class InstallSession:
    id: str
    organization_id: int
    creator_id: int
    created_by_agent: bool
    user_code: str
    github_org: str
    """
    Login of the GitHub account to connect, an organization or a person, as the creator typed it.
    The approver agrees to this account, so no other one may be connected.
    """
    expires_at: datetime
    status: InstallSessionStatus
    """Reads as EXPIRED once a pending session is past ``expires_at``."""
    step: InstallSessionStep
    approver_id: int | None = None
    browser_nonce_hash: str | None = field(default=None, repr=False)
    state_hash: str | None = field(default=None, repr=False)
    """Hash of the state sent with the current GitHub redirect, if the step has one."""
    github_login: str | None = None
    """Who the approver is on GitHub."""
    integration_id: int | None = None
    detail: str | None = None
    """
    Shown to the user and returned by the API, so it must be safe for both. Reads as
    OUTCOME_UNKNOWN once a session that was being linked has expired.
    """


@dataclass(frozen=True)
class StateMatch:
    session_id: str
    session: InstallSession | None
    """None if the state was already used or replaced, or if the session is gone."""


class InstallSessionChanges(TypedDict, total=False):
    """What a step may record. Identity, expiry, status and state can't be set this way."""

    approver_id: int | None
    browser_nonce_hash: str | None
    github_login: str | None


def _get_redis_client() -> RedisCluster[str] | StrictRedis[str]:
    return redis.redis_clusters.get(settings.SENTRY_SESSION_STORE_REDIS_CLUSTER)


def _session_key(session_id: str) -> str:
    return f"github-install-session:v1:{session_id}"


def _state_key(state_hash: str) -> str:
    return f"github-install-session-state:v1:{state_hash}"


def _hash_state(state: str) -> str:
    return sha256_text(state).hexdigest()


def _seconds_until_removal(session: InstallSession) -> int:
    remaining = session.expires_at + EXPIRED_INSTALL_SESSION_RETENTION - timezone.now()
    return int(remaining.total_seconds())


def _dump(session: InstallSession) -> str:
    return json.dumps({**dataclasses.asdict(session), "expires_at": session.expires_at.isoformat()})


def _load(value: str) -> InstallSession:
    data = json.loads(value)
    expires_at = datetime.fromisoformat(data["expires_at"])
    status = InstallSessionStatus(data["status"])
    step = InstallSessionStep(data["step"])
    detail = data["detail"]
    if status is InstallSessionStatus.PENDING and expires_at <= timezone.now():
        status = InstallSessionStatus.EXPIRED
        if step is InstallSessionStep.LINKING:
            detail = OUTCOME_UNKNOWN

    return InstallSession(
        id=data["id"],
        organization_id=data["organization_id"],
        creator_id=data["creator_id"],
        created_by_agent=data["created_by_agent"],
        user_code=data["user_code"],
        github_org=data["github_org"],
        expires_at=expires_at,
        status=status,
        step=step,
        approver_id=data["approver_id"],
        browser_nonce_hash=data["browser_nonce_hash"],
        state_hash=data["state_hash"],
        github_login=data["github_login"],
        integration_id=data["integration_id"],
        detail=detail,
    )


def create_install_session(
    *,
    organization_id: int,
    creator_id: int,
    created_by_agent: bool,
    github_org: str,
) -> InstallSession:
    session = InstallSession(
        id=secrets.token_urlsafe(_TOKEN_BYTES),
        organization_id=organization_id,
        creator_id=creator_id,
        created_by_agent=created_by_agent,
        user_code=generate_user_code(),
        github_org=github_org,
        expires_at=timezone.now() + INSTALL_SESSION_LIFETIME,
        status=InstallSessionStatus.PENDING,
        step=InstallSessionStep.CONFIRM,
    )
    ttl = INSTALL_SESSION_LIFETIME + EXPIRED_INSTALL_SESSION_RETENTION
    _get_redis_client().set(_session_key(session.id), _dump(session), ex=int(ttl.total_seconds()))
    return session


def get_install_session(session_id: str) -> InstallSession | None:
    if not _TOKEN_PATTERN.fullmatch(session_id):
        return None

    value = _get_redis_client().get(_session_key(session_id))
    return _load(value) if value is not None else None


def get_connected_account(session: InstallSession) -> str | None:
    """The name of the GitHub account that the session connected."""
    if session.integration_id is None:
        return None
    integration = Integration.objects.get_or_none(
        id=session.integration_id,
        organizationintegration__organization_id=session.organization_id,
    )
    # A GitHub integration is named after the account it's installed on.
    return integration.name if integration is not None else None


def match_state(state: str) -> StateMatch | None:
    """
    Finds which session sent the browser to GitHub with ``state``. Returns None only if no session
    did: a state that was used or replaced still belongs to its session, and to nothing else.
    """
    if not _TOKEN_PATTERN.fullmatch(state):
        return None

    state_hash = _hash_state(state)
    # An error report from here on would include the local variables.
    del state
    session_id = _get_redis_client().get(_state_key(state_hash))
    if session_id is None:
        return None

    # The index entry outlives the state, so the session decides whether it's still current.
    session = get_install_session(session_id)
    if (
        session is None
        or session.state_hash is None
        or not constant_time_compare(session.state_hash, state_hash)
    ):
        session = None
    return StateMatch(session_id=session_id, session=session)


def _advance(
    session: InstallSession,
    *,
    step: InstallSessionStep,
    status: InstallSessionStatus = InstallSessionStatus.PENDING,
    state_hash: str | None = None,
    integration_id: int | None = None,
    detail: str | None = None,
    changes: InstallSessionChanges | None = None,
) -> InstallSession | None:
    """
    Move the session on if it's still pending and where ``session`` says it is. Linking may also
    end after the expiry, so that what it did is recorded.
    """
    client = _get_redis_client()
    key = _session_key(session.id)
    value = client.get(key)
    if value is None:
        return None

    current = _load(value)
    ends_late_linking = (
        current.status is InstallSessionStatus.EXPIRED
        and current.step is InstallSessionStep.LINKING
        and step is InstallSessionStep.DONE
    )
    if (
        (current.status is not InstallSessionStatus.PENDING and not ends_late_linking)
        or current.step is not session.step
        or current.state_hash != session.state_hash
    ):
        return None

    updated = dataclasses.replace(
        current,
        step=step,
        status=status,
        state_hash=state_hash,
        integration_id=integration_id,
        detail=detail,
        **(changes or {}),
    )
    # The time left until removal is fixed when the session is created, so an update never extends it.
    ttl = _seconds_until_removal(current)
    if ttl <= 0 or not _compare_and_set((key,), ("1", value, _dump(updated), ttl), client):
        return None
    return updated


def transition(
    session: InstallSession, *, to: InstallSessionStep, **changes: Unpack[InstallSessionChanges]
) -> InstallSession | None:
    """
    Move a pending session to its next step, dropping any state it had.

    Returns None if the session expired or another request moved it first.
    """
    if to is InstallSessionStep.DONE:
        raise ValueError("Use finish() to end a session")
    return _advance(session, step=to, changes=changes)


def issue_state(
    session: InstallSession, *, to: InstallSessionStep, **changes: Unpack[InstallSessionChanges]
) -> tuple[InstallSession, SecretStr] | None:
    """
    Like ``transition()``, for a step that sends the browser to GitHub. Also returns the new
    single-use state for that redirect, which isn't stored and can't be read again. It's wrapped
    to stay out of error reports, which include local variables.
    """
    if to is InstallSessionStep.DONE:
        raise ValueError("Use finish() to end a session")

    ttl = _seconds_until_removal(session)
    if ttl <= 0:
        return None

    state = SecretStr(secrets.token_urlsafe(_TOKEN_BYTES))
    state_hash = _hash_state(state.get_secret_value())
    # Indexed first, so that a session never holds a state that can't be looked up. If the
    # session can't move on, the entry points at a session that doesn't accept this state.
    _get_redis_client().set(_state_key(state_hash), session.id, ex=ttl)
    updated = _advance(session, step=to, state_hash=state_hash, changes=changes)
    return (updated, state) if updated is not None else None


def finish(
    session: InstallSession,
    status: InstallSessionStatus,
    *,
    integration_id: int | None = None,
    detail: str | None = None,
) -> InstallSession | None:
    """
    End a pending session. A final status never changes.

    Returns None if another request moved the session first, or if it expired. A session that's
    being linked can still be ended after its expiry.
    """
    if status in (InstallSessionStatus.PENDING, InstallSessionStatus.EXPIRED):
        raise ValueError(f"A session can't be finished as {status}")
    return _advance(
        session,
        step=InstallSessionStep.DONE,
        status=status,
        integration_id=integration_id,
        detail=detail,
    )
