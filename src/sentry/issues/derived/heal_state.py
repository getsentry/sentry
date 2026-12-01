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
# major versions (INC-835). With the option on, store plain data and rebuild the model on read.
_STORE_AS_DICT_OPTION = "issues.derived.heal-state.store-as-dict"

_state_cache = CacheMapping[Literal["state"], HealSchedulerState | dict[str, Any]](
    lambda key: key,
    namespace="issues-derived-heal",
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


def load_state() -> HealSchedulerState | None:
    try:
        value = _state_cache.get("state")
    except Exception:
        # An entry pickled by another pydantic version can fail to unpickle in arbitrary ways.
        # Treat it as a miss: discovery reruns and rewrites the state.
        logger.warning("heal_state.unreadable_cache_entry", exc_info=True)
        metrics.incr("issues.derived.heal_state.unreadable_cache_entry")
        return None

    state: HealSchedulerState | None
    if isinstance(value, dict):
        try:
            state = HealSchedulerState(**value)
        except (ValidationError, TypeError):
            return None
    elif isinstance(value, HealSchedulerState):
        state = value
    else:
        return None
    return state if state.version == CURRENT_STATE_VERSION else None


def save_state(state: HealSchedulerState) -> None:
    if options.get(_STORE_AS_DICT_OPTION):
        _state_cache.set("state", _to_plain(state))
    else:
        _state_cache.set("state", state)
