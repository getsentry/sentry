"""Versioned binary checkpoints of an organization evaluator.

The evaluator's state is a tree of plain dataclasses, so msgspec encodes and type-checks
it without per-type code, and no class names or callables are stored. Two things need
help: several subsystems hold the same episode snapshot, so each distinct snapshot is
stored once in an episode table and restored as one object; and deques/counters are
stored with their bounds. Minute series are stored densely from their first minute.
"""

import logging
import zlib
from collections import Counter, deque
from dataclasses import dataclass
from datetime import timedelta
from types import GenericAlias
from typing import Any, get_args, get_origin, get_type_hints

import msgspec
from sentry_sdk import traces

from sentry.anomaly_detection.contracts import Episode, Minute, SeriesKey, as_minute
from sentry.anomaly_detection.evaluation.organization import Checkpoint, EvaluatorState
from sentry.anomaly_detection.evaluation.series import MinuteSeries
from sentry.anomaly_detection.inputs.shapes import SeriesShape

logger = logging.getLogger(__name__)

# Bump whenever a persisted type changes shape; other versions restart cold.
CHECKPOINT_VERSION = 8
_MINUTE = timedelta(minutes=1)

_EPISODE_FIELDS = {
    name: hint for name, hint in get_type_hints(Episode.__init__).items() if name != "return"
}
# One table row per shared episode, in constructor order.
_EPISODE_ROWS = GenericAlias(list, (GenericAlias(tuple, tuple(_EPISODE_FIELDS.values())),))
# A minute series from its first minute; absent minutes inside the span read as missing.
_DenseSeries = tuple[Minute, list[float | None]]


@dataclass
class _Payload:
    series: dict[SeriesKey, _DenseSeries | None]
    shapes: dict[SeriesKey, SeriesShape]
    state: EvaluatorState


@dataclass
class _Envelope:
    version: int
    episodes: msgspec.Raw
    payload: msgspec.Raw


def encode(checkpoint: Checkpoint) -> bytes:
    episodes: list[Episode] = []
    # Episodes are immutable values, so equal snapshots can share a row.
    indices: dict[Episode, int] = {}

    def enc_hook(obj: Any) -> Any:
        if isinstance(obj, Episode):
            index = indices.get(obj)
            if index is None:
                index = indices[obj] = len(episodes)
                episodes.append(obj)
            return index
        if isinstance(obj, deque):
            return obj.maxlen, list(obj)
        raise NotImplementedError(f"Cannot checkpoint {type(obj).__name__}")

    with traces.start_span(name="sentry.anomaly_detection.checkpoint.codec.encode") as span:
        payload = msgspec.msgpack.encode(
            _Payload(
                series={key: _dense(points) for key, points in checkpoint.series.items()},
                shapes=checkpoint.shapes,
                state=checkpoint.state,
            ),
            enc_hook=enc_hook,
        )
        # Episodes don't reference other episodes, so this adds no table entries.
        rows = msgspec.msgpack.encode(
            [tuple(getattr(episode, name) for name in _EPISODE_FIELDS) for episode in episodes],
            enc_hook=enc_hook,
        )
        envelope = _Envelope(CHECKPOINT_VERSION, msgspec.Raw(rows), msgspec.Raw(payload))
        packed = msgspec.msgpack.encode(envelope)
        blob = zlib.compress(packed, 1)
        span.set_attribute("anomaly_detection.checkpoint.uncompressed_bytes", len(packed))
        span.set_attribute("anomaly_detection.checkpoint.compressed_bytes", len(blob))
    return blob


@traces.trace
def decode(blob: bytes) -> Checkpoint | None:
    """Restore a checkpoint, or None if it is from another version or unreadable."""
    try:
        envelope = msgspec.msgpack.decode(zlib.decompress(blob), type=_Envelope)
        if envelope.version != CHECKPOINT_VERSION:
            return None
        rows = msgspec.msgpack.decode(envelope.episodes, type=_EPISODE_ROWS, dec_hook=_containers)
        episodes = [Episode(**dict(zip(_EPISODE_FIELDS, row))) for row in rows]

        def dec_hook(type_: Any, obj: Any) -> Any:
            if type_ is Episode:
                if type(obj) is not int or not 0 <= obj < len(episodes):
                    raise ValueError("Invalid checkpoint episode reference")
                return episodes[obj]
            return _containers(type_, obj, dec_hook)

        payload = msgspec.msgpack.decode(envelope.payload, type=_Payload, dec_hook=dec_hook)
        # msgspec doesn't check Minute alignment; misaligned checkpoints are unreadable.
        if payload.state.next_minute is not None:
            as_minute(payload.state.next_minute)
        series = {key: _sparse(dense) for key, dense in payload.series.items()}
    except (zlib.error, msgspec.DecodeError, ValueError, TypeError):
        logger.warning("anomaly_detection.checkpoint_unreadable", exc_info=True)
        return None
    return Checkpoint(series, payload.shapes, payload.state)


def _containers(type_: Any, obj: Any, dec_hook: Any = None) -> Any:
    origin, args = get_origin(type_), get_args(type_)
    if origin is deque:
        maxlen, items = obj
        items = msgspec.convert(items, GenericAlias(list, args), dec_hook=dec_hook)
        return deque(items, maxlen)
    if origin is Counter:
        counts = msgspec.convert(obj, GenericAlias(dict, (args[0], int)), dec_hook=dec_hook)
        return Counter(counts)
    raise NotImplementedError(f"Cannot restore {type_}")


def _dense(points: MinuteSeries) -> _DenseSeries | None:
    if not points:
        return None
    first, last = min(points), max(points)
    return first, [
        points.get(first + offset * _MINUTE) for offset in range((last - first) // _MINUTE + 1)
    ]


def _sparse(dense: _DenseSeries | None) -> MinuteSeries:
    if dense is None:
        return {}
    first, values = dense
    as_minute(first)
    return {first + offset * _MINUTE: value for offset, value in enumerate(values)}
