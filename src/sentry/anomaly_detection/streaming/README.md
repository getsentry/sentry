# Streaming anomaly detection (prototype)

A dev-only pipeline that detects anomalies from Kafka as events arrive, instead of querying
Snuba on a schedule. It takes raw errors and spans and emits changes to **episodes**:
one series behaving unusually for a stretch of time.

It's for trying out the shape of the pipeline: the stages, what they send each other, and
how they recover. Grouping episodes into anomalies isn't part of it.

## Overview

```mermaid
flowchart TD
    events[(events)] --> errors[ad2-extract-errors]
    items[(snuba-items)] --> spans[ad2-extract-spans]
    errors --> observations[(ad2-observations<br/>by project)]
    spans --> observations
    observations --> aggregate[ad2-aggregate-observations]
    aggregate --> buckets[(ad2-series-buckets<br/>by project)]
    buckets --> detect[ad2-detect-episodes]
    detect --> episodes[(ad2-episodes<br/>by organization)]
```

Cylinders are Kafka topics and boxes are consumers.

| Stage                                  | Reads               | Emits                                             | State                                                 |
| -------------------------------------- | ------------------- | ------------------------------------------------- | ----------------------------------------------------- |
| **Extract** (`extract.py`)             | error events, spans | observations: the facts we need about one event   | none                                                  |
| **Aggregate** (`aggregate.py`)         | observations        | each project's totals for each closed time bucket | open buckets                                          |
| **Detect** (`history.py`, `detect.py`) | bucket totals       | episode changes                                   | the last 150 minutes of totals, and detector progress |

`consumers.py` connects the stages to Kafka. The logic in the other modules does no I/O.

## Inputs

- **`events`**: error events. Only inserts are used.
- **`snuba-items`**: trace items. Only spans are used, and only those that are a segment
  (a request), a database call or an outbound HTTP call. One span can be several of these.

## What each topic carries

Messages are JSON. The `ad2-*` topics are dev-only and aren't in `sentry-kafka-schemas`.

### `ad2-observations`

One message per input message that has anything to measure. An observation says what
happened, not which series it counts toward. `weight` undoes sampling.

```json
{
  "source": {"topic": "snuba-items", "partition": 0},
  "observations": [
    {
      "project_id": 1,
      "env": "production",
      "kind": 2,
      "dim": "/checkout",
      "id": "ab12",
      "timestamp_ms": 1800000000000,
      "received_ms": 1800000001000,
      "weight": 10.0,
      "duration_ms": 41.5,
      "http_status": 500,
      "failed_status": true
    }
  ]
}
```

### `ad2-series-buckets`

One message per project and bucket, from each aggregator partition that saw the project.
Each slice is `[project, environment, signal, dimension]` with its totals:
`[weight, samples, failed weight]`.

```json
{
  "partial": {
    "source": {"topic": "ad2-observations", "partition": 0},
    "project_id": 1,
    "start": "2027-01-15T08:00:00+00:00",
    "width_ms": 60000,
    "slices": [
      [
        [1, "production", "endpoints", "/checkout"],
        [10.0, 1, 10.0]
      ],
      [
        [1, "production", "failed_requests", ""],
        [10.0, 1, 10.0]
      ],
      [
        [1, "production", "requests", ""],
        [10.0, 1, 10.0]
      ]
    ]
  }
}
```

These are sums rather than finished values so that parts of a bucket can be added together.
Rates are worked out only after that. A project's data arrives on one partition today, but
could be spread over several without changing detection.

### `ad2-episodes` (the output)

One message per change to an episode: `open`, `escalate`, `close`, or `expire` when its series
goes away. Each has the organization, the minute that decided the change, and the whole
episode: its series, type, start, and actual and expected values. See `episodes.py`.

Organization IDs are made up for now, derived from the project ID.

## What gets detected

The detectors are the existing ones in `../evaluation`, unmodified:

| Detector           | Finds                                                                                                                                                         |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DeviationTracker` | spikes in error and failed-request rates, and in endpoint and outbound HTTP failure rates; drops in requests; error count spikes in services without requests |
| `RateShiftTracker` | sustained increases in error and failed-request rates, comparing the last 30 minutes with the 120 before                                                      |

## How time moves

Stages follow the data's progress, not the clock. Every stage sends `progress` messages
saying how far it has got through each input partition, to every partition of its output:

```json
{
  "progress": {
    "source": {"topic": "ad2-observations", "partition": 0},
    "through_ms": 1800000180000,
    "source_partitions": 1
  }
}
```

The next stage's **watermark** is its slowest source. Aggregation closes a bucket once the
watermark is 90 seconds past its end (`--lateness-seconds`). Detection judges a minute once
the watermark has passed it. So a slow or stopped source delays results rather than
leaving its data out, and idle partitions don't hold anything up.

Observations for a bucket that has already closed are dropped and counted, as are ones
timestamped more than 5 minutes in the future.

**Bucket width is configuration.** It's one minute by default, or 1/N of a minute with
`--buckets-per-minute`. Only detection works in minutes, and it adds narrower buckets up.

## Restarts

Aggregation and detection commit the offset of the oldest input they still need, and only
once Kafka has acknowledged everything produced before it. A restart replays from there and
rebuilds its buckets or history.

- **Output can repeat.** Readers have to ignore repeats: detection replaces or skips a
  partial it already has, and `EpisodeEvent` describes what identifies an episode change.
- **Detector progress isn't fully recovered by a replay,** because an episode can stay open
  longer than the history. `AggregatorState` and `DetectorState` can be dumped and restored
  without loss, but nothing stores the dumps yet.

## Not covered yet

- p95 durations and unique users, which need mergeable sketches. So no slowdowns.
- Seasonal shapes: the detectors assume every hour is alike.
- Choosing which environments and slices to track. Everything seen is kept.
- Deduplicating input that extraction sends twice, so a restart there can overcount.
- Real organization lookup, new issues, and grouping episodes into anomalies.

## Trying it on made-up traffic

With Kafka up (`devservices up`):

```bash
bin/ad2-stream-demo all
```

This takes a minute or two. It sends 3.5 hours of made-up errors and spans with planted
incidents, runs each stage through them, and checks that:

- every count in `ad2-series-buckets` matches what was sent
- the episodes match what today's `OrgEvaluator` detectors find in the same buckets

It also lists which incidents were found. Missing some is expected and doesn't fail the
check: the detectors are the same, so they have the same blind spots.

It uses its own `ad2demo-*` topics, and deletes them if everything passes. To look at the
data yourself, use the `generate`, `run`, `check` and `clean` commands separately. Consumer
logs are in `.artifacts/ad2-stream-demo`. For a heavier load of about a million messages:

```bash
bin/ad2-stream-demo all --projects=60 --requests-per-minute=400
```

## Running it on local events

The consumers are defined in `src/sentry/conf/server.py` when `SENTRY_ENVIRONMENT` is
`development`. Run each in its own terminal, with Kafka up:

```bash
sentry run consumer ad2-extract-errors --consumer-group=ad2-dev
sentry run consumer ad2-extract-spans --consumer-group=ad2-dev
sentry run consumer ad2-aggregate-observations --consumer-group=ad2-dev
sentry run consumer ad2-detect-episodes --consumer-group=ad2-dev -- --min-requests=1
sentry run consumer ad2-log-episodes --consumer-group=ad2-dev-log
```

- **Nothing closes until every source reports.** To run only one extractor, tell the
  aggregator with `-- --source-topic=events` or `-- --source-topic=snuba-items`.
- **`--min-requests`** is the traffic a service needs for rate-shift checks: 200 requests a
  minute by default, which local traffic rarely reaches.
- **To see what's on the other topics,** run `ad2-log-observations` or
  `ad2-log-series-buckets`, each with its own consumer group.
- **After a message format changes,** delete the `ad2-*` topics, or use new consumer groups
  with `--auto-offset-reset=latest`.

Tests are in `tests/sentry/anomaly_detection/streaming`.
