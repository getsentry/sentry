# Anomaly detection

## Bucket timestamps

- Type bucket starts as `Minute` or `Hour` from `contracts.py`, not raw `datetime`. Use `MinuteSeries`/`HourSeries` and `SeriesRow[Minute]`/`SeriesRow[Hour]` for bucketed data.
- Minute-keyed and hour-keyed data don't mix, so `Minute` and `Hour` are separate types. Convert explicitly with `hour_of` (not `.replace(minute=0)`) and `first_minute`.
- Check values from outside the code (task arguments, Redis, checkpoints, Snuba) with `as_minute`/`as_hour`. In tests, build literals with `utc_minute`/`utc_hour`.
- Call `Minute(...)`/`Hour(...)` directly only where the value is aligned by construction. Arithmetic keeps the type without checking alignment, so only add whole buckets.
- Raw event times (received, first seen, query bounds) stay `datetime`.

## Value types

- Type an hour's seasonal multiplier as `ShapeMultiplier`, a baseline with the time-of-day pattern removed as `Level`, and a change's direction-free magnitude as `Size`, all from `contracts.py`.
- Convert one value between a level and an hour's expected value with `level_of` and `expected_for`. Sums weighted by shape, as in `count_windows`, stay plain arithmetic.
- Get a `Size` from a ratio with `novelty.size_of`.
- These are `NewType`s over `float`: arithmetic on them returns a plain `float`, so they are checked only where a function argument, return value or field is typed. Re-wrap a computed result (`Level(median(levels))`) only once it really is that quantity.
