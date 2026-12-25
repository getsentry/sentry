"""Work out which of two series is upstream of the other.

Requests flow downstream, from a caller to the services it calls. Trouble flows
upstream: when payments is slow, checkout, which calls it, gets slow too. So of two
related episodes the downstream one is the likelier cause, and this module says which
one that is.

Two series in the same service are ordered by their `ServiceLayer`. Two series in
different services are ordered by which service calls which (`CallGraph`).
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from enum import Enum

from sentry.anomaly_detection.contracts import SeriesKey, Service, Signal
from sentry.anomaly_detection.correlation.footprint import (
    CallEdge,
    ServiceLayer,
    TraceFootprint,
    layer_of,
    service_of,
)


class CallDirection(Enum):
    """Where a second series is, relative to a first.

    If checkout calls payments, then payments is DOWNSTREAM of checkout and checkout is
    UPSTREAM of payments.
    """

    UPSTREAM = "upstream"  # On the caller's side.
    DOWNSTREAM = "downstream"  # On the callee's side.
    NEITHER = "neither"  # Same service and same layer, e.g. two endpoints.


class CallGraph:
    """Which services call which.

    Built from call counts, e.g. {checkout -> payments: 40, payments -> checkout: 2}.
    When two services call each other like that, there are two ways to read it:

    - By default both directions are kept. Neither service is upstream of the other, so
      `direction` returns None for them. Use this for the calls in a handful of traces.
    - With `majority_direction_only`, only the direction with more calls is kept
      (checkout -> payments). Use this for calls counted over days, where a rare
      callback shouldn't cancel out the usual direction.

    `service_depth` is only filled in with `majority_direction_only`.
    """

    def __init__(
        self, edges: Mapping[CallEdge, int], *, majority_direction_only: bool = False
    ) -> None:
        # Calls from one service to another, summed over domains. A service calling
        # itself is ignored.
        pair_calls: Counter[tuple[Service, Service]] = Counter()
        for (caller, _, callee), count in edges.items():
            if caller != callee and count > 0:
                pair_calls[caller, callee] += count

        self._callees: dict[Service, set[Service]] = defaultdict(set)
        self._callees_by_domain: dict[tuple[Service, str], set[Service]] = defaultdict(set)
        for caller, domain, callee in edges:
            calls, reverse_calls = pair_calls[caller, callee], pair_calls[callee, caller]
            if not calls:
                continue
            # On a tie, keep the direction whose caller sorts first, so the result
            # doesn't depend on the order of `edges`.
            if majority_direction_only and (calls, callee) <= (reverse_calls, caller):
                continue
            self._callees[caller].add(callee)
            self._callees_by_domain[caller, domain].add(callee)

        self._services_called_by: dict[Service, set[Service]] = {}  # Cache.
        # How many calls deep each service is. A service nothing calls is at depth 0 and
        # is left out of the dict.
        self.service_depth: dict[Service, int] = (
            self._service_depths() if majority_direction_only else {}
        )

    def _service_depths(self) -> dict[Service, int]:
        """How many calls deep each service is, along the longest chain of calls to it.

        With a -> b -> c and a -> c, c is at depth 2.
        """
        calls = sorted(
            (caller, callee) for caller, callees in self._callees.items() for callee in callees
        )
        service_count = len({service for call in calls for service in call})
        depth: dict[Service, int] = {}
        # Put each callee one deeper than its caller, and repeat until nothing changes.
        # Services that call each other in a circle would deepen forever, so no depth
        # goes past the number of services.
        for _ in range(service_count):
            changed = False
            for caller, callee in calls:
                callee_depth = depth.get(caller, 0) + 1
                if depth.get(callee, 0) < callee_depth <= service_count:
                    depth[callee] = callee_depth
                    changed = True
            if not changed:
                break
        return depth

    def call_path_sort_key(self, key: SeriesKey) -> int:
        """A sort key: the further downstream a series is, the larger the number.

        Ordered by the depth of the series' service, then by its layer in that service.
        """
        return self.service_depth.get(service_of(key), 0) * len(ServiceLayer) + layer_of(key)

    def services_called_by(self, service: Service) -> set[Service]:
        """Every service that `service` calls, directly or through other services."""
        if service not in self._services_called_by:
            seen, pending = {service}, [service]
            while pending:
                for callee in self._callees.get(pending.pop(), ()):
                    if callee not in seen:
                        seen.add(callee)
                        pending.append(callee)
            seen.remove(service)
            self._services_called_by[service] = seen
        return self._services_called_by[service]

    def _can_reach(self, key: SeriesKey, service: Service) -> bool:
        """Whether a request that went through what `key` measures could go on to `service`.

        - A whole service, an endpoint or a tool: yes, if its service calls `service` at all.
        - An HTTP domain: only if a service answering on that domain is, or calls, `service`.
        - A database: never.
        """
        source = service_of(key)
        if service not in self.services_called_by(source):
            return False
        if layer_of(key) is not ServiceLayer.DEPENDENCY:
            return True
        if key.signal != Signal.OUTBOUND_HTTP:
            return False
        return any(
            service == callee or service in self.services_called_by(callee)
            for callee in self._callees_by_domain.get((source, key.dim_value), ())
        )

    def direction(self, from_key: SeriesKey, to_key: SeriesKey) -> CallDirection | None:
        """Whether `to_key` is upstream or downstream of `from_key`.

        None if the calls don't say: they lead neither way, or both ways.
        """
        reaches_to = self._can_reach(from_key, service_of(to_key))
        reaches_from = self._can_reach(to_key, service_of(from_key))
        if reaches_to == reaches_from:
            return None
        return CallDirection.DOWNSTREAM if reaches_to else CallDirection.UPSTREAM


def observed_direction(
    from_key: SeriesKey,
    to_key: SeriesKey,
    footprints: Sequence[TraceFootprint | None],
) -> CallDirection | None:
    """Whether `to_key` is upstream or downstream of `from_key`, going only by the two
    series and the calls in the given footprints.

    Same service: decided by layer. Different services: decided by the footprints'
    calls, or None if they don't say. The caller can then ask a `CallGraph` of older calls.
    """
    if service_of(from_key) == service_of(to_key):
        from_layer, to_layer = layer_of(from_key), layer_of(to_key)
        if from_layer == to_layer:
            return CallDirection.NEITHER
        return CallDirection.DOWNSTREAM if to_layer > from_layer else CallDirection.UPSTREAM
    observed_edges: Counter[CallEdge] = Counter()
    for footprint in footprints:
        if footprint is not None:
            observed_edges.update(footprint.edges)
    if not observed_edges:
        return None
    return CallGraph(observed_edges).direction(from_key, to_key)
