from unittest.mock import MagicMock, patch

from django.core.cache import cache

from sentry.testutils.cases import TestCase
from sentry.testutils.helpers.datetime import freeze_time
from sentry.utils.circuit_breaker import (
    ERROR_COUNT_CACHE_KEY,
    CircuitBreakerPassthrough,
    circuit_breaker_activated,
)


class TestCircuitBreaker(TestCase):
    def setUp(self) -> None:
        self.key = "test"
        self.error_limit = 5
        self.passthrough_data = CircuitBreakerPassthrough(limit=2, window=60)
        cache.set(ERROR_COUNT_CACHE_KEY(self.key), self.error_limit)

    def test_not_activated(self) -> None:
        assert not circuit_breaker_activated(self.key, self.error_limit + 1)

    def test_activated_at_error_limit(self) -> None:
        assert circuit_breaker_activated(key=self.key, error_limit=self.error_limit)

    @patch("sentry.utils.circuit_breaker.metrics.incr")
    def test_passthrough(self, mock_metrics: MagicMock) -> None:
        # The passthrough limiter counts in fixed windows aligned to the clock, and Redis
        # expires each window's counter in real time. Freeze at the start of a window so
        # the calls share one counter that outlives the test, then move the clock to the
        # next window instead of sleeping.
        with freeze_time("2000-01-01") as frozen_time:
            assert not circuit_breaker_activated(self.key, self.error_limit, self.passthrough_data)
            mock_metrics.assert_called_with(f"circuit_breaker.{self.key}.bypassed")

            assert not circuit_breaker_activated(self.key, self.error_limit, self.passthrough_data)
            mock_metrics.assert_called_with(f"circuit_breaker.{self.key}.bypassed")

            assert circuit_breaker_activated(self.key, self.error_limit, self.passthrough_data)
            mock_metrics.assert_called_with(f"circuit_breaker.{self.key}.throttled")

            # Move to the next passthrough window and try again
            frozen_time.shift(self.passthrough_data["window"])
            assert not circuit_breaker_activated(self.key, self.error_limit, self.passthrough_data)
            mock_metrics.assert_called_with(f"circuit_breaker.{self.key}.bypassed")
