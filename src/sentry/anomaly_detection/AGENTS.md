# Anomaly detection

## Bucket timestamps

- Type bucket starts as `Minute` or `Hour` from `contracts.py`, not raw `datetime`. Use `MinuteSeries`/`HourSeries` and `SeriesRow[Minute]`/`SeriesRow[Hour]` for bucketed data.
- Minute-keyed and hour-keyed data don't mix, so `Minute` and `Hour` are separate types. Convert explicitly with `hour_of` (not `.replace(minute=0)`) and `first_minute`.
- Check values from outside the code (task arguments, Redis, checkpoints, Snuba) with `as_minute`/`as_hour`. In tests, build literals with `utc_minute`/`utc_hour`.
- Call `Minute(...)`/`Hour(...)` directly only where the value is aligned by construction. Arithmetic keeps the type without checking alignment, so only add whole buckets.
- Use `MINUTE` and `HOUR` from `contracts.py` for bucket arithmetic.
- Raw event times (received, first seen, query bounds) stay `datetime`.

## Value types

- Type an hour's seasonal multiplier as `ShapeMultiplier`, a baseline with the time-of-day pattern removed as `Level`, and a change's direction-free magnitude as `Size`, all from `contracts.py`.
- Convert one value between a level and an hour's expected value with `level_of` and `expected_for`. Sums weighted by shape, as in `count_windows`, stay plain arithmetic.
- Get a `Size` from a ratio with `novelty.size_of`.
- At runtime these are `NewType`s over `float`. The type checker sees the classes under `if TYPE_CHECKING` in `contracts.py`, which allow only the listed operators: a level times anything is a plain `float`, for example. Re-wrap a result (`Level(median(...))`) only when it really is that quantity, and unwrap with `float(x)` for library calls such as `median`. Give those classes only methods `float` has: any other method type-checks, then fails with `AttributeError` at runtime.
