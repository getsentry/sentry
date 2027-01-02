from __future__ import annotations

import ipaddress
import re
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

from django.utils import timezone
from pydantic import (
    BaseModel,
    Extra,
    Field,
    StrictInt,
    StrictStr,
)
from sentry_redis_tools.clients import RedisCluster, StrictRedis

from sentry.utils import hashlib, redis

HANDOFF_LIFETIME = timedelta(minutes=15)
"""Time available to claim a handoff after it is issued."""

EXPIRED_HANDOFF_RETENTION = timedelta(days=1)
"""Time an unclaimed handoff is kept past expiry so late claims can be attributed."""

HANDOFF_CODE_PATTERN = re.compile(r"^sntryh_[A-Za-z0-9_-]{43}$")
"""Matches the codes issue_handoff mints: `sntryh_` and 32 random bytes, base64url."""

compare_and_delete = redis.load_redis_script("utils/compare_and_delete.lua")


class HandoffFlow(StrEnum):
    ADD_FEATURE = "add_feature"
    CREATE_PROJECT = "create_project"
    GUIDED_NEXT_STEPS = "guided_next_steps"
    ONBOARDING = "onboarding"


class AddFeatureProduct(StrEnum):
    TRACING = "tracing"
    AGENT_TRACING = "agent_tracing"

    @property
    def label(self) -> str:
        """The product name shown to the user and the agent."""
        return _ADD_FEATURE_PRODUCT_LABELS[self]


_ADD_FEATURE_PRODUCT_LABELS = {
    AddFeatureProduct.TRACING: "tracing",
    AddFeatureProduct.AGENT_TRACING: "AI agent tracing",
}


class AddFeatureContext(BaseModel):
    product: AddFeatureProduct
    project_id: StrictInt

    class Config:
        frozen = True
        extra = Extra.forbid


class ProjectSetupContext(BaseModel):
    run_id: StrictStr = Field(regex=r"^[a-f0-9]{32}$")

    class Config:
        frozen = True
        extra = Extra.forbid


HandoffContext = AddFeatureContext | ProjectSetupContext | None


class _AgentHandoff(BaseModel):
    """Authorization context approved by the user for one agent handoff."""

    handoff_id: StrictStr
    user_id: StrictInt
    organization_id: StrictInt
    application_id: StrictInt
    scope_list: tuple[StrictStr, ...]
    ip_address: StrictStr | None = None
    expires_at: datetime

    class Config:
        frozen = True
        extra = Extra.forbid


class AddFeatureHandoff(_AgentHandoff):
    flow: Literal[HandoffFlow.ADD_FEATURE]
    context: AddFeatureContext


class GuidedNextStepsHandoff(_AgentHandoff):
    flow: Literal[HandoffFlow.GUIDED_NEXT_STEPS] = HandoffFlow.GUIDED_NEXT_STEPS
    context: None = None


class OnboardingHandoff(_AgentHandoff):
    flow: Literal[HandoffFlow.ONBOARDING]
    context: ProjectSetupContext


class CreateProjectHandoff(_AgentHandoff):
    flow: Literal[HandoffFlow.CREATE_PROJECT]
    context: ProjectSetupContext


AgentHandoff = AddFeatureHandoff | CreateProjectHandoff | GuidedNextStepsHandoff | OnboardingHandoff


class _StoredAgentHandoff(BaseModel):
    __root__: AgentHandoff


class HandoffExpired(Exception):
    """The handoff was not claimed within its lifetime."""

    def __init__(self, handoff: AgentHandoff) -> None:
        super().__init__("Agent handoff has expired")
        self.handoff = handoff


@dataclass(frozen=True)
class IssuedAgentHandoff:
    handoff_id: str
    code: str = field(repr=False)
    expires_at: datetime


def _get_redis_client() -> RedisCluster[bytes] | StrictRedis[bytes]:
    # Minting and claiming both run in the control silo's Redis deployment.
    return redis.redis_clusters.get_binary("default")


def _handoff_key(code: str) -> str:
    # Versioned because replicas on an older payload schema reject unknown fields. During a
    # rollout each version sees the other's codes as unavailable instead of failing to parse.
    return f"agent-handoff:v4:{hashlib.sha256_text(code).hexdigest()}"


def normalize_handoff_ip(address: str | None) -> str | None:
    if address is None:
        return None

    try:
        return str(ipaddress.ip_address(address))
    except ValueError:
        return None


def _store_handoff(code: str, handoff: AgentHandoff, ttl: timedelta) -> bool:
    return bool(
        _get_redis_client().set(
            _handoff_key(code),
            handoff.json(exclude_defaults=True),
            ex=int(ttl.total_seconds()),
            nx=True,
        )
    )


def issue_handoff(
    *,
    flow: HandoffFlow,
    user_id: int,
    organization_id: int,
    application_id: int,
    scope_list: Sequence[str],
    ip_address: str | None,
    context: HandoffContext = None,
) -> IssuedAgentHandoff:
    handoff_id = uuid.uuid4().hex
    expires_at = timezone.now() + HANDOFF_LIFETIME
    handoff = _StoredAgentHandoff.parse_obj(
        {
            "handoff_id": handoff_id,
            "flow": flow,
            "user_id": user_id,
            "organization_id": organization_id,
            "application_id": application_id,
            "scope_list": tuple(scope_list),
            "ip_address": normalize_handoff_ip(ip_address),
            "context": context,
            "expires_at": expires_at,
        },
    ).__root__
    code = f"sntryh_{secrets.token_urlsafe(32)}"
    if not _store_handoff(code, handoff, HANDOFF_LIFETIME + EXPIRED_HANDOFF_RETENTION):
        raise RuntimeError("Unable to create an agent handoff")

    return IssuedAgentHandoff(handoff_id=handoff_id, code=code, expires_at=expires_at)


def consume_handoff(code: str) -> AgentHandoff | None:
    """Consume a handoff once; unavailable codes reveal no previous context."""
    client = _get_redis_client()
    key = _handoff_key(code)
    value = client.get(key)
    if value is None:
        return None

    handoff = _StoredAgentHandoff.parse_raw(value).__root__
    if handoff.expires_at <= timezone.now():
        raise HandoffExpired(handoff)

    # Compare-and-delete works on both Redis Cluster and sharded deployments.
    # Only the caller that deletes the value may receive its authorization context.
    if not compare_and_delete((key,), (value,), client):
        return None

    return handoff


def restore_handoff(code: str, handoff: AgentHandoff) -> None:
    """Make a consumed handoff claimable again for the rest of its lifetime."""
    retained_until = handoff.expires_at + EXPIRED_HANDOFF_RETENTION
    _store_handoff(code, handoff, retained_until - timezone.now())


def revoke_handoff(code: str) -> None:
    _get_redis_client().delete(_handoff_key(code))
