import unittest
from unittest import mock
from unittest.mock import MagicMock, call, patch

import pytest

from sentry.utils.locking import LockNotOwned, UnableToAcquireLock
from sentry.utils.locking.backends import LockBackend
from sentry.utils.locking.lock import Lock


class LockTestCase(unittest.TestCase):
    def test_procedural_interface(self) -> None:
        backend = mock.Mock(spec=LockBackend)
        key = "lock"
        duration = 60

        lock = Lock(backend, key, duration)

        lock.acquire()
        acquired = lock.token
        assert acquired is not None
        backend.acquire.assert_called_once_with(key, duration, acquired)

        lock.locked()
        backend.locked.assert_called_once_with(key)

        backend.acquire.side_effect = Exception("Boom!")
        with pytest.raises(UnableToAcquireLock):
            lock.acquire()
        # A direct assert on lock.token would narrow it to str for the rest of
        # the test, so the later check that release cleared it is unreachable.
        held = lock.token
        assert held == acquired
        backend.acquire.side_effect = None

        lock.release()
        backend.release.assert_called_once_with(key, acquired)
        assert lock.token is None

        lock.release()
        backend.release.assert_called_once_with(key, acquired)

    def test_context_manager_interface(self) -> None:
        backend = mock.Mock(spec=LockBackend)
        key = "lock"
        duration = 60

        lock = Lock(backend, key, duration)

        with lock.acquire():
            token = lock.token
            backend.acquire.assert_called_once_with(key, duration, token)
            assert token is not None

        backend.release.assert_called_once_with(key, token)
        assert lock.token is None

    def test_release_without_acquire_does_not_call_backend(self) -> None:
        backend = mock.Mock(spec=LockBackend)
        Lock(backend, "lock", 60).release()
        backend.release.assert_not_called()

    def test_release_swallows_lock_not_owned(self) -> None:
        backend = mock.Mock(spec=LockBackend)
        lock = Lock(backend, "lock", 60)
        lock.token = "holder"
        backend.release.side_effect = LockNotOwned("NOLOCK No lock at key exists at key: x")

        lock.release()

        backend.release.assert_called_once_with("lock", "holder")
        # The release did not succeed, so a retry still has the token to send.
        assert lock.token == "holder"

    def test_each_acquire_uses_a_fresh_token(self) -> None:
        backend = mock.Mock(spec=LockBackend)
        lock = Lock(backend, "lock", 60)

        lock.acquire()
        first = lock.token
        lock.release()
        lock.acquire()
        second = lock.token

        assert first is not None
        assert second is not None
        assert first != second
        assert backend.acquire.call_args_list == [
            call("lock", 60, first),
            call("lock", 60, second),
        ]
        assert backend.release.call_args_list == [
            call("lock", first),
        ]

    @patch("sentry.utils.locking.lock.random.random", return_value=0.5)
    @patch("sentry.utils.locking.lock.Lock._acquire_once", side_effect=UnableToAcquireLock)
    def test_blocking_acquire(self, mock_acquire: MagicMock, mock_random: MagicMock) -> None:
        backend = mock.Mock(spec=LockBackend)
        key = "lock"
        duration = 60

        lock = Lock(backend, key, duration)

        class MockTime:
            time: float = 0

            @classmethod
            def incr(cls, delta: float) -> None:
                cls.time += delta

        # Patch the module's own `time` reference. Patching `time.sleep` would also advance the
        # mock clock for the sleeps of every other thread in the test process.
        with patch("sentry.utils.locking.lock.time") as mock_time:
            mock_time.monotonic.side_effect = lambda: MockTime.time
            mock_time.sleep.side_effect = MockTime.incr
            with pytest.raises(UnableToAcquireLock):
                lock.blocking_acquire(initial_delay=0.1, timeout=1, exp_base=2)

            # 0.0, 0.05, 0.15, 0.35, 0.75
            assert len(mock_acquire.mock_calls) == 5
            assert mock_time.sleep.mock_calls == [call(0.05), call(0.1), call(0.2), call(0.4)]

        with patch("sentry.utils.locking.lock.Lock._acquire_once", return_value="foo"):
            # Success case:
            result: object = lock.blocking_acquire(initial_delay=0, timeout=1)
            assert result == "foo"


@patch("sentry.utils.locking.lock.metrics")
class LockMetricsTestCase(unittest.TestCase):
    def test_unnamed_lock_emits_nothing(self, mock_metrics: MagicMock) -> None:
        backend = mock.Mock(spec=LockBackend)
        lock = Lock(backend, "lock", 60)

        with lock.acquire():
            pass
        with lock.blocking_acquire(initial_delay=0, timeout=1):
            pass

        assert mock_metrics.mock_calls == []

    def test_acquire_and_release(self, mock_metrics: MagicMock) -> None:
        backend = mock.Mock(spec=LockBackend)
        lock = Lock(backend, "lock:123", 60, name="my_lock")

        # Patch the module's own `time` reference. Patching `time.monotonic` would let other threads
        # in the test process use up the mocked readings.
        with patch("sentry.utils.locking.lock.time") as mock_time:
            mock_time.monotonic.side_effect = [10.0, 12.5]
            with lock.acquire():
                pass

        mock_metrics.incr.assert_has_calls(
            [
                call(
                    "locks.acquire",
                    tags={"lock_name": "my_lock", "mode": "nonblocking", "result": "acquired"},
                ),
                call("locks.release", tags={"lock_name": "my_lock", "result": "released"}),
            ]
        )
        mock_metrics.timing.assert_called_once_with(
            "locks.held", 2.5, tags={"lock_name": "my_lock"}
        )

    def test_failed_acquire(self, mock_metrics: MagicMock) -> None:
        backend = mock.Mock(spec=LockBackend)
        backend.acquire.side_effect = Exception("Boom!")
        lock = Lock(backend, "lock", 60, name="my_lock")

        with pytest.raises(UnableToAcquireLock):
            lock.acquire()

        mock_metrics.incr.assert_called_once_with(
            "locks.acquire",
            tags={"lock_name": "my_lock", "mode": "nonblocking", "result": "failed"},
        )

    def test_blocking_acquire_records_wait(self, mock_metrics: MagicMock) -> None:
        backend = mock.Mock(spec=LockBackend)
        backend.acquire.side_effect = [Exception("held"), None]
        lock = Lock(backend, "lock", 60, name="my_lock")

        with (
            patch("sentry.utils.locking.lock.random.random", return_value=0.5),
            patch("sentry.utils.locking.lock.time") as mock_time,
        ):
            mock_time.monotonic.side_effect = [0.0, 0.0, 0.0, 0.5, 0.5, 0.75]
            lock.blocking_acquire(initial_delay=1, timeout=5)

        tags = {"lock_name": "my_lock", "mode": "blocking", "result": "acquired"}
        # Retries inside the loop do not count as failed acquires.
        mock_metrics.incr.assert_called_once_with("locks.acquire", tags=tags)
        mock_metrics.timing.assert_called_once_with("locks.acquire.wait", 0.75, tags=tags)

    def test_blocking_acquire_timeout(self, mock_metrics: MagicMock) -> None:
        backend = mock.Mock(spec=LockBackend)
        backend.acquire.side_effect = Exception("held")
        lock = Lock(backend, "lock", 60, name="my_lock")

        with pytest.raises(UnableToAcquireLock):
            lock.blocking_acquire(initial_delay=0, timeout=0.01)

        tags = {"lock_name": "my_lock", "mode": "blocking", "result": "timeout"}
        mock_metrics.incr.assert_called_once_with("locks.acquire", tags=tags)
        assert mock_metrics.timing.call_args.args[0] == "locks.acquire.wait"
        assert mock_metrics.timing.call_args.kwargs == {"tags": tags}

    def test_release_not_owned(self, mock_metrics: MagicMock) -> None:
        backend = mock.Mock(spec=LockBackend)
        backend.release.side_effect = LockNotOwned("NOLOCK No lock at key exists at key: x")
        lock = Lock(backend, "lock", 60, name="my_lock")
        # A lock rebuilt from a stored token, as callers that release in another request do.
        lock.token = "holder"

        lock.release()

        mock_metrics.incr.assert_called_once_with(
            "locks.release", tags={"lock_name": "my_lock", "result": "not_owned"}
        )
        mock_metrics.timing.assert_not_called()

    def test_release_error(self, mock_metrics: MagicMock) -> None:
        backend = mock.Mock(spec=LockBackend)
        backend.release.side_effect = Exception("connection reset")
        lock = Lock(backend, "lock", 60, name="my_lock")
        lock.token = "holder"

        lock.release()

        mock_metrics.incr.assert_called_once_with(
            "locks.release", tags={"lock_name": "my_lock", "result": "error"}
        )
