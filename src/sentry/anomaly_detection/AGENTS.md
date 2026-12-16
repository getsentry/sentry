# Anomaly detection

## Bucket timestamps

- Type bucket starts as `Minute` or `Hour` from `contracts.py`, not raw `datetime`. Use `MinuteSeries`/`HourSeries` and `SeriesRow[Minute]`/`SeriesRow[Hour]` for bucketed data.
- Minute-keyed and hour-keyed data don't mix, so `Minute` and `Hour` are separate types. Convert explicitly with `hour_of` (not `.replace(minute=0)`) and `first_minute`.
- Check values from outside the code (task arguments, Redis, checkpoints, Snuba) with `as_minute`/`as_hour`. In tests, build literals with `utc_minute`/`utc_hour`.
- Call `Minute(...)`/`Hour(...)` directly only where the value is aligned by construction. Arithmetic keeps the type without checking alignment, so only add whole buckets.
- Raw event times (received, first seen, query bounds) stay `datetime`.
