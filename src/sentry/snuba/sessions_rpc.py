import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace
from datetime import datetime
from typing import Any

from sentry_protos.snuba.v1.endpoint_time_series_pb2 import TimeSeries
from sentry_protos.snuba.v1.request_common_pb2 import PageToken
from sentry_sdk import traces

from sentry.api import event_search
from sentry.api.helpers.timeseries_transformations import Transformation
from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.columns import ResolvedAttribute, ResolvedFunction
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.rpc_utils import and_trace_item_filters
from sentry.search.eap.sessions.config import (
    SessionsSearchResolver,
    sessions_config,
)
from sentry.search.eap.sessions.definitions import SESSIONS_DEFINITIONS
from sentry.search.eap.sessions.grouping import (
    plan_session_grouping,
    run_grouped_by_session,
    session_resolver,
)
from sentry.search.eap.sessions.state import (
    SESSION_STATE_DEFINITIONS,
    TRACE_ITEM_TYPE_USER_SESSION_STATE,
    combine_joined,
    joined_condition,
    mentions_classifier,
    use_last_state,
)
from sentry.search.eap.sessions.state import joined_columns as joined_columns_of
from sentry.search.eap.types import AdditionalQueries, EAPResponse, SearchResolverConfig
from sentry.search.events.types import SAMPLING_MODES, SnubaParams
from sentry.snuba import rpc_dataset_common

logger = logging.getLogger(__name__)

# Grouping by these is grouping rows, not sessions: such a query stays on the session's rows.
_ROW_LEVEL_INTERNAL_NAMES = frozenset({"sentry.session_id", "sentry.item_id", "sentry.timestamp"})
SESSIONS_COUNT = "count_unique(session.id)"
# EAP's most rows per table request.
MAX_TABLE_ROWS = 10_000
# Rates, whose value over a bucket with no sessions is undefined rather than 0.
_RATE_FUNCTION = re.compile(r"^[a-z_]*_rate\(")
# Row-level aggregates: they count updates, so they stay on the session's rows.
_ROW_LEVEL_FUNCTIONS = frozenset({"count", "count_if", "last", "first", "collect_unique"})


class Sessions(rpc_dataset_common.RPCBase):
    """The sessions v2 dataset: one EAP row per session update (item type 12) or, for a grouped
    read, one row per session in its last state (item type 16, see search/eap/sessions/state.py).
    """

    DEFINITIONS = SESSIONS_DEFINITIONS

    @classmethod
    def get_resolver(
        cls,
        params: SnubaParams,
        config: SearchResolverConfig,
    ) -> SearchResolver:
        # Only rows of individual sessions, never Relay's release health bucket rows; or with
        # `last_state`, the sessions' last state.
        config = sessions_config(config)
        return SessionsSearchResolver(
            params=params,
            config=config,
            definitions=SESSION_STATE_DEFINITIONS if config.last_state else cls.DEFINITIONS,
        )

    @classmethod
    def last_state_resolver(
        cls, params: SnubaParams, config: SearchResolverConfig
    ) -> SearchResolver:
        return cls.get_resolver(params, sessions_config(config, last_state=True))

    @classmethod
    def process_timeseries_list(
        cls, timeseries_list: list[TimeSeries], config: SearchResolverConfig
    ) -> rpc_dataset_common.ProcessedTimeseries:
        """A rate over a bucket with no sessions is no value, not 0%: EAP's formulas default
        an empty division to 0, which drew a quiet hour as a total outage."""
        result = super().process_timeseries_list(timeseries_list, config)
        rate_labels = [
            series.label
            for series in timeseries_list
            if _RATE_FUNCTION.match(series.label) is not None
        ]
        for label in rate_labels:
            for row, counts in zip(result.timeseries, result.sample_count):
                if not counts.get(label):
                    row[label] = None
        return result

    @classmethod
    def reads_last_state(
        cls,
        resolver: SearchResolver,
        selected_columns: Sequence[str],
        equations: Sequence[str] | None,
    ) -> bool:
        """Whether a table query is about sessions grouped by an attribute (each once, under its
        last value), and is answered from the last state."""
        if equations or not use_last_state():
            return False
        columns = [column.strip() for column in selected_columns]
        resolved, _ = resolver.resolve_columns(columns)
        attributes = [res for res in resolved if isinstance(res, ResolvedAttribute)]
        functions = [
            column for column, res in zip(columns, resolved) if isinstance(res, ResolvedFunction)
        ]
        if not attributes or not functions:
            return False
        if any(res.internal_name in _ROW_LEVEL_INTERNAL_NAMES for res in attributes):
            return False
        # Grouped by, or aggregating, an attribute only rows added to the session carry
        # (classifier verdicts, agent summaries): not on the last state. A verdict *condition*
        # in count_unique_if or a rate is answered by the join instead.
        if any(
            mentions_classifier(column) and joined_columns_of(column) is None for column in columns
        ):
            return False
        return not any(
            (match := event_search_function(column)) is not None and match in _ROW_LEVEL_FUNCTIONS
            for column in functions
        )

    @classmethod
    @traces.trace
    def run_table_query(
        cls,
        *,
        params: SnubaParams,
        query_string: str,
        selected_columns: list[str],
        orderby: list[str] | None,
        offset: int,
        limit: int,
        referrer: str,
        config: SearchResolverConfig,
        sampling_mode: SAMPLING_MODES | None = None,
        equations: list[str] | None = None,
        search_resolver: SearchResolver | None = None,
        page_token: PageToken | None = None,
        additional_queries: AdditionalQueries | None = None,
        max_string_length: int | None = None,
    ) -> EAPResponse:
        resolver = search_resolver or cls.get_resolver(params, config)
        if (
            search_resolver is None
            and cls.reads_last_state(resolver, selected_columns, equations)
            and not _mixes_verdicts_and_having(query_string)
        ):
            # Grouped by an attribute: each session once, under its last value of it. One
            # query on the sessions' last state, with no cap on sessions.
            return cls.run_last_state_table_query(
                params=params,
                query_string=query_string,
                selected_columns=selected_columns,
                orderby=orderby,
                offset=offset,
                limit=limit,
                referrer=referrer,
                config=config,
                sampling_mode=sampling_mode,
                page_token=page_token,
                additional_queries=additional_queries,
                max_string_length=max_string_length,
            )

        # The fallback (option `sessions-v2.query.two-step-fallback`): group the session's rows
        # in two steps, capped at grouping.MAX_SESSIONS.
        plan = plan_session_grouping(resolver, query_string, selected_columns, equations)
        if plan is not None:
            first_step = session_resolver(resolver)
            flex_time = sampling_mode == "HIGHEST_ACCURACY_FLEX_TIME"

            def run_page(columns: list[str], page_offset: int, page_limit: int) -> EAPResponse:
                return cls._run_table_query(
                    rpc_dataset_common.TableQuery(
                        query_string=query_string,
                        selected_columns=columns,
                        orderby=["session.id"],
                        offset=page_offset,
                        limit=page_limit,
                        referrer=referrer,
                        # last() can't be extrapolated, so read every row rather than a tier.
                        sampling_mode="HIGHEST_ACCURACY",
                        resolver=first_step,
                        additional_queries=additional_queries,
                    ),
                    debug=params.debug,
                )

            response = run_grouped_by_session(
                plan, run_page, orderby, 0 if flex_time else offset, limit
            )
            if flex_time:
                # Every group is in this one page.
                response["page_token"] = PageToken(end_pagination=True)
            return response

        return cls._run_table_query(
            rpc_dataset_common.TableQuery(
                query_string=query_string,
                selected_columns=selected_columns,
                orderby=orderby,
                equations=equations,
                offset=offset,
                limit=limit,
                referrer=referrer,
                sampling_mode=sampling_mode,
                resolver=resolver,
                page_token=page_token,
                additional_queries=additional_queries,
                max_string_length=max_string_length,
            ),
            debug=params.debug,
        )

    @classmethod
    @traces.trace
    def run_last_state_table_query(
        cls,
        *,
        params: SnubaParams,
        query_string: str,
        selected_columns: list[str],
        orderby: list[str] | None,
        offset: int,
        limit: int,
        referrer: str,
        config: SearchResolverConfig,
        sampling_mode: SAMPLING_MODES | None = None,
        page_token: PageToken | None = None,
        additional_queries: AdditionalQueries | None = None,
        max_string_length: int | None = None,
        joined_query: str = "",
        state_query: str = "",
    ) -> EAPResponse:
        """A table query on the sessions' last state: every session once, no cap.

        A term on a classifier's verdict (in the query or in a column's condition) is on the
        session's verdict rows, never its last state: it is answered by joining the sessions
        with such a row (`joined_query`, or each column's own query). `state_query` is always
        answered on the last state (e.g. `session.last_seen`, which the rows don't have)."""
        query, joined = _split_query(query_string, joined_query)
        query = _and(state_query, query)
        resolver = cls.last_state_resolver(params, config)
        derived = {
            column: parts
            for column in selected_columns
            if (parts := joined_columns_of(column)) is not None
        }
        plain = [column for column in selected_columns if column not in derived]
        group_by = [
            column
            for column in plain
            if isinstance(resolver.resolve_column(column)[0], ResolvedAttribute)
        ]
        counted = list(dict.fromkeys(part for parts in derived.values() for part in parts))
        joined_counts = [part for part in counted if joined_condition(part) is not None]
        # The plain columns, plus every session's count: each group's row exists even when a
        # joined count is the only aggregate asked for, and a marker's rate is out of it.
        base_columns = list(
            dict.fromkeys(
                [*plain, *(part for part in counted if part not in joined_counts), SESSIONS_COUNT]
                if derived
                else plain
            )
        )
        response = cls._run_last_state(
            params,
            config,
            query,
            joined,
            base_columns,
            orderby if not derived else None,
            0 if derived else offset,
            # With joined columns the page is cut after merging them, so every group is read.
            MAX_TABLE_ROWS if derived else limit,
            referrer,
            sampling_mode,
            page_token,
            additional_queries,
            max_string_length,
        )
        if not derived:
            return response

        rows = response.get("data", [])
        for part in joined_counts:
            condition, counted_attribute = joined_condition(part)  # type: ignore[misc]
            count_column = f"count_unique({counted_attribute})"
            counts = cls._run_last_state(
                params,
                config,
                query,
                _and(joined, condition),
                [*group_by, count_column],
                None,
                0,
                MAX_TABLE_ROWS,
                referrer,
                sampling_mode,
                None,
                additional_queries,
                max_string_length,
            )
            by_group = {
                tuple(row.get(key) for key in group_by): row.get(count_column)
                for row in counts.get("data", [])
            }
            for row in rows:
                row[part] = by_group.get(tuple(row.get(key) for key in group_by)) or 0
        fields = response["meta"]["fields"]
        for column, parts in derived.items():
            for row in rows:
                row[column] = combine_joined(column, parts, row)
            fields[column] = "integer" if joined_condition(column) is not None else "percentage"
        _sort_rows(rows, orderby)
        response["data"] = [
            {key: row.get(key) for key in selected_columns} for row in rows[offset : offset + limit]
        ]
        response["meta"]["fields"] = {
            key: value for key, value in fields.items() if key in selected_columns
        }
        response["confidence"] = [{} for _ in response["data"]]
        return response

    @classmethod
    def _run_last_state(
        cls,
        params: SnubaParams,
        config: SearchResolverConfig,
        query: str,
        joined: str,
        columns: list[str],
        orderby: list[str] | None,
        offset: int,
        limit: int,
        referrer: str,
        sampling_mode: SAMPLING_MODES | None,
        page_token: PageToken | None,
        additional_queries: AdditionalQueries | None,
        max_string_length: int | None,
    ) -> EAPResponse:
        return cls._run_table_query(
            rpc_dataset_common.TableQuery(
                query_string=query,
                selected_columns=columns,
                orderby=orderby,
                offset=offset,
                limit=limit,
                referrer=referrer,
                # One row per session: read every one, never a sampled tier.
                sampling_mode="HIGHEST_ACCURACY"
                if sampling_mode != "HIGHEST_ACCURACY_FLEX_TIME"
                else sampling_mode,
                resolver=cls.last_state_resolver(params, config),
                page_token=page_token,
                additional_queries=_with_session_join(additional_queries, joined),
                max_string_length=max_string_length,
            ),
            debug=params.debug,
        )

    @classmethod
    def get_cross_trace_queries(
        cls,
        additional_queries: AdditionalQueries | None,
        config: SearchResolverConfig,
        query_params: SnubaParams,
    ) -> list[Any]:
        """The cross-item filters, each with the key Snuba joins it on (`join_key`), never left
        to Snuba's default for a session item type:

        - another item type's filters (an error event, a log, a span) keep the sessions of
          *users* with a matching item: a session's trace id is its own id, so a trace join
          never reaches the user's errors;
        - `session`: the session's own rows (verdict terms), joined on the session;
        - `users`: the session rows of users whose own session rows match, joined on the
          user, each with an optional `having` on those rows per user (`sessions:>5` is
          `count_unique(session.id):>5`): Snuba's `aggregation_filter`, so no list of users
          leaves ClickHouse."""
        from sentry_protos.snuba.v1.request_common_pb2 import TraceItemFilterWithType

        filters = super().get_cross_trace_queries(additional_queries, config, query_params)
        for trace_filter in filters:
            trace_filter.join_key = TraceItemFilterWithType.JOIN_KEY_USER
        if not isinstance(additional_queries, SessionAdditionalQueries):
            return filters
        rows = cls.get_resolver(query_params, sessions_config(config, last_state=False))
        for query in additional_queries.session or []:
            where, _, _ = rows.resolve_query(query)
            if where is not None:
                filters.append(
                    TraceItemFilterWithType(
                        item_type=SESSIONS_DEFINITIONS.trace_item_type,
                        filter=where,
                        join_key=TraceItemFilterWithType.JOIN_KEY_SESSION,
                    )
                )
        for user_join in additional_queries.users or []:
            filters.append(user_join_filter(user_join, config, query_params))
        return filters

    @classmethod
    def run_top_events_table_query(
        cls,
        *,
        params: SnubaParams,
        query_string: str,
        y_axes: list[str],
        raw_groupby: list[str],
        orderby: list[str] | None,
        limit: int,
        referrer: str,
        config: SearchResolverConfig,
        sampling_mode: SAMPLING_MODES | None,
        equations: list[str] | None = None,
        additional_queries: AdditionalQueries | None = None,
    ) -> EAPResponse:
        """The top groups of sessions, each session counted once under its last value."""
        cls.validate_granularity(params)
        table_params = params.copy()
        table_params.granularity_secs = None
        if equations or not use_last_state() or _mixes_verdicts_and_having(query_string):
            return super().run_top_events_table_query(
                params=params,
                query_string=query_string,
                y_axes=y_axes,
                raw_groupby=raw_groupby,
                orderby=orderby,
                limit=limit,
                referrer=referrer,
                config=config,
                sampling_mode=sampling_mode,
                equations=equations,
                additional_queries=additional_queries,
            )
        # The groups are ranked by `orderby`, so its aggregates are read too (the sessions
        # chart plots a rate and ranks by sessions).
        sort_columns = [order.lstrip("-") for order in orderby or [] if order.lstrip("-")]
        return cls.run_last_state_table_query(
            params=table_params,
            query_string=query_string,
            selected_columns=list(dict.fromkeys([*raw_groupby, *y_axes, *sort_columns])),
            orderby=orderby,
            offset=0,
            limit=limit,
            referrer=f"{referrer}{rpc_dataset_common.TOP_EVENTS_REFERRER_SUFFIX}",
            config=config,
            sampling_mode=sampling_mode,
            additional_queries=additional_queries,
        )

    @classmethod
    @traces.trace
    def run_top_events_timeseries_query(
        cls,
        *,
        params: SnubaParams,
        query_string: str,
        y_axes: list[str],
        raw_groupby: list[str],
        orderby: list[str] | None,
        limit: int,
        include_other: bool,
        referrer: str,
        config: SearchResolverConfig,
        sampling_mode: SAMPLING_MODES | None,
        equations: list[str] | None = None,
        additional_queries: AdditionalQueries | None = None,
        transformations: Mapping[int, Sequence[Transformation]] | None = None,
        top_events: EAPResponse | None = None,
        timeseries_start: datetime | None = None,
    ) -> Any:
        """One TimeSeries request on the sessions' last state for the top groups (and one for
        the rest): each session counted once, in the bucket it started in, under its last
        value. On the session's rows a session whose value changed would count under each."""
        last_state = (
            use_last_state() and not equations and not _mixes_verdicts_and_having(query_string)
        )
        if last_state:
            if any(joined_columns_of(axis) is not None for axis in y_axes):
                raise InvalidSearchQuery(
                    "A classifier's rate can't be split into top groups over time; chart it "
                    "without a group-by."
                )
            if top_events is None:
                top_events = cls.run_top_events_table_query(
                    params=params,
                    query_string=query_string,
                    y_axes=y_axes,
                    raw_groupby=raw_groupby,
                    orderby=orderby,
                    limit=limit,
                    referrer=referrer,
                    config=config,
                    sampling_mode=sampling_mode,
                    additional_queries=additional_queries,
                )
            query_string, joined = _split_query(query_string, "")
            additional_queries = _with_session_join(additional_queries, joined)
            config = sessions_config(config, last_state=True)
            sampling_mode = "HIGHEST_ACCURACY"
        return super().run_top_events_timeseries_query(
            params=params,
            query_string=query_string,
            y_axes=y_axes,
            raw_groupby=raw_groupby,
            orderby=orderby,
            limit=limit,
            include_other=include_other,
            referrer=referrer,
            config=config,
            sampling_mode=sampling_mode,
            equations=equations,
            additional_queries=additional_queries,
            transformations=transformations,
            top_events=top_events,
            timeseries_start=timeseries_start,
        )


@dataclass
class SessionAdditionalQueries(AdditionalQueries):
    """The cross-item queries, plus queries on the session's own rows (type 12) that a session
    in its last state must have a row matching."""

    session: list[str] | None = None
    # Users with items matching each join (and its per-user `having`): joined on the user.
    users: list["UserJoin"] | None = None


@dataclass(frozen=True)
class UserJoin:
    """The users with items matching `query`, joined to the sessions on the user
    (`JOIN_KEY_USER`), and of them those whose matching items compare as `having` says, per
    user: Snuba's `aggregation_filter`, the HAVING of the subquery that picks the users. No
    list of users leaves ClickHouse.

    - `dataset` "sessions": the sessions in their last state (one row per session, as every
      per-user count reads them), `having` like `count_unique(session.id):>5`;
    - `dataset` "occurrences": error events, `having` like `count():>3`.

    `since` and `until` (seconds) bound the items read, inside the request's range."""

    dataset: str = "sessions"
    query: str = ""
    having: str = ""
    since: float | None = None
    until: float | None = None


class UnjoinableHaving(InvalidSearchQuery):
    """A per-user condition a join can't carry: a conditional aggregate with its own filter,
    which `JoinAggregationComparisonFilter` has no field for."""


def _timestamp_bounds(since: float | None, until: float | None) -> Any:
    from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, AttributeValue
    from sentry_protos.snuba.v1.trace_item_filter_pb2 import ComparisonFilter, TraceItemFilter

    key = AttributeKey(name="sentry.timestamp", type=AttributeKey.Type.TYPE_DOUBLE)
    bounds = [
        TraceItemFilter(
            comparison_filter=ComparisonFilter(key=key, op=op, value=AttributeValue(val_double=v))
        )
        for op, v in (
            (ComparisonFilter.OP_GREATER_THAN_OR_EQUALS, since),
            (ComparisonFilter.OP_LESS_THAN, until),
        )
        if v is not None
    ]
    return and_trace_item_filters(*bounds) if bounds else None


def user_join_filter(user_join: UserJoin, config: SearchResolverConfig, params: SnubaParams) -> Any:
    """A user join as Snuba's cross-item filter."""
    from sentry_protos.snuba.v1.request_common_pb2 import TraceItemFilterWithType
    from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey
    from sentry_protos.snuba.v1.trace_item_filter_pb2 import ExistsFilter, TraceItemFilter

    from sentry.search.eap.occurrences.definitions import OCCURRENCE_DEFINITIONS

    if user_join.dataset == "occurrences":
        # A plain config: a sessions config would add the session-row filter to error events.
        plain = SearchResolverConfig(
            **{
                field.name: getattr(config, field.name)
                for field in fields(SearchResolverConfig)
                if field.init
            }
        )
        resolver: SearchResolver = SearchResolver(
            params=params,
            config=replace(
                plain, use_aggregate_conditions=True, disable_aggregate_extrapolation=True
            ),
            definitions=OCCURRENCE_DEFINITIONS,
        )
        item_type: Any = OCCURRENCE_DEFINITIONS.trace_item_type
    elif user_join.dataset == "sessions":
        resolver = Sessions.last_state_resolver(
            params,
            replace(config, use_aggregate_conditions=True, disable_aggregate_extrapolation=True),
        )
        item_type = TRACE_ITEM_TYPE_USER_SESSION_STATE
    else:
        raise ValueError(f"Unknown user join dataset: {user_join.dataset}")
    where, _, _ = resolver.resolve_query_with_columns(user_join.query, [], None)
    user_column, _ = resolver.resolve_column("user.id")
    assert isinstance(user_column, ResolvedAttribute)
    has_user = TraceItemFilter(
        exists_filter=ExistsFilter(
            key=AttributeKey(name=user_column.internal_name, type=AttributeKey.Type.TYPE_STRING)
        )
    )
    where = and_trace_item_filters(
        has_user, where, _timestamp_bounds(user_join.since, user_join.until)
    )
    out = TraceItemFilterWithType(
        item_type=item_type, filter=where, join_key=TraceItemFilterWithType.JOIN_KEY_USER
    )
    if user_join.having:
        _, having, _ = resolver.resolve_query(user_join.having)
        if having is None:
            raise InvalidSearchQuery(f"Not a per-user condition: {user_join.having}")
        out.aggregation_filter.CopyFrom(join_aggregation_filter(having))
    return out


def join_aggregation_filter(having: Any) -> Any:
    """A resolved HAVING (`AggregationFilter`) as a join's `JoinAggregationFilter`: the same
    tree of comparisons, each on a plain aggregate. Raises UnjoinableHaving for a conditional
    aggregate with a filter (`count_unique_if`), which the join can't express."""
    from sentry_protos.snuba.v1.request_common_pb2 import (
        JoinAggregationAndFilter,
        JoinAggregationComparisonFilter,
        JoinAggregationFilter,
        JoinAggregationOrFilter,
    )
    from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeAggregation

    which = having.WhichOneof("value")
    if which in ("and_filter", "or_filter"):
        children = [join_aggregation_filter(child) for child in getattr(having, which).filters]
        if which == "and_filter":
            return JoinAggregationFilter(and_filter=JoinAggregationAndFilter(filters=children))
        return JoinAggregationFilter(or_filter=JoinAggregationOrFilter(filters=children))
    comparison = having.comparison_filter
    if comparison.HasField("aggregation"):
        aggregation = comparison.aggregation
    elif comparison.HasField("conditional_aggregation") and not (
        comparison.conditional_aggregation.HasField("filter")
    ):
        conditional = comparison.conditional_aggregation
        aggregation = AttributeAggregation(
            aggregate=conditional.aggregate,
            key=conditional.key,
            extrapolation_mode=conditional.extrapolation_mode,
        )
    else:
        raise UnjoinableHaving("This per-user condition can't be joined on the user.")
    return JoinAggregationFilter(
        comparison_filter=JoinAggregationComparisonFilter(
            aggregation=aggregation, op=comparison.op, val=comparison.val
        )
    )


def _with_session_join(
    additional_queries: AdditionalQueries | None, joined: str
) -> AdditionalQueries | None:
    if not joined:
        return additional_queries
    base = (
        {
            field.name: getattr(additional_queries, field.name)
            for field in fields(additional_queries)
        }
        if additional_queries is not None
        else {}
    )
    base["session"] = [*(base.get("session") or []), joined]
    return SessionAdditionalQueries(**base)


def _split_query(query_string: str, joined_query: str) -> tuple[str, str]:
    """The query as the last state answers it, and the part joined to the session's rows: a
    query with a term on a classifier's verdict is matched on the session's rows whole, as the
    user wrote it (any row may match, as on the rows). Raises _NeedsRows when it also has an
    aggregate filter, which only the rows' two-step grouping can apply with it."""
    if not mentions_classifier(query_string):
        return query_string, joined_query
    tokens = event_search.parse_search_query(query_string)
    if any(isinstance(token, event_search.AggregateFilter) for token in tokens):
        raise _NeedsRows()
    return "", _and(joined_query, query_string)


def _mixes_verdicts_and_having(query_string: str) -> bool:
    try:
        _split_query(query_string, "")
    except _NeedsRows:
        return True
    return False


class _NeedsRows(Exception):
    """The query can't be split between the last state and the session's rows."""


def _and(*queries: str) -> str:
    parts = [query.strip() for query in queries if query and query.strip()]
    if len(parts) <= 1:
        return parts[0] if parts else ""
    return " ".join(f"({part})" for part in parts)


def _sort_rows(rows: list[dict[str, Any]], orderby: Sequence[str] | None) -> None:
    # Sort by the last key first: Python's sort is stable. Nulls go last either way.
    for order in reversed(list(orderby or [])):
        descending = order.startswith("-")
        column = order.removeprefix("-")
        nulls = [row for row in rows if row.get(column) is None]
        values = [row for row in rows if row.get(column) is not None]
        values.sort(key=lambda row: row[column], reverse=descending)
        rows[:] = values + nulls


def event_search_function(column: str) -> str | None:
    from sentry.search.events.fields import is_function

    match = is_function(column)
    return match.group("function") if match is not None else None
