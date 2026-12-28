"""Rewrite span filters so they apply to a whole conversation.

Normal search asks one span to match every `AND` condition. Conversation data can live on
different spans, so we instead count matching spans after grouping by conversation ID:

    gen_ai.agent.name:researcher AND gen_ai.tool.name:search
    → count_if(`gen_ai.agent.name:researcher`,span.duration):>0
      AND count_if(`gen_ai.tool.name:search`,span.duration):>0

We use `event_search_grammar` because values can contain spaces, quotes, and parentheses.
For `gen_ai.tool.name:search OR conversation.totalCost:>10`, its named nodes are:

    search
    ├── term → filter → text_filter
    │                    ├── text_key → search_key → key: gen_ai.tool.name
    │                    └── search_value → value: search
    ├── term → boolean_operator → or_operator: OR
    └── term → filter → numeric_filter
                         ├── search_key → key: conversation.totalCost
                         ├── operator: >
                         └── numeric_value → numeric: 10

Compiler replaces complete `filter` nodes by source position and keeps Boolean syntax.
"""

import re
from collections.abc import Iterator, Sequence
from math import isfinite

from parsimonious.exceptions import ParseError
from parsimonious.nodes import Node

from sentry.ai_monitoring.constants import AI_CONVERSATIONS_FIELDS
from sentry.api.event_search import AggregateFilter, SearchFilter, event_search_grammar
from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.resolver import SearchResolver
from sentry.search.eap.types import FieldsACL, SearchResolverConfig
from sentry.search.utils import InvalidQuery, parse_duration
from sentry.telemetry_classifiers.constants import RESULT_ATTRIBUTE_PREFIX
from sentry.telemetry_classifiers.definitions import (
    has_valid_definition,
    resolve_classifier_definition,
)
from sentry.telemetry_classifiers.models import TelemetryClassifier
from sentry.telemetry_classifiers.types import Dataset

# Resolver config for compiled conversation queries. elapsed_if backs the time span alias.
CONVERSATION_RESOLVER_CONFIG = SearchResolverConfig(
    auto_fields=True,
    disable_aggregate_extrapolation=True,
    fields_acl=FieldsACL(functions={"elapsed_if"}),
)

# Matches a query that is exactly one positive conversation ID filter. Keeping this
# predicate in WHERE lets Snuba use its indexed ai_conversation_id column.
_CONVERSATION_ID_LOOKUP_RE = re.compile(r'^gen_ai\.conversation\.id:(?:"[^"]+"|(?![!<>=\[\]])\S+)$')


def is_conversation_id_lookup(query: str) -> bool:
    return bool(_CONVERSATION_ID_LOOKUP_RE.match(query.strip()))


# A quoted tree value without wildcards: characters other than a quote, a backslash or
# `*`, and escape sequences such as `\*`.
_TREE_PREFIX = r'(?:[^"\\*]|\\.)+'
# Matches a query for a conversation's sub-conversations by `gen_ai.conversation.tree`:
# all descendants (`gen_ai.conversation.tree:"A~B~*"`), or only the direct children
# (that filter followed by `!gen_ai.conversation.tree:"A~B~*~*"`).
_CONVERSATION_TREE_LOOKUP_RE = re.compile(
    rf'^(?P<descendants>gen_ai\.conversation\.tree:"(?P<prefix>{_TREE_PREFIX})\*")'
    r'(?:\s+(?:AND\s+)?!gen_ai\.conversation\.tree:"(?P=prefix)\*~\*")?$'
)


# The one sort that doesn't depend on which of a conversation's spans are counted.
_SPAN_INDEPENDENT_SORT_EXPRESSIONS = {"gen_ai.conversation.id"}


def _get_tree_lookup_span_filter(query: str, sorts: Sequence[str] | None) -> str | None:
    """Return the span filter of a sub-conversation lookup, or None for other queries.

    Only spans that carry the tree are grouped then, so sorting by a total such as
    cost, or by the latest span, would leave out the conversation's other spans. Only
    lookups sorted by conversation ID filter spans first. Callers that don't say how
    they sort (`sorts` is None) keep grouping every span too, since they may filter or
    sort by totals themselves.
    """
    if sorts is None:
        return None
    match = _CONVERSATION_TREE_LOOKUP_RE.match(query.strip())
    if match is None:
        return None
    for sort in sorts:
        field = AI_CONVERSATIONS_FIELDS.get(sort.removeprefix("-"))
        if field is None or field[0] not in _SPAN_INDEPENDENT_SORT_EXPRESSIONS:
            return None
    return match["descendants"]


def is_conversation_tree_lookup(query: str, sorts: Sequence[str]) -> bool:
    """Whether the query is a sub-conversation lookup that filters spans before grouping."""
    return _get_tree_lookup_span_filter(query, sorts) is not None


def _nodes(node: Node, names: set[str], depth: int = 0) -> Iterator[Node]:
    """Yield requested parts of a parsed search query.

    For example, `(conversation.toolCalls:>0 OR conversation.errors:0)` is a `paren_group` containing two
    `filter` nodes and a `boolean_operator`. Asking for `filter` yields both filters.
    """
    # Only parenthesized search groups count toward this limit. Function calls do not.
    if node.expr_name == "paren_group":
        depth += 1
    if depth > 20:
        raise InvalidSearchQuery("Conversation query has too many nested groups.")
    if node.expr_name in names:
        # Treat a match as one unit. For example, asking for `filter` returns
        # `conversation.toolCalls:>0`, not its nested `search_key` and `operator` nodes.
        yield node
    else:
        for child in node.children:
            yield from _nodes(child, names, depth)


def _is_aggregate_alias(name: str) -> bool:
    """Return whether a name is a filterable aggregate alias, such as `conversation.totalCost`."""
    field = AI_CONVERSATIONS_FIELDS.get(name.strip('"'))
    # Conversation ID is a stored field. max(timestamp) aliases are only expanded
    # when sorting, not when filtering.
    return field is not None and field[0] not in {"gen_ai.conversation.id", "max(timestamp)"}


def _compile_alias_filter(condition: Node, key: Node, resolver: SearchResolver) -> str:
    """Replace a table alias with the EAP expression that calculates it.

    For example, `conversation.totalCost:>10` becomes
    ``sum_if(`gen_ai.operation.type:ai_client`,gen_ai.cost.total_tokens):>10``.
    """
    expression, alias = AI_CONVERSATIONS_FIELDS[key.text.strip('"')]
    query = condition.text.replace(key.text, expression, 1)
    if alias == "time_span":
        time_span_format = next(_nodes(condition, {"duration_format"}), None)
        if time_span_format is not None:
            time_span_value, unit = time_span_format.children[:2]
            try:
                milliseconds = parse_duration(time_span_value.text, unit.text)
            except InvalidQuery as error:
                raise InvalidSearchQuery(str(error)) from error
            query = query.replace(time_span_format.text, str(milliseconds), 1)
    terms = resolver.parse_search_query(query)
    if len(terms) != 1 or not isinstance(terms[0], AggregateFilter):
        raise InvalidSearchQuery(f"Invalid conversation aggregate filter: {condition.text}")
    term = terms[0]
    value = term.value.raw_value
    if not isinstance(value, (int, float)) or not isfinite(value):
        raise InvalidSearchQuery(f"Expected a finite numeric aggregate value: {condition.text}")
    # NOTE: Remove this conversion once EAP resolves aggregate filters in their result unit.
    # Timespan filters parse as milliseconds; elapsed_if returns seconds.
    if alias == "time_span":
        return f"{expression}:{term.operator}{value / 1000}"
    return term.to_query_string()


def _compile_condition(condition: Node, resolver: SearchResolver) -> str:
    """Make one condition apply to a whole conversation.

    For example, `gen_ai.tool.name:search` becomes
    ``count_if(`gen_ai.tool.name:search`,span.duration):>0``.
    Aggregate conditions already apply to the whole conversation, so they stay unchanged.
    """
    keys = list(_nodes(condition, {"aggregate_key", "search_key", "text_key"}))
    if keys:
        key = keys[0]
        if key.expr_name == "aggregate_key":
            # Keep aggregates such as `sum(span.duration):>10` unchanged.
            return condition.text
        if _is_aggregate_alias(key.text):
            return _compile_alias_filter(condition, key, resolver)
        if key.text == "has" and any(_is_aggregate_alias(k.text) for k in keys[1:]):
            raise InvalidSearchQuery("Use a numeric comparison for aggregate aliases.")

    # `!span.duration:>2s` means no span exceeds 2s. `span.duration:<=2s` only
    # needs one short span, so keep the predicate and handle negation separately.
    positive = condition.text
    # We wrap this text in backticks below. An input backtick could close that wrapper.
    if "`" in positive:
        raise InvalidSearchQuery("Literal backticks are not supported in conversation filters.")
    excluded = False
    if condition.expr_name == "filter":
        excluded = positive.startswith("!")
        positive = positive.removeprefix("!")
        # Both `!field:value` and `field:!=value` mean zero positive matches.
        if any(operator.text == "!=" for operator in _nodes(condition, {"operator"})):
            positive = positive.replace("!=", "", 1)
            excluded = not excluded
        if keys:
            field = AI_CONVERSATIONS_FIELDS.get(keys[0].text.strip('"'))
            if field and field[0] == "gen_ai.conversation.id":
                # Replace UI alias with stored span field.
                positive = positive.replace(keys[0].text, field[0], 1)
    return f"count_if(`{positive}`,span.duration):{'=0' if excluded else '>0'}"


def _compile_classifier_filter(condition: str, resolver: SearchResolver) -> str:
    """Compare a classifier's probability to its threshold.

    For example, `sentry.enrichment.agent_refused:true` becomes
    `(project.id:1 has:tags[sentry.enrichment.agent_refused,number]
    tags[sentry.enrichment.agent_refused,number]:>=0.8)`.
    """
    term = resolver.parse_search_query(condition)[0]
    if not isinstance(term, SearchFilter) or term.value.value not in ("true", "false"):
        raise InvalidSearchQuery(f"Classifier filters must be true or false: {condition}")
    key = term.key.name
    matched = term.value.value == "true"
    if term.operator == "!=":
        matched = not matched
    operator = ">=" if matched else "<"
    # Snuba reads a missing number as 0. Without `has`, a result that doesn't have this
    # attribute would be read as 0 < 0.8, which is true, and would match by mistake.
    filters = [
        f"(project.id:{classifier.project_id} has:tags[{key},number] tags[{key},number]:{operator}"
        f"{resolve_classifier_definition(classifier).binary_threshold})"
        for classifier in TelemetryClassifier.objects.filter(
            project__in=resolver.params.projects,
            dataset=Dataset.CONVERSATION,
            result_attribute=key.removeprefix(RESULT_ATTRIBUTE_PREFIX),
        )
        if has_valid_definition(classifier)
    ]
    if not filters:
        raise InvalidSearchQuery(f"No classifier in the selected projects writes to {key}.")
    return " OR ".join(filters)


def _has_classifier_filter(node: Node) -> bool:
    keys = _nodes(node, {"aggregate_key", "search_key", "text_key"})
    return any(key.text.startswith(RESULT_ATTRIBUTE_PREFIX) for key in keys)


def _group_classifier_filters(group: Node) -> Iterator[list[Node]]:
    """Yield classifier filters, keeping the ones joined by OR together.

    `a AND (b OR c)` yields `[a]` and `[b, c]`.
    """
    names = {"filter", "free_text", "or_operator", "paren_group"}
    nodes = [node for child in group.children for node in _nodes(child, names)]
    classifiers = [node for node in nodes if _has_classifier_filter(node)]
    or_count = sum(node.expr_name == "or_operator" for node in nodes)

    if not or_count:
        for node in classifiers:
            if node.expr_name == "paren_group":
                yield from _group_classifier_filters(node)
            else:
                yield [node]
    elif classifiers:
        only_ors = ["filter", "or_operator"] * or_count + ["filter"]
        if [node.expr_name for node in nodes] != only_ors or len(classifiers) <= or_count:
            # Cross-trace filters always have to match, so this OR would silently behave like AND.
            raise InvalidSearchQuery("Classifier filters can only be in an OR with each other.")
        yield classifiers


def split_classifier_filters(query: str, resolver: SearchResolver) -> tuple[str, list[str]]:
    """Move classifier filters out of a query, to run them as cross-trace filters."""
    try:
        groups = list(_group_classifier_filters(event_search_grammar.parse(query)))
    except (ParseError, RecursionError):
        return query, []  # compile_conversation_query reports malformed queries.

    filters = []
    for nodes in reversed(groups):
        filters.append(" OR ".join(_compile_classifier_filter(n.text, resolver) for n in nodes))
        # Always true, so the operators around the filter stay valid.
        query = f"{query[: nodes[0].start]}count():>0{query[nodes[-1].end :]}"
    return query, filters


def compile_conversation_query(
    query: str, resolver: SearchResolver, sorts: Sequence[str] | None = None
) -> str:
    """Turn span filters into conversation filters while keeping Boolean logic.

    For example, `gen_ai.tool.name:search OR conversation.errors:>0` can match either
    any search span or the conversation's error total.

    `sorts` are the sorts the conversations will be ordered by. Only callers that pass
    them get the sub-conversation lookup's span filter.
    """
    conversation_scope = "has:gen_ai.conversation.id has:gen_ai.operation.type"
    if is_conversation_id_lookup(query):
        return f"{conversation_scope} AND ({query.strip()})"
    if tree_span_filter := _get_tree_lookup_span_filter(query, sorts):
        # Otherwise every conversation in scope is grouped before HAVING checks its tree.
        # Every span the HAVING terms count, grandchildren included, matches the
        # descendant filter, so filtering spans by it first returns the same conversations.
        # Returned totals are recomputed over all of their spans.
        conversation_scope = f"{conversation_scope} {tree_span_filter}"

    try:
        conditions = list(_nodes(event_search_grammar.parse(query), {"filter", "free_text"}))
    except (ParseError, RecursionError) as error:
        # Convert malformed input such as `(conversation.errors:0` into a 400.
        raise InvalidSearchQuery(
            "Invalid conversation query. Check parentheses and quoting."
        ) from error
    # Combine unchanged text with compiled conditions. For `a:1 OR b:2`, the slices
    # preserve ` OR ` while each condition gets replaced.
    parts: list[str] = []
    offset = 0
    for condition in conditions:
        parts.extend((query[offset : condition.start], _compile_condition(condition, resolver)))
        offset = condition.end
    parts.append(query[offset:])
    group_query = "".join(parts).strip()

    return f"{conversation_scope} AND ({group_query})" if group_query else conversation_scope
