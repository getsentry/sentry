"""The trace footprint of an episode: where its example traces went.

An episode is an anomaly on one series, for example "p95 of `GET /cart` in the checkout
service got slow". To find the other episodes of the same incident, we take a few
example traces from that endpoint at that time and record:

- every place those traces went (services, endpoints, databases, outbound HTTP calls)
  and what share of the traces went there (`TraceFootprint.slices`);
- which service called which (`TraceFootprint.edges`).

That record is the episode's footprint. If most of the example traces also went through
`POST /charge` in the payments service, and that endpoint has an episode of its own, the
two episodes are related. The calls show that checkout is the caller.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Final, NamedTuple

from sentry.anomaly_detection.contracts import SeriesKey, Service, Signal


class ServiceLayer(IntEnum):
    """Which part of a service a series measures.

    Numbered in the order a request passes through a service: it arrives, one endpoint
    handles it, and that endpoint calls databases and other services, sometimes through
    an AI agent's tools.

        WHOLE_SERVICE -> ENDPOINT -> TOOL -> DEPENDENCY

    Trouble spreads the other way: a slow database makes its endpoint slow, which makes
    the whole service slow. So of two anomalous series in one service, the one in the
    later layer is the likelier cause.
    """

    WHOLE_SERVICE = 0  # e.g. the service's error rate or request count
    ENDPOINT = 1  # e.g. p95 of `GET /cart`
    TOOL = 2  # e.g. the failure rate of the `search` tool
    DEPENDENCY = 3  # e.g. p95 of queries to the `orders` database, or of calls to one domain


# A series measures an endpoint, a tool or a dependency when it has one of these signals and
# names which one in `dim_value`. Every other series measures the whole service.
SIGNAL_LAYERS: Final[Mapping[Signal, ServiceLayer]] = {
    Signal.ENDPOINTS: ServiceLayer.ENDPOINT,
    Signal.AI_TOOLS: ServiceLayer.TOOL,
    Signal.OUTBOUND_DB: ServiceLayer.DEPENDENCY,
    Signal.OUTBOUND_HTTP: ServiceLayer.DEPENDENCY,
    Signal.AI_MODELS: ServiceLayer.DEPENDENCY,
}
DEPENDENCY_SIGNALS = frozenset({Signal.OUTBOUND_DB, Signal.OUTBOUND_HTTP, Signal.AI_MODELS})
ERROR_SIGNALS = frozenset({Signal.ERRORS, Signal.ERROR_RATE, Signal.FAILED_RATE, Signal.NEW_ISSUE})


# `ServiceSlice` and `CallEdge` are NamedTuples because they are dict keys. Like the
# keys in `contracts`, checkpoints store them by position: append fields, never reorder.


class ServiceSlice(NamedTuple):
    """One place a trace can pass through: a whole service, or one endpoint, database
    or HTTP domain of it.

    Not the same as `SeriesSlice`. A service has many whole-service series (error count,
    error rate, request count, ...) and they all share one whole-service `ServiceSlice`,
    because a trace only shows that it went through the service.
    """

    service: Service
    # One of SIGNAL_LAYERS; None for the whole service.
    signal: Signal | None
    dim_value: str  # The endpoint, tool or dependency name; "" for the whole service.


class CallEdge(NamedTuple):
    """One service calling another over HTTP, e.g. checkout -> payments."""

    caller: Service
    domain: str  # The host the caller requested, from its HTTP client span.
    callee: Service  # The service that handled the request.


@dataclass(frozen=True)
class SliceStats:
    """What the sampled traces did in one `ServiceSlice`."""

    # Fraction of the sampled traces that passed through the slice: 0.25 is 5 of 20.
    trace_share: float
    # p95 duration, in milliseconds, of their spans in the slice. None if unknown.
    p95_ms: float | None


@dataclass
class TraceFootprint:
    """Where the traces sampled for one episode went. See the module docstring."""

    # Every place at least one sampled trace passed through.
    slices: dict[ServiceSlice, SliceStats] = field(default_factory=dict)
    # How many times the sampled traces made each service-to-service call.
    edges: Counter[CallEdge] = field(default_factory=Counter)

    def touches(self, key: SeriesKey, min_share: float) -> SliceStats | None:
        """The stats for the place `key` measures, if at least `min_share` of the sampled
        traces passed through it. Otherwise None."""
        stats = self.slices.get(service_slice_of(key))
        return stats if stats is not None and stats.trace_share >= min_share else None


class _Deferred(Enum):
    # A one-member enum rather than `object()`, so that mypy understands
    # `result is FOOTPRINT_DEFERRED`.
    DEFERRED = "deferred"


# A footprint lookup has three possible answers:
#   a TraceFootprint    the traces were sampled and summarized
#   None                there is nothing to sample for this episode
#   FOOTPRINT_DEFERRED  the lookup has used up its query budget; ask again later
FOOTPRINT_DEFERRED: Final = _Deferred.DEFERRED
FootprintResult = TraceFootprint | None | _Deferred


def service_of(key: SeriesKey) -> Service:
    return Service(key.project_id, key.env)


def layer_of(key: SeriesKey) -> ServiceLayer:
    if not key.dim_value:
        return ServiceLayer.WHOLE_SERVICE
    return SIGNAL_LAYERS.get(key.signal, ServiceLayer.WHOLE_SERVICE)


def is_service_wide(key: SeriesKey) -> bool:
    """Whether the series measures its whole service, not one endpoint or dependency."""
    return layer_of(key) is ServiceLayer.WHOLE_SERVICE


def service_slice_of(key: SeriesKey) -> ServiceSlice:
    """The place a series measures."""
    if is_service_wide(key):
        return ServiceSlice(service_of(key), None, "")
    return ServiceSlice(service_of(key), key.signal, key.dim_value)
