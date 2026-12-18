from __future__ import annotations

import itertools
from collections.abc import Iterable, Iterator, Sequence
from datetime import timedelta

from django.db import connections, router
from django.db.models import QuerySet
from django.db.models.functions import Now

from sentry.utils.kvstore.abstract import KVStorage
from sentry.utils.kvstore.models import KVEntry

SET_BATCH_SIZE = 1000
CLEANUP_BATCH_SIZE = 10_000

_MAX_CODE_POINT = 0x10FFFF
_SURROGATES = range(0xD800, 0xE000)


def _prefix_upper_bound(prefix: str) -> str | None:
    """
    Returns the smallest string that sorts after every string starting with
    ``prefix`` in code point order, which is the byte order of UTF-8. Returns
    ``None`` if no such string exists, so the scan has no upper bound.
    """
    chars = list(prefix)
    while chars:
        code_point = ord(chars.pop()) + 1
        if code_point in _SURROGATES:
            code_point = _SURROGATES.stop
        if code_point <= _MAX_CODE_POINT:
            return "".join(chars) + chr(code_point)
    return None


class DjangoKVStorage(KVStorage[str, bytes]):
    """
    This class provides a key/value store backed by Postgres. All instances
    share the ``kvstore_entry`` table, and each one keeps its rows under its
    own ``namespace``, the counterpart of a Bigtable table name.

    Every row expires. Writes require a ``ttl`` or a ``default_ttl``, and
    reads skip expired rows whether or not ``delete_expired_entries`` has
    removed them yet. Expiry uses the database clock.
    """

    def __init__(self, namespace: str, default_ttl: timedelta | None = None) -> None:
        self.namespace = namespace
        self.default_ttl = default_ttl

    def _live_entries(self) -> QuerySet[KVEntry]:
        return KVEntry.objects.filter(namespace=self.namespace, expires_at__gt=Now())

    def get(self, key: str) -> bytes | None:
        value = self._live_entries().filter(key=key).values_list("value", flat=True).first()
        return bytes(value) if value is not None else None

    def get_many(self, keys: Sequence[str]) -> Iterator[tuple[str, bytes]]:
        if not keys:
            return
        entries = self._live_entries().filter(key__in=keys).values_list("key", "value")
        for key, value in entries:
            yield key, bytes(value)

    def scan(self, prefix: str, *, limit: int | None = None) -> Iterator[tuple[str, bytes]]:
        live = self._live_entries().filter(key__gte=prefix)
        upper = _prefix_upper_bound(prefix)
        if upper is not None:
            live = live.filter(key__lt=upper)
        entries = live.order_by("key").values_list("key", "value")
        if limit is not None:
            entries = entries[:limit]
        for key, value in entries:
            yield key, bytes(value)

    def scan_many(
        self, prefixes: Sequence[str], *, limit: int | None = None
    ) -> Iterator[tuple[str, str, bytes]]:
        if not prefixes:
            return

        uppers = [_prefix_upper_bound(prefix) for prefix in prefixes]
        if None in uppers:
            # The lateral query below needs an upper bound for an index range
            # scan. Only prefixes such as "" have none, and they scan the
            # whole namespace anyway.
            for prefix in prefixes:
                for key, value in self.scan(prefix, limit=limit):
                    yield prefix, key, value
            return

        query = f"""
            SELECT p.prefix, e.key, e.value
            FROM unnest(%s::text[], %s::text[]) AS p(prefix, upper)
            CROSS JOIN LATERAL (
                SELECT key, value FROM {KVEntry._meta.db_table}
                WHERE namespace = %s
                  AND key >= p.prefix COLLATE "C"
                  AND key < p.upper COLLATE "C"
                  AND expires_at > now()
                ORDER BY key
                LIMIT %s
            ) e
        """
        with connections[router.db_for_read(KVEntry)].cursor() as cursor:
            cursor.execute(query, [list(prefixes), uppers, self.namespace, limit])
            for prefix, key, value in cursor.fetchall():
                yield prefix, key, bytes(value)

    def set(self, key: str, value: bytes, ttl: timedelta | None = None) -> None:
        self.set_many([(key, value)], ttl)

    def set_many(self, items: Iterable[tuple[str, bytes]], ttl: timedelta | None = None) -> None:
        # ON CONFLICT cannot update the same row twice in one statement, so
        # keep only the last value of each key.
        deduped = dict(items)
        if not deduped:
            return

        ttl = ttl or self.default_ttl
        if not ttl:
            raise ValueError(f"Refusing to write to KV namespace {self.namespace!r} with no TTL")

        ttl_seconds = ttl.total_seconds()
        table = KVEntry._meta.db_table
        with connections[router.db_for_write(KVEntry)].cursor() as cursor:
            for batch in itertools.batched(deduped.items(), SET_BATCH_SIZE):
                values = ", ".join(["(%s, %s, %s, now() + make_interval(secs => %s))"] * len(batch))
                params = [
                    param
                    for key, value in batch
                    for param in (self.namespace, key, value, ttl_seconds)
                ]
                cursor.execute(
                    f"""
                    INSERT INTO {table} (namespace, key, value, expires_at)
                    VALUES {values}
                    ON CONFLICT (namespace, key)
                    DO UPDATE SET value = EXCLUDED.value, expires_at = EXCLUDED.expires_at
                    """,
                    params,
                )

    def delete(self, key: str) -> None:
        self.delete_many([key])

    def delete_many(self, keys: Sequence[str]) -> None:
        if keys:
            KVEntry.objects.filter(namespace=self.namespace, key__in=keys).delete()

    def bootstrap(self, automatic_expiry: bool = True) -> None:
        pass  # migrations create the table

    def destroy(self) -> None:
        KVEntry.objects.filter(namespace=self.namespace).delete()


def delete_expired_entries(batch_size: int = CLEANUP_BATCH_SIZE) -> int:
    """
    Delete expired rows of every namespace in batches. Returns the number of
    deleted rows.
    """
    table = KVEntry._meta.db_table
    deleted = 0
    with connections[router.db_for_write(KVEntry)].cursor() as cursor:
        while True:
            # The outer expires_at check makes Postgres recheck rows that a
            # concurrent set() refreshed after the subquery selected them, so
            # refreshed rows survive.
            cursor.execute(
                f"""
                DELETE FROM {table}
                WHERE id IN (SELECT id FROM {table} WHERE expires_at <= now() LIMIT %s)
                  AND expires_at <= now()
                """,
                [batch_size],
            )
            # A short batch does not mean we are done: the recheck above can
            # skip refreshed rows while more expired rows remain.
            if cursor.rowcount == 0:
                return deleted
            deleted += cursor.rowcount
