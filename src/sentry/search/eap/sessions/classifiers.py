"""Classifier verdicts in the sessions dataset.

A classifier's verdict about a conversation is written as one more row of the session the
conversation happened in (`sentry.telemetry_classifiers.sessions`), with
`classifier.<attribute>: "true" | "false"` and `classifier.name: <attribute>`. So the classifiers
are session attributes like any other: `classifier.user_frustrated:true` filters, groups and
marks sessions with no join.

This module adds what the plain attributes can't say:

- `has:classifier.*`, `!has:classifier.*`: sessions any classifier looked at (or none did);
- `classifier.*:true`, `classifier.any:true`: any classifier matched (`:false`, any didn't). A
  key can't hold `*`, so the parser hands `classifier.*:true` over as free text; it is read back
  into the filter here.
- `classifier_rate(<attribute>)`: of the sessions the classifier looked at, the share it matched.
  Unlike `marker_rate(`classifier.<attribute>:true`)`, whose denominator is every session, it
  answers "how often is the agent not helpful" without the sessions that had no conversation.
"""

from __future__ import annotations

from sentry_protos.snuba.v1.endpoint_trace_item_table_pb2 import Column
from sentry_protos.snuba.v1.formula_pb2 import Literal as LiteralValue
from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey, AttributeValue
from sentry_protos.snuba.v1.trace_item_filter_pb2 import (
    ComparisonFilter,
    ExistsFilter,
    TraceItemFilter,
)

from sentry.api import event_search
from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.columns import (
    FormulaDefinition,
    ResolvedArguments,
    ResolverSettings,
    ValueArgumentDefinition,
)

CLASSIFIER_PREFIX = "classifier."
# On every verdict row, naming the classifier's result attribute.
CLASSIFIER_NAME = "classifier.name"
# On every verdict row: "true" when the classifier matched.
CLASSIFIER_MATCHED = "classifier.matched"
# Any classifier's verdict.
CLASSIFIER_ANY = "classifier.any"
# What `has:classifier.*` parses into: the key up to the wildcard.
_WILDCARD_HAS_KEY = "classifier."

# The attributes of a verdict row a session's timeline shows.
CLASSIFIER_SUMMARY_ATTRIBUTES = (
    CLASSIFIER_NAME,
    CLASSIFIER_MATCHED,
    "classifier.label",
    "classifier.probability",
    "classifier.threshold",
    "classifier.polarity",
    "classifier.model",
    "classifier.evidence",
    "classifier.span_id",
    "gen_ai.conversation.id",
)

_RESULT_ATTRIBUTE_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_.")


def verdict_key(result_attribute: str) -> AttributeKey:
    return AttributeKey(
        name=f"{CLASSIFIER_PREFIX}{result_attribute}", type=AttributeKey.Type.TYPE_STRING
    )


def _equals(key: AttributeKey, value: str) -> TraceItemFilter:
    return TraceItemFilter(
        comparison_filter=ComparisonFilter(
            key=key, op=ComparisonFilter.OP_EQUALS, value=AttributeValue(val_str=value)
        )
    )


def verdict_row_filter() -> TraceItemFilter:
    """A classifier verdict row."""
    return TraceItemFilter(
        exists_filter=ExistsFilter(
            key=AttributeKey(name=CLASSIFIER_NAME, type=AttributeKey.Type.TYPE_STRING)
        )
    )


def _is_wildcard_has(term: event_search.SearchFilter) -> bool:
    # `has:classifier.*` parses as `classifier.` != empty, and `!has:` as = empty.
    return term.key.name == _WILDCARD_HAS_KEY and term.value.raw_value in ("", None)


def _wildcard_value(term: event_search.SearchFilter) -> tuple[str, bool] | None:
    """`true` or `false`, and whether negated, for the free text `classifier.*:true` (or
    `!classifier.*:true`) parses into; else None."""
    raw = term.value.raw_value
    if term.key.name != "message" or not isinstance(raw, str):
        return None
    text = raw.strip("*")
    negated = text.startswith("!")
    text = text.removeprefix("!")
    prefix = f"{_WILDCARD_HAS_KEY}*:"
    if text.startswith(prefix) and text[len(prefix) :] in ("true", "false"):
        return text[len(prefix) :], negated
    return None


def _rewrite_filter(term: event_search.SearchFilter) -> event_search.SearchFilter:
    if (wildcard := _wildcard_value(term)) is not None:
        value, negated = wildcard
        return term._replace(
            key=event_search.SearchKey(CLASSIFIER_MATCHED),
            operator="!=" if negated else "=",
            value=event_search.SearchValue(value),
        )
    if _is_wildcard_has(term):
        return term._replace(key=event_search.SearchKey(CLASSIFIER_NAME))
    if term.key.name == CLASSIFIER_ANY:
        return term._replace(key=event_search.SearchKey(CLASSIFIER_MATCHED))
    return term


def rewrite_classifier_terms(
    terms: list[event_search.QueryToken],
) -> list[event_search.QueryToken]:
    """`has:classifier.*` as `has:classifier.name`, and `classifier.any:true` as
    `classifier.matched:true`.

    `has:classifier.*` arrives as two tokens: the key before the `*`, and free text `*`, which
    would otherwise match every row's message. The free text is dropped with it.
    """
    out: list[event_search.QueryToken] = []
    skip_wildcard_text = False
    for term in terms:
        if isinstance(term, event_search.SearchFilter):
            if skip_wildcard_text and term.key.name == "message" and term.value.raw_value == "*":
                skip_wildcard_text = False
                continue
            skip_wildcard_text = _is_wildcard_has(term)
            out.append(_rewrite_filter(term))
        elif isinstance(term, event_search.ParenExpression):
            skip_wildcard_text = False
            out.append(term._replace(children=rewrite_classifier_terms(list(term.children))))
        else:
            skip_wildcard_text = False
            out.append(term)
    return out


def _attribute_validator(argument: str) -> bool:
    name = argument.removeprefix(CLASSIFIER_PREFIX)
    return bool(name) and set(name) <= _RESULT_ATTRIBUTE_CHARS


def _attribute(args: ResolvedArguments) -> str:
    name = str(args[0]).strip().removeprefix(CLASSIFIER_PREFIX)
    if not _attribute_validator(name):
        raise InvalidSearchQuery(f"{args[0]} is not a classifier's result attribute")
    return name


def classifier_rate(args: ResolvedArguments, settings: ResolverSettings) -> Column.BinaryFormula:
    """Sessions the classifier matched over sessions it looked at; 0 when it looked at none."""
    # Imported here: formulas imports this module for its definition.
    from sentry.search.eap.sessions.formulas import SESSION_ID_KEY, _uniq_if

    key = verdict_key(_attribute(args))
    matched = _equals(key, "true")
    looked_at = TraceItemFilter(exists_filter=ExistsFilter(key=key))
    return Column.BinaryFormula(
        default_value_double=0.0,
        left=Column(
            formula=Column.BinaryFormula(
                default_value_double=0.0,
                left=_uniq_if(SESSION_ID_KEY, matched, settings),
                op=Column.BinaryFormula.OP_MULTIPLY,
                right=Column(literal=LiteralValue(val_double=1.0)),
            )
        ),
        op=Column.BinaryFormula.OP_DIVIDE,
        right=_uniq_if(SESSION_ID_KEY, looked_at, settings),
    )


CLASSIFIER_FORMULA_DEFINITIONS = {
    "classifier_rate": FormulaDefinition(
        default_search_type="percentage",
        arguments=[
            ValueArgumentDefinition(argument_types={"string"}, validator=_attribute_validator)
        ],
        formula_resolver=classifier_rate,
        is_aggregate=True,
        valid_arithmetic=True,
    ),
}


def matched_and_classified_columns(column: str) -> tuple[str, str] | None:
    """For `classifier_rate(x)`, the per-session columns whose sums over sessions are its numerator
    and denominator; two-step grouping combines it from them."""
    if not column.startswith("classifier_rate(") or not column.endswith(")"):
        return None
    name = column[len("classifier_rate(") : -1].strip().removeprefix(CLASSIFIER_PREFIX)
    if not _attribute_validator(name):
        return None
    attribute = f"{CLASSIFIER_PREFIX}{name}"
    return (
        f"count_unique_if(`{attribute}:true`,session.id)",
        f"count_unique_if(`has:{attribute}`,session.id)",
    )
