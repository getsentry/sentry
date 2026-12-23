# Anomaly detection

## Bucket timestamps

- Type bucket starts as `Minute` or `Hour` from `contracts.py`, not raw `datetime`. Use `Frame[Minute]`/`Frame[Hour]` and `MinuteSeries`/`HourSeries` for bucketed data. `SeriesRow` is only what a source yields while it builds Frames.
- Minute-keyed and hour-keyed data don't mix, so `Minute` and `Hour` are separate types. Convert explicitly with `hour_of` (not `.replace(minute=0)`) and `first_minute`.
- Check values from outside the code (task arguments, Redis, checkpoints, Snuba) with `as_minute`/`as_hour`. In tests, build literals with `utc_minute`/`utc_hour`.
- Call `Minute(...)`/`Hour(...)` directly only where the value is aligned by construction. Arithmetic keeps the type without checking alignment, so only add whole buckets.
- Raw event times (received, first seen, query bounds) stay `datetime`.

## Frames

- A `Frame` is one self-contained update from a data source, such as a Snuba query, Kafka consumer, replay, Dataflow or Flink: what it measured for one project in one closed bucket. `frame.py` defines what 0, None and an absent key mean.
- Send one Frame per bucket or several, whichever suits the source, but not one per series: small Frames cost more memory. Put each series in only one Frame, and keep all metrics of a slice together. Nothing checks for duplicates.
- Hand over all Frames of a minute together, for every project in the organization. A minute is evaluated once per organization, and anything later for it is ignored, even for another project. Rates also need `errors`, `failed_requests` and `requests` from the same minute. If a query fails, leave its series out; don't send 0.
- Nothing after a source may depend on which source made a Frame. Don't add a source, query or provenance field, and don't branch on origin.
- `measurements` holds one final number per series and bucket. Data that isn't a number per series gets its own typed field, not a wider value type.

What detection needs from any source; breaking these raises no error, detection just stays quiet:

- Send service totals as 0 from the first bucket, not only after they were first seen: `errors` for every environment that has `requests`, and `failed_requests` for every bucket that served requests. Send `requests` as 0 when traffic stops, or an outage looks like missing data. Slices may come and go.
- Send `count_sample`, the number of stored spans behind a `count`, with every span count, p95 and failure rate of the same slice. An unsampled source sends its count for both.
- Send `requests` only for environments that serve requests: its presence turns off the raw error-count rule.
- Send p95 in milliseconds, and `failure_rate` as the share, from 0 to 1, of spans whose `span.status` is not `ok`, `cancelled` or `unknown`. It is not the 5xx share.
- Stay within `MAX_ENVIRONMENTS` per signal and `MAX_SLICES` per environment and signal, both from `frame.py`, busiest first. `errors` may go over the environment limit, but only to cover environments that have `requests`. Retention evicts series beyond its budget, which is sized from them.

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

### Add a source

Three places call `collect(organization, projects, start, end, interval)` in `inputs/measurements.py` for a past range of Frames: `inputs/runs.py` (minutes to evaluate), `inputs/shapes.py` (hours for the daily shapes) and `endpoints/series_replay.py` (minutes for one series). Another source returns the same Frames there.

To test a source, check episodes as well as decisions: a lone request drop opens a `silence` episode but is published only with corroborating evidence.

### Add a series

A Frame removes the dependency on Snuba, but not this work. Most omissions raise no error.

| Change                                                                                                       | If missed                                                                                                                 |
| ------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------- |
| `Signal`/`Metric` in `contracts.py`; add count metrics to `Metric.is_count`                                  | The series has no identity. A count left out of `is_count` gets None instead of 0 in quiet span buckets.                  |
| Collection: `SPAN_SLICES` or a collector, and `AGGREGATES`, in `inputs/measurements.py`, or your own source  | Nothing is measured.                                                                                                      |
| `WATCH_RULES` in `evaluation/deviations.py`, with `is_sliced` matching the series                            | It is stored but never evaluated for deviations.                                                                          |
| New rate: `is_share`, or `_DERIVED_RATES` for a service rate, in `evaluation/series.py`; both feed `is_rate` | It is judged as a count: wrong offset and pooling, and zero hours distort its shape.                                      |
| New rate of sampled trials: `uses_trials` in `evaluation/series.py` (includes `is_share`)                    | Its evidence is weighed as extrapolated events, not sampled trials.                                                       |
| New sparse count: `uses_count_windows` in `DeviationTracker.step_series`                                     | Only single minutes are tested, so an increase under 5 a minute never opens.                                              |
| New service rate: `RATES` in `evaluation/rate_shifts.py`                                                     | Sustained shifts go undetected.                                                                                           |
| Sliced signal: `SIGNAL_LAYERS` in `correlation/footprint.py`                                                 | It correlates as the whole service, and its localization omits the slice.                                                 |
| `DEPENDENCY_SIGNALS` and `ERROR_SIGNALS` in `correlation/footprint.py`                                       | Slow endpoints don't name the dependency they wait on; errors don't count as failures for urgency, linking or promotion.  |
| `_SLICE_NOUNS` or `_TOTAL_NOUNS` in `correlation/correlator.py`                                              | A signal in `SIGNAL_LAYERS` without a slice noun raises `KeyError`; a total shows its raw signal name.                    |
| `_PUBLIC_TITLES`, `_HARM_PROMOTABLE_SIGNALS` and `_VOUCHABLE_SIGNALS` in `evaluation/organization.py`        | The title is "Unexpected change detected"; nearby failures or new issues don't promote its routine episodes.              |
| `_ERROR_SIGNALS` or `_sample_span_traces` in `inputs/trace_lookup.py`; `SPAN_SLICES` signals are covered     | No traces are sampled, so it has no footprint to correlate with.                                                          |
| `series_query` in `inputs/measurements.py`; `SPAN_SLICES` signals and `_DERIVED_RATES` are covered           | It returns an errors query for a signal it doesn't know, so an investigation reads the wrong data.                        |
| `_anomaly_subject` in `src/sentry/investigations/services/anomaly.py`                                        | Type checking fails. At runtime, titling an investigation raises for an unknown metric, or for an unknown signal's count. |
| New dataset or kind of rate: `SeriesQuery` and `src/sentry/investigations/services/highlight_query.py`       | The investigation has no highlighted chart.                                                                               |

## Value types

- Type an hour's seasonal multiplier as `ShapeMultiplier`, a baseline with the time-of-day pattern removed as `Level`, and a change's direction-free magnitude as `Size`, all from `contracts.py`.
- Convert one value between a level and an hour's expected value with `level_of` and `expected_for`. Sums weighted by shape, as in `count_windows`, stay plain arithmetic.
- Get a `Size` from a ratio with `novelty.size_of`.
- At runtime these are `NewType`s over `float`. The type checker sees the classes under `if TYPE_CHECKING` in `contracts.py`, which allow only the listed operators: a level times anything is a plain `float`, for example. Re-wrap a result (`Level(median(...))`) only when it really is that quantity, and unwrap with `float(x)` for library calls such as `median`. Give those classes only methods `float` has: any other method type-checks, then fails with `AttributeError` at runtime.
