# Anomaly detection

## Bucket timestamps

- Type bucket starts as `Minute` or `Hour` from `contracts.py`, not raw `datetime`. Use `MinuteSeries`/`HourSeries` and `SeriesRow[Minute]`/`SeriesRow[Hour]` for bucketed data.
- Minute-keyed and hour-keyed data don't mix, so `Minute` and `Hour` are separate types. Convert explicitly with `hour_of` (not `.replace(minute=0)`) and `first_minute`.
- Check values from outside the code (task arguments, Redis, checkpoints, Snuba) with `as_minute`/`as_hour`. In tests, build literals with `utc_minute`/`utc_hour`.
- Call `Minute(...)`/`Hour(...)` directly only where the value is aligned by construction. Arithmetic keeps the type without checking alignment, so only add whole buckets.
- Raw event times (received, first seen, query bounds) stay `datetime`.

## Frames

- A `Frame` is one self-contained update from a data source, such as a Snuba query, Kafka consumer, replay, Dataflow or Flink: what it measured for one project in one closed bucket. `frame.py` defines what 0, None and an absent key mean.
- Collection and evaluation still pass `SeriesRow`s. Build a new source to return Frames; don't add another row format.
- Send one Frame per bucket or several, whichever suits the source, but not one per series: small Frames cost more memory. Put each series in only one Frame, and keep all metrics of a slice together. Nothing checks for duplicates.
- Hand over all Frames of a minute together, for every project in the organization. A minute is evaluated once per organization, and anything later for it is ignored, even for another project. Rates also need `errors`, `failed_requests` and `requests` from the same minute. If a query fails, leave its series out; don't send 0.
- Nothing after a source may depend on which source made a Frame. Don't add a source, query or provenance field, and don't branch on origin.
- `measurements` holds one final number per series and bucket. Data that isn't a number per series gets its own typed field, not a wider value type.

What detection needs from any source; breaking these raises no error, detection just stays quiet:

- Send service totals as 0 from the first bucket, not only after they were first seen: `errors` for every environment that has `requests`, and `failed_requests` for every bucket that served requests. Send `requests` as 0 when traffic stops, or an outage looks like missing data. Slices may come and go.
- Send `count_sample`, the number of stored spans behind a `count`, with every span count, p95 and failure rate of the same slice. An unsampled source sends its count for both.
- Send `requests` only for environments that serve requests: its presence turns off the raw error-count rule.
- Send p95 in milliseconds, and `failure_rate` as the share, from 0 to 1, of spans whose `span.status` is not `ok`, `cancelled` or `unknown`. It is not the 5xx share.
- Stay within `MAX_ENVIRONMENTS` per signal and `MAX_SLICES` per environment and signal, both from `inputs/measurements.py`, busiest first. `errors` may go over the environment limit, but only to cover environments that have `requests`. Retention evicts series beyond its budget, which is sized from them.

These are the only signals a source sends. `error_rate` and `failed_rate` are derived from them, and `new_issue` is never a measured series.

| Signal              | Population                                        | Slice dimension | Metrics                                        |
| ------------------- | ------------------------------------------------- | --------------- | ---------------------------------------------- |
| `errors`            | Error events                                      | None            | `count`, `users`                               |
| `errors_by_release` | Error events with a release                       | Release         | `count`, `users`                               |
| `requests`          | Spans matching `is_transaction:true`              | None            | `count`, `count_sample`                        |
| `failed_requests`   | `requests` with `http.response_status_code:>=500` | None            | `count`, `count_sample`                        |
| `endpoints`         | Same as `requests`                                | `transaction`   | `count`, `count_sample`, `p95`, `failure_rate` |
| `outbound_db`       | Spans matching `span.category:db`                 | `db.name`       | `count`, `count_sample`, `p95`                 |
| `outbound_http`     | Spans matching `span.op:http.client`              | `span.domain`   | `count`, `count_sample`, `p95`, `failure_rate` |

## Value types

- Type an hour's seasonal multiplier as `ShapeMultiplier`, a baseline with the time-of-day pattern removed as `Level`, and a change's direction-free magnitude as `Size`, all from `contracts.py`.
- Convert one value between a level and an hour's expected value with `level_of` and `expected_for`. Sums weighted by shape, as in `count_windows`, stay plain arithmetic.
- Get a `Size` from a ratio with `novelty.size_of`.
- At runtime these are `NewType`s over `float`. The type checker sees the classes under `if TYPE_CHECKING` in `contracts.py`, which allow only the listed operators: a level times anything is a plain `float`, for example. Re-wrap a result (`Level(median(...))`) only when it really is that quantity, and unwrap with `float(x)` for library calls such as `median`. Give those classes only methods `float` has: any other method type-checks, then fails with `AttributeError` at runtime.
