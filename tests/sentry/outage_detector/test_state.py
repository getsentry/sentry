import dataclasses

import msgspec
import pytest

from sentry.outage_detector.checks import CheckStatus
from sentry.outage_detector.score import WindowScore
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.state import (
    HEALTHY,
    OutageState,
    Status,
    advance,
    load_states,
    save_states,
    state_key,
)
from sentry.outage_detector.store import Client
from sentry.utils import json, redis

SETTINGS = ClassSettings(
    confirm_seconds=90,
    fast_confirm_seconds=60,
    resolve_seconds=300,
    reopen_seconds=900,
    max_backdate_seconds=600,
    expire_seconds=900,
)
WINDOW = 30
START = 1700000010

# One letter per window: healthy, abnormal, suspect or fast confirm. Upper case means the same
# score with an open-only check, or whatever check the test passes. `?` is a thin window that
# can't decide anything, which is a healthy score with an open-only check.
SCORES: dict[str, WindowScore] = {
    ".": WindowScore(0, 200, 0.01, 0.0, 0.0, abnormal=False, suspect=False, fast_confirm=False),
    "a": WindowScore(10, 200, 0.01, 4.0, 0.05, abnormal=True, suspect=False, fast_confirm=False),
    "s": WindowScore(20, 200, 0.01, 13.0, 0.1, abnormal=True, suspect=True, fast_confirm=False),
    "f": WindowScore(60, 200, 0.01, 69.0, 0.3, abnormal=True, suspect=True, fast_confirm=True),
}


def replay(
    windows: str, state: OutageState = HEALTHY, upper: CheckStatus = CheckStatus.OPEN_ONLY
) -> list[OutageState]:
    states = []
    for i, letter in enumerate(windows.replace(" ", "")):
        if letter == "?":
            score, check = SCORES["."], CheckStatus.OPEN_ONLY
        else:
            score = SCORES[letter.lower()]
            check = upper if letter.isupper() else CheckStatus.OK
        state = advance(state, START + i * WINDOW, WINDOW, score, SETTINGS, check)
        states.append(state)
    return states


LETTERS = {
    Status.HEALTHY: ".",
    Status.ABNORMAL: "A",
    Status.SUSPECTED: "S",
    Status.CONFIRMED: "C",
    Status.RESOLVED: "R",
    Status.EXPIRED: "X",
}


def statuses(
    windows: str, state: OutageState = HEALTHY, upper: CheckStatus = CheckStatus.OPEN_ONLY
) -> str:
    return "".join(LETTERS[state.status] for state in replay(windows, state, upper))


@pytest.mark.parametrize(
    "windows,expected",
    [
        (". a .", ". A ."),
        # Confirms after 90 s of new windows that pass.
        (". a s s s s", ". A S S S C"),
        # A blip can't confirm itself.
        (". s . . . s s", ". S S S . S S"),
        # Abnormal windows and up to 60 s of healthy ones pause it. More healthy ones reset it.
        (". s a s s s", ". S S S S C"),
        (". s a s a s a s", ". S S S S S S C"),
        (". s . s . s s", ". S S S S S C"),
        (". s a . . s s s", ". S S S S S S C"),
        (". s a . . . s s s", ". S S S S . S S S"),
        # Thin windows pause confirm without resetting it.
        (". s s ? ? s s", ". S S S S S C"),
        # Fast confirm: 60 s of strong windows in a row.
        (". f f", ". S C"),
        (". f s f", ". S S S"),
        (". f ? f", ". S S C"),
        # Resolves after 300 s below abnormal. An abnormal window restarts the clock.
        (". f f . . . . . . . . . .", ". S C C C C C C C C C C R"),
        (". f f . . . . . a . . . . . . . . . .", ". S C C C C C C C C C C C C C C C C R"),
        # And pause resolve too.
        (". f f . . . . . ? . . . . . .", ". S C C C C C C C C C C C R R"),
        # Open-only windows can open and confirm an outage.
        (". S S S S", ". S S S C"),
        (". F F", ". S C"),
        (". A .", ". . ."),
        # And reopen a resolved one.
        (". f f . . . . . . . . . . A F", ". S C C C C C C C C C C R R C"),
        # But they don't reset progress or count toward resolve.
        (". s . . . S", ". S S S . S"),
        (". s s A s s", ". S S S S C"),
        (". f f . . . . . . . . A . .", ". S C C C C C C C C C C C R"),
        # Unless they pass suspect, which restarts the resolve clock like any failing window.
        (". f f . . . . . . . . A F . .", ". S C C C C C C C C C C C C C"),
        (". f f . . . . . . . . S" + " ." * 10, ". S C C C C C C C C C C" + " C" * 9 + " R"),
        # A confirmed outage they still show failing doesn't expire.
        ("f f" + " F" * 40, "S C" + " C" * 40),
    ],
)
def test_transitions(windows: str, expected: str) -> None:
    assert statuses(windows) == expected.replace(" ", "")


def test_two_60s_blips_60s_apart_confirm() -> None:
    # A dependency that fails for a minute twice in three minutes is having an outage.
    assert statuses(". s s . . s s") == ". S S S S S C".replace(" ", "")


def test_fast_confirm_needs_two_windows() -> None:
    settings = msgspec.structs.replace(SETTINGS, fast_confirm_seconds=60)
    suspected = advance(HEALTHY, START, 60, SCORES["f"], settings)
    assert suspected.status is Status.SUSPECTED
    assert advance(suspected, START + 60, 60, SCORES["f"], settings).status is Status.CONFIRMED


def test_backdates_to_the_first_abnormal_window() -> None:
    states = replay(". a a s s s s")
    assert states[-1].status is Status.CONFIRMED
    assert states[-1].started_at == START + WINDOW


@pytest.mark.parametrize("last", ["s", "f f"])
def test_backdating_is_capped(last: str) -> None:
    abnormal_windows = 30
    states = replay("a" * abnormal_windows + last)
    assert states[-1].started_at == START + abnormal_windows * WINDOW - 600


def test_resolve_ends_at_the_first_healthy_window() -> None:
    states = replay(". f f a . . . . . . . . . .")
    assert states[-1].status is Status.RESOLVED
    assert states[-1].started_at == START + WINDOW
    assert states[-1].ended_at == START + 4 * WINDOW
    assert states[-1].resolved_at == START + 13 * WINDOW


@pytest.mark.parametrize(
    "gap,windows,status,started_at",
    [
        # A suspect window within 15 min of resolving reopens the same outage.
        (29, "s", Status.CONFIRMED, START),
        (29, "f", Status.CONFIRMED, START),
        (29, "a", Status.RESOLVED, START),
        (29, "?", Status.RESOLVED, START),
        # Later, it's a new outage.
        (31, "s", Status.SUSPECTED, None),
        (31, ".", Status.HEALTHY, None),
    ],
)
def test_reopen(gap: int, windows: str, status: Status, started_at: int | None) -> None:
    resolved = OutageState(
        status=Status.RESOLVED, started_at=START, ended_at=START, resolved_at=START + 10 * WINDOW
    )
    states = replay("." * (10 + gap) + windows, resolved)
    assert states[-1].status is status
    if status is not Status.HEALTHY:
        expected_start = START if started_at is not None else START + (10 + gap) * WINDOW
        assert states[-1].started_at == expected_start


# An outage with fast_confirm_min_share of orgs failing gets up to max_full_outage_seconds.
@pytest.mark.parametrize("letter,windows", [("a", 20), ("s", 20), ("f", 40), ("F", 40)])
def test_a_long_outage_ends_as_a_level_shift(letter: str, windows: int) -> None:
    settings = msgspec.structs.replace(
        SETTINGS, max_outage_seconds=20 * WINDOW, max_full_outage_seconds=40 * WINDOW
    )
    score = SCORES[letter.lower()]
    check = CheckStatus.OPEN_ONLY if letter.isupper() else CheckStatus.OK
    state = HEALTHY
    seen = []
    for i in range(windows + 2):
        state = advance(state, START + i * WINDOW, WINDOW, score, settings, check)
        seen.append(state)

    assert seen[windows - 1].status is not Status.RESOLVED
    assert seen[windows] == OutageState(
        status=Status.RESOLVED,
        started_at=START,
        ended_at=START + windows * WINDOW,
        resolved_at=START + windows * WINDOW,
        scored_at=START + windows * WINDOW,
        level_shift=True,
    )
    # It doesn't reopen. Anything after it is a new outage.
    assert seen[windows + 1].started_at == START + (windows + 1) * WINDOW


def test_a_healthy_window_past_the_max_outage_resolves_as_usual() -> None:
    settings = msgspec.structs.replace(SETTINGS, max_outage_seconds=20 * WINDOW)
    state = HEALTHY
    for i, letter in enumerate("a" * 20 + "."):
        state = advance(state, START + i * WINDOW, WINDOW, SCORES[letter], settings)
    assert state == HEALTHY


@pytest.mark.parametrize(
    "windows,expected",
    [
        # 15 min without a scored window.
        ("f f" + " ?" * 30, "S C" + " C" * 29 + " X"),
        ("s" + " A" * 30, "S" + " S" * 29 + " X"),
        ("a" + " ?" * 30, "A" + " A" * 29 + " ."),
    ],
)
def test_states_without_scored_windows_expire(windows: str, expected: str) -> None:
    assert statuses(windows) == expected.replace(" ", "")


@pytest.mark.parametrize(
    "windows,expected",
    [
        # 15 min without a window that passes the suspect rule.
        ("s" + " a" * 30, "S" + " S" * 29 + " A"),
        ("s" + " a" * 29 + " A", "S" + " S" * 29 + " ."),
        ("s" + " a" * 28 + " s", "S" + " S" * 28 + " S"),
    ],
)
def test_paused_confirm_progress_expires(windows: str, expected: str) -> None:
    assert statuses(windows) == expected.replace(" ", "")


def test_paused_confirm_progress_starts_over() -> None:
    states = replay("s" + " a" * 30 + " s s s s")
    assert states[30].started_at == START + 30 * WINDOW
    assert states[30].confirmed_seconds == 0
    assert states[-1].status is Status.CONFIRMED


def test_a_stale_state_expires_before_its_next_window_counts() -> None:
    confirmed = replay("f f")[-1]
    expired = advance(confirmed, START + WINDOW + 900, WINDOW, SCORES["f"], SETTINGS)
    assert expired.status is Status.EXPIRED
    assert expired.ended_at == START + 2 * WINDOW

    abnormal = replay("a")[-1]
    bucket = START + 900
    suspected = advance(abnormal, bucket, WINDOW, SCORES["s"], SETTINGS)
    assert suspected.status is Status.SUSPECTED
    assert suspected.started_at == bucket


def test_an_expired_outage_ends_after_its_last_scored_window() -> None:
    expired = replay("f f" + " ?" * 30)[-1]
    assert expired.status is Status.EXPIRED
    assert (expired.started_at, expired.ended_at) == (START, START + 2 * WINDOW)
    assert expired.resolved_at == START + 31 * WINDOW


@pytest.fixture(params=["default", "cluster"])
def client(request: pytest.FixtureRequest) -> Client:
    return redis.redis_clusters.get(request.param)


def test_states_round_trip_and_skip_healthy(client: Client) -> None:
    key = state_key(WINDOW, "backend")
    confirmed = OutageState(status=Status.CONFIRMED, started_at=START, confirmed_seconds=90)
    expired = OutageState(status=Status.EXPIRED, started_at=START)
    assert load_states(client, key) == ({}, None)
    states = {"stripe": confirmed, "aws/s3": confirmed, "openai": expired}
    save_states(client, key, START, states)
    assert load_states(client, key) == ({"stripe": confirmed, "aws/s3": confirmed}, START)

    save_states(client, key, START + WINDOW, {"stripe": HEALTHY})
    assert load_states(client, key) == ({"aws/s3": confirmed}, START + WINDOW)

    # The window is saved even when nothing changed.
    save_states(client, key, START + 2 * WINDOW, {})
    assert load_states(client, key) == ({"aws/s3": confirmed}, START + 2 * WINDOW)


def test_load_skips_states_it_cant_read(client: Client) -> None:
    key = state_key(WINDOW, "backend")
    confirmed = OutageState(status=Status.CONFIRMED, started_at=START)
    stored = {**dataclasses.asdict(confirmed), "removed_field": 1}
    client.hset(key, "stripe", json.dumps(stored))
    client.hset(key, "openai", json.dumps({"status": "nope"}))
    client.hset(key, "anthropic", "not json")
    assert load_states(client, key) == ({"stripe": confirmed}, None)
