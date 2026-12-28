from collections.abc import Sequence
from dataclasses import dataclass, fields, replace

from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey
from sentry_protos.snuba.v1.trace_item_filter_pb2 import ExistsFilter, OrFilter, TraceItemFilter

from sentry.api import event_search
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.sessions.agent import agent_summary_row_filter
from sentry.search.eap.sessions.classifiers import rewrite_classifier_terms, verdict_row_filter
from sentry.search.eap.types import SearchResolverConfig

# Relay also writes per-bucket rows (`session_count`, `status`) under the same item type for
# release health. Only rows of individual sessions carry `session.status`, and classifier verdicts
# about a session (`classifier.name`, see classifiers.py) are rows of the session too, and so is
# an agent session's summary of its spans (`agent.summary`, see agent.py).
SESSION_ROWS_FILTER = TraceItemFilter(
    or_filter=OrFilter(
        filters=[
            TraceItemFilter(
                exists_filter=ExistsFilter(
                    key=AttributeKey(name="session.status", type=AttributeKey.Type.TYPE_STRING)
                )
            ),
            verdict_row_filter(),
            agent_summary_row_filter(),
        ]
    )
)


@dataclass(frozen=True, kw_only=True)
class SessionsSearchResolverConfig(SearchResolverConfig):
    # Read each session once, in its last state (Snuba's item type 16, see state.py), rather
    # than the session's rows. Its rows are all session updates, so no row filter applies.
    last_state: bool = False

    def extra_conditions(
        self,
        search_resolver: SearchResolver,
        selected_columns: list[str] | None,
        equations: list[str] | None,
    ) -> TraceItemFilter | None:
        return None if self.last_state else SESSION_ROWS_FILTER


def sessions_config(
    config: SearchResolverConfig, last_state: bool | None = None
) -> SessionsSearchResolverConfig:
    """`config`, scoped to the rows of individual sessions, or to their last state."""
    if isinstance(config, SessionsSearchResolverConfig):
        if last_state is None or config.last_state == last_state:
            return config
        return replace(config, last_state=last_state)
    return SessionsSearchResolverConfig(
        **{
            field.name: getattr(config, field.name)
            for field in fields(SearchResolverConfig)
            if field.init
        },
        last_state=bool(last_state),
    )


class SessionsSearchResolver(SearchResolver):
    """The sessions dataset's resolver: the classifier shorthands (`has:classifier.*`,
    `classifier.*:true`) are rewritten before the query resolves."""

    def parse_search_query(self, querystring: str) -> Sequence[event_search.QueryToken]:
        return rewrite_classifier_terms(list(super().parse_search_query(querystring)))
