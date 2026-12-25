import base64
import bisect
import functools
import logging
import math
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, Protocol, cast
from urllib.parse import quote

from django.core.exceptions import EmptyResultSet, ObjectDoesNotExist
from django.db import connections
from django.db.models import Model, QuerySet
from django.db.models.functions import Lower
from sentry_protos.snuba.v1.request_common_pb2 import PageToken

from sentry.utils.cursors import Cursor, CursorResult, CursorValue, build_cursor
from sentry.utils.pagination_factory import PaginatorLike

quote_name = connections["default"].ops.quote_name

logger = logging.getLogger()


MAX_LIMIT = 100
MAX_HITS_LIMIT = 1000
MAX_SNUBA_ELEMENTS = 10000


def count_hits(queryset: Any, max_hits: int) -> int:
    if not max_hits:
        return 0
    hits_query = queryset.values()[:max_hits].query
    # clear out any select fields (include select_related) and pull just the id
    hits_query.clear_select_clause()
    hits_query.add_fields(["id"])
    hits_query.clear_ordering(force=True, clear_default=True)
    try:
        h_sql, h_params = hits_query.sql_with_params()
    except EmptyResultSet:
        return 0
    cursor = connections[queryset.using_replica().db].cursor()
    # VULN-1571: Use string concatenation instead of % formatting to avoid Semgrep false positive.
    # The h_sql comes from Django's sql_with_params() which generates safe parameterized SQL,
    # and h_params contains the properly escaped parameters that are passed to cursor.execute().
    count_sql = "SELECT COUNT(*) FROM (" + h_sql + ") as t"
    cursor.execute(count_sql, h_params)
    return cursor.fetchone()[0]


class BadPaginationError(Exception):
    pass


class MissingPaginationError(Exception):
    error_message: str = """Response is not paginated correctly in {func_name}.
                    List API response should be paginated, as lack of pagination can break the product in the future due to eventual growth.
                    Learn more about pagination in https://develop.sentry.dev/api/concepts/#paginating-responses and reach out to #discuss-api if you have any questions."""

    def __init__(self, func_name: str) -> None:
        self.func_name = func_name
        super().__init__(self.error_message.format(func_name=func_name))


class _PaginatorQuery(Protocol):
    order_by: tuple[str, ...]
    extra: Mapping[str, tuple[str, list[object]]]


class _PaginatorQuerySet(Protocol):
    query: _PaginatorQuery
    model: type[Model]

    def order_by(self, *field_names: str) -> QuerySet[Model]: ...

    def extra(self, *, where: Sequence[str], params: Sequence[object]) -> QuerySet[Model]: ...


class BasePaginator:
    def __init__(
        self,
        queryset: QuerySet[Model],
        order_by: str | None = None,
        max_limit: int = MAX_LIMIT,
        on_results: Callable[[Sequence[Model]], Sequence[Model]] | None = None,
        post_query_filter: Callable[[Sequence[Model]], Sequence[Model]] | None = None,
    ) -> None:
        self.key: str | None
        self.desc: bool
        if order_by:
            if order_by.startswith("-"):
                self.key, self.desc = order_by[1:], True
            else:
                self.key, self.desc = order_by, False
        else:
            self.key = None
            self.desc = False
        self.queryset = queryset
        self.max_limit = max_limit
        self.on_results = on_results
        self.post_query_filter = post_query_filter

    def _is_asc(self, is_prev: bool) -> bool:
        return (self.desc and is_prev) or not (self.desc or is_prev)

    def build_queryset(self, value: object, is_prev: bool) -> QuerySet[Model]:
        source: _PaginatorQuerySet = cast(_PaginatorQuerySet, self.queryset)
        queryset: QuerySet[Model] = self.queryset

        # "asc" controls whether or not we need to change the ORDER BY to
        # ascending.  If we're sorting by DESC but we're using a previous
        # page cursor, we'll change the ordering to ASC and reverse the
        # list below (this is so we know how to get the before/after row).
        # If we're sorting ASC _AND_ we're not using a previous page cursor,
        # then we'll need to resume using ASC.
        asc = self._is_asc(is_prev)

        # We need to reverse the ORDER BY if we're using a cursor for a
        # previous page so we know exactly where we ended last page.  The
        # results will get reversed back to the requested order below.
        if self.key:
            if self.key in source.query.order_by:
                if not asc:
                    new_order_by = list(source.query.order_by)
                    index = new_order_by.index(self.key)
                    new_order_by[index] = f"-{new_order_by[index]}"
                    source.query.order_by = tuple(new_order_by)
            elif ("-%s" % self.key) in source.query.order_by:
                if asc:
                    new_order_by = list(source.query.order_by)
                    index = new_order_by.index(f"-{self.key}")
                    new_order_by[index] = new_order_by[index][1:]
                    source.query.order_by = tuple(new_order_by)
            else:
                if asc:
                    queryset = queryset.order_by(self.key)
                else:
                    queryset = queryset.order_by("-%s" % self.key)

        if value:
            assert self.key
            source = cast(_PaginatorQuerySet, queryset)
            if self.key in source.query.extra:
                col_query, col_params = source.query.extra[self.key]
                col_params = col_params[:]
            else:
                col_query, col_params = quote_name(self.key), []
            col_params.append(value)

            col = col_query if "." in col_query else f"{queryset.model._meta.db_table}.{col_query}"
            operator = ">=" if asc else "<="
            queryset = source.extra(
                where=[f"{col} {operator} %s"],
                params=col_params,
            )

        return queryset

    def fetch_results(self, queryset: QuerySet[Model], offset: int, stop: int) -> list[Model]:
        return list(queryset[offset:stop])

    def get_item_key(self, item: Any, for_prev: bool = False) -> CursorValue:
        raise NotImplementedError

    def value_from_cursor(self, cursor: Cursor) -> CursorValue:
        raise NotImplementedError

    def get_result(
        self,
        limit: int = 100,
        cursor: Cursor | None = None,
        count_hits: bool = False,
        known_hits: int | None = None,
        max_hits: int | None = None,
    ) -> CursorResult[Model]:
        # cursors are:
        #   (identifier(integer), row offset, is_prev)
        if cursor is None:
            cursor = Cursor(0, 0, 0)

        if cursor.offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        limit = min(limit, self.max_limit)

        if cursor.value:
            cursor_value = self.value_from_cursor(cursor)
        else:
            cursor_value = 0

        queryset: QuerySet[Model] = self.build_queryset(cursor_value, cursor.is_prev)

        # TODO(dcramer): this does not yet work correctly for ``is_prev`` when
        # the key is not unique

        # max_hits can be limited to speed up the query
        if max_hits is None:
            max_hits = MAX_HITS_LIMIT
        if count_hits:
            hits = self.count_hits(max_hits)
        elif known_hits is not None:
            hits = known_hits
        else:
            hits = None

        offset = cursor.offset
        # The extra amount is needed so we can decide in the ResultCursor if there is
        # more on the next page.
        extra = 1
        # this effectively gets us the before row, and the current (after) row
        # every time. Do not offset if the provided cursor value was empty since
        # there is nothing to traverse past.
        # We need to actually fetch the before row so that we can compare it to the
        # cursor value. This allows us to handle an edge case where the first row
        # for a given cursor is the same row that generated the cursor on the
        # previous page, but we want to display since it has had its its sort value
        # updated.
        if cursor.is_prev and cursor.value:
            extra += 1

        stop = offset + limit + extra
        results = self.fetch_results(queryset, offset, stop)

        if cursor.is_prev and cursor.value:
            # If the first result is equal to the cursor_value then it's safe to filter
            # it out, since the value hasn't been updated
            if results and self.get_item_key(results[0], for_prev=True) == cursor.value:
                results = results[1:]
            # Otherwise we may have fetched an extra row, just drop it off the end if so.
            elif len(results) == offset + limit + extra:
                results = results[:-1]

        if cursor.is_prev:
            results.reverse()

        result: CursorResult[Model] = build_cursor(
            results=results,
            limit=limit,
            hits=hits,
            max_hits=max_hits if count_hits else None,
            cursor=cursor,
            is_desc=self.desc,
            key=self.get_item_key,  # type: ignore[arg-type] # mypy loses default-param info on bound methods
            on_results=self.on_results,
        )

        # Note that this filter is just to remove unwanted rows from the result set.
        # This will reduce the number of rows returned rather than fill a full page,
        # and could result in an empty page being returned
        if self.post_query_filter:
            result.results = self.post_query_filter(result.results)

        return result

    def count_hits(self, max_hits: int) -> int:
        return count_hits(self.queryset, max_hits)


class Paginator(BasePaginator):
    def get_item_key(self, item: Any, for_prev: bool = False) -> int:
        value = getattr(item, cast(str, self.key))
        return int(math.floor(value) if self._is_asc(for_prev) else math.ceil(value))

    def value_from_cursor(self, cursor: Cursor) -> CursorValue:
        return cursor.value


class DateTimePaginator(BasePaginator):
    multiplier = 1000

    def get_item_key(self, item: Any, for_prev: bool = False) -> int:
        value = getattr(item, cast(str, self.key))
        value = float(value.strftime("%s.%f")) * self.multiplier
        return int(math.floor(value) if self._is_asc(for_prev) else math.ceil(value))

    def value_from_cursor(self, cursor: Cursor) -> datetime:  # type: ignore[override]
        return datetime.fromtimestamp(float(cursor.value) / self.multiplier).replace(
            tzinfo=timezone.utc
        )


# TODO(dcramer): previous cursors are too complex at the moment for many things
# and are only useful for polling situations. The OffsetPaginator ignores them
# entirely and uses standard paging
class OffsetPaginator(PaginatorLike):
    def __init__(
        self,
        queryset: QuerySet[Model],
        order_by: str | Sequence[str] | None = None,
        max_limit: int = MAX_LIMIT,
        max_offset: int | None = None,
        on_results: Callable[[Sequence[Model]], Sequence[Model]] | None = None,
    ) -> None:
        self.key: Collection[str] | None = (
            order_by
            if order_by is None or isinstance(order_by, (list, tuple, set))
            else (order_by,)
        )
        self.queryset = queryset
        self.max_limit = max_limit
        self.max_offset = max_offset
        self.on_results = on_results

    def _validate_cursor(self, cursor: Cursor) -> None:
        if not isinstance(cursor.value, int):
            raise BadPaginationError("Pagination limit must be an integer")
        if cursor.value < 0:
            raise BadPaginationError("Pagination limit cannot be negative")
        if cursor.value > self.max_limit:
            raise BadPaginationError("Pagination limit too large")
        if cursor.offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

    def get_result(
        self,
        limit: int = 100,
        cursor: Any = None,
        count_hits: bool = False,
        known_hits: int | None = None,
        max_hits: int | None = None,
    ) -> CursorResult[Any]:
        # offset is page #
        # value is page limit
        if cursor is None:
            cursor = Cursor(0, 0, 0)

        limit = min(limit, self.max_limit)
        self._validate_cursor(cursor)

        queryset = self.queryset
        if self.key:
            queryset = queryset.order_by(*self.key)

        page = cursor.offset
        offset = cursor.offset * cursor.value
        stop = offset + (cursor.value or limit) + 1

        if self.max_offset is not None and offset >= self.max_offset:
            raise BadPaginationError("Pagination offset too large")
        if offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        results = list(queryset[offset:stop])
        if cursor.value != limit:
            results = results[-(limit + 1) :]

        next_cursor = Cursor(limit, page + 1, False, len(results) > limit)
        prev_cursor = Cursor(limit, page - 1, True, page > 0)

        page_results: Sequence[Model] = list(results[:limit])
        if self.on_results:
            page_results = self.on_results(page_results)

        if known_hits is not None:
            hits = known_hits
        elif count_hits:
            if max_hits is None:
                max_hits = MAX_HITS_LIMIT
            hits = self.count_hits(max_hits)
        else:
            hits = None

        return CursorResult(
            results=page_results,
            next=next_cursor,
            prev=prev_cursor,
            hits=hits,
            max_hits=max_hits if count_hits else None,
        )

    def count_hits(self, max_hits: int) -> int:
        return count_hits(self.queryset, max_hits)


class MergingOffsetPaginator(OffsetPaginator):
    """This paginator uses a function to first look up items from an
    independently paginated resource to only then fall back to a query set.
    This is for instance useful if you want to query snuba for the primary
    sort order and then look up data in postgres.
    """

    def __init__(
        self,
        queryset: QuerySet[Model],
        data_load_func: Callable[..., Sequence[object]],
        apply_to_queryset: Callable[[QuerySet[Model], Sequence[object]], QuerySet[Model]],
        key_from_model: Callable[[Model], object] | None = None,
        key_from_data: Callable[[object], object] | None = None,
        max_limit: int = MAX_LIMIT,
        on_results: Callable[[Sequence[Model]], Sequence[Model]] | None = None,
        data_count_func: Callable[[], int] | None = None,
        queryset_load_func: Callable[[QuerySet[Model], int, int, int], Sequence[Model]]
        | None = None,
        max_offset: int | None = None,
    ) -> None:
        super().__init__(
            queryset, max_limit=max_limit, max_offset=max_offset, on_results=on_results
        )
        self.data_load_func = data_load_func
        self.apply_to_queryset = apply_to_queryset
        self.key_from_model = key_from_model or (lambda x: getattr(x, "id"))
        self.key_from_data = key_from_data or (lambda x: x)
        self.data_count_func = data_count_func
        self.queryset_load_func = queryset_load_func

    def get_result(self, limit: int = 100, cursor: Any = None) -> CursorResult[Any]:  # type: ignore[override]
        if cursor is None:
            cursor = Cursor(0, 0, 0)

        limit = min(limit, self.max_limit)
        self._validate_cursor(cursor)

        page = cursor.offset
        offset = cursor.offset * cursor.value
        limit = cursor.value or limit

        if self.max_offset is not None and offset >= self.max_offset:
            raise BadPaginationError("Pagination offset too large")
        if offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        primary_results = self.data_load_func(offset=offset, limit=self.max_limit + 1)

        queryset = self.apply_to_queryset(self.queryset, primary_results)

        mapping = {self.key_from_model(model): model for model in queryset}

        results = []
        for row in primary_results:
            model = mapping.get(self.key_from_data(row))
            if model is not None:
                results.append(model)

        if self.queryset_load_func and self.data_count_func and len(results) < limit:
            # If we hit the end of the results from the data load func, check whether there are
            # any additional results in the queryset_load_func, if one is provided.
            extra_limit = limit - len(results) + 1
            total_data_count = self.data_count_func()
            total_offset = offset + len(results)
            qs_offset = max(0, total_offset - total_data_count)
            qs_results = self.queryset_load_func(
                self.queryset, total_offset, qs_offset, extra_limit
            )
            results.extend(qs_results)
            has_more = len(qs_results) == extra_limit
        else:
            has_more = len(primary_results) > limit

        results = results[:limit]
        next_cursor = Cursor(limit, page + 1, False, has_more)
        prev_cursor = Cursor(limit, page - 1, True, page > 0)

        returned_results: Sequence[Model] = results
        if self.on_results:
            returned_results = self.on_results(returned_results)
        return CursorResult(results=returned_results, next=next_cursor, prev=prev_cursor)


def reverse_bisect_left(a: Sequence[Any], x: Any, lo: int = 0, hi: int | None = None) -> int:
    """\
    Similar to ``bisect.bisect_left``, but expects the data in the array ``a``
    to be provided in descending order, rather than the ascending order assumed
    by ``bisect_left``.

    The returned index ``i`` partitions the array ``a`` into two halves so that:

    - left side: ``all(val > x for val in a[lo:i])``
    - right side: ``all(val <= x for val in a[i:hi])``
    """
    if lo < 0:
        raise ValueError("lo must be non-negative")

    if hi is None or hi > len(a):
        hi = len(a)

    while lo < hi:
        mid = (lo + hi) // 2
        if a[mid] > x:
            lo = mid + 1
        else:
            hi = mid

    return lo


class SequencePaginator[T]:
    def __init__(
        self,
        data: Iterable[tuple[int, T]],
        reverse: bool = False,
        max_limit: int = MAX_LIMIT,
        on_results: Callable[[list[T]], list[T]] | None = None,
    ) -> None:
        data = sorted(data, reverse=reverse)
        self.scores = [score for score, _ in data]
        self.values = [value for _, value in data]
        self.reverse = reverse
        self.search = functools.partial(
            reverse_bisect_left if reverse else bisect.bisect_left, self.scores
        )
        self.max_limit = max_limit
        self.on_results = on_results

    def get_result(
        self,
        limit: int,
        cursor: Cursor | None = None,
        count_hits: bool = False,
        known_hits: int | None = None,
        max_hits: int | None = None,
    ) -> CursorResult[T]:
        limit = min(limit, self.max_limit)

        if cursor is None:
            cursor = Cursor(0, 0, False)

        if cursor.offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        if cursor.value == 0:
            position = len(self.scores) if cursor.is_prev else 0
        else:
            position = self.search(cursor.value)

        position = position + cursor.offset

        if cursor.is_prev:
            # TODO: It might make sense to ensure that this hi value is at
            # least the length of the page + 1 if we want to ensure we return a
            # full page of results when paginating backwards while data is
            # being mutated.
            hi = min(position, len(self.scores))
            lo = max(hi - limit, 0)
        else:
            lo = max(position, 0)
            hi = min(lo + limit, len(self.scores))

        if self.scores:
            prev_score = self.scores[min(lo, len(self.scores) - 1)]
            prev_cursor = Cursor(
                prev_score,
                lo - self.search(prev_score, hi=lo),
                is_prev=True,
                has_results=lo > 0,
            )

            next_score = self.scores[min(hi, len(self.scores) - 1)]
            next_cursor = Cursor(
                next_score,
                hi - self.search(next_score, hi=hi),
                is_prev=False,
                has_results=hi < len(self.scores),
            )
        else:
            prev_cursor = Cursor(cursor.value, cursor.offset, True, False)
            next_cursor = Cursor(cursor.value, cursor.offset, False, False)

        results = self.values[lo:hi]
        if self.on_results:
            results = self.on_results(results)

        # max_hits can be limited to speed up the query
        if max_hits is None:
            max_hits = MAX_HITS_LIMIT
        if known_hits is not None:
            hits = min(known_hits, max_hits)
        elif count_hits:
            hits = min(len(self.scores), max_hits)
        else:
            hits = None

        return CursorResult(
            results,
            prev=prev_cursor,
            next=next_cursor,
            hits=hits,
            max_hits=max_hits if hits is not None else None,
        )


class GenericOffsetPaginator:
    """
    A paginator for getting pages of results for a query using the OFFSET/LIMIT
    mechanism.

    This class makes the assumption that the query provides a static,
    totally-ordered view on the data, so that the next page of data can be
    retrieved by incrementing OFFSET to the next multiple of LIMIT with no
    overlaps or gaps from the previous page.

    It is potentially less performant than a ranged query solution that might
    not to have to look at as many rows.

    Can either take data as a list or dictionary with data as value in order to
    return full object if necessary. (if isinstance statement)
    """

    def __init__(
        self,
        data_fn: Callable[..., Any],
    ) -> None:
        self.data_fn = data_fn

    def get_result(self, limit: int, cursor: Cursor | None = None) -> CursorResult[object]:
        assert limit > 0
        offset = cursor.offset if cursor is not None else 0
        if offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        # Request 1 more than limit so we can tell if there is another page
        data = self.data_fn(offset=offset, limit=limit + 1)

        if isinstance(data, list):
            has_more = len(data) == limit + 1
            if has_more:
                data.pop()
        elif isinstance(data.get("data"), list):
            has_more = len(data["data"]) == limit + 1
            if has_more:
                data["data"].pop()
        else:
            raise NotImplementedError

        # Since we are not issuing ranged queries, our cursors always have
        # `value=0` (ie. all rows have the same value), and so offset naturally
        # becomes the absolute row offset from the beginning of the entire
        # dataset, which is the same meaning as SQLs `OFFSET`.
        return CursorResult(
            cast(Sequence[object], data),
            prev=Cursor(0, max(0, offset - limit), True, offset > 0),
            next=Cursor(0, max(0, offset + limit), False, has_more),
        )
        # TODO: use Cursor.value as the `end` argument to data_fn() so that
        # subsequent pages returned using these cursors are using the same end
        # date for queries, this should stop drift from new incoming events.


class CombinedQuerysetIntermediary:
    is_empty: bool = False
    instance_type: type
    order_by_type: type

    def __init__(self, queryset: QuerySet[Any], order_by: list[str]) -> None:
        assert isinstance(order_by, list), "order_by must be a list of keys/field names"
        self.queryset = queryset
        self.order_by = order_by
        try:
            instance = queryset[:1].get()
            self.instance_type = type(instance)
            for key in self.order_by:
                self._assert_has_field(instance, key)
            self.order_by_type = type(getattr(instance, self.order_by[0]))
        except ObjectDoesNotExist:
            self.is_empty = True

    def _assert_has_field(self, instance: object, field: str) -> None:
        assert hasattr(instance, field), (
            f"Model of type {self.instance_type} does not have field {field}"
        )


class CombinedQuerysetPaginator:
    """This paginator can be used to paginate between multiple querysets.
    It needs to be passed a list of CombinedQuerysetIntermediary. Each CombinedQuerysetIntermediary must be populated with a queryset and an order_by key
        i.e. intermediaries = [
                CombinedQuerysetIntermediary(AlertRule.objects.all(), "name")
                CombinedQuerysetIntermediary(Rule.objects.all(), "label")
            ]
    and an optional parameter `desc` to determine whether the sort is ascending or descending. Default is False.

    There is an issue with sorting between multiple models using a mixture of
    date fields and non-date fields. This is because the cursor value is converted differently for dates vs non-dates.
    It assumes if _any_ field is a date key, all of them are.

    There is an assertion in the constructor to help prevent this from manifesting.
    """

    multiplier: int = 1000000  # Use microseconds for date keys.
    using_dates: bool = False

    def __init__(
        self,
        intermediaries: list[CombinedQuerysetIntermediary],
        desc: bool = False,
        on_results: Callable[[list[Any]], list[Any]] | None = None,
        case_insensitive: bool = False,
    ) -> None:
        self.desc = desc
        self.intermediaries = intermediaries
        self.on_results = on_results
        self.case_insensitive = case_insensitive
        self.model_key_map: dict[type, list[str]] = {}
        for intermediary in list(self.intermediaries):
            if intermediary.is_empty:
                self.intermediaries.remove(intermediary)
            else:
                self.model_key_map[intermediary.instance_type] = intermediary.order_by

        # This is an assertion to make sure date field sorts are all or nothing.###
        # (i.e. all fields must be a date type, or none of them)
        using_other = False
        for intermediary in self.intermediaries:
            if intermediary.order_by_type is datetime:
                self.using_dates = True
            else:
                using_other = True

        if self.using_dates:
            assert not using_other, (
                "When sorting by a date, it must be the key used on all intermediaries"
            )

    def key_from_item(self, item: object) -> str:
        return self.model_key_map[type(item)][0]

    def _prep_value(self, item: object, key: str, for_prev: bool) -> object:
        """
        Formats values for use in the cursor
        """
        value = getattr(item, key)
        value_type = type(value)
        if isinstance(value, float):
            return math.floor(value) if self._is_asc(for_prev) else math.ceil(value)
        elif value_type is str and self.case_insensitive:
            return quote(value.lower())
        return value

    def get_item_key(self, item: object, for_prev: bool = False) -> object:
        if self.using_dates:
            return int(
                self.multiplier * float(getattr(item, self.key_from_item(item)).strftime("%s.%f"))
            )
        else:
            return self._prep_value(item, self.key_from_item(item), for_prev)

    def _is_asc(self, is_prev: bool) -> bool:
        return (self.desc and is_prev) or not (self.desc or is_prev)

    def _build_combined_querysets(self, is_prev: bool, max_rows: int | None = None) -> list[object]:
        asc = self._is_asc(is_prev)
        combined_querysets = list()
        for intermediary in self.intermediaries:
            key = intermediary.order_by[0]
            annotate = {}
            if self.case_insensitive:
                key = f"{key}_lower"
                annotate[key] = Lower(intermediary.order_by[0])

            queryset = intermediary.queryset.annotate(**annotate)
            for key in intermediary.order_by:
                if self.case_insensitive:
                    key = f"{key}_lower"
                if asc:
                    queryset = queryset.order_by(key)
                else:
                    queryset = queryset.order_by(f"-{key}")
            if max_rows is not None:
                queryset = queryset[:max_rows]
            combined_querysets += list(queryset)

        def _sort_combined_querysets(item: object) -> tuple[object, ...]:
            sort_keys: list[object] = []
            sort_keys.append(self.get_item_key(item))
            if len(self.model_key_map[type(item)]) > 1:
                # XXX: This doesn't do anything - it just uses a column name as the sort key. It should be pulling the
                # value of the other keys out instead.
                sort_keys.extend(iter(self.model_key_map[type(item)][1:]))
            sort_keys.append(type(item).__name__)
            return tuple(sort_keys)

        combined_querysets.sort(
            key=_sort_combined_querysets,
            reverse=asc if is_prev else not asc,
        )

        return combined_querysets

    def get_result(self, cursor: Cursor | None = None, limit: int = 100) -> CursorResult[Any]:
        # offset is page #
        # value is page limit
        if cursor is None:
            cursor = Cursor(0, 0, 0)

        limit = min(limit, MAX_LIMIT)

        page = int(cursor.offset)
        cursor_value = int(cursor.value)
        offset = page * cursor_value
        stop = offset + (int(cursor_value) or limit) + 1

        # is_prev reverses the SQL sort direction, so applying max_rows would
        # keep items from the wrong end of each queryset.
        max_rows = stop if not cursor.is_prev else None
        combined_querysets = self._build_combined_querysets(cursor.is_prev, max_rows=max_rows)

        if offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        results = list(combined_querysets[offset:stop])
        if cursor.value != limit:
            results = results[-(limit + 1) :]

        next_cursor = Cursor(limit, page + 1, False, len(results) > limit)
        prev_cursor = Cursor(limit, page - 1, True, page > 0)

        results = list(results[:limit])
        if self.on_results:
            results = self.on_results(results)

        return CursorResult(results=results, next=next_cursor, prev=prev_cursor)


class ChainPaginator[T]:
    """
    Chain multiple datasources together and paginate them as one source.
    The datasources should be provided in the order they should be used.

    The `sources` should be a list of sliceable collections. It is also
    assumed that sources have their data sorted already.
    """

    def __init__(
        self,
        sources: Sequence[Sequence[T]],
        max_limit: int = MAX_LIMIT,
        max_offset: int | None = None,
        on_results: Callable[[list[T]], list[T]] | None = None,
    ) -> None:
        self.sources = sources
        self.max_limit = max_limit
        self.max_offset = max_offset
        self.on_results = on_results

    def get_result(self, limit: int = 100, cursor: Cursor | None = None) -> CursorResult[T]:
        # offset is page #
        # value is page limit
        if cursor is None:
            cursor = Cursor(0, 0, 0)

        limit = min(limit, self.max_limit)

        page = cursor.offset
        offset = cursor.offset * cast(int, cursor.value)

        if self.max_offset is not None and offset >= self.max_offset:
            raise BadPaginationError("Pagination offset too large")
        if limit <= 0:
            raise BadPaginationError("Limit must be positive")
        if offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        results: list[T] = []
        # note: we shouldn't use itertools.islice(itertools.chain.from_iterable(self.sources))
        # because source may be a QuerySet which is much more efficient to slice directly
        for source in self.sources:
            # Get an additional item so we can check for a next page.
            remaining = limit - len(results) + 1
            results.extend(source[offset : offset + remaining])
            # don't do offset = max(0, offset - len(source)) because len(source) may be expensive
            if not results:
                offset -= len(source)
            else:
                offset = 0
            if len(results) > limit:
                assert len(results) == limit + 1
                break

        next_cursor = Cursor(limit, page + 1, False, len(results) > limit)
        prev_cursor = Cursor(limit, page - 1, True, page > 0)

        if next_cursor.has_results:
            results.pop()

        if self.on_results:
            results = self.on_results(results)

        return CursorResult(results=results, next=next_cursor, prev=prev_cursor)


class Callback(Protocol):
    def __call__(self, limit: int, offset: int) -> list[Any]: ...


class CallbackPaginator:
    def __init__(
        self,
        callback: Callback,
        on_results: Callable[[Sequence[Any]], Any] | None = None,
    ):
        self.offset = 0
        self.callback = callback
        self.on_results = on_results

    def get_result(self, limit: int, cursor: Cursor | None = None) -> CursorResult[Any]:
        if cursor is None:
            cursor = Cursor(0, 0, 0)

        # if the limit is equal to the max, we can only return 1 page
        fetch_limit = limit
        if fetch_limit < MAX_SNUBA_ELEMENTS:
            fetch_limit += 1  # +1 to limit so that we can tell if there are more results left after the current page

        # offset = "page" number * max number of items per page
        assert isinstance(cursor.value, (int, float))
        fetch_offset = int(cursor.offset * cursor.value)
        if self.offset < 0:
            raise BadPaginationError("Pagination offset cannot be negative")

        results = self.callback(limit=fetch_limit, offset=fetch_offset)

        next_cursor = Cursor(limit, cursor.offset + 1, False, len(results) > limit)
        prev_cursor = Cursor(limit, cursor.offset - 1, True, cursor.offset > 0)

        if next_cursor.has_results:
            results.pop()  # pop the last result bc we have more results than the limit by 1 on this page

        if self.on_results:
            results = self.on_results(results)

        return CursorResult(results=results, next=next_cursor, prev=prev_cursor)


class EAPPageTokenPaginator:
    def __init__(
        self,
        data_fn: Callable[[int, PageToken | None], Mapping[str, object]],
    ) -> None:
        self.data_fn = data_fn

    def get_result(self, limit: int, cursor: Cursor | None = None) -> CursorResult[object]:
        assert limit > 0

        page_token = self.page_token_from_cursor(cursor)

        data = cast("dict[str, object]", self.data_fn(limit, page_token))

        next_page_token = cast(PageToken, data.pop("page_token"))

        return CursorResult(
            results=cast("Sequence[object]", data),
            prev=Cursor("", 0, True, False),
            next=self.cursor_from_page_token(page_token=next_page_token),
        )

    def cursor_from_page_token(self, page_token: PageToken) -> Cursor:
        has_more = not page_token.HasField("end_pagination") or not page_token.end_pagination

        return Cursor(
            base64.b64encode(page_token.SerializeToString()).decode("utf-8"),
            is_prev=False,
            has_results=has_more,
        )

    def page_token_from_cursor(self, cursor: Cursor | None) -> PageToken | None:
        if cursor is None:
            return None

        assert isinstance(cursor.value, str)
        bytes = base64.b64decode(cursor.value.encode("utf-8"))

        page_token = PageToken()
        page_token.ParseFromString(bytes)

        return page_token
