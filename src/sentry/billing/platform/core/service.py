from __future__ import annotations

import contextlib
import contextvars
import functools
import hashlib
import logging
import time
from collections.abc import Callable, Generator
from datetime import timedelta
from typing import Any, ClassVar, Generic, Literal, TypeVar, overload

from django.core.cache import cache
from django.db import connections
from google.protobuf.json_format import MessageToDict
from google.protobuf.message import Message
from sentry_sdk import traces

from sentry.utils import metrics
from sentry.utils.env import in_test_environment
from sentry.utils.sdk import get_trace_id

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=Message)
R = TypeVar("R", bound=Message)
DataServiceT = TypeVar("DataServiceT", bound="DataService")


class BillingService:
    """
    Base class for all billing services.

    Each service should inherit from this class and define service methods
    decorated with @service_method. Service methods must accept protobuf
    messages as input and return protobuf messages as output.

    Example:
        class ContractService(BillingService):
            @service_method
            def get_contract(self, request: GetContractRequest) -> GetContractResponse:
                # implementation here
                pass

        contract = ContractService().get_contract(GetContractRequest(organization_id=1))

    Key characteristics:
    1. No __init__ arguments - all services should be uniform
    2. Service methods are decorated with @service_method for observability
    3. All interfaces use protobuf input/output
    4. Services should not import across service boundaries
    """

    def __init__(self) -> None:
        """
        Initialize the billing service.

        Services should have no __init__ arguments to maintain uniformity.
        """
        pass


def _in_transaction() -> bool:
    # A service can read from several databases. Don't share uncommitted results.
    if in_test_environment():
        from sentry.testutils.hybrid_cloud import simulated_transaction_watermarks  # NOQA:S007

        return bool(simulated_transaction_watermarks.connections_above_watermark())
    return any(conn.in_atomic_block for conn in connections.all(initialized_only=True))


class DataService(BillingService):
    """Billing service with opt-in caching for individual read-only queries.

    Methods marked @service_method(cacheable=True) expose from_cache(request).
    Calling the method directly always bypasses the cache.
    """

    cache_ttl: ClassVar[timedelta] = timedelta(minutes=1)

    def _call_from_cache(self, func: Callable[[Any, T], R], request: T) -> R:
        if _in_transaction():
            return func(self, request)

        cls = type(self)
        scope = (
            f"{cls.__module__}.{cls.__qualname__}:{func.__module__}.{func.__qualname__}:"
            f"{request.DESCRIPTOR.full_name}:"
        )
        digest = hashlib.sha256(scope.encode())
        digest.update(request.SerializeToString(deterministic=True))
        key = f"billing:data:v1:{digest.hexdigest()}"

        try:
            cached: R | None = cache.get(key)
        except Exception:
            logger.exception("billing.data_service.cache_read_failed")
        else:
            if isinstance(cached, Message):
                return cached

        result = func(self, request)
        # Leave invalid responses for @service_method to report without caching them.
        if isinstance(result, Message):
            try:
                cache.set(key, result, timeout=self.cache_ttl.total_seconds())
            except Exception:
                logger.exception("billing.data_service.cache_write_failed")
        return result


class _BoundCacheableMethod(Generic[DataServiceT, T, R]):
    def __init__(self, service: DataServiceT, method: _CacheableMethod[DataServiceT, T, R]) -> None:
        self._service = service
        self._method = method

    def __call__(self, request: T) -> R:
        return self._method.direct(self._service, request)

    def from_cache(self, request: T) -> R:
        """Return the cached response, running the query on a miss."""
        return self._method.cached(self._service, request)


class _CacheableMethod(Generic[DataServiceT, T, R]):
    """Bind both instrumented call paths to the instance that accessed the method."""

    def __init__(
        self, direct: Callable[[DataServiceT, T], R], cached: Callable[[DataServiceT, T], R]
    ) -> None:
        self.direct = direct
        self.cached = cached

    @overload
    def __get__(
        self, instance: None, owner: type[DataServiceT]
    ) -> Callable[[DataServiceT, T], R]: ...

    @overload
    def __get__(
        self, instance: DataServiceT, owner: type[DataServiceT]
    ) -> _BoundCacheableMethod[DataServiceT, T, R]: ...

    def __get__(
        self, instance: DataServiceT | None, owner: type[DataServiceT]
    ) -> Callable[[DataServiceT, T], R] | _BoundCacheableMethod[DataServiceT, T, R]:
        if instance is None:
            return self.direct
        return _BoundCacheableMethod(instance, self)


_effective_sample_rate: contextvars.ContextVar[float] = contextvars.ContextVar(
    "_effective_sample_rate"
)


@contextlib.contextmanager
def _propagate_sample_rate(rate: float) -> Generator[None]:
    """Set the effective sample rate for this scope and restore it on exit.

    The effective rate is ``max(rate, parent_rate)`` so that if a parent
    service method is being logged, all children in the same call tree
    will be logged too.  The previous value is restored when the context
    manager exits, preventing siblings from inheriting each other's rates.
    """
    effective = max(rate, _effective_sample_rate.get(0.0))
    token = _effective_sample_rate.set(effective)
    try:
        yield
    finally:
        _effective_sample_rate.reset(token)


def _get_trace_hash() -> int | None:
    """Return a deterministic hash value for the current trace ID, or None if unavailable."""
    trace_id = get_trace_id()
    if trace_id is None:
        return None
    return int(hashlib.md5(str(trace_id).encode()).hexdigest(), 16) % 10000


def _should_log_trace() -> bool:
    """
    Determine whether to log based on a hash of the current trace ID and the
    effective sample rate from the ContextVar.

    The effective rate is set by ``_propagate_sample_rate`` as
    ``max(own_rate, parent_rate)``, so if a parent decided to log, all children
    in the same call tree will too.
    """
    effective_rate = _effective_sample_rate.get(0.0)
    trace_hash = _get_trace_hash()
    if trace_hash is None:
        return False
    return trace_hash < int(effective_rate * 10000)


@overload
def service_method(func: Callable[[Any, T], R]) -> Callable[[Any, T], R]: ...


@overload
def service_method(
    *, trace_log_sample_rate: float = ..., cacheable: Literal[False] = ...
) -> Callable[[Callable[[Any, T], R]], Callable[[Any, T], R]]: ...


@overload
def service_method(
    *, trace_log_sample_rate: float = ..., cacheable: Literal[True]
) -> Callable[[Callable[[DataServiceT, T], R]], _CacheableMethod[DataServiceT, T, R]]: ...


def service_method(
    func: Callable[[Any, T], R] | None = None,
    *,
    trace_log_sample_rate: float = 0.001,
    cacheable: bool = False,
) -> (
    Callable[[Any, T], R]
    | Callable[[Callable[[Any, T], R]], Callable[[Any, T], R] | _CacheableMethod[Any, T, R]]
):
    """
    Decorator for billing service methods.

    Provides base functionality for service endpoints including:
    - Metrics collection
    - Observability/logging
    - Error handling
    - Request/response validation

    The decorated method should accept a protobuf request and return a protobuf response.

    Args:
        cacheable: Expose method.from_cache(request) on a DataService subclass.
            Calling the method directly always bypasses the cache.
            Only mark read-only queries whose request fully determines the result,
            including tenant and permission scope.
        trace_log_sample_rate: Rate at which to log successful calls, based on
            a hash of the trace ID. Defaults to 0.001 (0.1%). Error logs are
            always emitted. The behavior is such that in a call tree of service methods,
            the effective sample rate for any node is max(self.trace_log_sample_rate, parent.trace_log_sample_rate)

            Example:
                Service.method_1(trace_log_sample_rate=0.1) # effective rate = 0.1
                    -> Service.method_2(trace_log_sample_rate=0.5) # effective_rate = 0.5
                        -> Service.method_3(trace_log_sample_rate=0.001) # effective_rate = 0.5 (because parent is higher)
                    -> Service.method_4(trace_log_sample_rate=0.2) # effective_rate = 0.2
    Example:
        @service_method
        def get_contract(self, request: GetContractRequest) -> GetContractResponse:
            pass

        @service_method(trace_log_sample_rate=0.01)
        def high_volume_method(self, request: Request) -> Response:
            pass
    """

    def instrument(func: Callable[[Any, T], R], *, use_cache: bool) -> Callable[[Any, T], R]:
        @functools.wraps(func)
        def wrapper(self: BillingService, request: T) -> R:
            service_name = self.__class__.__name__
            method_name = func.__name__
            metric_tags = {"service": service_name, "method": method_name}

            # Validate input is a protobuf message
            if not isinstance(request, Message):
                raise TypeError(
                    f"{service_name}.{method_name} expects a protobuf Message, "
                    f"got {type(request).__name__}"
                )

            with _propagate_sample_rate(trace_log_sample_rate):
                start_time = time.time()

                metrics.incr("billing.service.method.called", tags=metric_tags, sample_rate=1.0)
                dict_message = MessageToDict(request)
                extras = {
                    "service": service_name,
                    "method": method_name,
                    "request_type": type(request).__name__,
                    "request": dict_message,
                }
                organization_id = getattr(request, "organization_id", None)
                if organization_id:
                    extras["organization_id"] = organization_id

                contract_id = getattr(request, "contract_id", None)
                if contract_id:
                    extras["contract_id"] = contract_id

                try:
                    with traces.start_span(
                        name=f"{service_name}.{method_name}",
                        attributes={
                            "sentry.op": "function",
                            "service": service_name,
                            "method": method_name,
                            "request_type": type(request).__name__,
                            "request": repr(dict_message),
                        },
                    ) as cur_span:
                        if organization_id is not None:
                            cur_span.set_attribute("organization_id", organization_id)
                        if contract_id is not None:
                            cur_span.set_attribute("contract_id", contract_id)
                        if cacheable and not isinstance(self, DataService):
                            raise TypeError(
                                f"{service_name}.{method_name}: cacheable=True requires "
                                "a DataService subclass"
                            )
                        if use_cache and isinstance(self, DataService):
                            result = self._call_from_cache(func, request)
                        else:
                            result = func(self, request)

                    # Validate output is a protobuf message
                    if not isinstance(result, Message):
                        raise TypeError(
                            f"{service_name}.{method_name} must return a protobuf Message, "
                            f"returned {type(result).__name__}"
                        )

                    duration_ms = (time.time() - start_time) * 1000

                    metrics.timing(
                        "billing.service.method.duration",
                        duration_ms,
                        tags=metric_tags,
                        sample_rate=1.0,
                    )
                    metrics.incr(
                        "billing.service.method.success", tags=metric_tags, sample_rate=1.0
                    )

                    if _should_log_trace():
                        logger.info(
                            "billing.service.method.success",
                            extra={
                                "duration_ms": duration_ms,
                                "response_type": type(result).__name__,
                                "response": MessageToDict(result),
                                **extras,
                            },
                        )

                    return result

                except Exception as e:
                    duration_ms = (time.time() - start_time) * 1000

                    metrics.timing(
                        "billing.service.method.duration",
                        duration_ms,
                        tags=metric_tags,
                        sample_rate=1.0,
                    )
                    metrics.incr(
                        "billing.service.method.error",
                        tags={**metric_tags, "error_type": type(e).__name__},
                        sample_rate=1.0,
                    )

                    logger.exception(
                        "billing.service.method.error",
                        extra={
                            "duration_ms": duration_ms,
                            "error": str(e),
                            "error_type": type(e).__name__,
                            **extras,
                        },
                    )
                    raise

        return wrapper

    def decorator(
        func: Callable[[Any, T], R],
    ) -> Callable[[Any, T], R] | _CacheableMethod[Any, T, R]:
        direct = instrument(func, use_cache=False)
        if cacheable:
            return _CacheableMethod(direct, instrument(func, use_cache=True))
        return direct

    if func is not None:
        return instrument(func, use_cache=False)
    return decorator
