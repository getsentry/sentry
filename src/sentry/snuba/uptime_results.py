import logging
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from sentry_protos.snuba.v1.request_common_pb2 import PageToken
from sentry_sdk import traces

from sentry.api.helpers.timeseries_transformations import Transformation
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.types import AdditionalQueries, EAPResponse, SearchResolverConfig
from sentry.search.eap.uptime_results.definitions import UPTIME_RESULT_DEFINITIONS
from sentry.search.events.types import SAMPLING_MODES, SnubaParams
from sentry.snuba import rpc_dataset_common
from sentry.utils.snuba import SnubaTSResult

logger = logging.getLogger("sentry.snuba.uptime_results")


class UptimeResults(rpc_dataset_common.RPCBase):
    DEFINITIONS = UPTIME_RESULT_DEFINITIONS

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
        return cls._run_table_query(
            rpc_dataset_common.TableQuery(
                query_string=query_string,
                selected_columns=selected_columns,
                equations=equations,
                orderby=orderby,
                offset=offset,
                limit=limit,
                referrer=referrer,
                sampling_mode=sampling_mode,
                resolver=search_resolver or cls.get_resolver(params, config),
                page_token=page_token,
                max_string_length=max_string_length,
            ),
            params.debug,
        )

    @classmethod
    def run_timeseries_query(
        cls,
        *,
        params: SnubaParams,
        query_string: str,
        y_axes: list[str],
        referrer: str,
        config: SearchResolverConfig,
        sampling_mode: SAMPLING_MODES | None,
        comparison_delta: timedelta | None = None,
        additional_queries: AdditionalQueries | None = None,
        transformations: Mapping[int, Sequence[Transformation]] | None = None,
        search_resolver: SearchResolver | None = None,
        routing_hint: str | None = None,
    ) -> SnubaTSResult:
        """Wasn't implemented before a refactor to move the timeseries code into RPCBase, but can just delete this
        function entirely if we want timeseries"""
        raise NotImplementedError()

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
        """Since run_timeseries_query isn't implemented, this is also being marked as not implemented, should be able to
        just delete this if top_events are wanted on this dataset"""
        raise NotImplementedError()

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
        """Top events aren't implemented for this dataset, see run_top_events_timeseries_query"""
        raise NotImplementedError()
