from __future__ import annotations

import time
import uuid
from unittest import TestCase

from sentry.utils.locking.backends.redis import RedisClusterLockBackend
from sentry.utils.locking.lock import Lock


class ScratchStaleReleaseTestCase(TestCase):
    def _key(self) -> str:
        return f"scratch:stale-release:{uuid.uuid4().hex}"

    def test_same_process_stale_release_deletes_newer_holder(self) -> None:
        # One backend instance per process, like the shared locks.backend.
        backend = RedisClusterLockBackend("default")
        key = self._key()

        first = Lock(backend, key, duration=1)
        first.acquire()
        time.sleep(1.5)  # first's lease expires; Redis drops the key

        second = Lock(backend, key, duration=60)
        second.acquire()
        assert backend.locked(key)

        first.release()  # stale holder releases after expiry

        assert backend.locked(key), "stale release deleted the newer holder's lock"
        second.release()

    def test_cross_process_stale_release_leaves_newer_holder(self) -> None:
        # A different process has its own backend instance and its own token.
        first_backend = RedisClusterLockBackend("default")
        second_backend = RedisClusterLockBackend("default")
        assert first_backend.uuid != second_backend.uuid
        key = self._key()

        first = Lock(first_backend, key, duration=1)
        first.acquire()
        time.sleep(1.5)

        second = Lock(second_backend, key, duration=60)
        second.acquire()

        first.release()

        assert second_backend.locked(key), "cross-process stale release removed the lock"
        second.release()
