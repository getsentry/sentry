from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from functools import partial
from typing import cast, overload

from sentry.api.event_search import (
    AggregateFilter,
    ParenExpression,
    QueryOp,
    QueryToken,
    SearchConfig,
    SearchFilter,
    SearchKey,
    SearchValue,
    default_config,
)
from sentry.api.event_search import parse_search_query as base_parse_query
from sentry.auth.principal import RequestPrincipal
from sentry.exceptions import InvalidSearchQuery
from sentry.issues.grouptype import (
    GroupCategory,
    get_group_type_by_slug,
)
from sentry.issues.grouptype import registry as GROUP_TYPE_REGISTRY
from sentry.issues.progress_state import IssueProgressState
from sentry.models.environment import Environment
from sentry.models.group import GROUP_SUBSTATUS_TO_STATUS_MAP, STATUS_QUERY_CHOICES
from sentry.models.organization import Organization
from sentry.models.project import Project
from sentry.models.team import Team
from sentry.search.events.constants import EQUALITY_OPERATORS, INEQUALITY_OPERATORS
from sentry.search.events.filter import ParsedTerm, to_list
from sentry.search.events.types import ParamsType
from sentry.search.utils import (
    DEVICE_CLASS,
    get_teams_for_users,
    parse_actor_or_none_value,
    parse_release,
    parse_status_value,
    parse_substatus_value,
    parse_user_value,
)
from sentry.seer.autofix.constants import FixabilityScoreThresholds
from sentry.seer.autofix.issue_search import AUTOFIX_STATE_VALUES
from sentry.types.group import SUBSTATUS_UPDATE_CHOICES, PriorityLevel
from sentry.users.services.user import RpcUser

is_filter_translation: dict[str, tuple[str, int]] = {
    "assigned": ("unassigned", False),
    "unassigned": ("unassigned", True),
    "linked": ("linked", True),
    "unlinked": ("linked", False),
}
for status_key, status_value in STATUS_QUERY_CHOICES.items():
    is_filter_translation[status_key] = ("status", status_value)

for substatus_key, substatus_value in SUBSTATUS_UPDATE_CHOICES.items():
    is_filter_translation[substatus_key] = ("substatus", substatus_value)

issue_search_config = SearchConfig.create_from(
    default_config,
    allow_boolean=False,
    is_filter_translation=is_filter_translation,
    numeric_keys=default_config.numeric_keys | {"times_seen", "user_count"},
    date_keys=default_config.date_keys | {"date", "first_seen", "last_seen", "issue.seer_last_run"},
    key_mappings={
        "assigned_to": ["assigned"],
        "bookmarked_by": ["bookmarks"],
        "subscribed_by": ["subscribed"],
        "assigned_or_suggested": ["assigned_or_suggested"],
        "first_release": ["first-release", "firstRelease"],
        "first_seen": ["age", "firstSeen"],
        "last_seen": ["lastSeen"],
        # TODO: Special case this in the backends, since they currently rely
        # on date_from and date_to explicitly
        "date": ["event.timestamp"],
        "times_seen": ["timesSeen"],
        "user_count": ["userCount", "affectedUsers", "affected_users"],
        "sentry:dist": ["dist"],
    },
)
parse_search_query = partial(base_parse_query, config=issue_search_config)

ValueConverter = Callable[
    [
        Iterable[str],
        Sequence[Project],
        RequestPrincipal | None,
        Sequence[Environment] | None,
    ],
    str | list[str] | list[RpcUser | Team | None] | list[RpcUser] | list[int] | list[float],
]


def convert_actor_or_none_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[RpcUser | Team | None]:
    # TODO: This will make N queries. This should be ok, we don't typically have large
    # lists of actors here, but we can look into batching it if needed.
    actors_or_none: list[RpcUser | Team | None] = []
    for actor in value:
        if actor == "my_teams":
            actors_or_none.extend(get_teams_for_users(projects, [user]))
        else:
            actors_or_none.append(parse_actor_or_none_value(projects, actor, user))
    return actors_or_none


def convert_user_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[RpcUser]:
    # TODO: This will make N queries. This should be ok, we don't typically have large
    # lists of usernames here, but we can look into batching it if needed.
    return [parse_user_value(username, user) for username in value]


def convert_release_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> str | list[str]:
    # TODO: This will make N queries. This should be ok, we don't typically have large
    # lists of versions here, but we can look into batching it if needed.
    releases: set[str] = set()
    for version in value:
        releases.update(parse_release(version, projects, environments))
    results = list(releases)
    if len(results) == 1:
        return results[0]
    return results


def convert_first_release_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[str]:
    # TODO: This will make N queries. This should be ok, we don't typically have large
    # lists of versions here, but we can look into batching it if needed.
    releases: set[str] = set()
    for version in value:
        releases.update(parse_release(version, projects, environments))
    return list(releases)


def convert_substatus_value(
    value: Iterable[str | int],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[int]:
    parsed = []
    for substatus in value:
        try:
            parsed.append(parse_substatus_value(substatus))
        except ValueError:
            raise InvalidSearchQuery(f"invalid substatus value of '{substatus}'")
    return parsed


def convert_status_value(
    value: Iterable[str | int],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[int]:
    parsed = []
    for status in value:
        try:
            parsed.append(parse_status_value(status))
        except ValueError:
            raise InvalidSearchQuery(f"invalid status value of '{status}'")
    return parsed


def convert_category_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[int]:
    """Convert a value like 'error' or 'performance' to the GroupType value for issue lookup"""
    results: list[int] = []
    for category in value:
        group_category = getattr(GroupCategory, category.upper(), None)
        if not group_category:
            raise InvalidSearchQuery(f"Invalid category value of '{category}'")
        results.extend(GROUP_TYPE_REGISTRY.get_by_category(group_category.value))
    return results


def convert_priority_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[int]:
    """Convert a value like 'high' or 'medium' to the Priority value for issue lookup"""
    results: list[int] = []
    for priority in value:
        priority_value = PriorityLevel.from_str(priority)
        if not priority_value:
            raise InvalidSearchQuery(f"Invalid priority value of '{priority}'")
        results.append(priority_value.value)
    return results


def convert_type_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[int]:
    """Convert a value like 'error' or 'performance_n_plus_one_db_queries' to the GroupType value for issue lookup"""
    results = []
    for type in value:
        group_type = get_group_type_by_slug(type)
        if not group_type:
            raise InvalidSearchQuery(f"Invalid type value of '{type}'")
        results.append(group_type.type_id)
    return results


def convert_device_class_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[str]:
    """Convert high, medium, and low to the underlying device class values"""
    results = set()
    for device_class in value:
        device_class_values = DEVICE_CLASS.get(device_class)
        if not device_class_values:
            raise InvalidSearchQuery(f"Invalid device class value of '{device_class}'")
        results.update(device_class_values)
    return list(results)


def convert_seer_actionability_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[float]:
    """Convert high, medium, and low to fixability score thresholds"""
    results: list[float] = []
    for fixable in value:
        fixability_score_threshold = FixabilityScoreThresholds.from_str(fixable)
        if not fixability_score_threshold:
            raise InvalidSearchQuery(f"Invalid fixable value of '{fixable}'")
        results.append(fixability_score_threshold.value)
    return results


def convert_issue_progress_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[str]:
    results: list[str] = []
    for status in value:
        try:
            IssueProgressState(status)
        except ValueError:
            raise InvalidSearchQuery(f"Invalid issue.progress value of '{status}'")
        results.append(status)
    return results


def convert_autofix_state_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[str]:
    results: list[str] = []
    for state in value:
        if state not in AUTOFIX_STATE_VALUES:
            raise InvalidSearchQuery(f"Invalid issue.autofix_state value of '{state}'")
        results.append(state)
    return results


def convert_detector_value(
    value: Iterable[str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
) -> list[str]:
    """Convert detector ID(s) to a list of strings for consistent handling"""
    return list(value)


value_converters: Mapping[str, ValueConverter] = {
    "assigned_or_suggested": convert_actor_or_none_value,
    "assigned_to": convert_actor_or_none_value,
    "bookmarked_by": convert_user_value,
    "subscribed_by": convert_user_value,
    "first_release": convert_first_release_value,
    "release": convert_release_value,
    "status": convert_status_value,
    "regressed_in_release": convert_first_release_value,
    "issue.category": convert_category_value,
    "issue.priority": convert_priority_value,
    "issue.type": convert_type_value,
    "device.class": convert_device_class_value,
    "substatus": convert_substatus_value,
    "issue.seer_actionability": convert_seer_actionability_value,
    "issue.progress": convert_issue_progress_value,
    "issue.autofix_state": convert_autofix_state_value,
    "detector": convert_detector_value,  # TODO - delete this once the UI has been updated
    "monitor": convert_detector_value,
}

# Keys whose converters check values against a fixed set of choices and need no
# database or request state, so a stored query can be checked when it is saved.
# Keys whose converters accept a fixed set of values and need no database or
# request state, mapped to those values. A rejected value gets the valid ones in
# its error, so the caller can correct the query on the next try.
_FIXED_CHOICES: Mapping[str, Callable[[], Iterable[str]]] = {
    "status": lambda: STATUS_QUERY_CHOICES.keys(),
    "substatus": lambda: SUBSTATUS_UPDATE_CHOICES.keys(),
    "issue.category": lambda: (category.name.lower() for category in GroupCategory),
    "issue.priority": lambda: (level.name.lower() for level in PriorityLevel),
    "issue.type": lambda: (group_type.slug for group_type in GROUP_TYPE_REGISTRY.all()),
    "device.class": lambda: DEVICE_CLASS.keys(),
    "issue.seer_actionability": lambda: (
        threshold.name.lower() for threshold in FixabilityScoreThresholds
    ),
    "issue.progress": lambda: (state.value for state in IssueProgressState),
    "issue.autofix_state": lambda: AUTOFIX_STATE_VALUES,
}


def validate_issue_search_query(query: str, params: ParamsType | None = None) -> None:
    """
    Raise `InvalidSearchQuery` for a query that would fail when it runs, such as
    `issue.priority:critical`. `parse_search_query` alone checks syntax but not
    these values. Values that resolve against the database, such as users and
    releases, are not checked.
    """
    for search_filter in parse_search_query(query, params=params):
        if not isinstance(search_filter, SearchFilter):
            continue
        key = search_filter.key.name
        choices = _FIXED_CHOICES.get(key)
        if choices is None:
            continue
        raw_value = cast(str | list[str], search_filter.value.raw_value)
        try:
            value_converters[key](to_list(raw_value), [], None, None)
        except InvalidSearchQuery as e:
            valid = ", ".join(sorted(choices()))
            raise InvalidSearchQuery(f"{e}. Valid `{key}` values: {valid}") from e


# makes testing easier for the common case
@overload
def convert_query_values(
    search_filters: list[SearchFilter],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
    value_converters: Mapping[str, ValueConverter] = value_converters,
    allow_aggregate_filters: bool = False,
) -> list[SearchFilter]: ...


# maintain a specific subtype of QueryToken union
@overload
def convert_query_values(
    search_filters: Sequence[AggregateFilter | SearchFilter],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
    value_converters: Mapping[str, ValueConverter] = value_converters,
    allow_aggregate_filters: bool = False,
) -> Sequence[AggregateFilter | SearchFilter]: ...


@overload
def convert_query_values(
    search_filters: Sequence[QueryToken],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
    value_converters: Mapping[str, ValueConverter] = value_converters,
    allow_aggregate_filters: bool = False,
) -> Sequence[QueryToken]: ...


@overload
def convert_query_values(
    search_filters: Sequence[ParsedTerm],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
    value_converters: Mapping[str, ValueConverter] = value_converters,
    allow_aggregate_filters: bool = False,
) -> Sequence[ParsedTerm]: ...


def convert_query_values(
    search_filters: Sequence[QueryToken | str],
    projects: Sequence[Project],
    user: RequestPrincipal | None,
    environments: Sequence[Environment] | None,
    value_converters: Mapping[str, ValueConverter] = value_converters,
    allow_aggregate_filters: bool = False,
) -> Sequence[QueryToken | str]:
    """
    Accepts a collection of SearchFilter objects and converts their values into
    a specific format, based on converters specified in `value_converters`.
    :param search_filters: Collection of `SearchFilter` objects.
    :param projects: List of projects being searched across
    :param user: The user making the search
    :param environments: The environments to consider when making the search
    :param value_converters: A dictionary of functions that convert search filter values into different formats.
    :return: New collection of `SearchFilters`, which may have converted values.
    """

    @overload
    def convert_search_filter(
        search_filter: SearchFilter, organization: Organization
    ) -> SearchFilter: ...

    @overload
    def convert_search_filter(
        search_filter: AggregateFilter, organization: Organization
    ) -> AggregateFilter: ...

    @overload
    def convert_search_filter(
        search_filter: ParenExpression, organization: Organization
    ) -> ParenExpression: ...

    @overload
    def convert_search_filter(search_filter: QueryOp, organization: Organization) -> QueryOp: ...

    @overload
    def convert_search_filter(search_filter: str, organization: Organization) -> str: ...

    def convert_search_filter(
        search_filter: QueryToken | str, organization: Organization
    ) -> QueryToken | str:
        if isinstance(search_filter, ParenExpression):
            return search_filter._replace(
                children=[
                    convert_search_filter(child, organization) for child in search_filter.children
                ]
            )
        elif isinstance(search_filter, str):
            return search_filter

        if search_filter.key.name in value_converters:
            converter = value_converters[search_filter.key.name]
            raw_value = cast(str | list[str], search_filter.value.raw_value)
            new_value = converter(to_list(raw_value), projects, user, environments)
            if isinstance(new_value, list):
                operator = "IN" if search_filter.operator in EQUALITY_OPERATORS else "NOT IN"
            else:
                operator = "=" if search_filter.operator in EQUALITY_OPERATORS else "!="

            search_value = cast(
                str | float | datetime | Sequence[float] | Sequence[str] | None, new_value
            )
            search_filter = search_filter._replace(
                value=SearchValue(search_value),
                operator=operator,
            )
        elif isinstance(search_filter, AggregateFilter) and not allow_aggregate_filters:
            raise InvalidSearchQuery(
                f"Aggregate filters ({search_filter.key.name}) are not supported in issue searches."
            )

        return search_filter

    def expand_substatus_query_values(
        search_filters: Sequence[QueryToken | str], org: Organization
    ) -> Sequence[QueryToken | str]:
        first_status_incl = None
        first_status_excl = None
        includes_status_filter = False
        includes_substatus_filter = False
        for search_filter in search_filters:
            if isinstance(search_filter, (ParenExpression, str)):
                continue
            if search_filter.key.name == "substatus":
                if "substatus" not in value_converters:
                    raise InvalidSearchQuery(
                        "The substatus filter is not supported for this dataset."
                    )
                converted = convert_search_filter(search_filter, org)
                new_value = converted.value.raw_value
                new_value_int = new_value[0] if isinstance(new_value, list) else new_value
                assert isinstance(new_value_int, int), new_value_int
                status = GROUP_SUBSTATUS_TO_STATUS_MAP[new_value_int]
                if first_status_incl is None and converted.operator in EQUALITY_OPERATORS:
                    first_status_incl = SearchFilter(
                        key=SearchKey(name="status"), operator="IN", value=SearchValue([status])
                    )

                if first_status_excl is None and converted.operator in INEQUALITY_OPERATORS:
                    first_status_excl = SearchFilter(
                        key=SearchKey(name="status"), operator="NOT IN", value=SearchValue([status])
                    )

                includes_substatus_filter = True

            if search_filter.key.name == "status":
                includes_status_filter = True

        if includes_status_filter:
            return search_filters

        if includes_substatus_filter:
            new_filter = first_status_incl or first_status_excl
            assert new_filter is not None
            return [*search_filters, new_filter]

        return search_filters

    organization = projects[0].organization

    expanded_filters = expand_substatus_query_values(search_filters, organization)

    return [convert_search_filter(filter, organization) for filter in expanded_filters]
