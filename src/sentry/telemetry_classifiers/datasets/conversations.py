from __future__ import annotations

from datetime import timedelta

from sentry.ai_monitoring.conversation_query import (
    CONVERSATION_RESOLVER_CONFIG,
    compile_conversation_query,
)
from sentry.search.events.types import SnubaParams
from sentry.snuba.referrer import Referrer
from sentry.snuba.spans_rpc import Spans
from sentry.telemetry_classifiers.datasets.base import ClassifierDataset
from sentry.telemetry_classifiers.processors import MESSAGE_ATTRIBUTES
from sentry.telemetry_classifiers.types import Dataset

CONVERSATION_ID = "gen_ai.conversation.id"


class ConversationDataset(ClassifierDataset):
    """AI conversations: spans grouped by ``gen_ai.conversation.id``."""

    dataset = Dataset.CONVERSATION
    group_by = CONVERSATION_ID
    # A conversation is classified once 20 minutes pass after its last span.
    cooldown = timedelta(minutes=20)
    lookback = timedelta(days=7)
    filter_config = CONVERSATION_RESOLVER_CONFIG
    event_query = (
        "has:gen_ai.operation.type (has:gen_ai.input.messages OR has:gen_ai.output.messages)"
    )
    event_columns = list(MESSAGE_ATTRIBUTES)
    select_referrer = Referrer.TELEMETRY_CLASSIFIERS_CONVERSATIONS_SELECT
    load_referrer = Referrer.TELEMETRY_CLASSIFIERS_CONVERSATIONS_LOAD

    def compile_filter(self, filter_query: str, snuba_params: SnubaParams) -> str:
        """Select whole conversations: conditions match when any of their spans matches."""
        resolver = Spans.get_resolver(snuba_params, self.filter_config)
        query = compile_conversation_query(filter_query, resolver)
        return super().compile_filter(query, snuba_params)

    def conversation_id(self, entity_id: str) -> str | None:
        return entity_id
