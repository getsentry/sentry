from __future__ import annotations

from datetime import datetime, timedelta

from django.utils import timezone

from sentry.ai_monitoring.conversation_query import (
    CONVERSATION_RESOLVER_CONFIG,
    compile_conversation_query,
)
from sentry.constants import DataCategory
from sentry.models.project import Project
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.types import FieldsACL, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.telemetry_classifiers.processors import MESSAGE_ATTRIBUTES, TOOL_CALL_FIELDS
from sentry.telemetry_classifiers.types import Dataset, TelemetryInput
from sentry.utils import metrics

CONVERSATION_ID = "gen_ai.conversation.id"
# How far back a conversation's spans are read, both for filters and for its events.
LOOKBACK = timedelta(days=7)
MAX_SPANS = 1_000
# Span columns loaded for processors.
EVENT_COLUMNS = (
    "span_id",
    "parent_span",
    "gen_ai.operation.type",
    "gen_ai.request.model",
    *MESSAGE_ATTRIBUTES,
    *TOOL_CALL_FIELDS,
)

# The session a span happened in. EAP stores it in the item's session_id column.
SESSION_ID = "sentry.session_id"

# EAP returns the nil UUID for spans that carry no session.
_NO_SESSION = {"", "0" * 32, "00000000-0000-0000-0000-000000000000"}


def _session_id(value: str | None) -> str | None:
    return None if value is None or value in _NO_SESSION else value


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


class ConversationDataset:
    """AI conversations: spans grouped by ``gen_ai.conversation.id``."""

    # A conversation is classified once 20 minutes pass after its last span.
    cooldown = timedelta(minutes=20)
    data_category = DataCategory.SPAN

    def compile_filter(self, filter_query: str, snuba_params: SnubaParams) -> str:
        """Compile a classifier filter into a query that selects whole conversations.

        Span conditions match when any span in the conversation matches them. Raises
        InvalidSearchQuery for filters that can't be compiled or resolved.
        """
        resolver = Spans.get_resolver(snuba_params, CONVERSATION_RESOLVER_CONFIG)
        query = compile_conversation_query(filter_query, resolver)
        # Resolve without querying, so invalid filters fail at creation instead of at selection.
        resolver.resolve_query(query)
        return query

    def select(
        self,
        project: Project,
        filter_query: str,
        start: datetime,
        end: datetime,
        limit: int,
        offset: int,
    ) -> list[str]:
        """Return a page of IDs of conversations whose cooldown ended in ``[start, end)`` and that match
        the filter.

        Any newer span keeps a conversation out until it goes quiet again.
        """
        now = timezone.now()
        last_span_start = int((start - self.cooldown).timestamp())
        last_span_end = int((end - self.cooldown).timestamp())
        # The filter needs all of a conversation's spans, so the query covers the lookback.
        params = SnubaParams(
            start=now - LOOKBACK, end=now, projects=[project], organization=project.organization
        )
        result = Spans.run_table_query(
            params=params,
            query_string=(
                f"{self.compile_filter(filter_query, params)} "
                f"max(timestamp):>={last_span_start} max(timestamp):<{last_span_end}"
            ),
            selected_columns=[CONVERSATION_ID, "max(timestamp)"],
            orderby=["-max(timestamp)", CONVERSATION_ID],
            offset=offset,
            limit=limit,
            referrer=Referrer.TELEMETRY_CLASSIFIERS_CONVERSATIONS_SELECT.value,
            config=CONVERSATION_RESOLVER_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
        return [row[CONVERSATION_ID] for row in result["data"]]

    def load(self, project: Project, entity_id: str) -> TelemetryInput | None:
        """Load the conversation's newest message and tool spans, oldest first, as span events."""
        now = timezone.now()
        result = Spans.run_table_query(
            params=SnubaParams(
                start=now - LOOKBACK, end=now, projects=[project], organization=project.organization
            ),
            query_string=(
                f"{build_escaped_term_filter(CONVERSATION_ID, [entity_id])} "
                "has:gen_ai.operation.type "
                "(has:gen_ai.input.messages OR has:gen_ai.output.messages "
                "OR gen_ai.operation.type:tool)"
            ),
            selected_columns=[
                "timestamp",
                "trace",
                "client_sample_rate",
                SESSION_ID,
                *_COPIED_ATTRIBUTES,
                *EVENT_COLUMNS,
            ],
            orderby=["-timestamp"],
            offset=0,
            limit=MAX_SPANS + 1,
            referrer=Referrer.TELEMETRY_CLASSIFIERS_CONVERSATIONS_LOAD.value,
            config=SearchResolverConfig(
                auto_fields=False, fields_acl=FieldsACL(attributes={SESSION_ID})
            ),
            sampling_mode="HIGHEST_ACCURACY",
        )
        rows = result["data"]
        if not rows:
            return None

        truncated = len(rows) > MAX_SPANS
        if truncated:
            metrics.incr(
                "telemetry_classifiers.load.truncated", tags={"dataset": Dataset.CONVERSATION}
            )
        newest = rows[0]
        return TelemetryInput(
            events=[
                {
                    **{column: span.get(column) for column in EVENT_COLUMNS},
                    # Not shown to the model (processors pick their fields); anchors a verdict
                    # to the span it is about. See sessions.py.
                    "timestamp": span.get("timestamp"),
                }
                for span in reversed(rows[:MAX_SPANS])
            ],
            truncated=truncated,
            trace_id=newest["trace"],
            timestamp=datetime.fromisoformat(newest["timestamp"]),
            client_sample_rate=newest.get("client_sample_rate") or 1.0,
            conversation_id=entity_id,
            session_id=_session_id(newest.get(SESSION_ID)),
            copied_attributes={
                name: value
                for column, name in _COPIED_ATTRIBUTES.items()
                if (value := newest.get(column))
            },
        )
