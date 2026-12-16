from typing import Protocol

from snuba_sdk import Column, Condition

from sentry.search.events.types import EventsResponse, SnubaParams
from sentry.snuba.dataset import Dataset
from sentry.snuba.query_sources import QuerySource


class DatasetQuery(Protocol):
    def __call__(
        self,
        selected_columns: list[str],
        query: str,
        snuba_params: SnubaParams,
        equations: list[str] | None = None,
        orderby: list[str] | None = None,
        offset: int | None = None,
        limit: int = 50,
        auto_fields: bool = False,
        auto_aggregations: bool = False,
        include_equation_fields: bool = False,
        use_aggregate_conditions: bool = False,
        conditions: list[Condition] | None = None,
        functions_acl: list[str] | None = None,
        transform_alias_to_input_format: bool = False,
        sample: float | None = None,
        skip_tag_resolution: bool = False,
        extra_columns: list[Column] | None = None,
        dataset: Dataset = Dataset.Discover,
        query_source: QuerySource | None = None,
        *,
        referrer: str,
    ) -> EventsResponse: ...
