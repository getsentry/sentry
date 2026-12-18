from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from django.conf import settings
from rest_framework import serializers

from sentry.constants import ENABLED_CONSOLE_PLATFORMS_DEFAULT
from sentry.ingest import legacy_filter_lists
from sentry.ingest.legacy_filter_lists import FilterTypes as FilterTypes
from sentry.models.custominboundfilter import (
    COMPARISON_OPERATORS,
    IP_OPERATORS,
    MAX_FILTERS_PER_PROJECT,
    TEXT_OPERATORS,
    ConditionOperator,
    ConditionType,
    CustomInboundFilter,
    DataType,
)
from sentry.models.options.project_option import ProjectOption
from sentry.models.project import Project
from sentry.relay.types import GenericFilter, GenericFiltersConfig, RuleCondition
from sentry.relay.types.rule_condition import NotCondition
from sentry.relay.utils import to_camel_case_name
from sentry.signals import inbound_filter_toggled
from sentry.tsdb.base import TSDBModel

GENERIC_FILTERS_VERSION = 1


class FilterStatKeys:
    """
    NOTE: This enum also exists in Relay, check if alignment is needed when
    editing this.
    """

    IP_ADDRESS = "ip-address"
    RELEASE_VERSION = "release-version"
    ERROR_MESSAGE = "error-message"
    BROWSER_EXTENSION = "browser-extensions"
    LEGACY_BROWSER = "legacy-browsers"
    LOCALHOST = "localhost"
    WEB_CRAWLER = "web-crawlers"
    INVALID_CSP = "invalid-csp"
    CORS = "cors"
    DISCARDED_HASH = "discarded-hash"  # Not replicated in Relay
    CRASH_REPORT_LIMIT = "crash-report-limit"  # Not replicated in Relay
    HEALTH_CHECK = "filtered-transaction"  # Ignore health-check transactions


FILTER_STAT_KEYS_TO_VALUES = {
    FilterStatKeys.IP_ADDRESS: TSDBModel.project_total_received_ip_address,
    FilterStatKeys.RELEASE_VERSION: TSDBModel.project_total_received_release_version,
    FilterStatKeys.ERROR_MESSAGE: TSDBModel.project_total_received_error_message,
    FilterStatKeys.BROWSER_EXTENSION: TSDBModel.project_total_received_browser_extensions,
    FilterStatKeys.LEGACY_BROWSER: TSDBModel.project_total_received_legacy_browsers,
    FilterStatKeys.LOCALHOST: TSDBModel.project_total_received_localhost,
    FilterStatKeys.WEB_CRAWLER: TSDBModel.project_total_received_web_crawlers,
    FilterStatKeys.INVALID_CSP: TSDBModel.project_total_received_invalid_csp,
    FilterStatKeys.CORS: TSDBModel.project_total_received_cors,
    FilterStatKeys.DISCARDED_HASH: TSDBModel.project_total_received_discarded,
    FilterStatKeys.HEALTH_CHECK: TSDBModel.project_total_healthcheck,
}


def get_filter_key(flt: _FilterSpec) -> str:
    return to_camel_case_name(flt.config_name.replace("-", "_"))


def get_all_filter_specs() -> tuple[_FilterSpec, ...]:
    """
    Return metadata about the filters known by Sentry.

    An event filter is a function that receives a project_config and an event data payload and returns a tuple
    (should_filter:bool, filter_reason: string | None) representing

    :return: list of registered event filters
    """
    filters = [
        _localhost_filter,
        _browser_extensions_filter,
        _legacy_browsers_filter,
        _web_crawlers_filter,
        _healthcheck_filter,
    ]

    return tuple(filters)  # returning tuple for backwards compatibility


def set_filter_state(
    filter_id: str,
    project: Project,
    state: Mapping[str, Any] | None,
) -> bool | list[str]:
    flt = _filter_from_filter_id(filter_id)
    if flt is None:
        raise FilterNotRegistered(filter_id)

    if flt == _legacy_browsers_filter:
        if state is None:
            state = {}

        option_val: str | list[str] = "0"
        if "active" in state:
            if state["active"]:
                option_val = "1"
        elif "subfilters" in state and len(state["subfilters"]) > 0:
            option_val = sorted(set(state["subfilters"]))

        ProjectOption.objects.set_value(
            project=project, key=f"filters:{filter_id}", value=option_val
        )

        return option_val == "1" if option_val in ("0", "1") else cast("list[str]", option_val)

    else:
        # all boolean filters
        if state is None:
            state = {"active": True}

        ProjectOption.objects.set_value(
            project=project,
            key=f"filters:{filter_id}",
            value="1" if state.get("active", False) else "0",
        )

        if state:
            inbound_filter_toggled.send(project=project, sender=flt)

        return state.get("active", False)


def get_filter_state(filter_id: str, project: Project) -> bool | list[str]:
    """
    Returns the filter state

    IMPORTANT: this function accesses the database, it should NEVER be used by the ingestion pipe.
    This api is used by the ProjectFilterDetails and ProjectFilters endpoints
    :param filter_id: the filter Id
    :param project: the project for which we want the filter state
    :return: True if the filter is enabled False otherwise
    :raises: ValueError if filter id not registered
    """
    flt = _filter_from_filter_id(filter_id)
    if flt is None:
        raise FilterNotRegistered(filter_id)

    filter_state = ProjectOption.objects.get_value(project=project, key=f"filters:{flt.id}")

    if filter_state is None:
        raise ValueError(
            f"Could not find filter state for filter {filter_id}."
            " You need to register default filter state in projectoptions.defaults."
        )

    if flt == _legacy_browsers_filter:
        # special handling for legacy browser state
        if filter_state == "1":
            return True
        if filter_state == "0":
            return False
        return filter_state
    else:
        return filter_state == "1"


class FilterNotRegistered(Exception):
    pass


def _filter_from_filter_id(filter_id: str) -> _FilterSpec | None:
    """
    Returns the corresponding filter for a filter id or None if no filter with the given id found
    """
    for flt in get_all_filter_specs():
        if flt.id == filter_id:
            return flt
    return None


class _FilterSerializer(serializers.Serializer):
    active = serializers.BooleanField(
        help_text="Toggle the browser-extensions, localhost, filtered-transaction, or web-crawlers filter on or off.",
        required=False,
    )


class _FilterSpec:
    """
    Data associated with a filter, it defines its name, id, default enable state and how its  state is serialized
    in the database

    id: the id of the filter
    name: name of the filter
    description: short description
    serializer_cls: class for filter serialization
    config_name: the name under which it will be serialized in the config (if None id will be used)
    """

    def __init__(
        self,
        id: str,
        name: str,
        description: str,
        serializer_cls: type[serializers.Serializer] | None = None,
        config_name: str | None = None,
    ) -> None:
        self.id = id
        self.name = name
        self.description = description
        self.serializer_cls: type[serializers.Serializer] = serializer_cls or _FilterSerializer

        if config_name is None:
            self.config_name = id
        else:
            self.config_name = config_name


_localhost_filter = _FilterSpec(
    id=FilterStatKeys.LOCALHOST,
    name="Filter out events coming from localhost",
    description="This applies to both IPv4 (``127.0.0.1``) and IPv6 (``::1``) addresses.",
)

_browser_extensions_filter = _FilterSpec(
    id=FilterStatKeys.BROWSER_EXTENSION,
    name="Filter out errors known to be caused by browser extensions",
    description="Certain browser extensions will inject inline scripts and are known to cause errors.",
)


class _LegacyBrowserFilterSerializer(_FilterSerializer):
    subfilters = serializers.MultipleChoiceField(
        help_text="""
Specifies which legacy browser filters should be active. Anything excluded from the list will be
disabled. The options are:
- `ie` - Internet Explorer Version 11 and lower
- `edge` - Edge Version 110 and lower
- `safari` - Safari Version 15 and lower
- `firefox` - Firefox Version 110 and lower
- `chrome` - Chrome Version 110 and lower
- `opera` - Opera Version 99 and lower
- `android` - Android Version 3 and lower
- `opera_mini` - Opera Mini Version 34 and lower

Deprecated options:
- `ie_pre_9` - Internet Explorer Version 8 and lower
- `ie9` - Internet Explorer Version 9
- `ie10` - Internet Explorer Version 10
- `ie11` - Internet Explorer Version 11
- `safari_pre_6` - Safari Version 5 and lower
- `opera_pre_15` - Opera Version 14 and lower
- `opera_mini_pre_8` - Opera Mini Version 8 and lower
- `android_pre_4` - Android Version 3 and lower
- `edge_pre_79` - Edge Version 18 and lower (non Chromium based)
""",
        choices=[
            "ie",
            "edge",
            "safari",
            "firefox",
            "chrome",
            "opera",
            "android",
            "opera_mini",
            "ie_pre_9",
            "ie9",
            "ie10",
            "ie11",
            "opera_pre_15",
            "android_pre_4",
            "safari_pre_6",
            "opera_mini_pre_8",
            "edge_pre_79",
        ],
        required=False,
    )


_legacy_browsers_filter = _FilterSpec(
    id=FilterStatKeys.LEGACY_BROWSER,
    name="Filter out known errors from legacy browsers",
    description="Older browsers often give less accurate information, and while they may report valid issues, "
    "the context to understand them is incorrect or missing.",
    serializer_cls=_LegacyBrowserFilterSerializer,
)


_web_crawlers_filter = _FilterSpec(
    id=FilterStatKeys.WEB_CRAWLER,
    name="Filter out known web crawlers",
    description="Some crawlers may execute pages in incompatible ways which then cause errors that"
    " are unlikely to be seen by a normal user.",
)


_healthcheck_filter = _FilterSpec(
    id=FilterStatKeys.HEALTH_CHECK,
    name="Filter out health check transactions",
    description="Filter transactions that match most common naming patterns for health checks.",
    serializer_cls=None,
    config_name="ignoreTransactions",
)


def _error_message_condition(
    values: Sequence[tuple[str | None, str | None]],
    match_logentry: bool = False,
) -> RuleCondition:
    """
    Condition that expresses error message matching for an inbound filter.

    When ``match_logentry`` is set, type-less patterns (``(None, message)``) also match
    the event's ``logentry.formatted`` message, so events captured via ``capture_message``
    (which carry no exception interface) are covered in addition to exceptions.
    """
    conditions = []
    message_conditions: list[RuleCondition] = []

    for ty, value in values:
        ty_and_value: list[RuleCondition] = []

        if ty is not None:
            ty_and_value.append({"op": "glob", "name": "ty", "value": [ty]})
        if value is not None:
            ty_and_value.append({"op": "glob", "name": "value", "value": [value]})

        if len(ty_and_value) == 1:
            conditions.append(ty_and_value[0])
        elif len(ty_and_value) == 2:
            conditions.append(
                {
                    "op": "and",
                    "inner": ty_and_value,
                }
            )

        # A logentry message has no exception type, so only type-less patterns can match
        # it. Glob the formatted message string directly.
        if match_logentry and ty is None and value is not None:
            message_conditions.append(
                {"op": "glob", "name": "event.logentry.formatted", "value": [value]}
            )
    exception_condition = cast(
        RuleCondition,
        {
            "op": "any",
            "name": "event.exception.values",
            "inner": {
                "op": "or",
                "inner": conditions,
            },
        },
    )

    if not message_conditions:
        return exception_condition

    return cast(
        RuleCondition,
        {
            "op": "or",
            "inner": [exception_condition, *message_conditions],
        },
    )


def _chunk_load_error_filter() -> RuleCondition:
    """
    Filters out chunk load errors.

    Example:
    ChunkLoadError: Loading chunk 3662 failed.\n(error:
    https://domain.com/_next/static/chunks/29107295-0151559bd23117ba.js)
    """
    values = [
        # Webpack
        ("ChunkLoadError", "Loading chunk *"),
        ("*Uncaught *", "ChunkLoadError: Loading chunk *"),
        # Turbopack
        ("ChunkLoadError", "Failed to load chunk *"),
        ("*Uncaught *", "ChunkLoadError: Failed to load chunk *"),
        # Promise rejections
        ("Error", "Uncaught (in promise): ChunkLoadError*"),
    ]

    return _error_message_condition(values)


def _custom_error_filter() -> RuleCondition | None:
    values = settings.SENTRY_INBOUND_FILTER_CUSTOM_VALUES
    # The filter is enabled by default for all projects, but is a no-op unless custom
    # values are configured. Omit the global condition until there are values to match.
    if not values:
        return None
    return _error_message_condition(values, match_logentry=True)


def _hydration_error_filter() -> RuleCondition:
    """
    Filters out hydration errors.

    Example:
    418 - Hydration failed because the initial UI does not match what was rendered on the server.
    419 - The server could not finish this Suspense boundary, likely due to an error during server rendering.
        Switched to client rendering.
    421 - This Suspense boundary received an update before it finished hydrating. This caused the boundary to switch to client rendering.
        The usual way to fix this is to wrap the original update in startTransition.
    422 - There was an error while hydrating this Suspense boundary. Switched to client rendering.
    423 - There was an error while hydrating. Because the error happened outside of a Suspense boundary, the entire
        root will switch to client rendering.
    425 - Text content does not match server-rendered HTML.
    """
    values = [
        (None, "*https://reactjs.org/docs/error-decoder.html?invariant={418,419,421,422,423,425}*"),
        (None, "*https://react.dev/errors/{418,419,421,422,423,425}*"),
    ]

    return _error_message_condition(values)


# List of all active generic filters that Sentry currently sends to Relay.
ACTIVE_GENERIC_FILTERS: Sequence[tuple[str, Callable[[], RuleCondition | None]]] = [
    ("chunk-load-error", _chunk_load_error_filter),
    ("react-hydration-errors", _hydration_error_filter),
    ("custom-error", _custom_error_filter),
]


# Game engine SDKs that report the console OS without a console-specific SDK name.
_GAME_ENGINE_SDK_NAMES = [
    "sentry.dotnet.unity",
    "sentry.native.unity",
    "sentry.unity",
    "sentry.unity.lite",
    "sentry.unreal",
    "sentry.native.unreal",
]


@dataclass(frozen=True)
class _ConsolePlatformFilter:
    # Value stored in the `sentry:enabled_console_platforms` organization option.
    platform: str
    sdk_names: list[str]
    os_names: list[str]

    @property
    def filter_id(self) -> str:
        return f"console-platform-{self.platform}"

    def condition(self) -> RuleCondition:
        return {
            "op": "or",
            "inner": [
                {"op": "glob", "name": "event.sdk.name", "value": self.sdk_names},
                {
                    "op": "and",
                    "inner": [
                        {"op": "glob", "name": "event.contexts.os.name", "value": self.os_names},
                        {"op": "glob", "name": "event.sdk.name", "value": _GAME_ENGINE_SDK_NAMES},
                    ],
                },
            ],
        }


# Drops events from console platforms that the organization has no access to, matched
# by console SDK name, or by console OS name from a game engine SDK.
CONSOLE_PLATFORM_FILTERS: Sequence[_ConsolePlatformFilter] = [
    _ConsolePlatformFilter(
        platform="playstation",
        sdk_names=[
            "sentry.native.playstation",
            "sentry.native.playstation.*",
            # Set by Relay for events built from PlayStation crash dumps.
            "sentry.playstation.*",
        ],
        os_names=["PlayStation", "PlayStation *", "PS4", "PS5", "orbis_*"],
    ),
    _ConsolePlatformFilter(
        platform="xbox",
        sdk_names=["sentry.native.xbox", "sentry.native.xbox.*"],
        os_names=["Xbox", "durangoos"],
    ),
]


def get_global_generic_filters() -> GenericFiltersConfig:
    """Build shared generic filter definitions for Relay's global config.

    These definitions are disabled globally. Projects opt in with a lightweight
    entry containing the filter ID and their existing project-level toggle.
    """
    filters: list[GenericFilter] = []
    for filter_id, filter_fn in ACTIVE_GENERIC_FILTERS:
        condition = filter_fn()
        if condition is not None:
            filters.append({"id": filter_id, "isEnabled": False, "condition": condition})

    for console_filter in CONSOLE_PLATFORM_FILTERS:
        filters.append(
            {
                "id": console_filter.filter_id,
                "isEnabled": False,
                "condition": console_filter.condition(),
            }
        )

    return {"version": GENERIC_FILTERS_VERSION, "filters": filters}


def _generic_filter(filter_id: str, condition: RuleCondition) -> GenericFilter:
    return {"id": filter_id, "isEnabled": True, "condition": condition}


def _log_messages_generic_filters(project: Project) -> list[GenericFilter]:
    globs = legacy_filter_lists.get_applied_lines(project, FilterTypes.LOG_MESSAGES)
    if not globs:
        return []

    condition: RuleCondition = {"op": "glob", "name": "log.body", "value": globs}
    return [_generic_filter("log-message", condition)]


def _trace_metric_names_generic_filters(project: Project) -> list[GenericFilter]:
    globs = legacy_filter_lists.get_applied_lines(project, FilterTypes.TRACE_METRIC_NAMES)
    if not globs:
        return []

    condition: RuleCondition = {"op": "glob", "name": "trace_metric.name", "value": globs}
    return [_generic_filter("trace-metric-name", condition)]


def _console_platform_generic_filters(project: Project) -> list[GenericFilter]:
    enabled_platforms = project.organization.get_option(
        "sentry:enabled_console_platforms", ENABLED_CONSOLE_PLATFORMS_DEFAULT
    )
    return [
        {"id": console_filter.filter_id, "isEnabled": True, "condition": None}
        for console_filter in CONSOLE_PLATFORM_FILTERS
        if console_filter.platform not in enabled_platforms
    ]


def _ip_denylist_generic_filters(project: Project) -> list[GenericFilter]:
    """
    The legacy IP address list as a generic filter. It keeps the outcome reason of the
    native ``clientIps`` filter it replaces, so filter stats stay continuous.
    """
    ips = project.get_option("sentry:blacklisted_ips")
    if not ips:
        return []

    return [_generic_filter(FilterStatKeys.IP_ADDRESS, _client_ip_matcher.match(None, ips))]


@dataclass(frozen=True)
class InboundFilterFeatures:
    """
    Whether each of a project's feature-gated inbound filters is enabled.

    ``custom_inbound_filters`` gates the other three, and additionally gates the
    legacy ``releases`` and ``errorMessages`` filter settings built by the caller.

    ``generic_ip_filter`` serves the legacy IP address list as a generic filter. The
    caller then leaves out the native ``clientIps`` setting.

    ``console_platforms`` drops events from console platforms that are not in the
    organization's ``sentry:enabled_console_platforms`` option.
    """

    custom_inbound_filters: bool = False
    logs: bool = False
    metrics: bool = False
    custom_inbound_filters_v2: bool = False
    generic_ip_filter: bool = False
    console_platforms: bool = False


def get_generic_filters(
    project: Project, filter_features: InboundFilterFeatures
) -> GenericFiltersConfig | None:
    """
    Computes the generic inbound filters configuration for inbound filters.

    Generic inbound filters are able to express arbitrary filtering conditions on an event, using
    Relay's `RuleCondition` DSL. They differ from static inbound filters which filter events based on a
    hardcoded set of rules, specific to each type.
    """
    generic_filters: list[GenericFilter] = []

    # First, as the native IP filter runs before the other native filters.
    if filter_features.generic_ip_filter:
        generic_filters += _ip_denylist_generic_filters(project)

    if filter_features.custom_inbound_filters:
        if filter_features.logs:
            generic_filters += _log_messages_generic_filters(project)
        if filter_features.metrics:
            generic_filters += _trace_metric_names_generic_filters(project)
        if filter_features.custom_inbound_filters_v2:
            generic_filters += get_custom_inbound_filter_generic_filters(project)

    # These filters are defined once in global config. Keep the project toggle
    # independent from the current condition so global conditions can change
    # without rebuilding each project's cached config.
    for generic_filter_id, _ in ACTIVE_GENERIC_FILTERS:
        # This option was defaulted to string but was changed at runtime to a boolean due to an error in the
        # implementation. In order to bring it back to a string, we need to repair on read stored options. This is
        # why the value true is determined by either `1` or `True`.
        if project.get_option(f"filters:{generic_filter_id}") not in ("1", True):
            continue

        generic_filters.append({"id": generic_filter_id, "isEnabled": True, "condition": None})

    if filter_features.console_platforms:
        generic_filters += _console_platform_generic_filters(project)

    if not generic_filters:
        return None

    return {
        "version": GENERIC_FILTERS_VERSION,
        "filters": generic_filters,
    }


CUSTOM_INBOUND_FILTER_ID_PREFIX = "custom-inbound-filter:"


def _custom_error_message_condition(values: list[str]) -> RuleCondition:
    """
    Matches events whose exception type, exception value, or log entry message
    matches one of the globs.

    The legacy ``errorMessages`` filter matches patterns against the formatted
    ``"{type}: {value}"`` message. Relay's rule DSL cannot express that
    concatenation, so type and value are matched individually instead.
    """
    patterns: list[tuple[str | None, str | None]] = [(glob, None) for glob in values]
    patterns += [(None, glob) for glob in values]
    return _error_message_condition(patterns, match_logentry=True)


def _custom_error_type_condition(values: list[str]) -> RuleCondition:
    """
    Matches events that carry an exception whose type matches one of the globs.

    Unlike ``error_message``, this reads the exception type alone, so it narrows a
    filter to a type without also matching events that merely mention it in their
    message.
    """
    return cast(
        RuleCondition,
        {
            "op": "any",
            "name": "event.exception.values",
            "inner": {"op": "glob", "name": "ty", "value": values},
        },
    )


ReleaseComparator = Literal["gt", "gte", "lt", "lte"]


@dataclass(frozen=True)
class _ConditionMatcher:
    """
    Builds the Relay condition for one field.

    ``operators`` are the operators the field takes. ``match`` builds the condition that
    compares the field to the values with one of them, or without one against glob
    patterns. The values act as OR.
    """

    operators: frozenset[ConditionOperator]
    match: Callable[[ConditionOperator | None, list[str]], RuleCondition]


# The matcher for each condition type a data type supports.
_ConditionMatchers = Mapping[ConditionType, _ConditionMatcher]


# Relay reads `\\` as an escape for the character after it, special or not.
_GLOB_SPECIAL_CHARS = re.compile(r"[\\*?\[\]{}]")


def _text_glob(operator: ConditionOperator, value: str) -> str:
    """The glob pattern that matches a field the way the literal `operator` compares it to `value`."""
    literal = _GLOB_SPECIAL_CHARS.sub(r"\\\g<0>", value)
    if operator is ConditionOperator.STARTS_WITH:
        return f"{literal}*"
    if operator is ConditionOperator.CONTAINS:
        return f"*{literal}*"
    if operator is ConditionOperator.ENDS_WITH:
        return f"*{literal}"
    return literal


def _text_matcher(build: Callable[[list[str]], RuleCondition]) -> _ConditionMatcher:
    """
    A text field. ``build`` matches the values as glob patterns, which is what ``glob`` and
    no operator pass; a literal operator turns each value into the pattern that compares
    it the way the operator does. A negated operator is matched as the operator it
    negates, see ``_NEGATED_OPERATORS``.
    """

    def match(operator: ConditionOperator | None, values: list[str]) -> RuleCondition:
        if operator is None or operator is ConditionOperator.GLOB:
            return build(values)
        return build([_text_glob(operator, value) for value in values])

    return _ConditionMatcher(TEXT_OPERATORS, match)


def _field_matcher(name: str) -> _ConditionMatcher:
    return _text_matcher(lambda values: {"op": "glob", "name": name, "value": values})


def _cidr_matcher(name: str) -> _ConditionMatcher:
    return _ConditionMatcher(
        IP_OPERATORS, lambda operator, values: {"op": "cidr", "name": name, "value": values}
    )


def _release_matcher(name: str) -> _ConditionMatcher:
    patterns = _field_matcher(name)

    # A comparison takes one value, which `_custom_filter_condition` guarantees.
    def match(operator: ConditionOperator | None, values: list[str]) -> RuleCondition:
        if operator not in COMPARISON_OPERATORS:
            return patterns.match(operator, values)
        return {
            "op": "release",
            "name": name,
            "comparator": cast(ReleaseComparator, operator.value),
            "value": values[0],
        }

    return _ConditionMatcher(TEXT_OPERATORS | COMPARISON_OPERATORS, match)


def _any_condition_matcher(matchers: Sequence[_ConditionMatcher]) -> _ConditionMatcher:
    # Relay reads a field the item does not carry as no match, so the OR reduces to the
    # item's own field.
    def match(operator: ConditionOperator | None, values: list[str]) -> RuleCondition:
        inner: list[RuleCondition] = []
        for matcher in matchers:
            condition = matcher.match(operator, values)
            inner += condition["inner"] if condition["op"] == "or" else [condition]
        return {"op": "or", "inner": inner}

    operators = frozenset.intersection(*(matcher.operators for matcher in matchers))
    return _ConditionMatcher(operators, match)


def _span_matcher(
    matcher: Callable[[str], _ConditionMatcher], span_field: str, transaction_field: str
) -> _ConditionMatcher:
    """
    A field of a span filter. A span carries it in an attribute. A span filter also
    applies to transactions, which carry the spans of older SDKs and hold the field
    as events do.
    """
    return _any_condition_matcher([matcher(span_field), matcher(transaction_field)])


_client_ip_matcher = _cidr_matcher("envelope.client_ip")


# Each negated operator and the operator it negates. The negation wraps the whole match of
# the field, so that a catch-all drops an item only when none of its fields match.
_NEGATED_OPERATORS: Mapping[ConditionOperator, ConditionOperator] = {
    ConditionOperator.DOES_NOT_START_WITH: ConditionOperator.STARTS_WITH,
    ConditionOperator.DOES_NOT_CONTAIN: ConditionOperator.CONTAINS,
    ConditionOperator.DOES_NOT_END_WITH: ConditionOperator.ENDS_WITH,
    ConditionOperator.NOT_CIDR: ConditionOperator.CIDR,
}


def _negation(
    matcher: _ConditionMatcher, negated: ConditionOperator, values: list[str]
) -> RuleCondition:
    """
    Matches an item that carries the matcher's field and does not match it with `negated`.

    Relay runs every filter against every item type and reads a field the item does not
    carry as no match. A bare negation is true for such an item, so a span filter would
    drop every error, log and session. An item of the filter's own data type that lacks
    the field is kept too.
    """
    negation: NotCondition = {"op": "not", "inner": matcher.match(negated, values)}
    if ConditionOperator.GLOB not in matcher.operators:
        # The client IP belongs to the envelope, which every item type has.
        return negation
    return {"op": "and", "inner": [matcher.match(ConditionOperator.GLOB, ["*"]), negation]}


_CONDITION_MATCHERS: Mapping[
    ConditionType,
    _ConditionMatcher | Mapping[DataType, _ConditionMatcher],
] = {
    ConditionType.ERROR_TYPE: {
        DataType.ERROR: _text_matcher(_custom_error_type_condition),
    },
    ConditionType.ERROR_MESSAGE: {
        DataType.ERROR: _text_matcher(_custom_error_message_condition),
    },
    ConditionType.LOG_MESSAGE: {
        DataType.LOG: _field_matcher("log.body"),
    },
    ConditionType.METRIC_NAME: {
        DataType.METRIC: _field_matcher("trace_metric.name"),
    },
    ConditionType.RELEASE: {
        DataType.ERROR: _release_matcher("event.release"),
        DataType.LOG: _release_matcher("log.attributes.sentry.release.value"),
        DataType.METRIC: _release_matcher("trace_metric.attributes.sentry.release.value"),
        DataType.REPLAY: _release_matcher("replay.release"),
        DataType.SPAN: _span_matcher(
            _release_matcher, "span.attributes.sentry.release.value", "transaction.release"
        ),
    },
    ConditionType.ENVIRONMENT: {
        DataType.ERROR: _field_matcher("event.environment"),
        DataType.LOG: _field_matcher("log.attributes.sentry.environment.value"),
        DataType.METRIC: _field_matcher("trace_metric.attributes.sentry.environment.value"),
        DataType.REPLAY: _field_matcher("replay.environment"),
        DataType.SPAN: _span_matcher(
            _field_matcher, "span.attributes.sentry.environment.value", "transaction.environment"
        ),
    },
    ConditionType.IP_ADDRESS: _client_ip_matcher,
    # Relay fills the geo from the client IP before filtering, unless the SDK sent one.
    ConditionType.GEO_COUNTRY_CODE: {
        DataType.ERROR: _field_matcher("event.user.geo.country_code"),
    },
    # Relay fills the browser from the user agent before filtering, unless the SDK sent
    # one. Errors and replays carry it in the browser context, the other data types in the
    # `browser.name` and `browser.version` convention attributes, which Relay also
    # backfills from the deprecated `sentry.browser.*` ones.
    ConditionType.BROWSER_NAME: {
        DataType.ERROR: _field_matcher("event.contexts.browser.name"),
        DataType.LOG: _field_matcher("log.attributes.browser.name.value"),
        DataType.METRIC: _field_matcher("trace_metric.attributes.browser.name.value"),
        DataType.REPLAY: _field_matcher("replay.contexts.browser.name"),
        DataType.SPAN: _span_matcher(
            _field_matcher,
            "span.attributes.browser.name.value",
            "transaction.contexts.browser.name",
        ),
    },
    ConditionType.BROWSER_VERSION: {
        DataType.ERROR: _release_matcher("event.contexts.browser.version"),
        DataType.LOG: _release_matcher("log.attributes.browser.version.value"),
        DataType.METRIC: _release_matcher("trace_metric.attributes.browser.version.value"),
        DataType.REPLAY: _release_matcher("replay.contexts.browser.version"),
        DataType.SPAN: _span_matcher(
            _release_matcher,
            "span.attributes.browser.version.value",
            "transaction.contexts.browser.version",
        ),
    },
}

_SINGLE_DATA_TYPES = frozenset(DataType) - {DataType.ALL}


def _matcher(condition_type: ConditionType, data_type: DataType) -> _ConditionMatcher | None:
    spec = _CONDITION_MATCHERS[condition_type]
    if isinstance(spec, _ConditionMatcher):
        return spec
    if data_type is not DataType.ALL:
        return spec.get(data_type)
    if set(spec) != _SINGLE_DATA_TYPES:
        return None
    return _any_condition_matcher(list(spec.values()))


_MATCHERS_BY_DATA_TYPE: Mapping[DataType, _ConditionMatchers] = {
    data_type: {
        condition_type: matcher
        for condition_type in ConditionType
        if (matcher := _matcher(condition_type, data_type)) is not None
    }
    for data_type in DataType
}


def get_supported_condition_types(
    data_type: DataType,
) -> list[ConditionType]:
    return list(_MATCHERS_BY_DATA_TYPE[data_type])


def get_supported_operators(condition_type: ConditionType) -> list[ConditionOperator]:
    """The operators a condition type takes, the same on every data type that carries it."""
    spec = _CONDITION_MATCHERS[condition_type]
    matchers = [spec] if isinstance(spec, _ConditionMatcher) else list(spec.values())
    operators = frozenset.intersection(*(matcher.operators for matcher in matchers))
    return [operator for operator in ConditionOperator if operator in operators]


# Relay's `$datatype` values per data type. No filter drops an item type that Relay
# adds later until it is listed here.
_RELAY_DATA_TYPES: Mapping[DataType, list[str]] = {
    DataType.ERROR: [
        "error",
        "default",
        "csp",
        "feedback",
        # An event that has no type yet.
        "event",
        "session",
    ],
    DataType.LOG: ["log"],
    DataType.METRIC: ["trace_metric"],
    DataType.REPLAY: ["replay"],
    DataType.SPAN: ["span", "transaction"],
    DataType.ALL: [
        "error",
        "default",
        "csp",
        "feedback",
        "event",
        "transaction",
        "replay",
        "session",
        "profile",
        "span",
        "log",
        "trace_metric",
    ],
}


def _custom_filter_condition(
    conditions: list[dict[str, Any]], data_type: str | None
) -> RuleCondition | None:
    """
    Translates a custom inbound filter's conditions into a Relay rule condition.

    Conditions are combined with AND, together with a condition that limits the filter to
    the item types of its data type, see ``_RELAY_DATA_TYPES``.
    Returns None if the filter cannot be translated
    (a missing data type, a data type, condition type, operator, or value shape unknown
    to this revision, a condition type whose field the filter's data type does not
    carry, an operator the field does not take, or a version comparison that does not
    take exactly one value): since every condition narrows the match, dropping only the
    broken condition would filter more data than configured.

    A condition without an operator holds raw values, see ``ConditionOperator``.
    """
    if not conditions or data_type is None:
        return None

    try:
        filter_data_type = DataType(data_type)
    except ValueError:
        return None
    matchers = _MATCHERS_BY_DATA_TYPE[filter_data_type]

    rule_conditions: list[RuleCondition] = [
        {"op": "eq", "name": "$datatype", "value": _RELAY_DATA_TYPES[filter_data_type]}
    ]

    for condition in conditions:
        try:
            condition_type = ConditionType(condition.get("type", ""))
            operator = ConditionOperator(condition["operator"]) if "operator" in condition else None
        except ValueError:
            return None

        values = condition.get("value")
        if not (isinstance(values, list) and values and all(isinstance(v, str) for v in values)):
            return None

        matcher = matchers.get(condition_type)
        if matcher is None or (operator is not None and operator not in matcher.operators):
            return None
        if operator in COMPARISON_OPERATORS and len(values) != 1:
            return None
        negated = _NEGATED_OPERATORS.get(operator) if operator is not None else None
        if negated is None:
            rule_conditions.append(matcher.match(operator, values))
        else:
            rule_conditions.append(_negation(matcher, negated, values))

    return {"op": "and", "inner": rule_conditions}


def get_custom_inbound_filter_generic_filters(project: Project) -> list[GenericFilter]:
    generic_filters: list[GenericFilter] = []
    custom_filters = CustomInboundFilter.objects.filter(
        project_id=project.id, active=True, legacy_filter__isnull=True
    ).order_by("id")[:MAX_FILTERS_PER_PROJECT]
    for custom_filter in custom_filters:
        condition = _custom_filter_condition(custom_filter.conditions, custom_filter.data_type)
        if condition is not None:
            generic_filters.append(
                _generic_filter(f"{CUSTOM_INBOUND_FILTER_ID_PREFIX}{custom_filter.id}", condition)
            )

    return generic_filters
