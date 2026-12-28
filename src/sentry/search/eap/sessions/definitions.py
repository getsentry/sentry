from sentry_protos.snuba.v1.request_common_pb2 import TraceItemType

from sentry.search.eap.columns import ColumnDefinitions
from sentry.search.eap.common_columns import project_virtual_contexts
from sentry.search.eap.sessions.aggregates import SESSIONS_AGGREGATE_DEFINITIONS
from sentry.search.eap.sessions.attributes import SESSIONS_ATTRIBUTE_DEFINITIONS
from sentry.search.eap.sessions.formulas import SESSIONS_FORMULA_DEFINITIONS

SESSIONS_DEFINITIONS = ColumnDefinitions(
    aggregates=SESSIONS_AGGREGATE_DEFINITIONS,
    formulas=SESSIONS_FORMULA_DEFINITIONS,
    columns=SESSIONS_ATTRIBUTE_DEFINITIONS,
    contexts=project_virtual_contexts(),
    trace_item_type=TraceItemType.TRACE_ITEM_TYPE_USER_SESSION,
    filter_aliases={},
    column_to_alias=None,
    alias_to_column=None,
)
