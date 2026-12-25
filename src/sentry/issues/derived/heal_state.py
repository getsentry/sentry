from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from sentry import options
from sentry.utils import metrics
from sentry.workflow_engine.caches.mapping import CacheMapping

logger = logging.getLogger(__name__)

# Sliding TTL, refreshed whenever state is saved (any mark or hash change). Continuous
# processing keeps state alive; once it goes quiet, expiry schedules a fresh discovery
# that picks up rows left below marks and double-checks a clean result.
_STATE_TTL_SECONDS = 12 * 60 * 60
# Bump when the state shape changes; incompatible cached state is discarded on load.
CURRENT_STATE_VERSION = 1


class HealSchedulerState(BaseModel):
    version: int = CURRENT_STATE_VERSION
    # Most recently observed pipeline hash.
    head_hash: str | None = None
    # Non-NULL stale pipeline hash to the next group ID to schedule.
    stale: dict[str, int] = Field(default_factory=dict)
    # When stale hash discovery last completed for this state; None until it does.
    discovered_at: datetime | None = None


# The Django cache pickles its values, and a pickled pydantic model does not load across pydantic
# major versions (INC-835). The legacy entry stays as the pickled model while old workers still
# read it. A second entry holds plain data under its own key, which any pydantic version can read.
# Rollout: write-plain on, then read-plain on, then stop writing the legacy entry.
_WRITE_PLAIN_OPTION = "issues.derived.heal-state.write-plain"
_READ_PLAIN_OPTION = "issues.derived.heal-state.read-plain"

_state_cache = CacheMapping[Literal["state"], HealSchedulerState](
    lambda key: key,
    namespace="issues-derived-heal",
    ttl_seconds=_STATE_TTL_SECONDS,
)
_plain_state_cache = CacheMapping[Literal["state"], dict[str, Any]](
    lambda key: key,
    namespace="issues-derived-heal-plain",
    ttl_seconds=_STATE_TTL_SECONDS,
)


def _to_plain(state: HealSchedulerState) -> dict[str, Any]:
    # Built by hand so this reads the same under pydantic 1 and 2.
    return {
        "version": state.version,
        "head_hash": state.head_hash,
        "stale": dict(state.stale),
        "discovered_at": state.discovered_at,
    }


def _load_plain() -> HealSchedulerState | None:
    try:
        value = _plain_state_cache.get("state")
    except Exception:
        logger.warning("heal_state.unreadable_cache_entry", extra={"entry": "plain"}, exc_info=True)
        metrics.incr("issues.derived.heal_state.unreadable_cache_entry", tags={"entry": "plain"})
        return None
    if not isinstance(value, dict):
        return None
    try:
        return HealSchedulerState(**value)
    except (ValidationError, TypeError):
        return None


def _load_legacy() -> HealSchedulerState | None:
    try:
        value = _state_cache.get("state")
    except Exception:
        # An entry pickled by another pydantic version can fail to unpickle in arbitrary ways.
        # Treat it as a miss: discovery reruns and rewrites the state.
        logger.warning(
            "heal_state.unreadable_cache_entry", extra={"entry": "legacy"}, exc_info=True
        )
        metrics.incr("issues.derived.heal_state.unreadable_cache_entry", tags={"entry": "legacy"})
        return None
    return value if isinstance(value, HealSchedulerState) else None


def load_state() -> HealSchedulerState | None:
    state = None
    if options.get(_READ_PLAIN_OPTION):
        state = _load_plain()
    if state is None:
        state = _load_legacy()
    return state if state is not None and state.version == CURRENT_STATE_VERSION else None


def save_state(state: HealSchedulerState) -> None:
    _state_cache.set("state", state)
    if options.get(_WRITE_PLAIN_OPTION):
        _plain_state_cache.set("state", _to_plain(state))
