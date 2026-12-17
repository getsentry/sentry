from __future__ import annotations

import dataclasses
import logging
import random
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
from sentry.outage_detector.chronic import (
    FailureRate,
    add_votes,
    chronic_orgs,
    read_failure_rates,
    record_failure_rates,
)
from sentry.outage_detector.client_classes import CLIENT_CLASSES, ClientClass
from sentry.outage_detector.dependencies import all_dependencies
from sentry.outage_detector.history import (
    Baseline,
    WindowRecord,
    baseline_key,
    compact_baselines,
    count_stash_healthy,
    day_failing_shares,
    delete_baseline_since,
    drop_stash,
    read_baselines,
    recent_volume,
    record_windows,
    restore_baseline,
    same_hour_counts,
    stash_baseline,
)
from sentry.outage_detector.keys import BUCKET_TTL_SECONDS, bucket_key, bucket_start, volume_key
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
    OPEN_STATUSES,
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
    is_failing,
    merge_windows,
    read_recent_call_rates,
    read_windows,
    record_recent_call_rates,
    rollup_parents,
    vote_kind,
    window_from_fields,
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
# Keeps a window_orgs log line well under 256 KB.
ORGS_PER_LOG_LINE = 500
# How many windows before an outage's first suspected window get their orgs logged too.
LEAD_UP_WINDOWS = 30
# Many leaves can open at once, and reading all their lead-ups could run past the deadline.
MAX_LEAD_UPS_PER_RUN = 5


@dataclasses.dataclass
class _Run:
    """What scoring one window collects. It's written to Redis, then sent as metrics and logs."""

    bucket: int
    readiness: Readiness
    volume_share: float | None
    now: float
    leaves: dict[str, WindowCounts]
    windows: dict[str, WindowCounts]
    failure_rates: dict[str, dict[int, FailureRate]]
    rate_updates: dict[str, dict[int, FailureRate]] = dataclasses.field(default_factory=dict)
    chronic_votes: Counter[str] = dataclasses.field(default_factory=Counter)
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
    sparse_rates: list[tuple[VoteKind, float]] = dataclasses.field(default_factory=list)
    scored: int = 0
    gauges: list[tuple[str, float]] = dataclasses.field(default_factory=list)
    logged: list[LoggedWindow] = dataclasses.field(default_factory=list)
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
    all_active: int
    chronic: frozenset[int]
    chronic_failing: int
    # The chronic orgs when they're left out of the vote.
    excluded: frozenset[int]


@dataclasses.dataclass(frozen=True)
class LoggedWindow:
    dependency: str
    old: OutageState
    new: OutageState
    score: WindowScore
    fields: dict[str, object]
    # Whether to log an outage_detector.window line, and whether that's only from the sample.
    window_line: bool
    sampled: bool
    chronic: frozenset[int]


def org_rows(
    window: WindowCounts, chronic: frozenset[int] = frozenset()
) -> list[list[int | float | None]]:
    """One row per org for the window_orgs log.

    Each row is the org's ID, its counts in this order, then whether it's chronic.
    """
    return [
        [
            org_id,
            org.ok_calls,
            org.failures,
            org.real_spans,
            org.real_failures,
            org.span_failures,
            org.real_failed_spans,
            None if org.recent_call_rate is None else round(org.recent_call_rate, 3),
            org_id in chronic,
        ]
        for org_id, org in window.orgs.items()
    ]


def last_scored_key(window_seconds: int, client_class: str) -> str:
    return f"outage-detector-last-scored:{window_seconds}:{client_class}"


def run_detector(now: float) -> None:
    window_seconds = options.get("outage_detector.window_seconds")
    if window_seconds < 1:
        metrics.incr("outage_detector.detector.bad_window")
        return
    failure_outcomes = load_failure_outcomes()
    exclude_chronic_orgs = options.get("outage_detector.exclude_chronic_orgs")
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
                client,
                client_class,
                settings,
                window_seconds,
                failure_outcomes,
                exclude_chronic_orgs=exclude_chronic_orgs,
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
    sample: Callable[[], float] = random.random
    exclude_chronic_orgs: bool = False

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
            volume_share = volume / recent if recent else None
            self.score_dependencies(bucket, readiness, volume_share, now)
            # Move the cursor only after the window's states are saved, so a failure retries it.
            self.client.set(last_key, bucket, ex=BUCKET_TTL_SECONDS)
            tags = {
                "class": name,
                "rule": self.client_class.ready_rule.name,
                "readiness": readiness,
            }
            metrics.timing("outage_detector.detector.time_to_ready", since_end, tags=tags)
            if volume_share is not None:
                metrics.distribution(
                    "outage_detector.detector.ready_volume_share", volume_share, tags=tags
                )
            bucket += size

    def score_dependencies(
        self, bucket: int, readiness: Readiness, volume_share: float | None, now: float
    ) -> None:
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
        windows = with_rollups(leaves)
        failure_rates = read_failure_rates(self.client, size, name, bucket, windows)
        run = _Run(bucket, readiness, volume_share, now, leaves, windows, failure_rates)
        self._score_all(run, states)
        # A retry skips windows whose states are saved, so send these first.
        self._emit(run)
        self._write(run, skey)
        # This reads Redis again, so do it after the save and don't let it fail the run.
        try:
            self._log_lead_ups(run)
        except Exception:
            logger.exception(
                "outage_detector.detector.lead_up_failed", extra={"client_class": name}
            )
            metrics.incr("outage_detector.detector.lead_up_failed", tags={"class": name})

    def _score_all(self, run: _Run, states: Mapping[str, OutageState]) -> None:
        # Forget states for dependencies that aren't listed.
        unlisted = [dep for dep in states if dep not in DEPENDENCIES and dep not in PARENTS]
        run.changed.update(dict.fromkeys(unlisted, HEALTHY))
        names = sorted((set(run.windows) | set(states)) - set(unlisted))
        run.scored = len(names)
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
        self._score_logged_against_day_and_hour(run)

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
            run.chronic_votes["failing"] += scored.chronic_failing
            run.chronic_votes["healthy"] += len(scored.chronic) - scored.chronic_failing
            # Only leaves vote, since a parent's orgs are already counted in its leaves.
            for org in scored.window.orgs.values():
                kind = vote_kind(org, settings)
                run.org_votes[kind] += 1
                if not org.real_spans:
                    # Without spans, an org's failures are all error events.
                    run.error_events[kind] += org.real_failures
                # Sample the rates that decide a vote, to see how many are near the minimum.
                if (
                    org.real_spans <= 1
                    and org.recent_call_rate is not None
                    and self.sample() < settings.log_sample_rate
                ):
                    run.sparse_rates.append((kind, org.recent_call_rate))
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
                    dependency, run.leaves, run.outage_leaves, scored.excluded
                )
            self._collect(run, dependency, baseline, scored, old, new, history_failing)

    def _score(self, run: _Run, dependency: str, baseline: Baseline) -> _Scored:
        # A dependency with an open state and no calls is a missing bucket, not a healthy one.
        window = run.windows.get(dependency) or WindowCounts(dependency, run.bucket, {})
        if run.readiness is Readiness.TIMED_OUT:
            # Errors can arrive long before their window's spans. Orgs that only have errors
            # would all look failing.
            window = window.spans_only()
        settings = self.settings
        chronic = chronic_orgs(window, run.failure_rates.get(dependency, {}), settings)
        excluded = chronic if self.exclude_chronic_orgs else frozenset()
        all_active = window.active_orgs(settings)
        active = window.active_orgs(settings, excluded)
        failing = window.failing_orgs(settings, excluded)
        # Chronic orgs still count toward min_active_orgs.
        usual_active = max(baseline.recent_active_orgs or 0, all_active)
        score = score_window(failing, active, baseline.failing_share, usual_active, settings)
        checks = run_checks(
            self.client_class.window_checks,
            window,
            CheckContext(run.readiness, all_active, active, baseline.recent_active_orgs),
        )
        run.check_counts.update(
            (check, result.status)
            for check, result in checks.items()
            if result.status is not CheckStatus.OK
        )
        chronic_failing = sum(1 for org_id in chronic if is_failing(window.orgs[org_id], settings))
        return _Scored(
            window,
            active,
            failing,
            score,
            checks,
            overall_status(checks),
            all_active,
            chronic,
            chronic_failing,
            excluded,
        )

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
        if old.status not in OPEN_STATUSES and new.status not in OPEN_STATUSES:
            rates = run.failure_rates.get(dependency, {})
            run.rate_updates[dependency] = add_votes(scored.window, rates, self.settings)
        level_shift = new.level_shift and not old.level_shift
        self._update_baseline(run, dependency, baseline, scored, old, new, level_shift)
        record = self._history_record(
            run, dependency, baseline, scored, new, level_shift, history_failing
        )
        if record is not None:
            run.records.append(record)
        score = scored.score
        if new.status in OPEN_STATUSES:
            run.gauges.append((dependency, score.score))
        window_line = self.logs_window(new, score)
        # Log a sample of the rest too, to see the share of healthy windows and how baselines
        # drift.
        sampled = not window_line and self.sample() < self.settings.log_sample_rate
        if new.status is not old.status or window_line or sampled:
            fields = self._window_log(run, dependency, baseline, scored, new)
            run.logged.append(
                LoggedWindow(
                    dependency,
                    old,
                    new,
                    score,
                    fields,
                    window_line or sampled,
                    sampled,
                    scored.chronic,
                )
            )

    def _window_log(
        self,
        run: _Run,
        dependency: str,
        baseline: Baseline,
        scored: _Scored,
        new: OutageState,
    ) -> dict[str, object]:
        score = scored.score
        return {
            "dependency": dependency,
            "client_class": self.client_class.name,
            "window_seconds": self.window_seconds,
            "bucket": run.bucket,
            "score": round(score.score, 2),
            "failing": score.failing,
            "active": score.active,
            "chronic": len(scored.chronic),
            "chronic_failing": scored.chronic_failing,
            "vote_kinds": {k.value: n for k, n in scored.window.vote_kinds(self.settings).items()},
            "recent_active": baseline.recent_active_orgs,
            "baseline": score.baseline,
            "dispersion": baseline.dispersion,
            "outcomes": {o.value: count for o, count in scored.window.outcomes.items()},
            "checks": {k: f"{r.status}: {r.reason}" for k, r in scored.checks.items()},
            "readiness": run.readiness,
            "volume_share": run.volume_share,
            "progress": {
                "confirmed_seconds": new.confirmed_seconds,
                "fast_confirm_streak": new.fast_confirm_streak,
                "paused_seconds": new.paused_seconds,
                "healthy_seconds": new.healthy_seconds,
                "suspect_at": new.suspect_at,
                "scored_at": new.scored_at,
            },
        }

    def _score_logged_against_day_and_hour(self, run: _Run) -> None:
        settings = self.settings
        # Also score against the last day, to compare with the 7-day baseline. It's only logged.
        keys = [
            baseline_key(self.window_seconds, self.client_class.name, item.dependency)
            for item in run.logged
        ]
        for item, share in zip(run.logged, day_failing_shares(self.client, keys, run.now)):
            item.fields["baseline_24h"] = item.fields["score_24h"] = None
            if share is not None:
                day = score_window(item.score.failing, item.score.active, share, None, settings)
                item.fields["baseline_24h"] = day.baseline
                item.fields["score_24h"] = round(day.score, 2)
        # And against the same time of day, an hour either side, to see daily cycles.
        for item, counts in zip(run.logged, same_hour_counts(self.client, keys, run.bucket)):
            item.fields["baseline_hour"] = item.fields["score_hour"] = None
            item.fields["active_vs_hour"] = None
            if counts is not None:
                hour_windows, hour_active, hour_failing = counts
                hour = score_window(
                    item.score.failing,
                    item.score.active,
                    hour_failing / hour_active,
                    None,
                    settings,
                )
                item.fields["baseline_hour"] = hour.baseline
                item.fields["score_hour"] = round(hour.score, 2)
                item.fields["active_vs_hour"] = round(
                    item.score.active * hour_windows / hour_active, 3
                )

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
        return WindowRecord(
            dependency, active, history_failing, usable, in_outage, scored.all_active
        )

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
        # Write the baselines and failure rates after the states are saved, so a failed save can be
        # retried.
        for write in run.baseline_writes:
            write()
        record_failure_rates(self.client, size, name, run.bucket, run.rate_updates)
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
        for vote, count in run.chronic_votes.items():
            if count:
                metrics.incr(
                    "outage_detector.detector.chronic_votes",
                    amount=count,
                    tags={"class": name, "vote": vote},
                )
        for kind, rate in run.sparse_rates:
            metrics.distribution(
                "outage_detector.detector.sparse_org_call_rate",
                rate,
                tags={"class": name, "kind": kind},
            )
        for dependency, value in run.gauges:
            metrics.gauge(
                "outage_detector.detector.score",
                value,
                tags={"class": name, "dependency": dependency},
            )
        # Most healthy windows aren't logged, so count every scored one to compare against.
        metrics.incr("outage_detector.detector.scored", amount=run.scored, tags={"class": name})
        for item in run.logged:
            old, new = item.old, item.new
            if new.status is not old.status:
                metrics.incr(
                    "outage_detector.detector.transition",
                    tags={"class": name, "from": old.status, "to": new.status},
                )
                transition = self._transition_log(item.dependency, run.bucket, old, new)
                logger.info("outage_detector.transition", extra={**item.fields, **transition})
            if item.window_line:
                extra = {**item.fields, "state": new.status, "sampled": item.sampled}
                logger.info("outage_detector.window", extra=extra)
                if item.dependency in run.leaves:
                    # Log the orgs with their errors, even if the window was scored on spans alone.
                    self.log_window_orgs(
                        run.leaves[item.dependency], run.readiness, chronic=item.chronic
                    )
        # Unlisted dependencies have no window, so their transitions aren't in logged.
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

    def _log_lead_ups(self, run: _Run) -> None:
        name = self.client_class.name
        # Only log lead-ups when an outage opens, since abnormal starts too often.
        opened = [
            item
            for item in run.logged
            if item.dependency not in PARENTS
            and item.old.status in (Status.HEALTHY, Status.ABNORMAL)
            and item.new.status in OUTAGE_STATUSES
        ]
        if len(opened) > MAX_LEAD_UPS_PER_RUN:
            metrics.incr(
                "outage_detector.detector.lead_up_skipped",
                amount=len(opened) - MAX_LEAD_UPS_PER_RUN,
                tags={"class": name},
            )
        opened.sort(key=lambda item: item.score.score, reverse=True)
        for item in opened[:MAX_LEAD_UPS_PER_RUN]:
            self.log_lead_up(item.dependency, run.bucket)

    def logs_window(self, state: OutageState, score: WindowScore) -> bool:
        if state.status is not Status.HEALTHY:
            return True
        return (
            score.score >= self.settings.log_score
            and score.failing >= self.settings.abnormal_min_failing_orgs
        )

    def log_window_orgs(
        self,
        window: WindowCounts,
        readiness: Readiness | None,
        lead_up: bool = False,
        chronic: frozenset[int] = frozenset(),
    ) -> None:
        rows = org_rows(window, chronic)
        parts = -(-len(rows) // ORGS_PER_LOG_LINE)
        for part in range(parts):
            start = part * ORGS_PER_LOG_LINE
            logger.info(
                "outage_detector.window_orgs",
                extra={
                    "dependency": window.dependency,
                    "client_class": self.client_class.name,
                    "window_seconds": self.window_seconds,
                    "bucket": window.bucket,
                    "readiness": readiness,
                    "lead_up": lead_up,
                    "part": part,
                    "parts": parts,
                    "orgs": rows[start : start + ORGS_PER_LOG_LINE],
                },
            )

    def log_lead_up(self, dependency: str, bucket: int) -> None:
        """Log the orgs of the windows before an outage's first suspected window.

        They're read from Redis again, so they have no recent call rate or readiness.
        """
        size = self.window_seconds
        buckets = [bucket - i * size for i in range(LEAD_UP_WINDOWS, 0, -1)]
        pipeline = self.client.pipeline(transaction=False)
        for earlier in buckets:
            pipeline.hgetall(bucket_key(size, self.client_class.name, dependency, earlier))
        for earlier, fields in zip(buckets, pipeline.execute()):
            if fields:
                window = window_from_fields(dependency, earlier, fields, self.failure_outcomes)
                self.log_window_orgs(window, None, lead_up=True)

    def failing_outside_outages(
        self,
        parent: str,
        leaves: Mapping[str, WindowCounts],
        outage_leaves: Mapping[str, OutageState],
        excluded: frozenset[int] = frozenset(),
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
        return merge_windows(parent, healthy_leaves).failing_orgs(self.settings, excluded)

    def is_abnormal_leaf(self, status: CheckStatus, score: WindowScore) -> bool:
        """Whether a leaf counts toward the 2 abnormal leaves its parents need to open.

        If orgs dropped out of the leaf (OPEN_ONLY), it has to pass suspect instead.
        """
        return score.failing >= self.settings.rollup_leaf_min_failing_orgs and (
            (status is CheckStatus.OK and score.abnormal)
            or (status is CheckStatus.OPEN_ONLY and score.suspect)
        )
