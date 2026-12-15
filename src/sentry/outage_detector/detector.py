from __future__ import annotations

import dataclasses
import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from functools import partial

from sentry import options
from sentry.locks import locks
from sentry.outage_detector.checks import (
    CheckContext,
    CheckResult,
    CheckStatus,
    overall_status,
    run_checks,
)
from sentry.outage_detector.client_classes import CLIENT_CLASSES, ClientClass
from sentry.outage_detector.dependencies import all_dependencies
from sentry.outage_detector.history import (
    Baseline,
    WindowRecord,
    baseline_key,
    compact_baselines,
    count_stash_healthy,
    delete_baseline_since,
    drop_stash,
    read_baselines,
    recent_volume,
    record_windows,
    restore_baseline,
    stash_baseline,
)
from sentry.outage_detector.keys import BUCKET_TTL_SECONDS, bucket_start, volume_key
from sentry.outage_detector.outcomes import Outcome
from sentry.outage_detector.ready import Readiness, ReadyInput
from sentry.outage_detector.score import WindowScore, score_window
from sentry.outage_detector.settings import (
    ClassSettings,
    fit_ready_waits,
    load_failure_outcomes,
    load_settings,
)
from sentry.outage_detector.state import (
    HEALTHY,
    OUTAGE_STATUSES,
    OutageState,
    Status,
    advance,
    expire,
    load_states,
    pause,
    save_states,
    state_key,
)
from sentry.outage_detector.store import Client, redis_client
from sentry.outage_detector.windows import (
    VoteKind,
    WindowCounts,
    merge_windows,
    read_recent_call_rates,
    read_windows,
    record_recent_call_rates,
    rollup_parents,
    vote_kind,
    with_rollups,
)
from sentry.utils import metrics
from sentry.utils.locking import UnableToAcquireLock

logger = logging.getLogger(__name__)

DEPENDENCIES = all_dependencies()
PARENTS = frozenset(parent for dep in DEPENDENCIES for parent in rollup_parents(dep))
# Matches the task's processing deadline.
LOCK_SECONDS = 30
# Caps a run that's catching up so it ends before the deadline. The next run picks up from there.
MAX_WINDOWS_PER_RUN = 10
GAUGE_STATUSES = frozenset({Status.ABNORMAL, Status.SUSPECTED, Status.CONFIRMED})


@dataclasses.dataclass
class _Run:
    """What scoring one window collects. It's written to Redis, then sent as metrics and logs."""

    bucket: int
    readiness: Readiness
    now: float
    leaves: dict[str, WindowCounts]
    windows: dict[str, WindowCounts]
    changed: dict[str, OutageState] = dataclasses.field(default_factory=dict)
    abnormal_leaves: Counter[str] = dataclasses.field(default_factory=Counter)
    outage_leaves: dict[str, OutageState] = dataclasses.field(default_factory=dict)
    confirmed_parents: list[str] = dataclasses.field(default_factory=list)
    records: list[WindowRecord] = dataclasses.field(default_factory=list)
    to_compact: list[str] = dataclasses.field(default_factory=list)
    baseline_writes: list[Callable[[], None]] = dataclasses.field(default_factory=list)
    stash_healthy: dict[str, bool] = dataclasses.field(default_factory=dict)
    check_counts: Counter[tuple[str, CheckStatus]] = dataclasses.field(default_factory=Counter)
    org_votes: Counter[VoteKind] = dataclasses.field(default_factory=Counter)
    error_events: Counter[VoteKind] = dataclasses.field(default_factory=Counter)
    gauges: list[tuple[str, float]] = dataclasses.field(default_factory=list)
    transitions: list[tuple[OutageState, OutageState, dict[str, object]]] = dataclasses.field(
        default_factory=list
    )
    moved: list[tuple[str, str]] = dataclasses.field(default_factory=list)


@dataclasses.dataclass(frozen=True)
class _Scored:
    window: WindowCounts
    active: int
    failing: int
    score: WindowScore
    checks: dict[str, CheckResult]
    status: CheckStatus


def last_scored_key(window_seconds: int, client_class: str) -> str:
    return f"outage-detector-last-scored:{window_seconds}:{client_class}"


def run_detector(now: float) -> None:
    window_seconds = options.get("outage_detector.window_seconds")
    if window_seconds < 1:
        metrics.incr("outage_detector.detector.bad_window")
        return
    failure_outcomes = load_failure_outcomes()
    for client_class in CLIENT_CLASSES:
        tags = {"class": client_class.name}
        lock = locks.get(
            f"outage-detector-detect:{window_seconds}:{client_class.name}",
            duration=LOCK_SECONDS,
            name="outage_detector_detect",
        )
        # One class failing shouldn't stop the others.
        try:
            client = redis_client()
            defaults = client_class.default_settings
            settings = fit_ready_waits(
                load_settings(client_class.thresholds_option, defaults), window_seconds, defaults
            )
            detector = ClassDetector(
                client, client_class, settings, window_seconds, failure_outcomes
            )
            with lock.acquire(), metrics.timer("outage_detector.detector.cycle", tags=tags):
                detector.score_ready_windows(now)
        except UnableToAcquireLock:
            metrics.incr("outage_detector.detector.locked", tags=tags)
        except Exception:
            logger.exception("outage_detector.detector_failed", extra=tags)
            metrics.incr("outage_detector.detector.failed", tags=tags)


@dataclasses.dataclass(frozen=True)
class ClassDetector:
    client: Client
    client_class: ClientClass
    settings: ClassSettings
    window_seconds: int
    failure_outcomes: frozenset[Outcome]

    def score_ready_windows(self, now: float) -> None:
        """Score ready windows oldest first, and stop at the first that isn't ready."""
        name = self.client_class.name
        size = self.window_seconds
        last_key = last_scored_key(size, name)
        # With no cursor, start at the latest finished window. Save it so the start doesn't move
        # on the next run.
        pipeline = self.client.pipeline(transaction=False)
        pipeline.set(last_key, bucket_start(now, size) - 2 * size, ex=BUCKET_TTL_SECONDS, nx=True)
        pipeline.get(last_key)
        last = pipeline.execute()[1]
        # Buckets older than their TTL are gone, so there's nothing to catch up on.
        bucket = max(int(last) + size, bucket_start(now - BUCKET_TTL_SECONDS, size) + size)

        for _ in range(MAX_WINDOWS_PER_RUN):
            since_end = now - bucket - size
            if since_end < 0:
                return
            volume = int(self.client.get(volume_key(size, name, bucket)) or 0)
            recent = recent_volume(self.client, size, name, bucket, self.settings)
            readiness = self.client_class.ready_rule(
                ReadyInput(since_end, volume, recent), self.settings
            )
            if readiness is Readiness.WAIT:
                return
            self.score_dependencies(bucket, readiness, now)
            # Move the cursor only after the window's states are saved, so a failure retries it.
            self.client.set(last_key, bucket, ex=BUCKET_TTL_SECONDS)
            tags = {
                "class": name,
                "rule": self.client_class.ready_rule.name,
                "readiness": readiness,
            }
            metrics.timing("outage_detector.detector.time_to_ready", since_end, tags=tags)
            if recent:
                metrics.distribution(
                    "outage_detector.detector.ready_volume_share", volume / recent, tags=tags
                )
            bucket += size

    def score_dependencies(self, bucket: int, readiness: Readiness, now: float) -> None:
        name = self.client_class.name
        size = self.window_seconds
        skey = state_key(size, name)
        states, saved_bucket = load_states(self.client, skey)
        if saved_bucket is not None and saved_bucket >= bucket:
            # The states were saved, so scoring again would advance them twice. Writes after the
            # save are lost if they failed.
            metrics.incr("outage_detector.detector.already_scored", tags={"class": name})
            return
        if saved_bucket is None:
            # A first run, or Redis lost the states and any open outages with them.
            metrics.incr("outage_detector.detector.states_missing", tags={"class": name})
        leaves = read_windows(
            self.client,
            size,
            name,
            DEPENDENCIES,
            bucket,
            self.failure_outcomes,
        )
        read_recent_call_rates(
            self.client, size, name, leaves, self.settings.recent_call_rate_weight
        )
        run = _Run(bucket, readiness, now, leaves, with_rollups(leaves))
        self._score_all(run, states)
        # A retry skips windows whose states are saved, so send these first.
        self._emit(run)
        self._write(run, skey)

    def _score_all(self, run: _Run, states: Mapping[str, OutageState]) -> None:
        # Forget states for dependencies that aren't listed.
        unlisted = [dep for dep in states if dep not in DEPENDENCIES and dep not in PARENTS]
        run.changed.update(dict.fromkeys(unlisted, HEALTHY))
        names = sorted((set(run.windows) | set(states)) - set(unlisted))
        # Score leaves first so parents know how many of their leaves are abnormal.
        names.sort(key=lambda dep: dep in PARENTS)
        baselines = read_baselines(
            self.client, self.window_seconds, self.client_class.name, names, self.settings
        )
        pairs = list(zip(names, baselines))
        self._score_leaves(run, states, [(d, b) for d, b in pairs if d not in PARENTS])
        self._score_parents(run, states, [(d, b) for d, b in pairs if d in PARENTS])

        # A confirmed parent takes in its leaves' open outages, so one incident is one outage.
        for parent in run.confirmed_parents:
            for leaf, state in run.outage_leaves.items():
                if state.parent is None and parent in rollup_parents(leaf):
                    run.outage_leaves[leaf] = run.changed[leaf] = dataclasses.replace(
                        state, parent=parent
                    )
                    run.moved.append((leaf, parent))

        for dependency in unlisted:
            old = states[dependency]
            if old.status in OUTAGE_STATUSES:
                expired = expire(old, run.bucket, self.window_seconds)
                log = self._transition_log(dependency, run.bucket, old, expired, reason="unlisted")
                run.transitions.append((old, expired, log))

    def _score_leaves(
        self,
        run: _Run,
        states: Mapping[str, OutageState],
        leaves: Sequence[tuple[str, Baseline]],
    ) -> None:
        settings = self.settings
        for dependency, baseline in leaves:
            scored = self._score(run, dependency, baseline)
            # Only leaves vote, since a parent's orgs are already counted in its leaves.
            for org in scored.window.orgs.values():
                kind = vote_kind(org, settings)
                run.org_votes[kind] += 1
                if not org.real_spans:
                    # Without spans, an org's failures are all error events.
                    run.error_events[kind] += org.real_failures
            old = states.get(dependency, HEALTHY)
            warmed_up = baseline.warmed_up(run.now, settings)
            if warmed_up and self.is_abnormal_leaf(scored.status, scored.score):
                run.abnormal_leaves.update(rollup_parents(dependency))
            new = self._next_state(run, old, scored, warmed_up, gated=False)
            if new.status in OUTAGE_STATUSES:
                run.outage_leaves[dependency] = new
            self._collect(run, dependency, baseline, scored, old, new, scored.failing)

    def _score_parents(
        self,
        run: _Run,
        states: Mapping[str, OutageState],
        parents: Sequence[tuple[str, Baseline]],
    ) -> None:
        settings = self.settings
        for dependency, baseline in parents:
            scored = self._score(run, dependency, baseline)
            old = states.get(dependency, HEALTHY)
            # One big leaf shouldn't open or confirm its parents on its own.
            gated = (
                run.abnormal_leaves[dependency] < 2
                and old.status is not Status.CONFIRMED
                and scored.score.suspect
            )
            new = self._next_state(run, old, scored, baseline.warmed_up(run.now, settings), gated)
            if new.status is Status.CONFIRMED:
                run.confirmed_parents.append(dependency)
            history_failing = scored.failing
            if run.outage_leaves:
                history_failing = self.failing_outside_outages(
                    dependency, run.leaves, run.outage_leaves
                )
            self._collect(run, dependency, baseline, scored, old, new, history_failing)

    def _score(self, run: _Run, dependency: str, baseline: Baseline) -> _Scored:
        # A dependency with an open state and no calls is a missing bucket, not a healthy one.
        window = run.windows.get(dependency) or WindowCounts(dependency, run.bucket, {})
        if run.readiness is Readiness.TIMED_OUT:
            # Errors can arrive long before their window's spans. Orgs that only have errors
            # would all look failing.
            window = window.spans_only()
        active = window.active_orgs(self.settings)
        failing = window.failing_orgs(self.settings)
        score = score_window(
            failing, active, baseline.failing_share, baseline.recent_active_orgs, self.settings
        )
        checks = run_checks(
            self.client_class.window_checks,
            window,
            CheckContext(run.readiness, active, baseline.recent_active_orgs),
        )
        run.check_counts.update(
            (check, result.status)
            for check, result in checks.items()
            if result.status is not CheckStatus.OK
        )
        return _Scored(window, active, failing, score, checks, overall_status(checks))

    def _next_state(
        self, run: _Run, old: OutageState, scored: _Scored, warmed_up: bool, gated: bool
    ) -> OutageState:
        score = scored.score
        if gated or (not warmed_up and old.status not in OUTAGE_STATUSES):
            # Opening an outage needs a warmed-up baseline. Closing one doesn't, so it can't get
            # stuck open.
            score = dataclasses.replace(score, suspect=False, fast_confirm=False)
        if gated and old.status is Status.SUSPECTED:
            # Wait for a second leaf without losing confirm progress.
            return pause(old, run.bucket, self.window_seconds, self.settings)
        if warmed_up or old.status is not Status.HEALTHY:
            return advance(
                old, run.bucket, self.window_seconds, score, self.settings, scored.status
            )
        return old

    def _collect(
        self,
        run: _Run,
        dependency: str,
        baseline: Baseline,
        scored: _Scored,
        old: OutageState,
        new: OutageState,
        history_failing: int,
    ) -> None:
        if new != old:
            run.changed[dependency] = new
        level_shift = new.level_shift and not old.level_shift
        self._update_baseline(run, dependency, baseline, scored, old, new, level_shift)
        record = self._history_record(
            run, dependency, baseline, scored, new, level_shift, history_failing
        )
        if record is not None:
            run.records.append(record)
        score = scored.score
        if new.status in GAUGE_STATUSES:
            run.gauges.append((dependency, score.score))
        if new.status is not old.status:
            log = self._transition_log(
                dependency,
                run.bucket,
                old,
                new,
                score=round(score.score, 2),
                failing=score.failing,
                active=score.active,
                recent_active=baseline.recent_active_orgs,
                baseline=score.baseline,
                outcomes={o.value: count for o, count in scored.window.outcomes.items()},
                checks={k: f"{r.status}: {r.reason}" for k, r in scored.checks.items()},
            )
            run.transitions.append((old, new, log))

    def _update_baseline(
        self,
        run: _Run,
        dependency: str,
        baseline: Baseline,
        scored: _Scored,
        old: OutageState,
        new: OutageState,
        level_shift: bool,
    ) -> None:
        settings = self.settings
        bkey = baseline_key(self.window_seconds, self.client_class.name, dependency)
        if new.status in OUTAGE_STATUSES and old.status not in OUTAGE_STATUSES:
            # Drop the windows since the outage started, so they don't raise the baseline.
            run.baseline_writes.append(
                partial(delete_baseline_since, self.client, bkey, new.started_at or run.bucket)
            )
        if level_shift:
            # Every window would stay abnormal against the old baseline, so start it over.
            # Keep the old one in case the shift ends.
            run.baseline_writes.append(partial(stash_baseline, self.client, bkey, run.bucket))
        elif baseline.stash is not None:
            stash_share = baseline.stash_share
            stashed_at = baseline.stash_at or 0
            if run.now - stashed_at >= settings.baseline_min_hours * 3600:
                run.baseline_writes.append(partial(drop_stash, self.client, bkey))
            elif (
                scored.window.orgs and run.readiness is Readiness.READY and stash_share is not None
            ):
                healthy = not score_window(
                    scored.failing,
                    scored.active,
                    stash_share,
                    baseline.recent_active_orgs,
                    settings,
                ).abnormal
                if (
                    healthy
                    and (baseline.stash_healthy + 1) * self.window_seconds
                    >= settings.resolve_seconds
                ):
                    # The shift ended, so put the old baseline back.
                    run.baseline_writes.append(partial(restore_baseline, self.client, bkey))
                else:
                    run.stash_healthy[bkey] = healthy
        if baseline.first is not None and baseline.needs_compaction(run.now, dependency):
            run.to_compact.append(bkey)

    def _history_record(
        self,
        run: _Run,
        dependency: str,
        baseline: Baseline,
        scored: _Scored,
        new: OutageState,
        level_shift: bool,
        history_failing: int,
    ) -> WindowRecord | None:
        """The window's record for the baseline, or None if it doesn't go in."""
        settings = self.settings
        recorded = baseline.last_window is not None and baseline.last_window >= run.bucket
        if not scored.window.orgs or run.readiness is not Readiness.READY or recorded:
            return None
        active = scored.active
        # An abnormal window would raise the baseline it's judged against. Until the baseline has
        # enough windows to judge by, leave out ones with a high share.
        if level_shift or baseline.excludes_high_shares(run.now, settings):
            abnormal = history_failing > settings.warmup_max_share * active
        else:
            abnormal = (
                baseline.windows >= settings.baseline_min_windows
                and score_window(
                    history_failing,
                    active,
                    baseline.failing_share,
                    baseline.recent_active_orgs,
                    settings,
                ).abnormal
            )
        in_outage = new.status in OUTAGE_STATUSES
        usable = scored.status is CheckStatus.OK and not in_outage and not abnormal
        return WindowRecord(dependency, active, history_failing, usable, in_outage)

    def _transition_log(
        self,
        dependency: str,
        bucket: int,
        old: OutageState,
        new: OutageState,
        **fields: object,
    ) -> dict[str, object]:
        return {
            "dependency": dependency,
            "client_class": self.client_class.name,
            "window_seconds": self.window_seconds,
            "bucket": bucket,
            "from": old.status,
            "to": new.status,
            "started_at": new.started_at,
            "ended_at": new.ended_at,
            "level_shift": new.level_shift,
            **fields,
        }

    def _write(self, run: _Run, skey: str) -> None:
        size = self.window_seconds
        name = self.client_class.name
        settings = self.settings
        record_recent_call_rates(
            self.client, size, name, run.leaves, settings.recent_call_rate_weight
        )
        save_states(self.client, skey, run.bucket, run.changed)
        # Write the baselines after the states are saved, so a failed save can be retried.
        for write in run.baseline_writes:
            write()
        record_windows(self.client, size, name, run.bucket, run.records, settings)
        compact_baselines(self.client, run.to_compact, run.now, settings.baseline_max_days)
        if run.stash_healthy:
            count_stash_healthy(self.client, run.stash_healthy)

    def _emit(self, run: _Run) -> None:
        name = self.client_class.name
        for (check, check_status), count in run.check_counts.items():
            metrics.incr(
                "outage_detector.detector.check",
                amount=count,
                tags={"class": name, "check": check, "status": check_status},
            )
        for kind, count in run.org_votes.items():
            metrics.incr(
                "outage_detector.detector.org_votes",
                amount=count,
                tags={"class": name, "kind": kind},
            )
        for kind, count in run.error_events.items():
            metrics.incr(
                "outage_detector.detector.error_events",
                amount=count,
                tags={"class": name, "kind": kind},
            )
        for dependency, value in run.gauges:
            metrics.gauge(
                "outage_detector.detector.score",
                value,
                tags={"class": name, "dependency": dependency},
            )
        for old, new, extra in run.transitions:
            metrics.incr(
                "outage_detector.detector.transition",
                tags={"class": name, "from": old.status, "to": new.status},
            )
            logger.info("outage_detector.transition", extra=extra)
        for leaf, parent in run.moved:
            logger.info(
                "outage_detector.moved_under_parent",
                extra={
                    "dependency": leaf,
                    "parent": parent,
                    "client_class": name,
                    "bucket": run.bucket,
                },
            )

    def failing_outside_outages(
        self,
        parent: str,
        leaves: Mapping[str, WindowCounts],
        outage_leaves: Mapping[str, OutageState],
    ) -> int:
        """Count a parent's failing orgs for its baseline.

        Orgs that only fail in leaves with an open outage count as active and healthy, so a leaf's
        outage doesn't raise the parent's baseline.
        """
        healthy_leaves = [
            window
            for leaf, window in leaves.items()
            if leaf not in outage_leaves and parent in rollup_parents(leaf)
        ]
        return merge_windows(parent, healthy_leaves).failing_orgs(self.settings)

    def is_abnormal_leaf(self, status: CheckStatus, score: WindowScore) -> bool:
        """Whether a leaf counts toward the 2 abnormal leaves its parents need to open.

        If orgs dropped out of the leaf (OPEN_ONLY), it has to pass suspect instead.
        """
        return score.failing >= self.settings.rollup_leaf_min_failing_orgs and (
            (status is CheckStatus.OK and score.abnormal)
            or (status is CheckStatus.OPEN_ONLY and score.suspect)
        )
