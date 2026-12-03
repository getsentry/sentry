import contextlib
import enum
import logging
import struct
from collections.abc import Generator, Iterator, Mapping, Sequence
from contextvars import ContextVar
from datetime import timedelta
from threading import Lock
from typing import Any, Protocol

import grpc
from django.utils import timezone
from google.api_core import exceptions, retry
from google.cloud import bigtable
from google.cloud.bigtable.row import PartialRowData, Row
from google.cloud.bigtable.row_data import DEFAULT_RETRY_READ_ROWS
from google.cloud.bigtable.row_set import RowSet
from google.cloud.bigtable.table import DEFAULT_RETRY as DEFAULT_RETRY_MUTATE_ROWS
from google.cloud.bigtable.table import Table, _BigtableRetryableError
from sentry_sdk import traces

from sentry.utils import metrics
from sentry.utils.codecs import Codec, ZlibCodec, ZstdCodec
from sentry.utils.kvstore.abstract import KVStorage

logger = logging.getLogger(__name__)

# Default timeout is 60 seconds, much too long for our ingestion pipeline
DEFAULT_GET_TIMEOUT = 5.0

# google-cloud-bigtable caps each mutation attempt at 5s (and rounds down to
# whole seconds), whatever larger timeout is passed.
_CLIENT_MAX_ATTEMPT_TIMEOUT = 5.0

# The client only retries errors raised when a MutateRows call starts. Errors
# raised while reading its response stream, such as an attempt running out of
# time, fail the operation on the first attempt. Retry those as well. Rows
# that already succeeded aren't sent again.
_RETRY_MUTATE_ROWS = DEFAULT_RETRY_MUTATE_ROWS.with_predicate(
    retry.if_exception_type(
        _BigtableRetryableError,
        exceptions.Aborted,
        exceptions.DeadlineExceeded,
        exceptions.ServiceUnavailable,
    )
)


class BigtableError(Exception):
    pass


class BigtableTransientError(BigtableError):
    """
    The operation timed out or Bigtable was unavailable, so a later retry
    may succeed.
    """


class _MutationStatus(Protocol):
    """The parts of ``google.rpc.status_pb2.Status`` we read; it has no type stubs."""

    code: int
    message: str


# ``StatusCode`` values are ``(code, name)`` pairs.
_TRANSIENT_STATUS_CODES = frozenset(
    code.value[0] for code in (grpc.StatusCode.DEADLINE_EXCEEDED, grpc.StatusCode.UNAVAILABLE)
)


def _mutation_error(status: _MutationStatus | None) -> BigtableError | None:
    """
    Returns the error for a row's mutation status, or ``None`` if it succeeded.
    A ``None`` status means the mutation ran out of time.
    """
    if status is None:
        return BigtableTransientError("Timed out mutating row")
    if status.code in _TRANSIENT_STATUS_CODES:
        return BigtableTransientError(status.code, status.message)
    if status.code != 0:
        return BigtableError(status.code, status.message)
    return None


_bigtable_operation_timeout: ContextVar[float | None] = ContextVar(
    "bigtable_operation_timeout", default=None
)


@contextlib.contextmanager
def cap_bigtable_operation_timeout(timeout_seconds: float) -> Generator[float]:
    """
    Only tightens, never loosens: an enclosing cap or an operation's own
    default that is shorter wins, so this can't give calls more time. Yields
    the effective cap.

    Caps how long each Bigtable operation (not the block as a whole) keeps
    retrying before raising ``BigtableError``. Applies to ``get``, ``get_many``,
    ``set``, ``delete`` and ``delete_many`` on every ``BigtableKVStorage``.

    A mutation attempt already running isn't cut short, so mutations can
    overrun the cap by up to one attempt (at most 5s; see ``_mutate_rows``).
    """
    if (outer := _bigtable_operation_timeout.get()) is not None:
        timeout_seconds = min(timeout_seconds, outer)
    token = _bigtable_operation_timeout.set(timeout_seconds)
    try:
        yield timeout_seconds
    finally:
        _bigtable_operation_timeout.reset(token)


class BigtableKVStorage(KVStorage[str, bytes]):
    column_family = "x"

    # The data column contains a bytearray up that may be up to ``max_size``
    # bytes. The value may be compressed or otherwise encoded based on the
    # value of the ``flags`` column.
    data_column = b"0"
    max_size = 1024 * 1024 * 10

    # The TTL column contains an integer that represents the original TTL
    # (default or row-level) a row was written with in seconds. (The original
    # write timestamp can be calculated by taking the cell timestamp and
    # subtracting this value.) If this column is not present, the row was
    # written without a TTL, and all other columns (data, and optionally flags)
    # will have a cell timestamp that corresponds to when the write occurred.
    ttl_column = b"t"
    ttl_struct = struct.Struct("<I")

    # The flags column contains a single byte that represents a bit set. The
    # structure of the bit set is defined in ``Flags``. If this column is not
    # present in the row returned by Bigtable, its value is assumed to be 0.
    flags_column = b"f"
    flags_struct = struct.Struct("B")

    class Flags(enum.IntFlag):
        # XXX: Compression flags are assumed to be mutually exclusive, the
        # behavior is explicitly undefined if both bits are set on a record.
        COMPRESSED_ZLIB = 1 << 0
        COMPRESSED_ZSTD = 1 << 1

    compression_strategies: Mapping[str, tuple[Flags, Codec[bytes, bytes]]] = {
        "zlib": (Flags.COMPRESSED_ZLIB, ZlibCodec()),
        "zstd": (Flags.COMPRESSED_ZSTD, ZstdCodec()),
    }

    def __init__(
        self,
        instance: str,
        table_name: str,
        project: str | None = None,
        client_options: Mapping[Any, Any] | None = None,
        default_ttl: timedelta | None = None,
        compression: str | None = None,
        app_profile: str | None = None,
    ) -> None:
        client_options = client_options if client_options is not None else {}
        if "admin" in client_options:
            raise ValueError('"admin" cannot be provided as a client option')

        if compression is not None and compression not in self.compression_strategies:
            raise ValueError(f'"compression" must be one of {self.compression_strategies.keys()!r}')

        self.project = project
        self.instance = instance
        self.table_name = table_name
        self.client_options = client_options
        self.default_ttl = default_ttl
        self.compression = compression
        self.app_profile = app_profile

        self.__table: Table
        self.__table_lock = Lock()

    def _get_table(self, admin: bool = False) -> Table:
        if admin is True:
            return (
                bigtable.Client(project=self.project, admin=True, **self.client_options)
                .instance(self.instance)
                .table(self.table_name, app_profile_id=self.app_profile)
            )

        try:
            # Fast check for an existing table
            return self.__table
        except AttributeError:
            # If missing, we acquire our lock to initialize a new one
            with self.__table_lock:
                # It's possible that the lock was blocked waiting on someone
                # else who already initialized, so we first check again to make
                # sure this isn't the case.
                try:
                    table = self.__table
                except AttributeError:
                    table = self.__table = (
                        bigtable.Client(project=self.project, **self.client_options)
                        .instance(self.instance)
                        .table(self.table_name, app_profile_id=self.app_profile)
                    )
            return table

    def get(self, key: str) -> bytes | None:
        with traces.start_span(name="bigtable.get", attributes={"sentry.op": "bigtable.get"}):
            # Modify retry based on https://cloud.google.com/python/docs/reference/storage/latest/retry_timeout#configuring-retries
            timeout = DEFAULT_GET_TIMEOUT
            if (context_timeout := _bigtable_operation_timeout.get()) is not None:
                timeout = min(timeout, context_timeout)
            modified_retry = DEFAULT_RETRY_READ_ROWS.with_timeout(timeout)
            row = self._get_table().read_row(key, retry=modified_retry)
        if row is None:
            return None

        return self.__decode_row(row)

    def get_many(self, keys: Sequence[str]) -> Iterator[tuple[str, bytes]]:
        if not keys:
            # This is probably unintentional, and the behavior isn't specified.
            logging.warning("get_many called with empty keys sequence")
            return

        rows = RowSet()
        for key in keys:
            rows.add_row_key(key)

        retry_read_rows = DEFAULT_RETRY_READ_ROWS
        if (context_timeout := _bigtable_operation_timeout.get()) is not None:
            retry_read_rows = retry_read_rows.with_timeout(context_timeout)

        for row in self._get_table().read_rows(row_set=rows, retry=retry_read_rows):
            value = self.__decode_row(row)

            # Even though Bigtable in't going to return empty rows, an empty
            # value may be returned by ``__decode_row`` if the row has
            # outlived its TTL, so we need to check its value here.
            if value is not None:
                yield row.row_key.decode("utf-8"), value

    def __decode_row(self, row: PartialRowData) -> bytes | None:
        columns = row.cells[self.column_family]

        try:
            cell = columns[self.data_column][0]
        except KeyError:
            logger.warning("Retrieved row (%r) which does not contain a data column!", row.row_key)
            return None

        # Check if a TTL column exists for this row. If there is, we can use
        # the `timestamp` property of the cells to see if we should return the
        # row or not.
        if self.ttl_column in columns:
            # NOTE: If you need the value, it can be unpacked with the struct.
            if cell.timestamp < timezone.now():
                return None

        value = cell.value

        if self.flags_column in columns:
            flags = self.Flags(self.flags_struct.unpack(columns[self.flags_column][0].value)[0])

            # Check if there is a compression flag set, if so decompress the value.
            # XXX: If no compression flags are matched, we unfortunately can't
            # tell the difference between data written with a compression
            # strategy that we're not aware of and data that was not compressed
            # at all, so we just return the data and hope for the best. It is
            # also possible that multiple compression flags match. We just stop
            # after the first one matches. Good luck!
            for compression_flag, strategy in self.compression_strategies.values():
                if compression_flag in flags:
                    value = strategy.decode(value)
                    break

        return value

    def set(self, key: str, value: bytes, ttl: timedelta | None = None) -> None:
        try:
            return self._set(key, value, ttl)
        except (exceptions.InternalServerError, exceptions.ServiceUnavailable) as e:
            metrics.incr("bigtable.set.retry", tags={"error": type(e).__name__})
            # Delete cached client before retry
            with self.__table_lock:
                del self.__table
            # Retry once on InternalServerError or ServiceUnavailable
            # 500 Received RST_STREAM with error code 2
            # SENTRY-S6D
            return self._set(key, value, ttl)

    def _set(self, key: str, value: bytes, ttl: timedelta | None = None) -> None:
        # XXX: There is a type mismatch here -- ``direct_row`` expects
        # ``bytes`` but we are providing it with ``str``.
        row = self._get_table().direct_row(key)

        # Call to delete is just a state mutation, and in this case is just
        # used to clear all columns so the entire row will be replaced.
        # Otherwise, if an existing row were mutated, and it took up more than
        # one column, it'd be possible to overwrite beginning columns and still
        # retain the end ones. This also ensures old data is collected during
        # garbage collection, as well ensuring that TTL mutation is respected,
        # particularly if the TTL is reduced (if the prior state was retained,
        # cell values would persist using the longest TTL, not the most
        # recently set TTL.)
        row.delete()

        # If we are setting a TTL on this row, we want to set the timestamp of
        # the cells into the future. This allows our GC policy to delete them
        # when the time comes. It also allows us to filter the rows on read if
        # we are past the timestamp to not return. We want to set a ttl column
        # to the ttl value in the future if we wanted to bump the timestamp and
        # rewrite a row with a new ttl.
        ttl = ttl or self.default_ttl
        if ttl is None:
            # XXX: If ``automatic_expiry`` is enabled and no TTL (default or
            # row-level TTL) is provided, this will default to the Bigtable
            # server timestamp and this row will be immediately evicted per the
            # garbage collection policy.
            ts = None
        else:
            ts = timezone.now() + ttl
            row.set_cell(
                self.column_family,
                self.ttl_column,
                self.ttl_struct.pack(int(ttl.total_seconds())),
                timestamp=ts,
            )

        # Track flags for metadata about this row. This only flag we're
        # tracking now is whether compression is on or not for the data column.
        flags = self.Flags(0)

        if self.compression:
            compression_flag, strategy = self.compression_strategies[self.compression]
            flags |= compression_flag
            value = strategy.encode(value)

            metrics.distribution(
                "storage.put.size",
                len(value),
                tags={"usecase": "nodestore", "compression": self.compression},
                unit="byte",
            )

        # Only need to write the column at all if any flags are enabled. And if
        # so, pack it into a single byte.
        if flags:
            row.set_cell(
                self.column_family,
                self.flags_column,
                self.flags_struct.pack(flags),
                timestamp=ts,
            )

        assert len(value) <= self.max_size

        row.set_cell(self.column_family, self.data_column, value, timestamp=ts)

        self._commit(row)

    def _mutate_rows(self, table: Table, rows: Sequence[Row]) -> list[_MutationStatus | None]:
        """
        Calls ``table.mutate_rows``, applying any contextual timeout. Rows
        whose mutations ran out of time have a ``None`` status.
        """
        context_timeout = _bigtable_operation_timeout.get()
        if context_timeout is None:
            return list(table.mutate_rows(rows))

        return list(
            table.mutate_rows(
                rows,
                retry=_RETRY_MUTATE_ROWS.with_timeout(context_timeout),
                # Per-attempt limit. Without it, each attempt may wait up to
                # the client default of 600s. At least 1s, since the client
                # would round anything less down to 0.
                timeout=max(1.0, min(context_timeout, _CLIENT_MAX_ATTEMPT_TIMEOUT)),
            )
        )

    def _commit(self, row: Row) -> None:
        # Equivalent to ``row.commit()``, which doesn't accept a timeout.
        [status] = self._mutate_rows(row.table, [row])
        row.clear()

        if (error := _mutation_error(status)) is not None:
            raise error

    def delete(self, key: str) -> None:
        # XXX: There is a type mismatch here -- ``direct_row`` expects
        # ``bytes`` but we are providing it with ``str``.
        row = self._get_table().direct_row(key)
        row.delete()

        self._commit(row)

    def delete_many(self, keys: Sequence[str]) -> None:
        table = self._get_table()

        rows = []
        for key in keys:
            # XXX: There is a type mismatch here -- ``direct_row`` expects
            # ``bytes`` but we are providing it with ``str``.
            row = table.direct_row(key)
            row.delete()
            rows.append(row)

        errors = []
        for status in self._mutate_rows(table, rows):
            if (error := _mutation_error(status)) is not None:
                errors.append(error)

        if errors:
            raise BigtableError(errors)

    def bootstrap(self, automatic_expiry: bool = True) -> None:
        table = self._get_table(admin=True)
        if table.exists():
            return

        # With automatic expiry, we set a GC rule to automatically delete rows
        # with an age of 0. This sounds odd, but when we write rows, we write
        # them with a future timestamp as long as a TTL is set during write. By
        # doing this, we are effectively writing rows into the future, and they
        # will be deleted due to TTL when their timestamp is passed.
        if automatic_expiry:
            # NOTE: Bigtable can't actually use 0 TTL, and
            # requires a minimum value of 1ms.
            # > InvalidArgument desc = Error in field 'Modifications list' : Error in element #0 : max_age must be at least one millisecond
            delta = timedelta(milliseconds=1)
            gc_rule = bigtable.column_family.MaxAgeGCRule(delta)
        else:
            gc_rule = None

        retry_504 = retry.Retry(retry.if_exception_type(exceptions.DeadlineExceeded))
        retry_504(table.create)(column_families={self.column_family: gc_rule})

    def destroy(self) -> None:
        table = self._get_table(admin=True)
        if not table.exists():
            return

        table.delete()
