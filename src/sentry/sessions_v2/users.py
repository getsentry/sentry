"""Reads of the Users page: people as their sessions and error events show them.

A user is every session row carrying their `user.id`, plus the error events (occurrences) that
carry it. One search bar filters them, so a query is split three ways:

- **session terms** (`release:1.0`, `os.name:Windows`, `flags.x:true`, ...) filter session rows;
- **user terms** (`sessions:>5`, `crashed:>0`, `errors:>3`) filter the per-user aggregates;
- **error terms** (`error.type:TypeError`, `level:fatal`, `user.email:a@b.com`) keep the users
  with a matching error event.

Error terms and user terms are joined to the session rows on the user in Snuba (a user join,
with the per-user count as its `aggregation_filter`), so no list of users is read for them.
Free text is matched against the user's id and the attributes people search by.
"""

from __future__ import annotations

import ipaddress
import logging
import math
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, TypedDict

from sentry.api.event_search import (
    AggregateFilter,
    ParenExpression,
    SearchConfig,
    SearchFilter,
    parse_search_query,
)
from sentry.exceptions import InvalidSearchQuery
from sentry.search.eap.constants import VALID_GRANULARITIES
from sentry.search.eap.occurrences.query_utils import build_escaped_term_filter
from sentry.search.eap.sessions.state import mentions_classifier
from sentry.search.eap.types import AdditionalQueries, FieldsACL, SearchResolverConfig
from sentry.search.events.types import SnubaParams
from sentry.sessions_v2.marker_evaluation import (
    applicable_markers,
    session_marker_column,
    valid_markers,
)
from sentry.sessions_v2.models import HealthMarkerKind
from sentry.sessions_v2.query import SessionVerdict, normalize_session_id, serialize_verdict
from sentry.snuba import rpc_dataset_common
from sentry.snuba.occurrences_rpc import Occurrences
from sentry.snuba.referrer import Referrer
from sentry.snuba.sessions_rpc import SessionAdditionalQueries, Sessions, UserJoin

logger = logging.getLogger(__name__)

# Aggregates over a user's session rows.
UNHEALTHY_QUERY = "session.status:[errored,crashed,abnormal,unhandled] OR session.errors:>0"
SESSIONS = "count_unique(session.id)"
UNHEALTHY = f"count_unique_if(`{UNHEALTHY_QUERY}`,session.id)"
CRASHED = "count_unique_if(`session.status:crashed`,session.id)"
ERRORED = "count_unique_if(`session.errors:>0`,session.id)"
FIRST_SEEN = "min(session.started)"
LAST_SEEN = "max(session.timestamp)"
RELEASES = "count_unique(release)"
USERS = "count_unique(user.id)"
UNHEALTHY_USERS = f"count_unique_if(`{UNHEALTHY_QUERY}`,user.id)"
CRASHED_USERS = "count_unique_if(`session.status:crashed`,user.id)"

# A user's latest value of each attribute shown in the table and the "who is this" panel.
LATEST_ATTRIBUTES: dict[str, str] = {
    "release": "release",
    "environment": "environment",
    "country": "user.geo.country_code",
    "os": "os.name",
    "browser": "browser.name",
    "device": "device.family",
    "sdk": "sentry.sdk.name",
    "lifecycle": "session.lifecycle",
    "mcpClient": "mcp.client.name",
    "email": "user.email",
    "username": "user.name",
}

# Per-user keys a query can compare, to the aggregate each is. `errors` (error events) comes
# from occurrences, so it is applied after the session read.
USER_KEYS: dict[str, str] = {
    "sessions": SESSIONS,
    "unhealthy": UNHEALTHY,
    "crashed": CRASHED,
    "errored": ERRORED,
    "releases": RELEASES,
}
ERROR_COUNT_KEY = "errors"

# Keys only error events carry: a term on one keeps the users with a matching event.
ERROR_KEYS = frozenset(
    {
        "error.type",
        "error.value",
        "error.mechanism",
        "error.handled",
        "level",
        "title",
        "message",
        "culprit",
        "transaction",
        "issue",
        "group_id",
        "platform",
        "http.url",
        "http.method",
        "user.ip",
        "user.email",
        "user.username",
        "user.name",
    }
)
# Free text is a contains match on each of these.
FREE_TEXT_SESSION_KEYS = (
    "user.id",
    "release",
    "os.name",
    "browser.name",
    "device.family",
    "user.geo.country_code",
    "mcp.client.name",
)
FREE_TEXT_ERROR_KEYS = ("user.email", "user.username")

# Per-user terms (`sessions:>5`, `crashed:>0`, `errors:>3`) are joined on the user in Snuba
# (`UserJoin`: Snuba's user join with an `aggregation_filter`), so no list of users is read.
# What a join can't say is read over the users it keeps, this many per query: whole emails and
# IPs, free text (session attributes OR error identity), and a count of matching sessions or
# errors that admits zero (`crashed:0`, `errors:<2`: a join only reaches users with a match).
# The chunks partition the users, so per-user and user counts add up exactly over them.
USER_CHUNK = 1000
# Per-user keys counted over the sessions matching a condition, to that condition.
USER_KEY_CONDITIONS: dict[str, str] = {
    "unhealthy": UNHEALTHY_QUERY,
    "crashed": "session.status:crashed",
    "errored": "session.errors:>0",
}
# Users read per page when listing every user a search keeps.
_PAGE = 10_000
# The most users such a search keeps; past it the stats cover the first of them, and say so.
MAX_SCOPED_USERS = 1_000_000
# A user is "active now" with a session update this recent.
ACTIVE_WINDOW = timedelta(minutes=5)
# A session row's sequence, to take the newest row of a session.
_SEQUENCE = "session.sequence"
# Users read per page of the list, to rank and sort on more than one page.
_RANK_POOL = 1000
# Releases read per chunk of users, to add up the top 10 across chunks.
_RELEASE_POOL = 100

_CONFIG = SearchResolverConfig(
    auto_fields=False,
    disable_aggregate_extrapolation=True,
    fields_acl=FieldsACL(functions={"last", "first", "collect_unique"}),
)
_ERROR_CONFIG = SearchResolverConfig(disable_aggregate_extrapolation=True)
_PARSER_CONFIG = SearchConfig(numeric_keys={*USER_KEYS, ERROR_COUNT_KEY})

UserSort = Literal[
    "affected", "lastSeen", "firstSeen", "sessions", "errors", "unhealthy", "crashed"
]
USER_SORTS: tuple[UserSort, ...] = (
    "affected",
    "lastSeen",
    "firstSeen",
    "sessions",
    "errors",
    "unhealthy",
    "crashed",
)
DEFAULT_USER_SORT: UserSort = "affected"

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


@dataclass
class UserQuery:
    """A Users search, split by where each part is answered."""

    sessions: list[str] = field(default_factory=list)
    having: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # The per-user terms (`sessions:>5`) as (key, operator, value), and aggregate filters typed
    # as they are (`count_unique(release):>2`): what `having` says, for the user joins.
    user_terms: list[tuple[str, str, float]] = field(default_factory=list)
    raw_having: list[str] = field(default_factory=list)
    # `errors:>3` style comparisons on error event counts.
    error_counts: list[tuple[str, float]] = field(default_factory=list)
    # Free text: matches the user's id and attributes on sessions, or identity on errors.
    free_text: list[str] = field(default_factory=list)
    # Whole emails and IPs typed: matched exactly on identity keys.
    identities: list[str] = field(default_factory=list)
    # A query the parser couldn't split (OR, parentheses): run on sessions as it is.
    raw: str | None = None

    @property
    def session_query(self) -> str:
        return self.raw if self.raw is not None else " ".join(self.sessions)

    @property
    def needs_error_users(self) -> bool:
        return bool(self.errors or self.identities or self.error_counts)

    @property
    def is_filtered(self) -> bool:
        return bool(
            self.sessions
            or self.having
            or self.errors
            or self.error_counts
            or self.free_text
            or self.identities
            or self.raw
        )


def _term(search_filter: SearchFilter) -> str:
    """A filter back as query syntax the resolvers read."""
    key = search_filter.key.name
    operator = search_filter.operator
    value = search_filter.value.raw_value
    negated = operator in ("!=", "NOT IN")
    prefix = "!" if negated else ""
    if value == "" and operator in ("=", "!="):
        # The parser reads `has:key` as `key != ""` and `!has:key` as `key = ""`.
        return f"has:{key}" if negated else f"!has:{key}"
    if isinstance(value, (list, tuple)):
        values = ",".join(_quote(str(v)) for v in value)
        return f"{prefix}{key}:[{values}]"
    if operator in (">", "<", ">=", "<="):
        return f"{key}:{operator}{_number(value)}"
    return f"{prefix}{key}:{_quote(str(value))}"


def _quote(value: str) -> str:
    if re.search(r'[\s"(),\[\]]', value) or value == "":
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _number(value: Any) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number)


def _comparison(operator: str, value: Any) -> str:
    """A HAVING comparison, `>3`, from a filter's operator and value."""
    if operator == "=":
        return _number(value)
    if operator == "!=":
        raise InvalidSearchQuery("Per-user counts compare with >, <, >=, <= or =.")
    return f"{operator}{_number(value)}"


def parse_user_query(query: str) -> UserQuery:
    """Splits a Users search into session, per-user and error terms."""
    parsed = UserQuery()
    query = query.strip()
    if not query:
        return parsed
    tokens = parse_search_query(query, config=_PARSER_CONFIG)
    if any(isinstance(token, (str, ParenExpression)) for token in tokens):
        # A boolean query is kept on session rows whole rather than split wrongly.
        parsed.raw = query
        return parsed

    for token in tokens:
        if isinstance(token, AggregateFilter):
            parsed.having.append(token.to_query_string())
            parsed.raw_having.append(token.to_query_string())
            continue
        if not isinstance(token, SearchFilter):
            continue
        key = token.key.name
        if key == "message" and not token.value.is_wildcard():
            for word in str(token.value.raw_value).split():
                if _EMAIL.match(word) or _is_ip(word):
                    parsed.identities.append(word)
                else:
                    parsed.free_text.append(word)
            continue
        if key in USER_KEYS:
            parsed.having.append(
                f"{USER_KEYS[key]}:{_comparison(token.operator, token.value.raw_value)}"
            )
            parsed.user_terms.append(
                (key, token.operator, float(token.value.raw_value))  # type: ignore[arg-type]
            )
        elif key == ERROR_COUNT_KEY:
            parsed.error_counts.append(
                (token.operator, float(token.value.raw_value))  # type: ignore[arg-type]
            )
        elif key in ERROR_KEYS:
            parsed.errors.append(_term(token))
        else:
            parsed.sessions.append(_term(token))
    return parsed


def _contains(key: str, word: str) -> str:
    escaped = word.replace("\\", "\\\\").replace("*", "\\*").replace('"', '\\"')
    return f'{key}:"*{escaped}*"'


def _free_text_session_query(words: Sequence[str]) -> str:
    """Each word matching any of the searchable attributes, as one boolean query."""
    parts = []
    for word in words:
        ors = " OR ".join(_contains(key, word) for key in FREE_TEXT_SESSION_KEYS)
        parts.append(f"({ors})")
    return " ".join(parts)


def _snuba_params(params: SnubaParams, **changes: Any) -> SnubaParams:
    copied = params.copy()
    for name, value in changes.items():
        setattr(copied, name, value)
    return copied


def _run_sessions(
    params: SnubaParams,
    query: str,
    columns: list[str],
    orderby: list[str] | None,
    limit: int,
    referrer: str,
    offset: int = 0,
    occurrences: Sequence[str] = (),
    joins: Sequence[UserJoin] = (),
) -> list[dict[str, Any]]:
    """A table query on session rows grouped as asked, without the per-session grouping step:
    `user.id` is the same on every row of a session, so grouping rows by user counts right.

    `occurrences` keeps the rows of users with an error event matching each query, and `joins`
    the rows of users each user join keeps: Snuba joins them on the user, server-side, with no
    list of users."""
    resolver = Sessions.get_resolver(params, _CONFIG)
    response = Sessions._run_table_query(
        rpc_dataset_common.TableQuery(
            query_string=query,
            selected_columns=columns,
            orderby=orderby,
            offset=offset,
            limit=limit,
            referrer=referrer,
            sampling_mode="HIGHEST_ACCURACY",
            resolver=resolver,
            additional_queries=_joined(occurrences, joins),
        ),
        debug=params.debug,
    )
    return response.get("data", [])


def _joined(occurrences: Sequence[str], joins: Sequence[UserJoin] = ()) -> AdditionalQueries | None:
    if joins:
        return SessionAdditionalQueries(occurrences=list(occurrences) or None, users=list(joins))
    return AdditionalQueries(occurrences=list(occurrences)) if occurrences else None


def _run_errors(
    params: SnubaParams,
    query: str,
    columns: list[str],
    orderby: list[str] | None,
    limit: int,
    referrer: str,
    offset: int = 0,
) -> list[dict[str, Any]]:
    response = Occurrences.run_table_query(
        params=params,
        query_string=query,
        selected_columns=columns,
        orderby=orderby,
        offset=offset,
        limit=limit,
        referrer=referrer,
        config=_ERROR_CONFIG,
        sampling_mode="HIGHEST_ACCURACY",
    )
    return response.get("data", [])


def _all_user_ids(run_page: Callable[[int, int], list[dict[str, Any]]]) -> list[str]:
    """Every `user.id` a query grouped by user returns, page by page."""
    out: dict[str, None] = {}
    offset = 0
    while True:
        rows = run_page(offset, _PAGE)
        for row in rows:
            if row.get("user.id"):
                out[str(row["user.id"])] = None
        if len(rows) < _PAGE or len(out) > MAX_SCOPED_USERS:
            break
        offset += _PAGE
    return list(out)


def _session_user_ids(
    params: SnubaParams,
    query: str,
    occurrences: Sequence[str] = (),
    joins: Sequence[UserJoin] = (),
) -> list[str]:
    return _all_user_ids(
        lambda offset, limit: _run_sessions(
            params,
            query,
            ["user.id", SESSIONS],
            ["user.id"],
            limit,
            Referrer.API_SESSIONS_V2_USERS_LIST.value,
            offset=offset,
            occurrences=occurrences,
            joins=joins,
        )
    )


def _error_user_ids_where(params: SnubaParams, query: str) -> list[str]:
    return _all_user_ids(
        lambda offset, limit: _run_errors(
            params,
            query,
            ["user.id", "count()"],
            ["user.id"],
            limit,
            Referrer.API_SESSIONS_V2_USERS_ERRORS.value,
            offset=offset,
        )
    )


@dataclass
class UserScope:
    """The users a search keeps, as session-row queries.

    - `query`: the session rows (`has:user.id` and the session terms);
    - `occurrences`: error terms, answered by Snuba's server-side join on the user;
    - `joins`: per-user terms (`sessions:>5`, `crashed:>0`, `errors:>3`), each a user join
      with an `aggregation_filter`, answered in Snuba too;
    - `user_ids`: the users a search keeps that no query can say, every one of them (whole
      emails and IPs, free text, a per-user count that admits zero): the reads run over
      chunks of at most `USER_CHUNK` of them, which partition the users, so counts of users
      add up exactly.
    - `truncated`: more than `MAX_SCOPED_USERS` matched; the reads cover the first of them.
    """

    query: str
    occurrences: list[str] = field(default_factory=list)
    joins: list[UserJoin] = field(default_factory=list)
    user_ids: list[str] | None = None
    truncated: bool = False

    def queries(self) -> list[str]:
        """One session-row query per chunk of users, or the query itself."""
        if self.user_ids is None:
            return [self.query]
        return [
            f"{self.query} {build_escaped_term_filter('user.id', chunk)}"
            for chunk in _chunks(self.user_ids, USER_CHUNK)
        ]

    def narrow(self, found: Sequence[str]) -> None:
        if len(found) > MAX_SCOPED_USERS:
            self.truncated = True
            found = list(found)[:MAX_SCOPED_USERS]
        if self.user_ids is None:
            self.user_ids = sorted(found)
        else:
            keep = set(found)
            self.user_ids = [user for user in self.user_ids if user in keep]


def _chunks(values: Sequence[str], size: int) -> list[list[str]]:
    return [list(values[start : start + size]) for start in range(0, len(values), size)]


def _excludes_zero(terms: Sequence[tuple[str, float]]) -> bool:
    """Whether a user with no matching item fails the terms: then the users who pass are
    among those a join reaches (those with a match)."""
    return any(not _compare(0, operator, value) for operator, value in terms)


def _range(params: SnubaParams) -> tuple[float | None, float | None]:
    return (
        params.start.timestamp() if params.start else None,
        params.end.timestamp() if params.end else None,
    )


def _user_term_joins(
    params: SnubaParams, parsed: UserQuery, scope_query: str
) -> tuple[list[UserJoin], list[str]]:
    """The per-user terms as user joins over the sessions (in their last state, as a read
    grouped by user counts them), and the HAVING terms a join can't say, left for a list:
    a count of matching sessions that admits zero (`crashed:0`, `releases:<1`) and an
    aggregate filter typed as it is."""
    since, until = _range(params)
    by_key: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for key, operator, value in parsed.user_terms:
        by_key[key].append((operator, value))
    joins: list[UserJoin] = []
    left: list[str] = list(parsed.raw_having)
    for key, terms in by_key.items():
        having = " ".join(f"{USER_KEYS[key]}:{_comparison(op, value)}" for op, value in terms)
        if key in USER_KEY_CONDITIONS:
            if not _excludes_zero(terms):
                left.append(having)
                continue
            query = f"{scope_query} ({USER_KEY_CONDITIONS[key]})"
            having = " ".join(f"{SESSIONS}:{_comparison(op, value)}" for op, value in terms)
        elif key == "releases" and not _excludes_zero(terms):
            left.append(having)
            continue
        else:
            # Every user the scope keeps has a session matching it: `sessions:<2` admits no
            # user with none.
            query = scope_query
        joins.append(UserJoin("sessions", query, having, since, until))
    return joins, left


def build_user_scope(
    params: SnubaParams, parsed: UserQuery, with_having: bool = True
) -> UserScope | None:
    """The users a Users search keeps, with no cap on how many; None when nobody matches.

    Per-user terms (`sessions:>5`, `crashed:>0`, `errors:>3`) become user joins Snuba
    answers with an `aggregation_filter`, so they read no list of users. `with_having` also
    applies them: a read grouped by user applies them itself, as HAVING."""
    parts = ["has:user.id"]
    session_query = parsed.session_query
    if session_query:
        parts.append(f"({session_query})" if parsed.raw is not None else session_query)
    scope = UserScope(query=" ".join(parts))
    since, until = _range(params)

    if parsed.error_counts and _excludes_zero(parsed.error_counts):
        # Users whose matching error events compare as asked: joined on the user, the count
        # as the join's HAVING.
        scope.joins.append(
            UserJoin(
                "occurrences",
                " ".join(parsed.errors),
                " ".join(f"count():{_comparison(op, v)}" for op, v in parsed.error_counts),
                since,
                until,
            )
        )
    elif parsed.error_counts:
        # A count of error events per user: every user with a matching event, then those whose
        # count compares as asked.
        query = " ".join(["has:user.id", *parsed.errors])
        scope.narrow(
            _error_counts_matching(
                params, query, parsed.error_counts, _error_user_ids_where(params, query)
            )
        )
    elif parsed.errors:
        # Users with a matching error event: joined server-side, no list.
        scope.occurrences.append(" ".join(parsed.errors))

    for identity in parsed.identities:
        key = "user.ip" if _is_ip(identity) else "user.email"
        identity_users = set(
            _error_user_ids_where(
                params, f"has:user.id {build_escaped_term_filter(key, [identity])}"
            )
        )
        try:
            identity_users |= set(
                _session_user_ids(
                    params, f"has:user.id {build_escaped_term_filter(key, [identity])}"
                )
            )
        except InvalidSearchQuery:
            pass
        # The id itself may be the email typed.
        identity_users.add(identity)
        scope.narrow(sorted(identity_users))

    if parsed.free_text:
        # Each word in a session attribute, or in the user's identity on an error event.
        text_users = set(
            _session_user_ids(params, f"has:user.id {_free_text_session_query(parsed.free_text)}")
        )
        text_users |= _free_text_user_ids(params, parsed.free_text)
        scope.narrow(sorted(text_users))

    if with_having and parsed.having:
        joins: list[UserJoin]
        left: list[str]
        if mentions_classifier(scope.query):
            # A verdict term is answered on the session's rows, not the last state a join
            # reads: every per-user term is read as a list.
            joins, left = [], parsed.having
        else:
            joins, left = _user_term_joins(params, parsed, scope.query)
        scope.joins.extend(joins)
        if left:
            found = []
            for query in scope.queries():
                found.extend(
                    _session_user_ids(
                        params, _with_having(query, left), scope.occurrences, scope.joins
                    )
                )
            scope.user_ids = None
            scope.narrow(found)

    if scope.user_ids is not None and not scope.user_ids:
        return None
    return scope


def _error_counts_matching(
    params: SnubaParams,
    query: str,
    error_counts: Sequence[tuple[str, float]],
    users: Sequence[str],
) -> list[str]:
    """Of `users`, those whose error events compare as asked."""
    out = []
    for chunk in _chunks(users, USER_CHUNK):
        rows = _run_errors(
            params,
            f"{query} {build_escaped_term_filter('user.id', chunk)}",
            ["user.id", "count()"],
            None,
            len(chunk),
            Referrer.API_SESSIONS_V2_USERS_ERRORS.value,
        )
        for row in rows:
            count = float(row.get("count()") or 0)
            if row.get("user.id") and all(_compare(count, op, v) for op, v in error_counts):
                out.append(str(row["user.id"]))
    return out


def _compare(value: float, operator: str, target: float) -> bool:
    return {
        ">": value > target,
        "<": value < target,
        ">=": value >= target,
        "<=": value <= target,
        "=": value == target,
        "!=": value != target,
    }.get(operator, True)


def _free_text_user_ids(params: SnubaParams, words: Sequence[str]) -> set[str]:
    """Users whose email or username on an error event contains every word."""
    if not words:
        return set()
    parts = []
    for word in words:
        ors = " OR ".join(_contains(key, word) for key in FREE_TEXT_ERROR_KEYS)
        parts.append(f"({ors})")
    try:
        return set(_error_user_ids_where(params, " ".join(["has:user.id", *parts])))
    except InvalidSearchQuery:
        return set()


# The list.


class UserMarker(TypedDict):
    id: str
    name: str
    sessions: int


class UserListRow(TypedDict):
    userId: str
    email: str | None
    username: str | None
    sessions: int
    unhealthy: int
    crashed: int
    errored: int
    errors: int
    issues: int
    releases: int
    firstSeen: str | None
    lastSeen: str | None
    isNew: bool
    release: str | None
    environment: str | None
    country: str | None
    os: str | None
    browser: str | None
    device: str | None
    sdk: str | None
    lifecycle: str | None
    mcpClient: str | None
    markers: list[UserMarker]
    activity: list[int]


def _iso(seconds: Any) -> str | None:
    if seconds in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(float(seconds), UTC).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _int(value: Any) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _latest(column: str) -> str:
    return f"last({column},{LAST_SEEN_COLUMN})"


# `last()` ranks by the row's timestamp: a user's latest value across all their sessions.
LAST_SEEN_COLUMN = "session.timestamp"

_SORT_COLUMNS: dict[str, list[str]] = {
    "affected": [f"-{CRASHED}", f"-{UNHEALTHY}", f"-{LAST_SEEN}"],
    "lastSeen": [f"-{LAST_SEEN}"],
    "firstSeen": [f"-{FIRST_SEEN}"],
    "sessions": [f"-{SESSIONS}", f"-{LAST_SEEN}"],
    "unhealthy": [f"-{UNHEALTHY}", f"-{LAST_SEEN}"],
    "crashed": [f"-{CRASHED}", f"-{LAST_SEEN}"],
    # Sorted after reading error counts: rank the pool by unhealthy sessions first.
    "errors": [f"-{UNHEALTHY}", f"-{LAST_SEEN}"],
}


def activity_granularity(params: SnubaParams, buckets: int = 24) -> int:
    """The smallest valid granularity giving at most `buckets` points over the range."""
    assert params.start is not None and params.end is not None
    seconds = (params.end - params.start).total_seconds()
    for granularity in sorted(VALID_GRANULARITIES):
        if seconds / granularity <= buckets:
            return granularity
    return max(VALID_GRANULARITIES)


def _with_having(query: str, having: Sequence[str]) -> str:
    return " ".join([query, *having]).strip()


def _sort_by(rows: list[dict[str, Any]], orderby: Sequence[str]) -> None:
    """Rows of several reads sorted as one read would: each key descending (`-`) or not."""
    for order in reversed(orderby):
        column = order.removeprefix("-")
        rows.sort(key=lambda row: float(row.get(column) or 0), reverse=order.startswith("-"))


def fetch_users(
    params: SnubaParams,
    query: str,
    sort: UserSort,
    offset: int,
    limit: int,
) -> list[UserListRow]:
    """One page of users matching `query`, sorted by `sort`, with their headline numbers,
    latest attributes, markers tripped and activity."""
    parsed = parse_user_query(query)
    # Per-user terms are applied by the grouped read itself, as HAVING.
    scope = build_user_scope(params, parsed, with_having=False)
    if scope is None:
        return []

    columns = [
        "user.id",
        SESSIONS,
        UNHEALTHY,
        CRASHED,
        ERRORED,
        RELEASES,
        FIRST_SEEN,
        LAST_SEEN,
    ]
    sorts_by_errors = sort == "errors"
    queries = [_with_having(q, parsed.having) for q in scope.queries()]
    if sorts_by_errors or len(queries) > 1:
        # Error counts come from another dataset, and chunks of users are read apart: rank the
        # top `offset + limit` of every chunk (or a pool, by errors) and cut the page after.
        wanted = max(offset + limit, _RANK_POOL) if sorts_by_errors else offset + limit
        rows = []
        for chunk_query in queries:
            rows.extend(
                _run_sessions(
                    params,
                    chunk_query,
                    columns,
                    _SORT_COLUMNS[sort],
                    wanted,
                    Referrer.API_SESSIONS_V2_USERS_LIST.value,
                    occurrences=scope.occurrences,
                    joins=scope.joins,
                )
            )
        if not sorts_by_errors:
            _sort_by(rows, _SORT_COLUMNS[sort])
            rows = rows[offset : offset + limit]
    else:
        rows = _run_sessions(
            params,
            queries[0],
            columns,
            _SORT_COLUMNS[sort],
            limit,
            Referrer.API_SESSIONS_V2_USERS_LIST.value,
            offset=offset,
            occurrences=scope.occurrences,
            joins=scope.joins,
        )

    user_ids = [str(row["user.id"]) for row in rows if row.get("user.id")]
    if not user_ids:
        return []
    error_counts = fetch_user_error_counts(params, user_ids)
    if sorts_by_errors:
        rows.sort(
            key=lambda row: (
                error_counts.get(str(row["user.id"]), (0, 0))[0],
                float(row.get(LAST_SEEN) or 0),
            ),
            reverse=True,
        )
        rows = rows[offset : offset + limit]
        user_ids = [str(row["user.id"]) for row in rows]
        if not user_ids:
            return []

    latest = fetch_latest_attributes(params, user_ids)
    markers = fetch_user_markers(params, user_ids)
    activity = fetch_user_activity(params, user_ids)
    new_users = fetch_new_users(params, user_ids)

    out: list[UserListRow] = []
    for row in rows:
        user_id = str(row["user.id"])
        attributes = latest.get(user_id, {})
        errors, issues = error_counts.get(user_id, (0, 0))
        out.append(
            {
                "userId": user_id,
                "email": attributes.get("email"),
                "username": attributes.get("username"),
                "sessions": _int(row.get(SESSIONS)),
                "unhealthy": _int(row.get(UNHEALTHY)),
                "crashed": _int(row.get(CRASHED)),
                "errored": _int(row.get(ERRORED)),
                "errors": errors,
                "issues": issues,
                "releases": _int(row.get(RELEASES)),
                "firstSeen": _iso(row.get(FIRST_SEEN)),
                "lastSeen": _iso(row.get(LAST_SEEN)),
                "isNew": user_id in new_users,
                "release": attributes.get("release"),
                "environment": attributes.get("environment"),
                "country": attributes.get("country"),
                "os": attributes.get("os"),
                "browser": attributes.get("browser"),
                "device": attributes.get("device"),
                "sdk": attributes.get("sdk"),
                "lifecycle": attributes.get("lifecycle"),
                "mcpClient": attributes.get("mcpClient"),
                "markers": markers.get(user_id, []),
                "activity": activity.get(user_id, []),
            }
        )
    return out


def fetch_latest_attributes(
    params: SnubaParams, user_ids: Sequence[str]
) -> dict[str, dict[str, str | None]]:
    """Each user's latest value of the attributes people recognise them by."""
    if not user_ids:
        return {}
    columns = {name: _latest(column) for name, column in LATEST_ATTRIBUTES.items()}
    try:
        rows = _run_sessions(
            params,
            build_escaped_term_filter("user.id", list(user_ids)),
            ["user.id", *columns.values()],
            None,
            len(user_ids),
            Referrer.API_SESSIONS_V2_USERS_ATTRIBUTES.value,
        )
    except InvalidSearchQuery:
        # An attribute no session in range has: read them one at a time instead.
        rows = []
    out: dict[str, dict[str, str | None]] = {}
    for row in rows:
        out[str(row["user.id"])] = {name: _str(row.get(column)) for name, column in columns.items()}

    # Error events know who a user is when their sessions don't.
    missing = [
        user_id
        for user_id in user_ids
        if not (out.get(user_id, {}).get("email") or out.get(user_id, {}).get("username"))
    ]
    if missing:
        try:
            error_rows = _run_errors(
                params,
                build_escaped_term_filter("user.id", missing),
                ["user.id", "user.email", "user.username", "count()"],
                ["-count()"],
                len(missing) * 3,
                Referrer.API_SESSIONS_V2_USERS_ATTRIBUTES.value,
            )
        except Exception:
            logger.exception("sessions_v2.users.identity_failed")
            error_rows = []
        for row in error_rows:
            user = out.setdefault(str(row.get("user.id")), {})
            if not user.get("email") and _str(row.get("user.email")):
                user["email"] = _str(row.get("user.email"))
            if not user.get("username") and _str(row.get("user.username")):
                user["username"] = _str(row.get("user.username"))
    return out


def fetch_user_error_counts(
    params: SnubaParams, user_ids: Sequence[str]
) -> dict[str, tuple[int, int]]:
    """Each user's error events and the issues they are in."""
    if not user_ids:
        return {}
    try:
        rows = _run_errors(
            params,
            build_escaped_term_filter("user.id", list(user_ids)),
            ["user.id", "group_id", "count()"],
            None,
            len(user_ids) * 50,
            Referrer.API_SESSIONS_V2_USERS_ERRORS.value,
        )
    except Exception:
        # The list is still useful without error counts.
        logger.exception("sessions_v2.users.error_counts_failed")
        return {}
    events: dict[str, int] = defaultdict(int)
    issues: dict[str, set[int]] = defaultdict(set)
    for row in rows:
        user_id = _str(row.get("user.id"))
        if user_id is None:
            continue
        events[user_id] += _int(row.get("count()"))
        if row.get("group_id") not in (None, ""):
            issues[user_id].add(_int(row["group_id"]))
    return {user_id: (count, len(issues[user_id])) for user_id, count in events.items()}


def fetch_user_markers(params: SnubaParams, user_ids: Sequence[str]) -> dict[str, list[UserMarker]]:
    """The session health markers each user's sessions tripped, with how many sessions each.

    Markers that only restate a session's status are left out: the table already counts
    crashed and unhealthy sessions. Classifiers count too: a verdict is a row of the session it
    is about, carrying the session's `user.id` (`sentry.telemetry_classifiers.sessions`). Saved
    conversation markers, which run over enrichment rows with no user, are left out."""
    organization = params.organization
    if not user_ids or organization is None:
        return {}
    markers = [
        marker
        for marker in valid_markers(params, applicable_markers(organization, params.project_ids))
        if marker.kind != HealthMarkerKind.CONVERSATION
    ]
    if not markers:
        return {}
    columns = {marker.id: session_marker_column(marker) for marker in markers}
    try:
        rows = _run_sessions(
            params,
            build_escaped_term_filter("user.id", list(user_ids)),
            ["user.id", *columns.values()],
            None,
            len(user_ids),
            Referrer.API_SESSIONS_V2_USERS_MARKERS.value,
        )
    except Exception:
        logger.exception("sessions_v2.users.markers_failed")
        return {}
    out: dict[str, list[UserMarker]] = {}
    for row in rows:
        hits: list[UserMarker] = []
        for marker in markers:
            count = _int(row.get(columns[marker.id]))
            if count > 0:
                hits.append({"id": marker.id, "name": marker.name, "sessions": count})
        out[str(row["user.id"])] = hits
    return out


def fetch_user_activity(params: SnubaParams, user_ids: Sequence[str]) -> dict[str, list[int]]:
    """Sessions per bucket over the range, per user, for the table's sparkline."""
    if not user_ids:
        return {}
    series_params = _snuba_params(params, granularity_secs=activity_granularity(params))
    try:
        results = Sessions.run_top_events_timeseries_query(
            params=series_params,
            query_string=build_escaped_term_filter("user.id", list(user_ids)),
            y_axes=[SESSIONS],
            raw_groupby=["user.id"],
            orderby=[f"-{SESSIONS}"],
            limit=len(user_ids),
            include_other=False,
            referrer=Referrer.API_SESSIONS_V2_USERS_ACTIVITY.value,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
    except Exception:
        logger.exception("sessions_v2.users.activity_failed")
        return {}
    out: dict[str, list[int]] = {}
    for key, result in results.items():
        data = result.data.get("data", []) if hasattr(result, "data") else []
        out[str(key)] = [_int(point.get(SESSIONS)) for point in data]
    return out


def fetch_new_users(params: SnubaParams, user_ids: Sequence[str]) -> set[str]:
    """The users first seen in range: none of their sessions started before it, as far back
    as the range is long."""
    assert params.start is not None and params.end is not None
    if not user_ids:
        return set()
    before = _snuba_params(
        params, start=params.start - (params.end - params.start), end=params.start
    )
    try:
        rows = _run_sessions(
            before,
            build_escaped_term_filter("user.id", list(user_ids)),
            ["user.id", SESSIONS],
            None,
            len(user_ids),
            Referrer.API_SESSIONS_V2_USERS_LIST.value,
        )
    except Exception:
        logger.exception("sessions_v2.users.new_users_failed")
        return set()
    returning = {str(row["user.id"]) for row in rows if row.get("user.id")}
    return set(user_ids) - returning


# Stats.


class SeriesPoint(TypedDict):
    timestamp: int
    users: int
    affected: int
    crashed: int


class ReleaseAdoption(TypedDict):
    release: str
    users: int
    share: float
    crashFreeUsers: float | None
    healthyUsers: float | None


class ActivePoint(TypedDict):
    timestamp: int
    users: int


class UserStats(TypedDict):
    users: int
    newUsers: int
    returningUsers: int
    affectedUsers: int
    crashedUsers: int
    activeNow: int
    activeSeries: list[ActivePoint]
    series: list[SeriesPoint]
    interval: int
    releases: list[ReleaseAdoption]
    # More users matched than are read (MAX_SCOPED_USERS): the numbers cover the first of them.
    narrowed: bool


def _count_users(
    params: SnubaParams,
    query: str,
    occurrences: Sequence[str] = (),
    joins: Sequence[UserJoin] = (),
) -> dict[str, int]:
    rows = _run_sessions(
        params,
        query,
        [USERS, UNHEALTHY_USERS, CRASHED_USERS],
        None,
        1,
        Referrer.API_SESSIONS_V2_USERS_STATS.value,
        occurrences=occurrences,
        joins=joins,
    )
    row = rows[0] if rows else {}
    return {
        "users": _int(row.get(USERS)),
        "affected": _int(row.get(UNHEALTHY_USERS)),
        "crashed": _int(row.get(CRASHED_USERS)),
    }


def _count_returning(
    params: SnubaParams,
    before: SnubaParams,
    query: str,
    occurrences: Sequence[str],
    joins: Sequence[UserJoin] = (),
) -> int:
    """Of the users a query keeps in range, how many had a session in `before` too, as one
    count: the sessions that started in range, joined on the user to those that started in
    `before`, with no list of users.

    Snuba bounds a join's items by the request's range, so the request spans both windows and
    the outer sessions are held to the range by their start (`session.timestamp`, on the last
    state). Every other join carries its own bounds, so the wider request changes nothing for
    them; error terms become joins bounded to the range for the same reason."""
    assert params.start is not None and params.end is not None
    assert before.start is not None and before.end is not None
    since, until = params.start.timestamp(), params.end.timestamp()
    bounded = [
        *joins,
        *(UserJoin("occurrences", errors, "", since, until) for errors in occurrences),
        UserJoin("sessions", "has:user.id", "", before.start.timestamp(), before.end.timestamp()),
    ]
    response = Sessions.run_last_state_table_query(
        params=_snuba_params(params, start=before.start),
        query_string=query,
        state_query=f"session.timestamp:>={_number(since)}",
        selected_columns=[USERS],
        orderby=None,
        offset=0,
        limit=1,
        referrer=Referrer.API_SESSIONS_V2_USERS_STATS.value,
        config=_CONFIG,
        additional_queries=_joined((), bounded),
    )
    rows = response.get("data", [])
    return _int(rows[0].get(USERS)) if rows else 0


def fetch_user_stats(params: SnubaParams, query: str, interval: int | None) -> UserStats:
    """Who the users in range are: how many, new and returning, how many hit an error or a
    crash, how many are active now, over time, and by release.

    Every user the search keeps is counted. Error terms are joined to the session rows on the
    user in Snuba; what can't be joined (per-user counts, `errors:>N`, identities typed) is
    read over chunks of the users it keeps, which partition them, so counts add up exactly.
    `narrowed` is set only when a search keeps more than MAX_SCOPED_USERS users."""
    assert params.start is not None and params.end is not None
    parsed = parse_user_query(query)
    scope = build_user_scope(params, parsed)
    granularity = interval if interval in VALID_GRANULARITIES else None
    granularity = granularity or activity_granularity(params, 48)
    empty: UserStats = {
        "users": 0,
        "newUsers": 0,
        "returningUsers": 0,
        "affectedUsers": 0,
        "crashedUsers": 0,
        "activeNow": 0,
        "activeSeries": [],
        "series": [],
        "interval": granularity,
        "releases": [],
        "narrowed": False,
    }
    if scope is None:
        return empty
    queries = scope.queries()
    occurrences = scope.occurrences
    joins = scope.joins

    totals = {"users": 0, "affected": 0, "crashed": 0}
    for chunk_query in queries:
        for key, value in _count_users(params, chunk_query, occurrences, joins).items():
            totals[key] += value
    if joins and not totals["users"]:
        # Nobody matches: the same empty answer as a search whose list of users is empty.
        return empty

    # Returning users had a session in the window just before as well.
    length = params.end - params.start
    before = _snuba_params(params, start=params.start - length, end=params.start)
    returning = sum(
        _count_returning(params, before, chunk_query, occurrences, joins) for chunk_query in queries
    )

    series_by_time: dict[int, SeriesPoint] = {}
    for chunk_query in queries:
        try:
            result = Sessions.run_timeseries_query(
                params=_snuba_params(params, granularity_secs=granularity),
                query_string=chunk_query,
                y_axes=[USERS, UNHEALTHY_USERS, CRASHED_USERS],
                referrer=Referrer.API_SESSIONS_V2_USERS_STATS.value,
                config=_CONFIG,
                sampling_mode="HIGHEST_ACCURACY",
                additional_queries=_joined(occurrences, joins),
            )
        except InvalidSearchQuery:
            logger.info("sessions_v2.users.series_invalid")
            continue
        for point in result.data.get("data", []):
            timestamp = int(point["time"])
            entry = series_by_time.setdefault(
                timestamp, {"timestamp": timestamp, "users": 0, "affected": 0, "crashed": 0}
            )
            entry["users"] += _int(point.get(USERS))
            entry["affected"] += _int(point.get(UNHEALTHY_USERS))
            entry["crashed"] += _int(point.get(CRASHED_USERS))
    series = [series_by_time[timestamp] for timestamp in sorted(series_by_time)]

    active_now, active_series = fetch_active_users(params, queries, occurrences, joins)

    # Per release: users, and the healthy and crash-free share of them, summed over chunks.
    by_release: dict[str, dict[str, int]] = {}
    for chunk_query in queries:
        rows = _run_sessions(
            params,
            f"{chunk_query} has:release",
            ["release", USERS, UNHEALTHY_USERS, CRASHED_USERS],
            [f"-{USERS}"],
            _RELEASE_POOL,
            Referrer.API_SESSIONS_V2_USERS_STATS.value,
            occurrences=occurrences,
            joins=joins,
        )
        for row in rows:
            release = _str(row.get("release"))
            if release is None:
                continue
            counted = by_release.setdefault(release, {"users": 0, "affected": 0, "crashed": 0})
            counted["users"] += _int(row.get(USERS))
            counted["affected"] += _int(row.get(UNHEALTHY_USERS))
            counted["crashed"] += _int(row.get(CRASHED_USERS))
    releases: list[ReleaseAdoption] = []
    # Ties by name, so the order doesn't depend on how Snuba returned them.
    for release, counts in sorted(
        by_release.items(), key=lambda item: (-item[1]["users"], item[0])
    )[:10]:
        users = counts["users"]
        releases.append(
            {
                "release": release,
                "users": users,
                "share": users / totals["users"] if totals["users"] else 0.0,
                "crashFreeUsers": 1 - counts["crashed"] / users if users else None,
                "healthyUsers": 1 - counts["affected"] / users if users else None,
            }
        )

    return {
        "users": totals["users"],
        "newUsers": max(totals["users"] - returning, 0),
        "returningUsers": returning,
        "affectedUsers": totals["affected"],
        "crashedUsers": totals["crashed"],
        "activeNow": active_now,
        "activeSeries": active_series,
        "series": series,
        "interval": granularity,
        "releases": releases,
        "narrowed": scope.truncated,
    }


def _rate(value: Any) -> float | None:
    if value is None:
        return None
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(rate) else rate


def fetch_active_users(
    params: SnubaParams,
    queries: Sequence[str],
    occurrences: Sequence[str] = (),
    joins: Sequence[UserJoin] = (),
) -> tuple[int, list[ActivePoint]]:
    """Users with a session update in the last few minutes, and active users per 5 minutes
    over the last hour, summed over the scope's queries. Read up to now whatever the page's
    range.

    A per-user term (`sessions:>5`) still means what it means on the page: over the page's
    range. Snuba bounds a join by the request's range, so with joins the requests span the
    page's range too, the rows are held to the live window by their own time, and each join
    carries its bounds (error terms to the live window, as without joins)."""
    now = datetime.now(UTC)
    live_start, hour_start = now - ACTIVE_WINDOW, now - timedelta(hours=1)
    extra = ""
    if joins:
        assert params.start is not None
        # 5-minute buckets over the widened range must stay within the RPC's bucket limit;
        # session rows are kept for 30 days, so nothing older is lost.
        wide_start = max(min(params.start, hour_start), now - timedelta(days=35))
        live = _snuba_params(params, start=wide_start, end=now, granularity_secs=None)
        hour = _snuba_params(params, start=wide_start, end=now, granularity_secs=5 * 60)
        joins = [
            *joins,
            *(
                UserJoin("occurrences", errors, "", live_start.timestamp(), now.timestamp())
                for errors in occurrences
            ),
        ]
        occurrences = ()
        extra = f"session.timestamp:>={_number(int(hour_start.timestamp()))}"
        live_extra = f"session.timestamp:>={_number(int(live_start.timestamp()))}"
    else:
        live = _snuba_params(params, start=live_start, end=now, granularity_secs=None)
        hour = _snuba_params(params, start=hour_start, end=now, granularity_secs=5 * 60)
        live_extra = ""
    active = 0
    by_time: dict[int, int] = {}
    for query in queries:
        try:
            rows = _run_sessions(
                live,
                f"{query} {live_extra}".strip(),
                [USERS],
                None,
                1,
                Referrer.API_SESSIONS_V2_USERS_ACTIVE.value,
                occurrences=occurrences,
                joins=joins,
            )
            active += _int(rows[0].get(USERS)) if rows else 0
        except InvalidSearchQuery:
            return 0, []
        try:
            result = Sessions.run_timeseries_query(
                params=hour,
                query_string=f"{query} {extra}".strip(),
                y_axes=[USERS],
                referrer=Referrer.API_SESSIONS_V2_USERS_ACTIVE.value,
                config=_CONFIG,
                sampling_mode="HIGHEST_ACCURACY",
                additional_queries=_joined(occurrences, joins),
            )
        except InvalidSearchQuery:
            continue
        for point in result.data.get("data", []):
            timestamp = int(point["time"])
            if joins and timestamp < hour_start.timestamp() - 5 * 60:
                continue
            by_time[timestamp] = by_time.get(timestamp, 0) + _int(point.get(USERS))
    series: list[ActivePoint] = [
        {"timestamp": timestamp, "users": users} for timestamp, users in sorted(by_time.items())
    ]
    return active, series


# One user.


class AttributeValue(TypedDict):
    key: str
    label: str
    value: str
    others: int


class UserIssue(TypedDict):
    groupId: int
    title: str | None
    events: int
    lastSeen: str | None


class UserDetail(TypedDict):
    userId: str
    sessions: int
    unhealthy: int
    crashed: int
    errored: int
    errors: int
    issues: list[UserIssue]
    firstSeen: str | None
    lastSeen: str | None
    isNew: bool
    who: list[AttributeValue]
    activity: list[SeriesPoint]
    interval: int
    markers: list[UserMarker]


# The "who is this" panel: each attribute's latest value and how many others the user had.
WHO_ATTRIBUTES: tuple[tuple[str, str], ...] = (
    ("user.email", "Email"),
    ("user.name", "Username"),
    ("release", "Release"),
    ("environment", "Environment"),
    ("user.geo.country_code", "Country"),
    ("os.name", "OS"),
    ("browser.name", "Browser"),
    ("device.family", "Device"),
    ("mcp.client.name", "MCP client"),
    ("sentry.sdk.name", "SDK"),
    ("session.lifecycle", "Session lifecycle"),
)
WHO_ERROR_ATTRIBUTES: tuple[tuple[str, str], ...] = (
    ("user.email", "Email"),
    ("user.username", "Username"),
    ("user.ip", "IP address"),
)


def fetch_user(params: SnubaParams, user_id: str) -> UserDetail | None:
    """One user: their numbers, who they are, their activity and the issues they hit."""
    user_filter = build_escaped_term_filter("user.id", [user_id])
    rows = _run_sessions(
        params,
        user_filter,
        ["user.id", SESSIONS, UNHEALTHY, CRASHED, ERRORED, FIRST_SEEN, LAST_SEEN],
        None,
        1,
        Referrer.API_SESSIONS_V2_USERS_DETAIL.value,
    )
    error_rows: list[dict[str, Any]] = []
    try:
        error_rows = _run_errors(
            params,
            user_filter,
            ["group_id", "title", "count()"],
            ["-count()"],
            50,
            Referrer.API_SESSIONS_V2_USERS_DETAIL.value,
        )
    except Exception:
        logger.exception("sessions_v2.users.issues_failed")
    if not rows and not error_rows:
        return None
    row = rows[0] if rows else {}

    issues: dict[int, UserIssue] = {}
    for error in error_rows:
        if error.get("group_id") in (None, ""):
            continue
        group_id = _int(error["group_id"])
        issue = issues.setdefault(
            group_id,
            {"groupId": group_id, "title": _str(error.get("title")), "events": 0, "lastSeen": None},
        )
        issue["events"] += _int(error.get("count()"))

    granularity = activity_granularity(params, 48)
    activity: list[SeriesPoint] = []
    try:
        result = Sessions.run_timeseries_query(
            params=_snuba_params(params, granularity_secs=granularity),
            query_string=user_filter,
            y_axes=[SESSIONS, UNHEALTHY, CRASHED],
            referrer=Referrer.API_SESSIONS_V2_USERS_DETAIL.value,
            config=_CONFIG,
            sampling_mode="HIGHEST_ACCURACY",
        )
        for point in result.data.get("data", []):
            activity.append(
                {
                    "timestamp": int(point["time"]),
                    "users": _int(point.get(SESSIONS)),
                    "affected": _int(point.get(UNHEALTHY)),
                    "crashed": _int(point.get(CRASHED)),
                }
            )
    except InvalidSearchQuery:
        logger.info("sessions_v2.users.activity_invalid")

    return {
        "userId": user_id,
        "sessions": _int(row.get(SESSIONS)),
        "unhealthy": _int(row.get(UNHEALTHY)),
        "crashed": _int(row.get(CRASHED)),
        "errored": _int(row.get(ERRORED)),
        "errors": sum(issue["events"] for issue in issues.values()),
        "issues": sorted(issues.values(), key=lambda issue: -issue["events"]),
        "firstSeen": _iso(row.get(FIRST_SEEN)),
        "lastSeen": _iso(row.get(LAST_SEEN)),
        "isNew": user_id in fetch_new_users(params, [user_id]),
        "who": fetch_who(params, user_id),
        "activity": activity,
        "interval": granularity,
        "markers": fetch_user_markers(params, [user_id]).get(user_id, []),
    }


def fetch_who(params: SnubaParams, user_id: str) -> list[AttributeValue]:
    """The latest value of each attribute across the user's sessions, and how many other
    values they had; email, username and IP from their error events when sessions lack them."""
    user_filter = build_escaped_term_filter("user.id", [user_id])
    columns: list[str] = []
    for key, _ in WHO_ATTRIBUTES:
        columns += [_latest(key), f"count_unique({key})"]
    try:
        rows = _run_sessions(
            params, user_filter, columns, None, 1, Referrer.API_SESSIONS_V2_USERS_DETAIL.value
        )
    except InvalidSearchQuery:
        rows = []
    row = rows[0] if rows else {}
    who: dict[str, AttributeValue] = {}
    for key, label in WHO_ATTRIBUTES:
        value = _str(row.get(_latest(key)))
        if value is None:
            continue
        who[label] = {
            "key": key,
            "label": label,
            "value": value,
            "others": max(_int(row.get(f"count_unique({key})")) - 1, 0),
        }

    try:
        error_rows = _run_errors(
            params,
            user_filter,
            [key for key, _ in WHO_ERROR_ATTRIBUTES] + ["count()"],
            ["-count()"],
            20,
            Referrer.API_SESSIONS_V2_USERS_DETAIL.value,
        )
    except Exception:
        logger.exception("sessions_v2.users.who_errors_failed")
        error_rows = []
    for key, label in WHO_ERROR_ATTRIBUTES:
        if label in who:
            continue
        values = [value for r in error_rows if (value := _str(r.get(key)))]
        if values:
            who[label] = {
                "key": key,
                "label": label,
                "value": values[0],
                "others": len(set(values)) - 1,
            }
    order = [label for _, label in WHO_ATTRIBUTES] + [label for _, label in WHO_ERROR_ATTRIBUTES]
    return sorted(who.values(), key=lambda value: order.index(value["label"]))


# A user's timeline.


class TimelineEntry(TypedDict):
    kind: Literal["session", "error", "feedback", "flag"]
    timestamp: str
    sessionId: str | None
    title: str
    detail: str | None
    level: str | None
    groupId: int | None
    status: str | None
    replayId: str | None


FEEDBACK_TYPES = frozenset({"feedback"})


def fetch_user_timeline(params: SnubaParams, user_id: str, limit: int = 200) -> list[TimelineEntry]:
    """Everything that happened to a user, newest first: each session, error and feedback, and
    each flag whose value changed from one session to the next."""
    user_filter = build_escaped_term_filter("user.id", [user_id])
    flag_keys = _flag_keys(params)
    flag_columns = {key: f"last({key},{_SEQUENCE})" for key in flag_keys}
    session_rows = _run_sessions(
        params,
        user_filter,
        [
            "session.id",
            f"last(session.status,{_SEQUENCE})",
            "max(session.errors)",
            "min(session.started)",
            "max(session.duration)",
            f"last(release,{_SEQUENCE})",
            f"last(replay_id,{_SEQUENCE})",
            *flag_columns.values(),
        ],
        ["-min(session.started)"],
        limit,
        Referrer.API_SESSIONS_V2_USERS_TIMELINE.value,
    )
    entries: list[TimelineEntry] = []
    previous_flags: dict[str, Any] = {}
    for row in reversed(session_rows):
        session_id = normalize_session_id(str(row.get("session.id") or ""))
        started = _iso(row.get("min(session.started)"))
        if started is None:
            continue
        status = _str(row.get(f"last(session.status,{_SEQUENCE})")) or "ok"
        errors = _int(row.get("max(session.errors)"))
        release = _str(row.get(f"last(release,{_SEQUENCE})"))
        entries.append(
            {
                "kind": "session",
                "timestamp": started,
                "sessionId": session_id,
                "title": status,
                "detail": release,
                "level": None,
                "groupId": None,
                "status": status
                if errors == 0
                else ("crashed" if status == "crashed" else "errored"),
                "replayId": _str(row.get(f"last(replay_id,{_SEQUENCE})")),
            }
        )
        for key, column in flag_columns.items():
            value = row.get(column)
            if value in (None, ""):
                continue
            if key in previous_flags and previous_flags[key] != value:
                entries.append(
                    {
                        "kind": "flag",
                        "timestamp": started,
                        "sessionId": session_id,
                        "title": key.removeprefix("flags."),
                        "detail": f"{previous_flags[key]} → {value}",
                        "level": None,
                        "groupId": None,
                        "status": None,
                        "replayId": None,
                    }
                )
            previous_flags[key] = value

    try:
        error_rows = _run_errors(
            params,
            user_filter,
            ["id", "timestamp", "title", "level", "group_id", "type", "session.id"],
            ["-timestamp"],
            limit,
            Referrer.API_SESSIONS_V2_USERS_TIMELINE.value,
        )
    except Exception:
        logger.exception("sessions_v2.users.timeline_errors_failed")
        error_rows = []
    for error in error_rows:
        timestamp = _str(error.get("timestamp"))
        if timestamp is None:
            continue
        kind: Literal["error", "feedback"] = (
            "feedback" if error.get("type") in FEEDBACK_TYPES else "error"
        )
        group_id = error.get("group_id")
        entries.append(
            {
                "kind": kind,
                "timestamp": timestamp,
                "sessionId": normalize_session_id(str(error.get("session.id") or "")),
                "title": _str(error.get("title")) or "",
                "detail": None,
                "level": _str(error.get("level")),
                "groupId": _int(group_id) if group_id not in (None, "") else None,
                "status": None,
                "replayId": None,
            }
        )
    entries.sort(key=lambda entry: _sort_time(entry["timestamp"]), reverse=True)
    return entries[:limit]


class UserVerdict(SessionVerdict):
    sessionId: str | None
    release: str | None


class UserClassifierSummary(TypedDict):
    attribute: str
    label: str
    polarity: str
    # Of the user's sessions this classifier looked at, how many it matched.
    sessions: int
    matched: int


class UserClassifiers(TypedDict):
    summary: list[UserClassifierSummary]
    verdicts: list[UserVerdict]
    # `local-rules` when any verdict came from local development's rule-based stand-ins.
    models: list[str]


_USER_VERDICT_COLUMNS = {
    "attribute": "classifier.name",
    "label": "classifier.label",
    "matched": "classifier.matched",
    "probability": "tags[classifier.probability,number]",
    "threshold": "tags[classifier.threshold,number]",
    "polarity": "classifier.polarity",
    "model": "classifier.model",
    "evidence": "classifier.evidence",
    "spanId": "classifier.span_id",
    "conversationId": "gen_ai.conversation.id",
}


def fetch_user_classifiers(params: SnubaParams, user_id: str, limit: int = 200) -> UserClassifiers:
    """A user's classifier history across their sessions: each classifier's verdicts, matched or
    not, newest first, and per classifier how many of their sessions it looked at and matched.

    Verdicts are rows of the session they are about and carry its `user.id`, see
    `sentry.telemetry_classifiers.sessions`."""
    query = f"{build_escaped_term_filter('user.id', [user_id])} has:classifier.name"
    rows = _run_sessions(
        params,
        query,
        ["session.id", "timestamp", "trace", "release", *_USER_VERDICT_COLUMNS.values()],
        ["-timestamp"],
        limit,
        Referrer.API_SESSIONS_V2_USERS_CLASSIFIERS.value,
    )
    verdicts: list[UserVerdict] = []
    seen: set[tuple[str | None, str, str | None]] = set()
    looked_at: dict[str, set[str | None]] = defaultdict(set)
    matched: dict[str, set[str | None]] = defaultdict(set)
    meta: dict[str, tuple[str, str]] = {}
    for row in rows:
        verdict = serialize_verdict(row, _USER_VERDICT_COLUMNS)
        if verdict is None:
            continue
        session_id = normalize_session_id(str(row.get("session.id") or ""))
        key = (session_id, verdict["attribute"], verdict["conversationId"])
        if key in seen:
            # An older verdict about the same conversation.
            continue
        seen.add(key)
        attribute = verdict["attribute"]
        meta.setdefault(attribute, (verdict["label"], verdict["polarity"]))
        looked_at[attribute].add(session_id)
        if verdict["matched"]:
            matched[attribute].add(session_id)
        verdicts.append({**verdict, "sessionId": session_id, "release": _str(row.get("release"))})
    summary: list[UserClassifierSummary] = [
        {
            "attribute": attribute,
            "label": label,
            "polarity": polarity,
            "sessions": len(looked_at[attribute]),
            "matched": len(matched[attribute]),
        }
        for attribute, (label, polarity) in meta.items()
    ]
    summary.sort(key=lambda item: (-item["matched"], item["label"]))
    return {
        "summary": summary,
        "verdicts": verdicts,
        "models": sorted({v["model"] for v in verdicts if v["model"]}),
    }


def _sort_time(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def _flag_keys(params: SnubaParams) -> list[str]:
    """The `flags.*` attributes on sessions in range."""
    from sentry_protos.snuba.v1.endpoint_trace_item_attributes_pb2 import (
        TraceItemAttributeNamesRequest,
    )
    from sentry_protos.snuba.v1.request_common_pb2 import PageToken
    from sentry_protos.snuba.v1.trace_item_attribute_pb2 import AttributeKey

    from sentry.utils.snuba_rpc import attribute_names_rpc

    meta = Sessions.get_resolver(params, _CONFIG).resolve_meta(
        referrer=Referrer.API_SESSIONS_V2_USERS_TIMELINE.value
    )
    try:
        response = attribute_names_rpc(
            TraceItemAttributeNamesRequest(
                meta=meta,
                limit=50,
                page_token=PageToken(offset=0),
                type=AttributeKey.Type.TYPE_STRING,
                value_substring_match="flags.",
            )
        )
    except Exception:
        logger.exception("sessions_v2.users.flag_keys_failed")
        return []
    return sorted(
        {attribute.name for attribute in response.attributes if attribute.name.startswith("flags.")}
    )[:20]
