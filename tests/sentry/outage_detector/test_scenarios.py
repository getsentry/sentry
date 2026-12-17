"""Scenarios that run the detector against simulated orgs.

Part A checks one org's vote in one window. Part B drives ClassDetector against Redis window by
window, with a population of orgs whose calls, sampling, errors and outages are simulated.
"""

from __future__ import annotations

import dataclasses
import heapq
import logging
import math
import random
from collections.abc import Callable
from typing import Any

import msgspec
import pytest

from sentry.outage_detector.client_classes import BACKEND, ClientClass
from sentry.outage_detector.detector import ClassDetector
from sentry.outage_detector.keys import bucket_key, count_field, volume_key
from sentry.outage_detector.outcomes import Outcome, weight_class
from sentry.outage_detector.settings import ClassSettings
from sentry.outage_detector.store import Client
from sentry.outage_detector.windows import is_active, is_failing, window_from_fields
from sentry.utils import redis

FAILURES = frozenset({Outcome.SERVER_ERROR, Outcome.NO_RESPONSE})
OK = Outcome.OK
CLIENT_ERROR = Outcome.CLIENT_ERROR
SERVER_ERROR = Outcome.SERVER_ERROR
NO_RESPONSE = Outcome.NO_RESPONSE
ERROR = Outcome.ERROR_EVENT


@dataclasses.dataclass(frozen=True)
class OrgCase:
    # (project, outcome, weight, count)
    rows: list[tuple[int, Outcome, int, int]]
    verdict: str
    recent_call_rate: float | None = None


ORG_CASES = {
    "A1 busy org, 10% sampled, 6 of 20 spans failed": OrgCase(
        [(1, OK, 10, 14), (1, SERVER_ERROR, 10, 6)], "failing"
    ),
    "A2 one ok span at 1%, no history": OrgCase([(1, OK, 100, 1)], "inactive"),
    "A2b one ok span at 1%, usually 100 calls": OrgCase([(1, OK, 100, 1)], "healthy", 100),
    "A3 one ok span at 1% and 3 errors, usually 100 calls": OrgCase(
        [(1, OK, 100, 1), (1, ERROR, 1, 3)], "healthy", 100
    ),
    "A4 1% sampled, 1% of 10k calls failing": OrgCase(
        [(1, OK, 100, 99), (1, SERVER_ERROR, 100, 1), (1, ERROR, 1, 100)], "healthy"
    ),
    "A5 full outage": OrgCase([(1, SERVER_ERROR, 100, 100), (1, ERROR, 1, 10_000)], "failing"),
    "A5b full outage, the SDK drops failed spans": OrgCase(
        [(1, ERROR, 1, 10_000)], "failing", 10_000
    ),
    "A6a 3 errors and no spans, usually 100 calls": OrgCase([(1, ERROR, 1, 3)], "healthy", 100),
    "A6b 3 errors and no spans, usually 4 calls": OrgCase([(1, ERROR, 1, 3)], "failing", 4),
    "A7 3 errors, never sent a span": OrgCase([(1, ERROR, 1, 3)], "inactive"),
    "A8 an org that calls hourly: 1 failed span and 3 retry errors": OrgCase(
        [(1, SERVER_ERROR, 1, 1), (1, ERROR, 1, 3)], "inactive", 0.1
    ),
    "A8b the same org, next window: 3 retry errors": OrgCase([(1, ERROR, 1, 3)], "inactive", 0.1),
    "A10 401s": OrgCase([(1, OK, 1, 10), (1, CLIENT_ERROR, 1, 10)], "healthy"),
    "A11 every call times out": OrgCase([(1, NO_RESPONSE, 1, 10)], "failing"),
    "A11b every call times out, 10% sampled": OrgCase([(1, NO_RESPONSE, 10, 3)], "failing"),
    "A12 one project fails, the org's other one is busier": OrgCase(
        [(1, OK, 1, 100), (2, SERVER_ERROR, 1, 10)], "healthy"
    ),
    "A12b one project fails, the org's other one is quieter": OrgCase(
        [(1, OK, 1, 5), (2, SERVER_ERROR, 1, 10)], "failing"
    ),
    "A13 failed spans and their errors": OrgCase(
        [(1, OK, 1, 5), (1, SERVER_ERROR, 1, 5), (1, ERROR, 1, 5)], "failing"
    ),
    "A14 one failed span at 1%, no history": OrgCase([(1, SERVER_ERROR, 100, 1)], "inactive"),
    "A15 two failed spans at 1%": OrgCase([(1, SERVER_ERROR, 100, 2)], "failing"),
    "A17 one ok span at 5% and 2 errors, usually 20 calls": OrgCase(
        [(1, OK, 20, 1), (1, ERROR, 1, 2)], "healthy", 20
    ),
}

# We get these wrong: each failure is counted more than once. Fixing them needs deduping
# when we write counts.
KNOWN_WRONG = {
    "A9 retries: 10% of 100 calls fail, each tried 3 times": OrgCase(
        [(1, OK, 1, 90), (1, SERVER_ERROR, 1, 30), (1, ERROR, 1, 10)], "healthy"
    ),
    "A16 one failure sent as 3 error events": OrgCase(
        [(1, OK, 1, 9), (1, SERVER_ERROR, 1, 1), (1, ERROR, 1, 3)], "healthy"
    ),
}


def vote(case: OrgCase) -> str:
    settings = ClassSettings()
    fields = {count_field(1, p, o, w): str(c) for p, o, w, c in case.rows}
    org = window_from_fields("stripe", 0, fields, FAILURES).orgs[1]
    org.recent_call_rate = case.recent_call_rate
    if is_failing(org, settings):
        return "failing"
    return "healthy" if is_active(org, settings) else "inactive"


@pytest.mark.parametrize("name", list(ORG_CASES))
def test_org_votes(name: str) -> None:
    assert vote(ORG_CASES[name]) == ORG_CASES[name].verdict


@pytest.mark.xfail(strict=True, reason="a failure that's reported more than once counts more")
@pytest.mark.parametrize("name", list(KNOWN_WRONG))
def test_known_wrong_org_votes(name: str) -> None:
    assert vote(KNOWN_WRONG[name]) == KNOWN_WRONG[name].verdict


WINDOW = 30
T0 = 1_800_000_000 - 1_800_000_000 % 3600
EVENT_MINUTE = 70
TICK = 10
# Log every window, since the tests read scores and baselines from the window logs.
SETTINGS = ClassSettings(baseline_min_hours=1, baseline_min_windows=60, log_sample_rate=1.0)


def at(minutes: float) -> int:
    return int(T0 + minutes * 60)


class Rng:
    def __init__(self, seed: int) -> None:
        self.r = random.Random(seed)

    def random(self) -> float:
        return self.r.random()

    def uniform(self, a: float, b: float) -> float:
        return self.r.uniform(a, b)

    def choice(self, items: list[Any], weights: list[float] | None = None) -> Any:
        return self.r.choices(items, weights=weights)[0]

    def poisson(self, mean: float) -> int:
        if mean > 50:
            return max(0, round(self.r.gauss(mean, math.sqrt(mean))))
        limit, k, prod = math.exp(-mean), 0, self.r.random()
        while prod > limit:
            k += 1
            prod *= self.r.random()
        return k

    def binomial(self, n: int, p: float) -> int:
        if n <= 0 or p <= 0:
            return 0
        if p >= 1:
            return n
        if n > 200:
            sd = math.sqrt(n * p * (1 - p))
            return min(n, max(0, round(self.r.gauss(n * p, sd))))
        return sum(1 for _ in range(n) if self.r.random() < p)


@dataclasses.dataclass
class SimOrg:
    id: int
    # Mean calls per window to each dependency it calls.
    deps: dict[str, float]
    sample_rate: float
    fail: float
    sends_errors: bool
    drops_failed_spans: bool
    tracing: bool
    projects: int
    # Windows where the org's own bug fails every call, during warm-up.
    bursts: set[int]


def make_orgs(
    seed: int,
    count: int,
    first_id: int,
    deps: Callable[[Rng, float], dict[str, float]],
    flaky_share: float = 0.12,
    broken_share: float = 0.03,
) -> list[SimOrg]:
    """Lognormal call rates with a long tail. Most orgs rarely fail, some are flaky or broken."""
    rng = Rng(seed)
    orgs = []
    for i in range(count):
        calls = min(max(rng.r.lognormvariate(math.log(3), 2.2), 0.02), 20_000)
        kind = rng.random()
        if kind < 1 - flaky_share - broken_share:
            fail = min(max(rng.r.lognormvariate(math.log(0.002), 1.0), 0.0001), 0.02)
        elif kind < 1 - broken_share:
            fail = rng.uniform(0.02, 0.08)
        else:
            fail = rng.uniform(0.2, 0.4)
        bursts: set[int] = set()
        w = 0
        while w < 400:
            if rng.random() < 1 / 1500:
                length = rng.r.randrange(2, 20)
                bursts.update(range(w, w + length))
                w += length
            w += 1
        dep_calls = deps(rng, calls)
        if calls > 500:
            sample_rate = rng.choice([0.01, 0.05, 0.1])
        elif calls > 50:
            sample_rate = rng.choice([0.1, 0.25, 1.0])
        else:
            sample_rate = rng.choice([0.1, 0.5, 1.0, 1.0])
        orgs.append(
            SimOrg(
                id=first_id + i,
                deps=dep_calls,
                sample_rate=sample_rate,
                fail=fail,
                sends_errors=rng.random() < 0.6,
                drops_failed_spans=rng.random() < 0.2,
                tracing=rng.random() > 0.08,
                projects=2 if rng.random() < 0.2 else 1,
                bursts=bursts,
            )
        )
    return orgs


@dataclasses.dataclass(frozen=True)
class Outage:
    deps: frozenset[str]
    orgs: frozenset[int] | None
    start: int
    end: int
    # Chance each call fails while it lasts.
    p: float
    outcome: Outcome = SERVER_ERROR
    # From here on, the orgs' calls hang and they send nothing.
    silent_from: int | None = None


@dataclasses.dataclass(frozen=True)
class SpanStall:
    """Spans for windows that start in [start, end) arrive at `until`. Errors stay on time."""

    start: int
    end: int
    until: int


@dataclasses.dataclass
class Run:
    transitions: list[dict[str, Any]]
    windows: list[dict[str, Any]]
    moved: list[tuple[str, str]]

    def after(self, minute: float) -> list[tuple[str, str, str, str]]:
        """(dependency, window start, decided at, to) for transitions from this minute on."""
        return [
            (t["dependency"], _mmss(t["bucket"]), _mmss(t["decided_at"]), str(t["to"]))
            for t in self.transitions
            if t["bucket"] >= at(minute)
        ]


def _mmss(ts: float) -> str:
    seconds = int(ts - T0)
    return f"{seconds // 60}:{seconds % 60:02d}"


class Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.now = 0.0
        self.run = Run([], [], [])

    def emit(self, record: logging.LogRecord) -> None:
        fields = {**record.__dict__, "decided_at": self.now}
        if record.msg == "outage_detector.transition":
            self.run.transitions.append(fields)
        elif record.msg == "outage_detector.window":
            self.run.windows.append(fields)
        elif record.msg == "outage_detector.moved_under_parent":
            self.run.moved.append((fields["dependency"], fields["parent"]))


def simulate(
    client: Client,
    orgs: list[SimOrg],
    end_minute: float,
    outages: tuple[Outage, ...] = (),
    stall: SpanStall | None = None,
    client_class: ClientClass = BACKEND,
    settings: ClassSettings = SETTINGS,
) -> Run:
    """Write each window's counts as they'd arrive and run the detector every 10 s."""
    detector = ClassDetector(client, client_class, settings, WINDOW, FAILURES, lambda: 0.0)
    name = client_class.name
    rng = Rng(7)
    capture = Capture()
    detector_logger = logging.getLogger("sentry.outage_detector.detector")
    old_level = detector_logger.level
    detector_logger.setLevel(logging.INFO)
    detector_logger.addHandler(capture)
    # (arrives at, sequence, key, field, count). An empty field is the class volume.
    pending: list[tuple[float, int, str, str, int]] = []
    seq = 0

    def send(arrives: float, key: str, field: str, count: int) -> None:
        nonlocal seq
        seq += 1
        heapq.heappush(pending, (arrives, seq, key, field, count))

    next_window = now = T0
    try:
        while now <= at(end_minute):
            while next_window + WINDOW <= now:
                index = (next_window - T0) // WINDOW
                window_end = next_window + WINDOW
                for org in orgs:
                    for dep, mean in org.deps.items():
                        calls = rng.poisson(mean)
                        if not calls:
                            continue
                        p, outcome = org.fail, SERVER_ERROR
                        silent = False
                        for outage in outages:
                            if dep in outage.deps and (
                                outage.orgs is None or org.id in outage.orgs
                            ):
                                overlap = min(outage.end, window_end) - max(
                                    outage.start, next_window
                                )
                                if overlap > 0:
                                    share = overlap / WINDOW
                                    p, outcome = share * outage.p + (1 - share) * p, outage.outcome
                                    silent = silent or (
                                        outage.silent_from is not None
                                        and next_window >= outage.silent_from
                                    )
                        if silent:
                            continue
                        if index in org.bursts and next_window < at(EVENT_MINUTE - 5):
                            p = 1.0
                        failed = rng.binomial(calls, min(p, 1.0))
                        weight = weight_class(org.sample_rate, None)
                        span_at = window_end + rng.uniform(0.2, 3.0)
                        if stall and stall.start <= next_window < stall.end:
                            span_at = max(span_at, stall.until + rng.uniform(0.2, 3.0))
                        error_at = window_end + rng.uniform(0.2, 3.0)
                        key = bucket_key(WINDOW, name, dep, next_window)
                        for project in range(1, org.projects + 1):
                            share = 1.0 if org.projects == 1 else (0.7 if project == 1 else 0.3)
                            ok_spans = rng.binomial(
                                round((calls - failed) * share), org.sample_rate
                            )
                            project_failed = round(failed * share)
                            spans = 0
                            if org.tracing:
                                failed_spans = 0
                                if not (org.drops_failed_spans and outcome is NO_RESPONSE):
                                    failed_spans = rng.binomial(project_failed, org.sample_rate)
                                for o, count in ((OK, ok_spans), (outcome, failed_spans)):
                                    if count:
                                        send(
                                            span_at,
                                            key,
                                            count_field(org.id, project, o, weight),
                                            count,
                                        )
                                spans = ok_spans + failed_spans
                            if spans:
                                send(span_at, volume_key(WINDOW, name, next_window), "", spans)
                            if org.sends_errors and project_failed:
                                field = count_field(org.id, project, ERROR, 1)
                                send(error_at, key, field, project_failed)
                next_window += WINDOW
            pipeline = client.pipeline(transaction=False)
            while pending and pending[0][0] <= now:
                _, _, key, field, count = heapq.heappop(pending)
                if field:
                    pipeline.hincrby(key, field, count)
                else:
                    pipeline.incrby(key, count)
            pipeline.execute()
            capture.now = now
            detector.score_ready_windows(now)
            now += TICK
    finally:
        detector_logger.removeHandler(capture)
        detector_logger.setLevel(old_level)
    return capture.run


def stripe(rng: Rng, calls: float) -> dict[str, float]:
    return {"stripe": calls}


def openai(rng: Rng, calls: float) -> dict[str, float]:
    return {"openai": calls}


def aws(rng: Rng, calls: float) -> dict[str, float]:
    region = rng.choice(["us-east-1", "eu-west-1", "us-west-2"], [0.6, 0.25, 0.15])
    deps = {
        f"aws/{service}/{region}": calls * rng.uniform(0.3, 1.0)
        for service, chance in (("s3", 0.8), ("dynamodb", 0.4), ("sqs", 0.3))
        if rng.random() < chance
    }
    return deps or {f"aws/s3/{region}": calls}


def stripe_and_openai(rng: Rng, calls: float) -> dict[str, float]:
    # Stripe is a tenth of the class's volume, so losing its calls doesn't hold windows back.
    return {"stripe": calls, "openai": 9 * calls}


def pick(orgs: list[SimOrg], share: float, seed: int) -> frozenset[int]:
    rng = Rng(seed)
    return frozenset(org.id for org in orgs if rng.random() < share)


STRIPE = make_orgs(11, 200, 1, stripe)
STRIPE_DEPS = frozenset({"stripe"})


@pytest.fixture
def client() -> Client:
    client = redis.redis_clusters.get("default")
    client.flushdb()
    return client


def test_quiet_day(client: Client) -> None:
    run = simulate(client, STRIPE, 100)
    assert run.after(EVENT_MINUTE - 5) == []


def test_full_outage_confirms_fast_and_resolves(client: Client) -> None:
    outage = Outage(STRIPE_DEPS, pick(STRIPE, 0.8, 1), at(70), at(80), 0.95)
    run = simulate(client, STRIPE, 90, (outage,))
    assert run.after(EVENT_MINUTE - 5) == [
        ("stripe", "70:00", "70:40", "suspected"),
        ("stripe", "70:30", "71:10", "confirmed"),
        ("stripe", "84:30", "85:10", "resolved"),
    ]


def test_partial_outage_confirms_without_flapping(client: Client) -> None:
    # 15% of orgs fail, which scores close to the suspect threshold on a ~4% baseline.
    outage = Outage(STRIPE_DEPS, pick(STRIPE, 0.15, 2), at(70), at(85), 0.95)
    run = simulate(client, STRIPE, 92, (outage,))
    transitions = run.after(EVENT_MINUTE - 5)
    assert [to for _, _, _, to in transitions] == ["suspected", "confirmed", "resolved"]
    assert transitions[0][2] == "70:40"
    assert transitions[1][2] <= "77:30"


def test_abnormal_windows_dont_raise_the_baseline(client: Client) -> None:
    # A library release breaks 20 small orgs for 20 minutes. It's abnormal for a while first.
    small = [org for org in STRIPE if 3 <= org.deps["stripe"] <= 30 and org.tracing][:20]
    outage = Outage(STRIPE_DEPS, frozenset(org.id for org in small), at(70), at(90), 1.0)
    run = simulate(client, STRIPE, 92, (outage,))

    assert run.after(EVENT_MINUTE - 5)[0] == ("stripe", "70:00", "70:40", "abnormal")
    baselines = {w["bucket"]: w["baseline"] for w in run.windows}
    assert baselines[at(91)] == pytest.approx(baselines[at(70)], rel=0.01)


def test_span_consumer_stall_on_a_big_dependency_opens_nothing(client: Client) -> None:
    # Errors arrive on time and spans 5 minutes late. Orgs with only errors can't all look
    # failing.
    orgs = make_orgs(23, 2000, 5001, openai)
    stall = SpanStall(at(70), at(75), at(75) + 30)
    run = simulate(client, orgs, 80, stall=stall)
    timed_out = [w for w in run.windows if str(w["readiness"]) == "timed_out"]
    assert timed_out
    assert run.after(EVENT_MINUTE - 5) == []


def test_leaf_outages_move_under_their_confirmed_service(client: Client) -> None:
    orgs = make_orgs(17, 300, 1001, aws)
    leaves = frozenset({"aws/s3/us-east-1", "aws/s3/eu-west-1"})
    run = simulate(client, orgs, 73, (Outage(leaves, None, at(70), at(80), 0.95),))

    confirmed = {dep for dep, _, _, to in run.after(EVENT_MINUTE) if to == "confirmed"}
    assert confirmed == {*leaves, "aws/s3"}
    assert sorted(run.moved) == [(leaf, "aws/s3") for leaf in sorted(leaves)]


def test_an_outage_during_warm_up_doesnt_raise_the_baseline(client: Client) -> None:
    # Warm-up ends at 60:00, but the baseline has enough windows to judge by from 30:00.
    outage = Outage(STRIPE_DEPS, pick(STRIPE, 0.8, 1), at(40), at(50), 0.95)
    run = simulate(client, STRIPE, 55, (outage,))

    assert run.transitions == []
    baselines = {w["bucket"]: w["baseline"] for w in run.windows}
    assert baselines[at(50)] == pytest.approx(baselines[at(40)], rel=0.01)


def test_orgs_that_drop_out_dont_resolve_an_outage_early(client: Client) -> None:
    # Most orgs fail for 2 minutes, then their calls hang for 10. The rest stay healthy.
    orgs = make_orgs(29, 200, 1, stripe_and_openai)
    failing = pick(orgs, 0.8, 4)
    outage = Outage(STRIPE_DEPS, failing, at(70), at(82), 0.95, NO_RESPONSE, silent_from=at(72))
    run = simulate(client, orgs, 90, (outage,))

    stripe = [t for t in run.transitions if t["dependency"] == "stripe"]
    assert [str(t["to"]) for t in stripe] == ["suspected", "confirmed", "resolved"]
    assert stripe[-1]["ended_at"] >= at(82)


# At 40:00 the baseline is still warming up, but it has enough windows to leave out
# abnormal ones.
@pytest.mark.parametrize("start", [70, 40])
def test_a_permanent_rise_ends_as_a_level_shift(client: Client, start: int) -> None:
    rise = Outage(STRIPE_DEPS, pick(STRIPE, 0.3, 3), at(start), at(1000), 0.95)
    # Over 25% of orgs fail, so it runs to max_full_outage_seconds.
    settings = msgspec.structs.replace(
        SETTINGS, max_outage_seconds=15 * 60, max_full_outage_seconds=30 * 60
    )
    run = simulate(client, STRIPE, 130, (rise,), settings=settings)

    resolved = [t for t in run.transitions if str(t["to"]) == "resolved"]
    assert [t["level_shift"] for t in resolved] == [True]
    # The baseline starts over at the new level, so nothing opens after.
    opened = [t["bucket"] for t in run.transitions if str(t["to"]) in ("suspected", "confirmed")]
    assert opened and max(opened) < resolved[0]["bucket"]
    baselines = {w["bucket"]: w["baseline"] for w in run.windows}
    assert baselines[at(128)] > 3 * baselines[at(start - 1)]
