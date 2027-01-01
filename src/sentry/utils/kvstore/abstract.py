from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Sequence
from datetime import timedelta
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class KVStorage(ABC, Generic[K, V]):
    """
    This class provides a generic key/value store interface that can be
    implemented using a variety of different storage systems.

    This class is not intended to be used as a proper noun in its own right
    in the system architecture (in other words, this is not intended to be
    "the Sentry key/value store") but should be leveraged as a foundational
    building block in other components that have varying storage needs and
    requirements in depending on the runtime environment.
    """

    @abstractmethod
    def get(self, key: K) -> V | None:
        """
        Fetch a value from the store by its key. Returns the value if it
        exists, otherwise ``None``.
        """
        raise NotImplementedError

    def get_many(self, keys: Sequence[K]) -> Iterator[tuple[K, V]]:
        """
        Fetch multiple values from the store by their keys. Returns an
        iterator of ``(key, value)`` pairs of items that were present in the
        store (missing items are not returned.)
        """
        # This implementation can/should be overridden by concrete subclasses
        # to improve performance using batched operations where possible.
        for key in keys:
            value = self.get(key)
            if value is not None:
                yield key, value

    def scan(self, prefix: K, *, limit: int | None = None) -> Iterator[tuple[K, V]]:
        """
        Fetch unexpired items whose key starts with ``prefix``, in key order.
        Stops after ``limit`` items. Pass ``limit + 1`` to detect truncation.
        """
        raise NotImplementedError

    def scan_many(
        self, prefixes: Sequence[K], *, limit: int | None = None
    ) -> Iterator[tuple[K, K, V]]:
        """
        Run ``scan`` for each of the provided prefixes. Yields
        ``(prefix, key, value)`` triples. ``limit`` applies to each prefix,
        and the order across prefixes is unspecified.
        """
        raise NotImplementedError

    @abstractmethod
    def set(self, key: K, value: V, ttl: timedelta | None = None) -> None:
        """
        Set a value in the store by its key, overwriting any data that
        already existed at that key.
        """
        raise NotImplementedError

    def set_many(self, items: Iterable[tuple[K, V]], ttl: timedelta | None = None) -> None:
        """
        Set multiple values in the store, overwriting any data that already
        existed at those keys.

        This operation is not guaranteed to be atomic and may result in only
        a subset of items being written if an error occurs. Retrying is safe.
        """
        raise NotImplementedError

    @abstractmethod
    def delete(self, key: K) -> None:
        """
        Delete the value at key (if it exists).
        """
        raise NotImplementedError

    def delete_many(self, keys: Sequence[K]) -> None:
        """
        Delete the values at the provided keys (if they exist.)

        This operation is not guaranteed to be atomic and may result in only
        a subset of keys being deleted if an error occurs.
        """
        # This implementation can/should be overridden by concrete subclasses
        # to improve performance using batched operations where possible.
        for key in keys:
            self.delete(key)

    @abstractmethod
    def bootstrap(self, automatic_expiry: bool = True) -> None:
        """
        Allocate the resources (create tables, etc.) required by the store to
        be usable.
        """
        raise NotImplementedError

    @abstractmethod
    def destroy(self) -> None:
        """
        Delete all data and release all resources (files, tables, etc.) used
        by the store.
        """
        raise NotImplementedError
