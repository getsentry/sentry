# Python Testing Guide

> This guide covers Python tests. For frontend React/TypeScript tests (`*.spec.tsx`, RTL, `MockApiClient`), use the **`react-testing`** skill.

## Commands

Run the test files or nodeids your change affects, from the virtualenv. Never run bare `pytest`: the full suite takes too long.

```bash
.venv/bin/pytest -n3 -svv --reuse-db tests/sentry/api/test_base.py
```

- `pytest` needs `devservices up`. For environment problems, use the **`setup-dev`** skill.
- Don't use `make test-selective` for routine local runs. It isn't optimized for them.
- If a PR's backend CI fails, find the nodeids it ran in the output of the `select-tests` job (`.github/workflows/backend.yml`), then run those locally.

For lint and type checks, see the [backend guide](../src/AGENTS.md#linting).

## How to Determine Where to Add New Test Cases

When fixing errors or adding functionality, you MUST add test cases to existing test files rather than creating new test files. Follow this pattern to locate the correct test file:

- Code location: `src/sentry/foo/bar.py`
- Test location: `tests/sentry/foo/test_bar.py`

Notice that we prefix `tests/` to the path and prefix `test_` to the module name.

**Exception**: Tests ensuring Snuba compatibility MUST be placed in `tests/snuba/`. Snuba's CI runs Sentry tests by marker, not by folder: tests marked `@pytest.mark.snuba_ci` on every Snuba PR, and tests marked `snuba` (which `SnubaTestCase` and similar bases apply) when the Snuba API changes.

## Testing Best Practices

### Python Tests

- For Kafka/Arroyo components: Use `LocalProducer` with `MemoryMessageStorage` instead of mocks

### Test Pattern

```python
# tests/sentry/core/endpoints/test_organization_details.py
from sentry.testutils.cases import APITestCase


class OrganizationDetailsTest(APITestCase):
    endpoint = "sentry-api-0-organization-details"

    def test_get_organization(self):
        org = self.create_organization(owner=self.user)
        self.login_as(self.user)

        response = self.get_success_response(org.slug)
        assert response.data["id"] == str(org.id)
```

Notes:

- Tests should ALWAYS be procedural with NO branching logic. It is very rare
  that you will need an if statement as part of a backend test.

## Date-stable tests (current or future year)

Flake8 **S015** rejects a current or future UTC year as a hardcoded test "now" at module or class scope, because that date drifts into Snuba retention. Use `before_now(...)` for relative time, or an older fixed year for an intentional historical fixture.

## EAP / Snuba endpoint tests (30d retention)

Snuba EAP outcomes routing defaults **standard retention to 30 days** and forces **tier 8** when the query start is older than that window. Sentry APIs still default unset windows to **90d**, so Snuba-integration tests that omit an explicit window under-count recent data (and rate functions like `epm()`/`eps()`/`tpm()` divide by the wrong window).

Shared defaults:

- `EAPClient` / `EAP_DEFAULT_STATS_PERIOD` (`src/sentry/testutils/helpers/eap.py`) inject `statsPeriod` of `EAP_DEFAULT_STATS_PERIOD_DAYS` (**29d**, one day under the limit to survive midnight-UTC rounding) for EAP datasets and known EAP paths.
- Suites that inherit `OrganizationEventsEndpointTestBase` also default through `client_get()` / `do_request()` to that same **29d** window (covers paths EAPClient heuristics miss, e.g. some trace-meta routes).

For those suites:

- Use `client_get()` or `do_request()`. Flake8 **S020** rejects raw `self.client.get(...)` in these suites.
- Keep query windows **≤30d** unless the test intentionally covers long-term retention / downsampling.
- Rate assertions (`epm`/`eps`/`tpm`/…) must use the **actual request window** (usually `EAP_DEFAULT_STATS_PERIOD_DAYS`), not a shorter hardcoded period.
- If you must query **>30d**, set the window **and** either send `standard_retention_days` (up to 90) or explicitly assert tier-8 / downsampled behavior. Do not weaken assertions just to make CI green.

## Tests That Don't Flake

These tests pass locally and fail now and then on CI, where workers run in parallel on loaded machines. Every rule below comes from a flaky test that had to be fixed.

### Row order

Postgres returns rows without an `ORDER BY` in whatever order its plan reads them. That's usually insertion order, so the test passes locally, until a different plan or a reused row slot reverses two rows.

- If the test asserts a list's order, the code under test must sort it, ending with a unique column: `.order_by("date_added", "id")`, not `.order_by("date_added")`. Rows created in one request, or under `freeze_time`, share timestamps.
- If users see the order (API responses, exports, UI lists), fix the query. If the order means nothing, compare without it, with `sorted(...)` or sets.
- Don't rely on `.first()`, `[0]`, or "the first configured" item from an unordered queryset or `prefetch_related`.

### Time

- **Read the clock once.** Rate limiters (`RedisRateLimiter`, `ratelimits.backend.is_limited`, the metrics writes limiter, circuit breakers), `int(time() / window)` keys, and minute or hour buckets reset at fixed boundaries. Two calls that straddle a boundary land in different windows. Wrap every call in one `freeze_time(...)` from `sentry.testutils.helpers.datetime`, set to the start of a window: `freeze_time("2000-01-01")` when the test doesn't read Snuba, or a `before_now(...)` value truncated to the window otherwise.
- **Redis TTLs run on real time**, even under `freeze_time`. A one-second window can expire its counter while the test runs. Use windows of a minute or more in tests, and move the frozen clock forward (`with freeze_time(...) as frozen:` then `frozen.shift(seconds)`) instead of calling `time.sleep`.
- **Don't compare two clock reads.** `(timezone.now() + ttl).replace(second=0)` in the test against an expiry the code computed a moment later differs by a minute when a boundary falls between them. Freeze the clock around both.
- **Take `before_now()` once** and offset from it. Separate `before_now(seconds=...)` calls drift apart by however long the stores between them take.
- **`auto_now_add` ignores the value you pass.** `create(date_added=...)` stores the insert time. To control it, freeze the clock or call `.update(date_added=...)` after the insert.

### Threads and global patches

- **Patch the module under test, not a global.** `patch("time.sleep")` also replaces the sleeps of background threads (DogStatsd, thread pools), so call counts include them. Patch the reference the code uses: `patch("sentry.foo.service.time")`, then assert on `mock_time.sleep`.
- **Wait for background work explicitly.** Join the thread, wait on a `threading.Event`, or drain the executor before you assert. Never assert right after starting work, or after a fixed sleep.

### Acceptance tests

- Wait for the element you're about to check before you wait for loading indicators to disappear. The indicator can disappear before the content renders.

## Use Factories Instead of Directly Calling `Model.objects.create`

In Sentry Python tests, you MUST use factory methods in this priority order:

1. Fixture methods (e.g., `self.create_model`) from base classes like `sentry.testutils.fixtures.Fixtures`
2. Factory methods from `sentry.testutils.factories.Factories` when fixtures aren't available

NEVER directly call `Model.objects.create` - this violates our testing standards and bypasses shared test setup logic.

For example, a diff that uses a fixture instead of directly calling `Model.objects.create` would look like:

```diff
-        direct_project = Project.objects.create(
-            organization=self.organization,
-            name="Directly Created",
-            slug="directly-created"
-        )
+        direct_project = self.create_project(
+            organization=self.organization,
+            name="Directly Created",
+            slug="directly-created" # Note: Ensure factory args match
+        )
```

## Use `pytest` Instead of `unittest`

In Sentry Python tests, always use `pytest` instead of `unittest`. This promotes consistency, reduces boilerplate, and leverages shared test setup logic defined in the factories.

For example, a diff that uses `pytest` instead of `unittest` would look like:

```diff
-        self.assertRaises(ValueError, EffectiveGrantStatus.from_cache, None)
+        with pytest.raises(ValueError):
+            EffectiveGrantStatus.from_cache(None)
```

## Backup/Relocation Test Coverage for Models

Adding a model with a `__relocation_scope__` other than `RelocationScope.Excluded`, or adding fields to one, fails the backup suite in `tests/sentry/backup/` until you update its fixtures and comparators. The steps are in `tests/sentry/backup/README.md`.

## File Location Map

### Tests

- **Python**: `tests/` mirrors `src/` structure
- **Fixtures**: `fixtures/{type}/`
- **Factories**: `src/sentry/testutils/factories.py`
