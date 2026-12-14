from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from django.utils import timezone

from sentry.constants import DataCategory
from sentry.models.project import Project
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.types import SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.telemetry_classifiers.types import Dataset, TelemetryInput
from sentry.utils import metrics

MAX_SPANS = 1_000

# Span columns copied from the newest span onto results, by public alias and EAP attribute name.
_COPIED_ATTRIBUTES = {
    "environment": "sentry.environment",
    "release": "sentry.release",
    "user": "sentry.user",
    "user.id": "sentry.user.id",
    "user.email": "sentry.user.email",
    "user.username": "sentry.user.username",
    "user.ip": "sentry.user.ip",
}


class ClassifierDataset:
    """Entities to classify, each made of the spans that share one attribute, such as a trace ID."""

    dataset: Dataset
    # The span column whose value identifies an entity.
    group_by: str
    # How long an entity must go without new spans before it's classified.
    cooldown: timedelta
    # How far back an entity's spans are read, both for filters and for its events.
    lookback: timedelta
    filter_config = SearchResolverConfig(auto_fields=True, disable_aggregate_extrapolation=True)
    # Extra conditions for the spans that are loaded.
    event_query: str = ""
    # Span columns loaded for processors.
    event_columns: Sequence[str]
    select_referrer: Referrer
    load_referrer: Referrer
    # The kind of telemetry entities are made of. Results keep its retention.
    data_category = DataCategory.SPAN

    def conversation_id(self, entity_id: str) -> str | None:
        """The conversation results are written to, if any."""
        return None

    def compile_filter(self, filter_query: str, snuba_params: SnubaParams) -> str:
        """Compile a classifier filter into a span query. Raises InvalidSearchQuery.

        Only spans that match the query count, both for selecting entities and for their cooldown.
        """
        # Resolve without querying, so invalid filters fail at creation instead of at selection.
        Spans.get_resolver(snuba_params, self.filter_config).resolve_query(filter_query)
        return filter_query

    def select(
        self,
        project: Project,
        filter_query: str,
        start: datetime,
        end: datetime,
        limit: int,
        offset: int,
    ) -> list[str]:
        """Return a page of IDs of entities whose cooldown ended in ``[start, end)`` and that match the
        filter, newest first.

        Any newer span keeps an entity out until it goes quiet again.
        """
        last_span_start = int((start - self.cooldown).timestamp())
        last_span_end = int((end - self.cooldown).timestamp())
        query = f"max(timestamp):>={last_span_start} max(timestamp):<{last_span_end}"
        # The filter needs all of an entity's spans, so the query covers the lookback.
        params = self._snuba_params(project)
        if compiled_filter := self.compile_filter(filter_query, params).strip():
            # Parentheses keep an OR in the filter from applying to the cooldown conditions.
            query = f"({compiled_filter}) {query}"
        result = Spans.run_table_query(
            params=params,
            query_string=query,
            selected_columns=[self.group_by, "max(timestamp)"],
            orderby=["-max(timestamp)", self.group_by],
            offset=offset,
            limit=limit,
            referrer=self.select_referrer.value,
            config=self.filter_config,
            sampling_mode="HIGHEST_ACCURACY",
        )
        return [row[self.group_by] for row in result["data"]]

    def load(self, project: Project, entity_id: str) -> TelemetryInput | None:
        """Load the entity's newest spans as events, oldest first, or None when it has none."""
        result = Spans.run_table_query(
            params=self._snuba_params(project),
            query_string=(
                f"{build_escaped_term_filter(self.group_by, [entity_id])} {self.event_query}"
            ),
            selected_columns=[
                "timestamp",
                "trace",
                "client_sample_rate",
                *_COPIED_ATTRIBUTES,
                *self.event_columns,
            ],
            orderby=["-timestamp"],
            offset=0,
            limit=MAX_SPANS + 1,
            referrer=self.load_referrer.value,
            config=SearchResolverConfig(auto_fields=False),
            sampling_mode="HIGHEST_ACCURACY",
        )
        rows = result["data"]
        if not rows:
            return None

        truncated = len(rows) > MAX_SPANS
        if truncated:
            metrics.incr("telemetry_classifiers.load.truncated", tags={"dataset": self.dataset})
        newest = rows[0]
        return TelemetryInput(
            events=[
                {column: span.get(column) for column in self.event_columns}
                for span in reversed(rows[:MAX_SPANS])
            ],
            truncated=truncated,
            trace_id=newest["trace"],
            timestamp=datetime.fromisoformat(newest["timestamp"]),
            client_sample_rate=newest.get("client_sample_rate") or 1.0,
            conversation_id=self.conversation_id(entity_id),
            copied_attributes={
                name: value
                for column, name in _COPIED_ATTRIBUTES.items()
                if (value := newest.get(column))
            },
        )

    def _snuba_params(self, project: Project) -> SnubaParams:
        now = timezone.now()
        return SnubaParams(
            start=now - self.lookback,
            end=now,
            projects=[project],
            organization=project.organization,
        )
