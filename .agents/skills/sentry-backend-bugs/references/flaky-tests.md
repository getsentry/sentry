# Flaky Tests and Undefined Order

## Table of Contents

- [Overview](#overview)
- [Real Examples](#real-examples)
- [Detection Checklist](#detection-checklist)
- [Not a Flake Risk](#not-a-flake-risk)

## Overview

**18 flaky-test fixes from December 2026, across sentry, getsentry and snuba.** Each test passed locally and failed now and then on CI, where workers run in parallel on loaded machines. 15 of the 18 come down to two mistakes:

1. **Undefined row order** (8 fixes). The code or the test relies on an order that no `ORDER BY` defines. Five of these fixes changed production code, because users saw the same unstable order.
2. **More than one clock read** (7 fixes). Fixed-window rate limiters, expiry times rounded to the minute, and time buckets give a different answer when two reads straddle a boundary.

The rest are global patches that catch other threads' calls, assertions that run before background work finishes, and acceptance tests that wait for the wrong element.

The guidance for writing tests is in `tests/AGENTS.md` under "Tests That Don't Flake". This file is the review checklist.

## Real Examples

### Undefined order

**Seer repos read without an order (#134186, SENTRY-TESTS-1HQH and 7 sibling issues, 90+ failures).** `_get_repo_definitions_by_project` read `SeerProjectRepository` rows with no `ORDER BY` for orgs without token billing. The "first configured repo", used as the coding agent's fallback, changed when Postgres picked a different plan. Fix: `.order_by("id")`, which matches the configured order.

**Ties in a sort (#134173, #134182).** Tagstore picked top values with `orderby=["-count"]`, and open-period activities sorted by `date_added`. Values with equal counts, and activities written in one request, came back in either order. Fix: add a unique tiebreaker, `["-count", value]` and `("date_added", "id")`.

**Order from a related manager (#134185, SENTRY-TESTS-1HQC, 1C7A, 1DAS).** Metric issue evidence listed triggered conditions in the order `prefetch_related("workflow_condition_group__conditions")` returned them. The test expected id order. Nothing downstream needed an order, so the test now compares without it.

**Keyset cursor compared differently from its `ORDER BY` (snuba #8822, SENTRY-TESTS-1F6K).** The export cursor compared `trace_id` as a hex string while the `ORDER BY` sorted it as a UUID, which ClickHouse orders differently. Pages skipped or repeated rows whenever a page ended inside a second with several traces.

### Time

**Fixed-window rate limiters (#134177, #134181, #134190).** `RedisRateLimiter` keys counters by `int(time() / window)`, and the metrics writes limiter by `timestamp // granularity`. A test that calls the limiter twice expects the second call to be limited, but gets a fresh quota when the calls straddle a window boundary. The failures we checked landed within about a second of a boundary. Fix: `freeze_time("2000-01-01")` around every call. The circuit breaker test also needed a window of 60 seconds instead of 1, because Redis expires the counter on real time even when the clock is frozen.

**Two clock reads rounded to the minute (#134189, SENTRY-TESTS-1HQ5, 19MJ, 1F8V).** The test computed `(timezone.now() + 8h).replace(second=0)` and compared it with an expiry the token code computed a moment later. It was a minute off whenever a minute boundary fell between them. Fix: freeze the clock around both reads.

**Several `before_now()` calls (#134176).** Events meant to be a fixed distance apart each took their own `before_now(...)`. Slow stores between the calls squeezed the gaps. Fix: take one base time and offset from it.

**`auto_now_add` ignores `date_added=` (#134182).** A test created a "too old" row with an explicit `date_added`, but the field stored the insert time, which was newer than the cutoff when setup took over a second. Fix: `.update(date_added=...)` after the insert.

### Threads and global patches

**Global `time.sleep` patch (#134178, SENTRY-TESTS-1FH4).** `patch("...service.time.sleep")` replaces `sleep` on the shared `time` module, so the mock also counted DogStatsd's background sleeps. Fix: patch the module's own reference, `patch("...service.time")`, and assert on `mock_time.sleep`.

**Asserting before pool threads finish (#134171).** Wind-down tests for `deliver_webhooks` asserted while pool threads were still running. Fix: synchronize on the threads before asserting.

## Detection Checklist

Production code:

- [ ] Does a queryset reach a response, export, `[0]`, or slice without `.order_by(...)` ending in a unique column?
- [ ] Does a cursor or keyset condition use the same column expressions as the `ORDER BY`?
- [ ] Does code pass a value to an `auto_now_add` field and expect it to be stored?

Test code:

- [ ] Does the test assert a list's order? Then the code under test must define it, or the test must compare without order.
- [ ] Does the test call a rate limiter, circuit breaker, or time-bucketed function more than once? Every call must run inside one `freeze_time(...)` at the start of a window, with a window of a minute or more.
- [ ] Does the test compare a time it computed with a time the code computed, after truncating either? Freeze the clock around both.
- [ ] Does the test call `before_now()` more than once for times that should be a fixed distance apart?
- [ ] Does the test patch a global (`time.sleep`, `time.time`, `random`) and count calls? Patch the module under test's reference instead.
- [ ] Does the test assert on work done by a thread, executor, or task without joining or waiting on it first?
- [ ] Does an acceptance test wait for a loading indicator to disappear before waiting for the element it checks?

## Not a Flake Risk

- `.first()` or `.last()` on an unordered queryset. Django orders by primary key.
- Tests that already run under `freeze_time(...)` with `tick=False` (the default in `sentry.testutils.helpers.datetime`) and make one limiter call.
- Order assertions on data the code sorts in Python before returning.
- Snuba-backed tests that failed with empty results between 2026-10-29 and 2026-12-04. Those came from a ClickHouse version CI no longer runs, not from the test.
