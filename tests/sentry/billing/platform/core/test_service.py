from __future__ import annotations

from datetime import timedelta
from typing import assert_type
from unittest import mock
from unittest.mock import MagicMock

import pytest
from django.db import transaction
from google.protobuf.wrappers_pb2 import Int32Value, StringValue

from sentry.billing.platform.core import BillingService, DataService, service_method
from sentry.billing.platform.core.service import (
    _effective_sample_rate,
    _propagate_sample_rate,
    _should_log_trace,
)
from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time


class TestBillingService:
    """Tests for the BillingService base class and service_method decorator."""

    @mock.patch("sentry.billing.platform.core.service.cache")
    def test_service_inheritance_and_basic_method(self, cache: MagicMock) -> None:
        """Services inherit from BillingService and methods accept/return protobufs."""

        class TestService(BillingService):
            @service_method
            def echo_string(self, request: StringValue) -> StringValue:
                return StringValue(value=request.value)

        service = TestService()
        assert isinstance(service, BillingService)

        response = service.echo_string(StringValue(value="hello"))
        assert isinstance(response, StringValue)
        assert response.value == "hello"
        cache.get.assert_not_called()
        cache.set.assert_not_called()

    def test_service_method_validates_input_type(self) -> None:
        """Service methods reject non-protobuf input."""

        class TestService(BillingService):
            @service_method
            def process(self, request: StringValue) -> StringValue:
                return StringValue(value="ok")

        service = TestService()

        with pytest.raises(TypeError, match="expects a protobuf Message"):
            service.process("not a protobuf")  # type: ignore[arg-type]

    def test_service_method_validates_return_type(self) -> None:
        """Service methods reject non-protobuf return values."""

        class TestService(BillingService):
            @service_method
            def bad_return(self, request: StringValue) -> StringValue:
                return "not a protobuf"  # type: ignore[return-value]

        service = TestService()

        with pytest.raises(TypeError, match="must return a protobuf Message"):
            service.bad_return(StringValue(value="test"))

    @mock.patch("sentry.billing.platform.core.service.metrics")
    @mock.patch("sentry.billing.platform.core.service.logger")
    @mock.patch("sentry.billing.platform.core.service._should_log_trace", return_value=True)
    def test_service_method_observability(
        self, mock_should_log: MagicMock, mock_logger: MagicMock, mock_metrics: MagicMock
    ) -> None:
        """Service methods emit metrics and logs."""

        class TestService(BillingService):
            @service_method
            def test_method(self, request: StringValue) -> StringValue:
                return StringValue(value="ok")

        service = TestService()
        service.test_method(StringValue(value="test"))

        # Verify metrics were called
        mock_metrics.incr.assert_any_call(
            "billing.service.method.called",
            tags={"service": "TestService", "method": "test_method"},
            sample_rate=1.0,
        )
        mock_metrics.incr.assert_any_call(
            "billing.service.method.success",
            tags={"service": "TestService", "method": "test_method"},
            sample_rate=1.0,
        )
        mock_metrics.timing.assert_called()

        # Verify logging
        assert mock_logger.info.call_count == 1

    @mock.patch("sentry.billing.platform.core.service.metrics")
    @mock.patch("sentry.billing.platform.core.service.logger")
    def test_service_method_skips_success_log_when_not_sampled(
        self, mock_logger: MagicMock, mock_metrics: MagicMock
    ) -> None:
        """Success logs are skipped when trace is not sampled."""

        class TestService(BillingService):
            @service_method(trace_log_sample_rate=0)
            def test_method(self, request: StringValue) -> StringValue:
                return StringValue(value="ok")

        service = TestService()
        service.test_method(StringValue(value="test"))

        # Metrics are still emitted
        mock_metrics.incr.assert_any_call(
            "billing.service.method.success",
            tags={"service": "TestService", "method": "test_method"},
            sample_rate=1.0,
        )

        # But no success log
        mock_logger.info.assert_not_called()

    @mock.patch("sentry.billing.platform.core.service.metrics")
    def test_service_method_error_handling(self, mock_metrics: MagicMock) -> None:
        """Service methods propagate exceptions and emit error metrics."""

        class TestService(BillingService):
            @service_method
            def failing_method(self, request: StringValue) -> StringValue:
                raise ValueError("Something went wrong")

        service = TestService()

        with pytest.raises(ValueError, match="Something went wrong"):
            service.failing_method(StringValue(value="test"))

        # Verify error metrics
        mock_metrics.incr.assert_any_call(
            "billing.service.method.error",
            tags={
                "service": "TestService",
                "method": "failing_method",
                "error_type": "ValueError",
            },
            sample_rate=1.0,
        )

    def test_multiple_methods_on_same_service(self) -> None:
        """A service can have multiple service methods."""

        class UserService(BillingService):
            @service_method
            def get_user_name(self, request: Int32Value) -> StringValue:
                return StringValue(value=f"User {request.value}")

            @service_method
            def get_user_count(self, request: StringValue) -> Int32Value:
                return Int32Value(value=42)

        service = UserService()

        assert service.get_user_name(Int32Value(value=123)).value == "User 123"
        assert service.get_user_count(StringValue(value="org_1")).value == 42


class TestDataService:
    def test_cacheable_requires_data_service(self) -> None:
        class ExampleService(BillingService):
            @service_method(cacheable=True)  # type: ignore[type-var]  # Exercise the runtime guard.
            def lookup(self, request: Int32Value) -> StringValue:
                raise AssertionError("The method should never run")

        with pytest.raises(TypeError, match="cacheable=True requires a DataService subclass"):
            ExampleService().lookup(Int32Value())

    def test_only_marked_methods_expose_from_cache(self) -> None:
        read = mock.Mock(
            side_effect=[
                StringValue(value="first"),
                StringValue(value="cached"),
                StringValue(value="latest"),
            ]
        )
        write = mock.Mock(return_value=StringValue(value="saved"))

        class ExampleService(DataService):
            @service_method(cacheable=True)
            def lookup(self, request: Int32Value) -> StringValue:
                return read(request)

            @service_method
            def save(self, request: Int32Value) -> StringValue:
                return write(request)

        service = ExampleService()
        request = Int32Value(value=1)
        first = assert_type(service.lookup(request), StringValue)
        cached = assert_type(service.lookup.from_cache(request), StringValue)
        assert first.value == "first"
        assert cached.value == "cached"
        assert service.lookup(request).value == "latest"
        assert service.lookup.from_cache(request).value == "cached"
        assert read.call_count == 3
        with pytest.raises(AttributeError, match="from_cache"):
            service.save.from_cache(request)  # type: ignore[attr-defined]
        with mock.patch("sentry.billing.platform.core.service.cache") as cache:
            assert service.save(request).value == "saved"
            assert service.save(request).value == "saved"
            cache.get.assert_not_called()
            cache.set.assert_not_called()
        assert write.call_count == 2

    def test_from_cache_validates_request_before_cache_lookup(self) -> None:
        class ExampleService(DataService):
            @service_method(cacheable=True)
            def lookup(self, request: Int32Value) -> StringValue:
                raise AssertionError("The method should never run")

        service = ExampleService()
        with pytest.raises(TypeError, match="expects a protobuf Message"):
            service.lookup.from_cache("not a protobuf")  # type: ignore[arg-type]

    def test_cache_hits_across_instances_return_independent_responses(self) -> None:
        query = mock.Mock(return_value=StringValue(value="original"))

        class ExampleService(DataService):
            @service_method(cacheable=True)
            def lookup(self, request: Int32Value) -> StringValue:
                return query(request)

        result = ExampleService().lookup.from_cache(Int32Value(value=1))
        result.value = "edited by caller"
        with mock.patch("sentry.billing.platform.core.service.metrics") as metrics:
            assert ExampleService().lookup.from_cache(Int32Value(value=1)).value == "original"
            metrics.incr.assert_any_call(
                "billing.service.method.success",
                tags={"service": "ExampleService", "method": "lookup"},
                sample_rate=1.0,
            )
        query.assert_called_once()

    def test_cache_is_scoped_to_request_method_and_concrete_service(self) -> None:
        calls: list[int] = []

        class ExampleService(DataService):
            @service_method(trace_log_sample_rate=0, cacheable=True)
            def lookup(self, request: Int32Value) -> Int32Value:
                calls.append(request.value)
                return Int32Value(value=len(calls))

            @service_method(cacheable=True)
            def other(self, request: Int32Value) -> Int32Value:
                return Int32Value(value=42)

        class ChildService(ExampleService):
            pass

        service = ExampleService()
        request = Int32Value(value=1)
        assert service.lookup.from_cache(request).value == 1
        assert service.other.from_cache(request).value == 42
        assert ChildService().lookup.from_cache(request).value == 2
        request.value = 2
        assert service.lookup.from_cache(request).value == 3
        assert service.lookup.from_cache(Int32Value(value=1)).value == 1
        assert calls == [1, 1, 2]

    def test_cache_expires(self) -> None:
        query = mock.Mock(side_effect=[StringValue(), StringValue(value="updated")])

        class ExampleService(DataService):
            cache_ttl = timedelta(minutes=2)

            @service_method(cacheable=True)
            def lookup(self, request: Int32Value) -> StringValue:
                return query(request)

        service = ExampleService()
        request = Int32Value()
        with freeze_time("2000-01-01") as frozen:
            assert service.lookup.from_cache(request) == StringValue()
            frozen.shift(119)
            assert service.lookup.from_cache(request) == StringValue()
            frozen.shift(2)
            assert service.lookup.from_cache(request).value == "updated"

    def test_only_successful_queries_are_cached(self) -> None:
        query = mock.Mock(side_effect=[ValueError("failed"), None, StringValue(value="ok")])

        class ExampleService(DataService):
            @service_method(cacheable=True)
            def lookup(self, request: Int32Value) -> StringValue:
                return query(request)

        request = Int32Value()
        service = ExampleService()
        with pytest.raises(ValueError, match="failed"):
            service.lookup.from_cache(request)
        with pytest.raises(TypeError, match="must return a protobuf Message"):
            service.lookup.from_cache(request)
        assert service.lookup.from_cache(request).value == "ok"
        assert service.lookup.from_cache(request).value == "ok"
        assert query.call_count == 3

    @mock.patch("sentry.billing.platform.core.service.cache")
    def test_cache_errors_do_not_fail_query(self, cache: MagicMock) -> None:
        cache.get.side_effect = OSError
        cache.set.side_effect = OSError

        class ExampleService(DataService):
            @service_method(cacheable=True)
            def lookup(self, request: Int32Value) -> StringValue:
                return StringValue(value="ok")

        assert ExampleService().lookup.from_cache(Int32Value()).value == "ok"
        cache.set.assert_called_once()


class DataServiceTransactionTest(TestCase):
    def test_transaction_bypasses_cache_reads_and_writes(self) -> None:
        query = mock.Mock(return_value=StringValue(value="committed"))

        class ExampleService(DataService):
            @service_method(cacheable=True)
            def lookup(self, request: Int32Value) -> StringValue:
                return query(request)

        request = Int32Value()
        service = ExampleService()
        assert service.lookup.from_cache(request).value == "committed"
        with transaction.atomic(using="default"):
            query.return_value = StringValue(value="uncommitted")
            assert service.lookup.from_cache(request).value == "uncommitted"
            transaction.set_rollback(True, using="default")
        assert service.lookup.from_cache(request).value == "committed"
        assert query.call_count == 2


class TestShouldLogTrace:
    """Tests for the _should_log_trace sampling logic."""

    @mock.patch("sentry.billing.platform.core.service._get_trace_hash", return_value=None)
    def test_returns_false_when_no_trace_id(self, mock_hash: MagicMock) -> None:
        with _propagate_sample_rate(1.0):
            assert _should_log_trace() is False

    @mock.patch("sentry.billing.platform.core.service._get_trace_hash", return_value=50)
    def test_logs_when_hash_below_threshold(self, mock_hash: MagicMock) -> None:
        with _propagate_sample_rate(0.01):  # threshold = 100
            assert _should_log_trace() is True

    @mock.patch("sentry.billing.platform.core.service._get_trace_hash", return_value=500)
    def test_skips_when_hash_above_threshold(self, mock_hash: MagicMock) -> None:
        with _propagate_sample_rate(0.01):  # threshold = 100
            assert _should_log_trace() is False


class TestEffectiveSampleRatePropagation:
    """Tests for ContextVar-based sample rate propagation across nested service methods."""

    @mock.patch("sentry.billing.platform.core.service._get_trace_hash", return_value=9999)
    @mock.patch("sentry.billing.platform.core.service.metrics")
    def test_parent_rate_propagates_to_child(
        self, mock_metrics: MagicMock, mock_hash: MagicMock
    ) -> None:
        """A child method inherits the parent's higher effective sample rate."""
        captured_rates: list[float] = []

        class TestService(BillingService):
            @service_method(trace_log_sample_rate=0.01)
            def parent_method(self, request: StringValue) -> StringValue:
                captured_rates.append(_effective_sample_rate.get(0.0))
                return self.child_method(request)

            @service_method(trace_log_sample_rate=0.001)
            def child_method(self, request: StringValue) -> StringValue:
                captured_rates.append(_effective_sample_rate.get(0.0))
                return StringValue(value="ok")

        service = TestService()
        service.parent_method(StringValue(value="test"))

        assert captured_rates[0] == 0.01  # parent's own rate
        assert captured_rates[1] == 0.01  # child inherited parent's higher rate

    @mock.patch("sentry.billing.platform.core.service._get_trace_hash", return_value=9999)
    @mock.patch("sentry.billing.platform.core.service.metrics")
    def test_child_higher_rate_takes_precedence(
        self, mock_metrics: MagicMock, mock_hash: MagicMock
    ) -> None:
        """A child with a higher rate than the parent uses its own rate."""
        captured_rates: list[float] = []

        class TestService(BillingService):
            @service_method(trace_log_sample_rate=0.001)
            def parent_method(self, request: StringValue) -> StringValue:
                captured_rates.append(_effective_sample_rate.get(0.0))
                return self.child_method(request)

            @service_method(trace_log_sample_rate=0.01)
            def child_method(self, request: StringValue) -> StringValue:
                captured_rates.append(_effective_sample_rate.get(0.0))
                return StringValue(value="ok")

        service = TestService()
        service.parent_method(StringValue(value="test"))

        assert captured_rates[0] == 0.001  # parent's own rate
        assert captured_rates[1] == 0.01  # child's higher rate wins

    @mock.patch("sentry.billing.platform.core.service._get_trace_hash", return_value=9999)
    @mock.patch("sentry.billing.platform.core.service.metrics")
    def test_effective_rate_resets_after_method_returns(
        self, mock_metrics: MagicMock, mock_hash: MagicMock
    ) -> None:
        """The effective rate is restored after a method returns, so siblings
        don't inherit each other's rates."""
        captured_rates: list[float] = []

        class TestService(BillingService):
            @service_method(trace_log_sample_rate=0.001)
            def parent_method(self, request: StringValue) -> StringValue:
                self.high_rate_child(request)
                # After high_rate_child returns, rate should be restored
                captured_rates.append(_effective_sample_rate.get(0.0))
                self.low_rate_sibling(request)
                return StringValue(value="ok")

            @service_method(trace_log_sample_rate=0.1)
            def high_rate_child(self, request: StringValue) -> StringValue:
                return StringValue(value="ok")

            @service_method(trace_log_sample_rate=0.0001)
            def low_rate_sibling(self, request: StringValue) -> StringValue:
                captured_rates.append(_effective_sample_rate.get(0.0))
                return StringValue(value="ok")

        service = TestService()
        service.parent_method(StringValue(value="test"))

        # After high_rate_child returns, parent's rate should be restored
        assert captured_rates[0] == 0.001
        # low_rate_sibling should use parent's rate (0.001) since it's higher
        assert captured_rates[1] == 0.001
