from __future__ import annotations

import dataclasses
import logging
from collections.abc import Mapping
from enum import StrEnum

from sentry.outage_detector.checks import CheckStatus
from sentry.outage_detector.score import WindowScore
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client
from sentry.utils import json

logger = logging.getLogger(__name__)

# advance() expires states itself. This only clears the key if the detector stops running.
STATE_TTL_SECONDS = 24 * 60 * 60


class Status(StrEnum):
    HEALTHY = "healthy"
    ABNORMAL = "abnormal"
    SUSPECTED = "suspected"
    CONFIRMED = "confirmed"
    RESOLVED = "resolved"
    # An outage that went too long without a scored window. We log it and drop the state.
    EXPIRED = "expired"


OUTAGE_STATUSES = frozenset({Status.SUSPECTED, Status.CONFIRMED})
_OPEN_STATUSES = OUTAGE_STATUSES | {Status.ABNORMAL}


@dataclasses.dataclass(frozen=True)
class OutageState:
    status: Status = Status.HEALTHY
    # Window start times: started_at is the first abnormal window and ended_at the first healthy one.
    started_at: int | None = None
    ended_at: int | None = None
    # The window the outage resolved or expired in.
    resolved_at: int | None = None
    # The last window with enough data to score.
    scored_at: int | None = None
    # While suspected, how many seconds of windows have passed the suspect rule.
    confirmed_seconds: int = 0
    fast_confirm_streak: int = 0
    # While confirmed, when windows stopped being abnormal, and for how long.
    healthy_since: int | None = None
    healthy_seconds: int = 0
    # While suspected, the last window that passed the suspect rule.
    suspect_at: int | None = None
    # While suspected, seconds of healthy windows in a row.
    paused_seconds: int = 0
    # It ran past max_outage_seconds, so it ended without recovering.
    level_shift: bool = False
    # The confirmed parent this leaf's outage is part of.
    parent: str | None = None


HEALTHY = OutageState()
_FIELDS = frozenset(field.name for field in dataclasses.fields(OutageState))


def _outage_start(state: OutageState, bucket: int, settings: ClassSettings) -> int:
    """Back-date an outage to its first abnormal window, but not too far."""
    if state.status is Status.SUSPECTED and state.started_at is not None:
        return state.started_at
    return max(state.started_at or bucket, bucket - settings.max_backdate_seconds)


def pause(
    state: OutageState, bucket: int, window_seconds: int, settings: ClassSettings
) -> OutageState:
    """Handle a window without enough data to score. Keep the state unless it expired or stalled."""
    if state.scored_at is None or bucket - state.scored_at < settings.expire_seconds:
        if _confirm_stalled(state, bucket, settings):
            return HEALTHY
        return state
    if state.status not in OUTAGE_STATUSES:
        return HEALTHY
    return expire(state, bucket, window_seconds)


def expire(state: OutageState, bucket: int, window_seconds: int) -> OutageState:
    """End an outage at the end of its last scored window."""
    return OutageState(
        status=Status.EXPIRED,
        started_at=state.started_at,
        ended_at=state.scored_at + window_seconds if state.scored_at is not None else None,
        resolved_at=bucket,
    )


def _confirm_stalled(state: OutageState, bucket: int, settings: ClassSettings) -> bool:
    return (
        state.status is Status.SUSPECTED
        and state.suspect_at is not None
        and bucket - state.suspect_at >= settings.max_confirm_pause_seconds
    )


def _can_reopen(state: OutageState, bucket: int, settings: ClassSettings) -> bool:
    return (
        state.status is Status.RESOLVED
        and not state.level_shift
        and state.resolved_at is not None
        and bucket - state.resolved_at <= settings.reopen_seconds
    )


def advance(
    state: OutageState,
    bucket: int,
    window_seconds: int,
    score: WindowScore,
    settings: ClassSettings,
    check: CheckStatus = CheckStatus.OK,
) -> OutageState:
    """Return the state after the next window.

    A window whose check isn't OK only counts if it passes the suspect rule. Then it can open,
    confirm or keep open an outage, but it can't resolve one or reset its progress.
    """
    if state.scored_at is not None and bucket - state.scored_at >= settings.expire_seconds:
        # The last scored window is too old, so expire the state before we use it.
        state = pause(state, bucket, window_seconds, settings)
        if state.status is Status.EXPIRED:
            return state
    if check is not CheckStatus.OK and not score.suspect:
        return pause(state, bucket, window_seconds, settings)
    if (
        state.status in _OPEN_STATUSES
        and state.started_at is not None
        and bucket - state.started_at >= settings.max_outage_seconds
        and score.abnormal
        and (
            score.share < settings.fast_confirm_min_share
            or bucket - state.started_at >= settings.max_full_outage_seconds
        )
    ):
        return OutageState(
            status=Status.RESOLVED,
            started_at=state.started_at,
            ended_at=bucket,
            resolved_at=bucket,
            scored_at=bucket,
            level_shift=True,
        )
    replace = dataclasses.replace
    if check is not CheckStatus.OK and state.status is Status.CONFIRMED:
        if score.suspect:
            return replace(state, scored_at=bucket, healthy_since=None, healthy_seconds=0)
        return replace(state, scored_at=bucket)
    streak = state.fast_confirm_streak + 1 if score.fast_confirm else 0
    state = replace(state, fast_confirm_streak=streak, scored_at=bucket)

    if state.status is Status.CONFIRMED:
        if score.abnormal:
            return replace(state, healthy_since=None, healthy_seconds=0)
        healthy_since = bucket if state.healthy_since is None else state.healthy_since
        healthy_seconds = state.healthy_seconds + window_seconds
        if healthy_seconds < settings.resolve_seconds:
            return replace(state, healthy_since=healthy_since, healthy_seconds=healthy_seconds)
        return OutageState(
            status=Status.RESOLVED,
            started_at=state.started_at,
            ended_at=healthy_since,
            resolved_at=bucket,
            scored_at=bucket,
        )

    if state.status is Status.RESOLVED:
        if _can_reopen(state, bucket, settings):
            if score.suspect:
                return replace(state, status=Status.CONFIRMED, ended_at=None, resolved_at=None)
            return state
        state = replace(HEALTHY, fast_confirm_streak=streak, scored_at=bucket)

    # Two windows at least, so one bad window can't confirm on its own.
    if streak >= 2 and streak * window_seconds >= settings.fast_confirm_seconds:
        return replace(
            state, status=Status.CONFIRMED, started_at=_outage_start(state, bucket, settings)
        )

    if state.status is Status.SUSPECTED and score.suspect:
        confirmed_seconds = state.confirmed_seconds + window_seconds
        status = Status.CONFIRMED if confirmed_seconds >= settings.confirm_seconds else state.status
        return replace(
            state,
            status=status,
            confirmed_seconds=confirmed_seconds,
            suspect_at=bucket,
            paused_seconds=0,
        )

    if _confirm_stalled(state, bucket, settings):
        state = replace(HEALTHY, fast_confirm_streak=streak, scored_at=bucket)

    if state.status is Status.SUSPECTED and score.abnormal:
        # Abnormal but not suspect: don't add confirm time, but don't reset it either.
        return replace(state, paused_seconds=0)

    if state.status is Status.SUSPECTED:
        paused = state.paused_seconds + window_seconds
        if paused <= settings.suspect_healthy_pause_seconds:
            return replace(state, paused_seconds=paused)

    if score.suspect:
        return replace(
            state,
            status=Status.SUSPECTED,
            started_at=_outage_start(state, bucket, settings),
            confirmed_seconds=0,
            suspect_at=bucket,
            paused_seconds=0,
        )

    if score.abnormal:
        return replace(
            state,
            status=Status.ABNORMAL,
            started_at=state.started_at or bucket,
            confirmed_seconds=0,
        )
    return HEALTHY


def state_key(window_seconds: int, client_class: str) -> str:
    return f"outage-detector-state:{window_seconds}:{client_class}"


# Hash field for the last saved window. No dependency name starts with an underscore.
_SAVED_BUCKET = "_bucket"


def load_states(client: Client, key: str) -> tuple[dict[str, OutageState], int | None]:
    """Load each dependency's state and the last window whose states were saved."""
    states = {}
    saved_bucket = None
    for dependency, raw in client.hgetall(key).items():
        if dependency == _SAVED_BUCKET:
            saved_bucket = int(raw)
            continue
        try:
            data = json.loads(raw)
            known = {name: value for name, value in data.items() if name in _FIELDS}
            states[dependency] = OutageState(**{**known, "status": Status(data["status"])})
        except (ValueError, KeyError, TypeError, AttributeError):
            logger.warning("outage_detector.bad_state", extra={"dependency": dependency})
    return states, saved_bucket


def save_states(client: Client, key: str, bucket: int, changed: Mapping[str, OutageState]) -> None:
    """Store each changed state, and forget the ones that are healthy or expired."""
    forget = [
        dep for dep, state in changed.items() if state.status in (Status.HEALTHY, Status.EXPIRED)
    ]
    stored: dict[str | bytes, int | str] = {
        dep: json.dumps(dataclasses.asdict(state))
        for dep, state in changed.items()
        if dep not in forget
    }
    pipeline = client.pipeline(transaction=False)
    if forget:
        pipeline.hdel(key, *forget)
    # Save the window and the states in one command, so a retry knows they're already saved.
    pipeline.hmset(key, {**stored, _SAVED_BUCKET: bucket})
    pipeline.expire(key, STATE_TTL_SECONDS)
    pipeline.execute()
