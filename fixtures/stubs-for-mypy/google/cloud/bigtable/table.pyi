from collections.abc import Iterable
from typing import Any

from google.rpc.status_pb2 import Status

from .row import PartialRowData, Row
from .row_data import Retry
from .row_set import RowSet

DEFAULT_RETRY: Retry

class _BigtableRetryableError(Exception): ...

class Table:
    def __init__(
        self,
        table_id: str,
        instance: Any,
        mutation_timeout: float | None = None,
        app_profile_id: str | None = None,
    ) -> None: ...
    def read_row(
        self, row_key: str, filter_: Any = None, retry: Any = None
    ) -> PartialRowData | None: ...
    def read_rows(
        self,
        start_key: str | None = None,
        end_key: str | None = None,
        limit: int | None = None,
        filter_: Any = None,
        end_inclusive: bool = False,
        row_set: RowSet | None = None,
        retry: Any = None,
    ) -> Iterable[PartialRowData]: ...
    def direct_row(self, key: str) -> Row: ...
    def mutate_rows(
        self, rows: Iterable[Row], retry: Any = None, timeout: float | None = None
    ) -> list[Status | None]: ...
    def exists(self) -> bool: ...
    def create(self, column_families: dict[str, Any] | None = None) -> None: ...
    def delete(self) -> None: ...
