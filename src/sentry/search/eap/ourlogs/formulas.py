from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey

from sentry.search.eap.columns import FormulaDefinition
from sentry.search.eap.common_formulas import make_epm, make_eps

_LOG_COUNT_KEY = AttributeKey(name="sentry.project_id", type=AttributeKey.Type.TYPE_INT)

LOG_FORMULA_DEFINITIONS = {
    "eps": FormulaDefinition(
        default_search_type="rate",
        arguments=[],
        formula_resolver=make_eps(_LOG_COUNT_KEY),
        is_aggregate=True,
        valid_arithmetic=True,
    ),
    "epm": FormulaDefinition(
        default_search_type="rate",
        arguments=[],
        formula_resolver=make_epm(_LOG_COUNT_KEY),
        is_aggregate=True,
        valid_arithmetic=True,
    ),
}
