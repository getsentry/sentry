import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from enum import Enum
from math import floor
from typing import Annotated, Any, TypedDict, cast

import sentry_sdk
from django.db.models import Max
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from sentry_sdk import traces

from sentry import features
from sentry.api.helpers.creator import get_creator_reference
from sentry.api.helpers.projects import filter_projects_by_permissions
from sentry.api.helpers.timeseries_transformations import parse_transformations
from sentry.api.serializers.rest_framework import CamelSnakeSerializer
from sentry.api.serializers.rest_framework.base import convert_dict_key_case, snake_to_camel_case
from sentry.apidocs.descriptions import ApiDescription
from sentry.apidocs.omissions import sentry_schema_serializer
from sentry.constants import ALL_ACCESS_PROJECTS, ObjectStatus
from sentry.discover.arithmetic import ArithmeticError, categorize_columns
from sentry.exceptions import InvalidSearchQuery
from sentry.issues.issue_search import parse_search_query
from sentry.models.dashboard import Dashboard
from sentry.models.dashboard_permissions import DashboardPermissions
from sentry.models.dashboard_widget import (
    DashboardFieldLink,
    DashboardWidget,
    DashboardWidgetDisplayTypes,
    DashboardWidgetLegendType,
    DashboardWidgetQuery,
    DashboardWidgetTypes,
    DatasetSourcesTypes,
    get_max_widget_limit,
    get_min_widget_height,
)
from sentry.models.project import Project
from sentry.models.team import Team
from sentry.search.eap.constants import QueryPriorities
from sentry.search.eap.trace_metrics.validator import extract_trace_metric_from_aggregate
from sentry.search.events.builder.discover import UnresolvedQuery
from sentry.search.events.fields import is_function
from sentry.search.events.types import ParamsType, QueryBuilderConfig
from sentry.snuba.dataset import Dataset
from sentry.snuba.errors import PARSER_CONFIG_OVERRIDES as ERROR_PARSER_CONFIG_OVERRIDES
from sentry.utils.dates import parse_stats_period
from sentry.utils.sdk import sdk_logger
from sentry.utils.snuba import UnqualifiedQueryError
from sentry.utils.strings import oxfordize_list

AGGREGATE_PATTERN = r"^(\w+)\((.*)?\)$"
AGGREGATE_BASE = r".*(\w+)\((.*)?\)"
EQUATION_PREFIX = "equation|"

DATASET_SOURCE_MAP = {source[1]: source[0] for source in DatasetSourcesTypes.as_choices()}


class QueryWarning(TypedDict):
    queries: Annotated[
        list[str | None],
        ApiDescription("One entry per widget query, in order. Null indicates no warning."),
    ]
    columns: Annotated[
        dict[str, str],
        ApiDescription("Widget query columns mapped to their warnings."),
    ]


class DashboardWidgetValidationResponse(TypedDict):
    warnings: Annotated[
        QueryWarning,
        ApiDescription("Warnings about the widget that don't block saving it."),
    ]


class LinkedDashboard(TypedDict):
    field: str
    dashboard_id: int


class QueryArrayEntry(TypedDict):
    query_obj: DashboardWidgetQuery
    query_data: dict[str, Any]


def is_equation(field: str) -> bool:
    """check if a public alias is an equation, which start with the equation prefix
    eg. `equation|5 + 5`
    """
    return field.startswith(EQUATION_PREFIX)


def is_aggregate(field: str) -> bool:
    field_match = re.match(AGGREGATE_PATTERN, field)
    if field_match:
        return True

    equation_match = re.match(AGGREGATE_BASE, field)
    if equation_match and is_equation(field):
        return True

    return False


def get_next_query_order(widget_id: int) -> int:
    max_order: int | None = DashboardWidgetQuery.objects.filter(widget_id=widget_id).aggregate(
        Max("order")
    )["order__max"]

    return max_order + 1 if max_order else 1


def validate_id(self: CamelSnakeSerializer[Dashboard], value: str) -> int:
    try:
        return int(value)
    except ValueError:
        raise serializers.ValidationError("Invalid ID format. Must be a numeric string")


# Widget limits follow the widget builder (static/app/views/dashboards/widgetBuilder),
# so a client that leaves the limit out gets the limit the UI would set.

# Display types that show rows or a single value rather than one series per
# group, so they need no limit.
NO_LIMIT_DISPLAY_TYPES = frozenset(
    {
        DashboardWidgetDisplayTypes.TABLE,
        DashboardWidgetDisplayTypes.BIG_NUMBER,
        DashboardWidgetDisplayTypes.WHEEL,
        DashboardWidgetDisplayTypes.DETAILS,
        DashboardWidgetDisplayTypes.TEXT,
        DashboardWidgetDisplayTypes.HEATMAP,
    }
)
# Display types whose limit the widget builder clears when a widget becomes one.
CLEARED_LIMIT_DISPLAY_TYPES = frozenset(
    {
        DashboardWidgetDisplayTypes.TABLE,
        DashboardWidgetDisplayTypes.BIG_NUMBER,
        DashboardWidgetDisplayTypes.HEATMAP,
    }
)
TIME_SERIES_DISPLAY_TYPES = frozenset(
    {
        DashboardWidgetDisplayTypes.LINE_CHART,
        DashboardWidgetDisplayTypes.AREA_CHART,
        DashboardWidgetDisplayTypes.BAR_CHART,
    }
)
# The most series a chart with group-by columns shows, across its queries and
# aggregates. More groups than this can stop the chart from loading.
MAX_GROUPED_CHART_SERIES = 10
# DEFAULT_RESULTS_LIMIT in the widget builder.
DEFAULT_GROUPED_CHART_LIMIT = 5
# DEFAULT_CATEGORICAL_BAR_LIMIT in the widget builder.
DEFAULT_CATEGORICAL_BAR_LIMIT = 20
DETAILS_LIMIT = 1


def has_group_by(queries: Sequence[Mapping[str, Any]]) -> bool:
    return any(query.get("columns") for query in queries)


def get_grouped_chart_max_limit(queries: Sequence[Mapping[str, Any]]) -> int:
    """
    The most groups a time series chart shows within 10 series, like
    getResultsLimit in the widget builder.
    """
    series_per_group = len(queries) * len(queries[0].get("aggregates") or []) if queries else 0
    if series_per_group == 0:
        return DEFAULT_GROUPED_CHART_LIMIT
    return max(1, floor(MAX_GROUPED_CHART_SERIES / series_per_group))


def get_default_widget_limit(
    display_type: int | None, queries: Sequence[Mapping[str, Any]]
) -> int | None:
    """
    The limit for a widget with group-by columns and no limit, as the widget
    builder sets it, or None when the widget needs no limit.
    """
    if display_type in NO_LIMIT_DISPLAY_TYPES or not has_group_by(queries):
        return None
    if display_type == DashboardWidgetDisplayTypes.CATEGORICAL_BAR_CHART:
        return DEFAULT_CATEGORICAL_BAR_LIMIT
    return min(DEFAULT_GROUPED_CHART_LIMIT, get_grouped_chart_max_limit(queries))


def get_updated_widget_limit(
    display_type: int,
    queries: Sequence[Mapping[str, Any]],
    saved_limit: int | None,
    display_type_changed: bool,
) -> int | None:
    """
    The limit of an existing widget after an edit that leaves its limit out, as
    the widget builder updates it when the display type or aggregates change.
    """
    if display_type_changed:
        if display_type in CLEARED_LIMIT_DISPLAY_TYPES:
            return None
        if display_type == DashboardWidgetDisplayTypes.DETAILS:
            return DETAILS_LIMIT
        if display_type == DashboardWidgetDisplayTypes.CATEGORICAL_BAR_CHART:
            return DEFAULT_CATEGORICAL_BAR_LIMIT
    if saved_limit is None:
        return get_default_widget_limit(display_type, queries)
    max_limit = get_max_widget_limit(display_type)
    if display_type in TIME_SERIES_DISPLAY_TYPES and has_group_by(queries):
        max_limit = min(max_limit, get_grouped_chart_max_limit(queries))
    return min(saved_limit, max_limit)


def is_table_display_type(display_type: object) -> bool:
    return bool(
        display_type == DashboardWidgetDisplayTypes.get_type_name(DashboardWidgetDisplayTypes.TABLE)
    )


MAX_WIDGET_COLS = 6
MAX_WIDGET_DESCRIPTION_LENGTH = 350
MAX_TEXT_WIDGET_DESCRIPTION_LENGTH = 15_000


_DEFAULT_CHART_AND_TABLE_TYPES: frozenset[int] = frozenset(
    {
        DashboardWidgetDisplayTypes.LINE_CHART,
        DashboardWidgetDisplayTypes.AREA_CHART,
        DashboardWidgetDisplayTypes.BAR_CHART,
        DashboardWidgetDisplayTypes.TABLE,
        DashboardWidgetDisplayTypes.BIG_NUMBER,
        DashboardWidgetDisplayTypes.CATEGORICAL_BAR_CHART,
    }
)


# Display types that only built-in widgets use. The API accepts them, but the
# widget builder doesn't offer them, so the public API schema leaves them out.
INTERNAL_DISPLAY_TYPES: frozenset[int] = frozenset(
    {
        DashboardWidgetDisplayTypes.WHEEL,
        DashboardWidgetDisplayTypes.RAGE_AND_DEAD_CLICKS,
        DashboardWidgetDisplayTypes.SERVER_TREE,
        DashboardWidgetDisplayTypes.AGENTS_TRACES_TABLE,
    }
)


@extend_schema_field(
    {
        "type": "string",
        "enum": [
            name
            for type_id, name in DashboardWidgetDisplayTypes.TYPES
            if type_id not in INTERNAL_DISPLAY_TYPES
        ],
    }
)
class DisplayTypeField(serializers.ChoiceField):
    pass


class DatasetConfig(TypedDict):
    supported_display_types: frozenset[int]


# Per-dataset config mirroring the frontend dataset configs
# (``static/app/views/dashboards/datasetConfig/*.tsx``). A display type is
# allowed for a widget_type iff it appears in ``supported_display_types`` here.
DATASET_CONFIG: dict[int, DatasetConfig] = {
    DashboardWidgetTypes.DISCOVER: {"supported_display_types": _DEFAULT_CHART_AND_TABLE_TYPES},
    # ERROR_EVENTS is intentionally omitted: it's the ``create_widget`` default
    # when a request omits widget_type, so any system display type a prebuilt
    # config doesn't tag will land here. Without a config entry the validation
    # falls through and lets the request pass.
    DashboardWidgetTypes.TRANSACTION_LIKE: {
        "supported_display_types": _DEFAULT_CHART_AND_TABLE_TYPES
    },
    DashboardWidgetTypes.RELEASE_HEALTH: {
        "supported_display_types": _DEFAULT_CHART_AND_TABLE_TYPES
    },
    DashboardWidgetTypes.METRICS: {"supported_display_types": _DEFAULT_CHART_AND_TABLE_TYPES},
    DashboardWidgetTypes.LOGS: {"supported_display_types": _DEFAULT_CHART_AND_TABLE_TYPES},
    DashboardWidgetTypes.ISSUE: {
        "supported_display_types": frozenset(
            {
                DashboardWidgetDisplayTypes.TABLE,
                DashboardWidgetDisplayTypes.LINE_CHART,
                DashboardWidgetDisplayTypes.AREA_CHART,
                DashboardWidgetDisplayTypes.BAR_CHART,
            }
        )
    },
    DashboardWidgetTypes.SPANS: {
        "supported_display_types": _DEFAULT_CHART_AND_TABLE_TYPES
        | frozenset(
            {
                DashboardWidgetDisplayTypes.DETAILS,
                DashboardWidgetDisplayTypes.SERVER_TREE,
                # WHEEL is used by built-in performance-score widgets.
                DashboardWidgetDisplayTypes.WHEEL,
            }
        )
    },
    DashboardWidgetTypes.TRACEMETRICS: {
        "supported_display_types": frozenset(
            {
                DashboardWidgetDisplayTypes.LINE_CHART,
                DashboardWidgetDisplayTypes.AREA_CHART,
                DashboardWidgetDisplayTypes.BAR_CHART,
                DashboardWidgetDisplayTypes.BIG_NUMBER,
                DashboardWidgetDisplayTypes.CATEGORICAL_BAR_CHART,
                DashboardWidgetDisplayTypes.HEATMAP,
                # WHEEL is used by built-in performance-score widgets.
                DashboardWidgetDisplayTypes.WHEEL,
            }
        )
    },
    DashboardWidgetTypes.PREPROD_APP_SIZE: {
        "supported_display_types": frozenset(
            {DashboardWidgetDisplayTypes.LINE_CHART, DashboardWidgetDisplayTypes.BAR_CHART}
        )
    },
}


class BaseWidgetLayoutSerializer(CamelSnakeSerializer[Dashboard]):
    """Widget grid layout position and dimensions.

    The dashboard uses a 6-column grid. Required keys: x, y, w, h.
    Constraints: x (0-5), y (>= 0), w (1-6), h (>= 1), and x + w <= 6.
    """

    x = serializers.IntegerField(
        min_value=0, max_value=MAX_WIDGET_COLS - 1, help_text="Column position (0-indexed)."
    )
    y = serializers.IntegerField(min_value=0, help_text="Row position (0-indexed).")
    w = serializers.IntegerField(
        min_value=1, max_value=MAX_WIDGET_COLS, help_text="Width in grid columns (1-6)."
    )
    h = serializers.IntegerField(min_value=1, help_text="Height in grid rows.")

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        if data["x"] + data["w"] > MAX_WIDGET_COLS:
            raise serializers.ValidationError(f"x + w must not exceed {MAX_WIDGET_COLS}")
        return convert_dict_key_case(data, snake_to_camel_case)


class WidgetLayoutSerializer(BaseWidgetLayoutSerializer):
    """Widget grid layout position and dimensions.

    The dashboard uses a 6-column grid. Required keys: x, y, w, h, minH.
    Constraints: x (0-5), y (>= 0), w (1-6), h (>= 1), minH (>= 1), and x + w <= 6.
    """

    min_h = serializers.IntegerField(min_value=1, help_text="Minimum height in grid rows.")


class DashboardCreateWidgetLayoutSerializer(BaseWidgetLayoutSerializer):
    """Widget grid layout position and dimensions for dashboard creation.

    The dashboard uses a 6-column grid. Required keys: x, y, w, h.
    Constraints: x (0-5), y (>= 0), w (1-6), h (>= 1), and x + w <= 6.
    """


def get_widget_layout_height_error(display_type: int, layout: dict[str, Any] | None) -> str | None:
    if layout is None:
        return None

    min_height = get_min_widget_height(display_type)
    height = layout.get("h")
    if isinstance(height, int) and height >= min_height:
        return None

    display_type_name = DashboardWidgetDisplayTypes.get_type_name(display_type)
    return f"Height must be at least {min_height} for {display_type_name} widgets."


class DashboardWidgetQueryOnDemandSerializer(CamelSnakeSerializer[Dashboard]):
    extraction_state = serializers.CharField(required=False)
    enabled = serializers.BooleanField(required=False)

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        return data


class LinkedDashboardSerializer(CamelSnakeSerializer[Dashboard]):
    field = serializers.CharField(required=True)
    dashboard_id = serializers.CharField(required=True)

    validate_dashboard_id = validate_id


class TransformationField(serializers.CharField):
    def to_internal_value(self, data: object) -> str:
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class TransformationListField(serializers.ListField):
    child = TransformationField(trim_whitespace=False)

    def to_internal_value(self, data: list[Any]) -> list[str]:
        values = super().to_internal_value(data)
        try:
            parse_transformations(values)
        except InvalidSearchQuery as error:
            raise serializers.ValidationError(str(error))
        return values


def validate_transformation_indices(
    transformations: dict[str, list[str]], aggregate_count: int
) -> None:
    if any(
        len(index) > len(str(aggregate_count)) or int(index) >= aggregate_count
        for index in transformations
    ):
        raise serializers.ValidationError(
            {"transformations": ["Transformations index must match an aggregate position."]}
        )


class DashboardWidgetQuerySerializer(CamelSnakeSerializer[Dashboard]):
    # Is a string because output serializers also make it a string.
    id = serializers.CharField(
        required=False, help_text="ID of an existing query. Omit it to create a new query."
    )
    fields = serializers.ListField(  # type: ignore[assignment]  # XXX: clobbering Serializer.fields
        child=serializers.CharField(),
        required=False,
        help_text=(
            "Every field the query selects: its `columns` and `aggregates`. Tables list all of "
            "them in display order. Charts list the aggregates and any group-by columns."
        ),
    )
    aggregates = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        allow_null=True,
        help_text=(
            "Aggregate functions or `equation|<expr>` expressions to compute, such as "
            "`count()` or `p95(span.duration)`. Charts plot them on the Y axis, and tables "
            "show them as columns. Which functions are valid depends on the widget's dataset.\n\n"
            "- In `spans` and `logs`, refer to a numeric custom attribute as "
            "`tags[<name>,number]`, such as `p95(tags[queue_wait_ms,number])`. A bare custom "
            "attribute is a string, so numeric aggregates over it fail.\n"
            "- `issue` charts take only `count(new_issues)` or `count(resolved_issues)`. Issue "
            "tables take none.\n"
            "- `tracemetrics` aggregates take four arguments: "
            "`func(value, metric_name, metric_type, metric_unit)`, such as "
            "`p95(value, my.app.latency, distribution, millisecond)`. `metric_type` is "
            "`counter`, `gauge`, or `distribution`. Use `none` as the unit when the metric has "
            "none. Each type supports only these functions:\n"
            "  - `counter`: `sum`, `per_second`, `per_minute`\n"
            "  - `gauge`: `avg`, `min`, `max`, `per_second`, `per_minute`\n"
            "  - `distribution`: `p50`, `p75`, `p90`, `p95`, `p99`, `avg`, `min`, `max`, `sum`, "
            "`count`, `per_second`, `per_minute`"
        ),
    )
    transformations = serializers.DictField(
        child=TransformationListField(),
        required=False,
    )
    columns = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        allow_null=True,
        help_text=(
            "Non-aggregate fields to group by. They identify the rows of a table and split a "
            "chart into one series per group."
        ),
    )
    field_aliases = serializers.ListField(
        child=serializers.CharField(allow_blank=True),
        required=False,
        allow_null=True,
        help_text=(
            "Display names for `fields`, in the same order. An empty string keeps the field's name."
        ),
    )
    name = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text=(
            "Legend name for this query's series. Queries on one widget differ only by `name` "
            "and `conditions`."
        ),
    )
    conditions = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text=(
            "Filter in [Sentry search syntax](https://docs.sentry.io/concepts/search/), such as "
            "`level:error transaction:/checkout*`. Terms are ANDed; use parentheses with `OR` "
            "for other logic. An empty string matches everything."
        ),
    )
    orderby = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text=(
            "Field, aggregate, or `equation|<expr>` to sort by, with a leading `-` for "
            "descending. An empty string means no explicit sort. `issue` widgets sort only by "
            "`date`, `new`, `trends`, `freq`, or `user`, with no `-`."
        ),
    )

    is_hidden = serializers.BooleanField(required=False)

    on_demand_extraction = DashboardWidgetQueryOnDemandSerializer(many=False, required=False)
    on_demand_extraction_disabled = serializers.BooleanField(required=False)

    selected_aggregate = serializers.IntegerField(required=False, allow_null=True)
    linked_dashboards = LinkedDashboardSerializer(many=True, required=False, allow_null=True)

    required_for_create = {"fields", "conditions"}

    validate_id = validate_id

    def validate_transformations(self, value: dict[str, list[str]]) -> dict[str, list[str]]:
        if value and not features.has(
            "organizations:explore-interpolation-and-smoothing",
            self.context["organization"],
            actor=self.context.get("user"),
        ):
            raise serializers.ValidationError(
                "Transformations are not enabled for this organization."
            )
        if any(
            not index.isascii() or not index.isdigit() or (len(index) > 1 and index.startswith("0"))
            for index in value
        ):
            raise serializers.ValidationError("Invalid transformations index.")
        return value

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        if not data.get("id"):
            keys = set(data.keys())
            if self.required_for_create - keys:
                raise serializers.ValidationError(
                    {
                        "fields": "fields are required during creation.",
                        "conditions": "conditions are required during creation.",
                    }
                )

        if "aggregates" in data or not data.get("id"):
            validate_transformation_indices(
                data.get("transformations", {}), len(data.get("aggregates") or [])
            )

        # Validate the query that would be created when run.
        conditions = self._get_attr(data, "conditions", "")
        orderby = self._get_attr(data, "orderby", "")
        is_table = is_table_display_type(self.context.get("display_type"))
        columns: list[str] = self._get_attr(data, "columns", []).copy()
        aggregates: list[str] = self._get_attr(data, "aggregates", []).copy()
        fields = columns + aggregates

        # Handle the orderby since it can be a value that's not included in fields
        # e.g. a custom equation, or a function that isn't plotted as a y-axis
        injected_orderby_equation, orderby_prefix = None, None
        stripped_orderby = orderby.lstrip("-")
        if is_equation(stripped_orderby):
            # The orderby is a custom equation and needs to be added to fields
            injected_orderby_equation = stripped_orderby
            fields.append(injected_orderby_equation)
            orderby_prefix = "-" if orderby.startswith("-") else ""
        elif is_function(stripped_orderby) and stripped_orderby not in fields:
            fields.append(stripped_orderby)

        equations, fields = categorize_columns(fields)

        if injected_orderby_equation is not None and orderby_prefix is not None:
            # Subtract one because the equation is injected to fields
            orderby = f"{orderby_prefix}equation[{len(equations) - 1}]"

        validation_projects = self._get_validation_projects()
        params: ParamsType = {
            "start": datetime.now() - timedelta(days=1),
            "end": datetime.now(),
            "project_id": [project.id for project in validation_projects],
            "project_objects": validation_projects,
            "organization_id": self.context["organization"].id,
            "environment": self.context.get("environment", []),
        }

        try:
            parse_search_query(conditions, params=params)
        except InvalidSearchQuery as err:
            # We don't know if the widget that this query belongs to is an
            # Issue widget or Discover widget. Pass the error back to the
            # Widget serializer to decide if whether or not to raise this
            # error based on the Widget's type
            data["issue_query_error"] = {"conditions": [f"Invalid conditions: {err}"]}

        try:
            # When using the eps/epm functions, they require an interval argument
            # or to provide the start/end so that the interval can be computed.
            # This uses a hard coded start/end to ensure the validation succeeds
            # since the values themselves don't matter.
            config = QueryBuilderConfig(
                equation_config={
                    "auto_add": bool(not is_table or injected_orderby_equation),
                    "aggregates_only": not is_table,
                },
                use_aggregate_conditions=True,
            )
            if self.context.get("widget_type") == DashboardWidgetTypes.get_type_name(
                DashboardWidgetTypes.ERROR_EVENTS
            ):
                config.parser_config_overrides = ERROR_PARSER_CONFIG_OVERRIDES
            builder = UnresolvedQuery(
                dataset=Dataset.Discover,
                params=params,
                config=config,
            )

            builder.resolve_time_conditions()
            builder.resolve_conditions(conditions)
            # We need to resolve params to set time range params here since some
            # field aliases might those params to be resolved (total.count)
            builder.where = builder.resolve_params()
        except InvalidSearchQuery as err:
            data["discover_query_error"] = {"conditions": [f"Invalid conditions: {err}"]}
            return data
        except UnqualifiedQueryError:
            # Fixed message: sibling SnubaError types leak Snuba internals.
            data["discover_query_error"] = {
                "conditions": ["Could not validate query: no project available."]
            }
            return data

        # TODO(dam): Add validation for metrics fields/queries
        try:
            builder.columns = builder.resolve_select(fields, equations)
        except (InvalidSearchQuery, ArithmeticError) as err:
            # We don't know if the widget that this query belongs to is an
            # Issue widget or Discover widget. Pass the error back to the
            # Widget serializer to decide if whether or not to raise this
            # error based on the Widget's type
            data["discover_query_error"] = {"fields": f"Invalid fields: {err}"}

        try:
            builder.resolve_orderby(orderby)
        except InvalidSearchQuery as err:
            data["discover_query_error"] = {"orderby": f"Invalid orderby: {err}"}

        return data

    def _get_validation_projects(self) -> list[Project]:
        """Projects for the query builder. Non-request callers supply only `projects`."""
        projects = self.context.get("validation_projects")
        if projects is None:
            projects = self.context["projects"]
        return projects

    def _get_attr[T](self, data: dict[str, Any], attr: str, empty_value: T) -> T:
        value = data.get(attr)
        if value is not None:
            return value
        if self.instance:
            return getattr(self.instance, attr)
        return empty_value


class ThresholdMaxKeys(Enum):
    MAX_1 = "max1"
    MAX_2 = "max2"


@sentry_schema_serializer(
    omit_from_public_schema={
        "dataset_source": "Records whether the widget's dataset was chosen by the user or inferred; internal provenance.",
    }
)
class DashboardWidgetSerializer(CamelSnakeSerializer[Dashboard]):
    # Is a string because output serializers also make it a string.
    id = serializers.CharField(
        required=False, help_text="ID of an existing widget. Omit it to create a new widget."
    )
    title = serializers.CharField(
        required=False, allow_blank=True, max_length=255, help_text="Title of the widget."
    )
    description = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        help_text=(
            f"Description of the widget, shown as a tooltip, up to "
            f"{MAX_WIDGET_DESCRIPTION_LENGTH:,} characters. For a text widget, its markdown "
            f"content, up to {MAX_TEXT_WIDGET_DESCRIPTION_LENGTH:,} characters."
        ),
    )
    thresholds = serializers.JSONField(
        required=False, allow_null=True, help_text="Thresholds that color the widget's values."
    )
    display_type = DisplayTypeField(
        choices=DashboardWidgetDisplayTypes.as_text_choices(),
        required=False,
        help_text="How the widget is displayed, such as line, area, bar, table or big_number.",
    )
    interval = serializers.CharField(
        required=False,
        max_length=10,
        help_text="Time interval for the widget's series, such as 5m.",
    )
    queries = DashboardWidgetQuerySerializer(
        many=True,
        required=False,
        help_text=(
            "Queries that provide the widget's data, one per series. All queries on a widget "
            "share the same `aggregates`, `columns`, and `orderby`. To plot several aggregates, "
            "put them in one query's `aggregates`."
        ),
    )
    widget_type = serializers.ChoiceField(
        choices=DashboardWidgetTypes.as_text_choices(),
        required=False,
        allow_null=True,
        help_text=(
            "Dataset the widget queries: `spans` for most widgets, `error-events` for errors, "
            "`logs`, `tracemetrics` for application metrics, or `issue` for issues. `discover` "
            "and `transaction-like` are deprecated. Text widgets have none."
        ),
    )
    limit = serializers.IntegerField(
        min_value=1,
        required=False,
        allow_null=True,
        help_text=(
            "Maximum number of series or rows the widget shows. Charts with group-by columns "
            f"default to {DEFAULT_GROUPED_CHART_LIMIT} groups, or fewer so they show at most "
            f"{MAX_GROUPED_CHART_SERIES} series across their queries and aggregates, and "
            f"categorical bar charts to {DEFAULT_CATEGORICAL_BAR_LIMIT}. At most {get_max_widget_limit(DashboardWidgetDisplayTypes.TABLE)} for "
            "tables, "
            f"{get_max_widget_limit(DashboardWidgetDisplayTypes.CATEGORICAL_BAR_CHART)} for "
            "categorical bar charts, and "
            f"{get_max_widget_limit(DashboardWidgetDisplayTypes.LINE_CHART)} for other charts."
        ),
    )
    layout: BaseWidgetLayoutSerializer = WidgetLayoutSerializer(
        required=False,
        allow_null=True,
        help_text="Position and size of the widget on the dashboard grid.",
    )
    axis_range = serializers.ChoiceField(
        choices=[("auto", "auto"), ("dataMin", "dataMin")],
        required=False,
        allow_null=True,
        help_text="Y-axis range: auto or dataMin.",
    )
    legend_type = serializers.ChoiceField(
        choices=DashboardWidgetLegendType.as_text_choices(),
        required=False,
        allow_null=True,
        help_text="Legend style: default or breakdown.",
    )
    query_warnings: QueryWarning = {"queries": [], "columns": {}}
    dataset_source = serializers.ChoiceField(
        choices=DatasetSourcesTypes.as_text_choices(),
        required=False,
        help_text="A widgets's unique id.",
        error_messages={"invalid_choice": "Invalid dataset source"},
    )

    def validate_display_type(self, display_type: str) -> int | None:
        display_type_id = DashboardWidgetDisplayTypes.get_id_for_type_name(display_type)

        widget_type_name = self.context.get("widget_type")
        if widget_type_name is not None and display_type_id is not None:
            widget_type_id = DashboardWidgetTypes.get_id_for_type_name(widget_type_name)
            config = DATASET_CONFIG.get(widget_type_id) if widget_type_id is not None else None
            if (
                config is not None
                and display_type_id not in config["supported_display_types"]
                # Existing tracemetrics table widgets (those sent with an ``id``)
                # are allowed to save. New tracemetrics table widgets are enabled
                # by the feature flag.
                and not self._allows_tracemetrics_table(widget_type_id, display_type_id)
            ):
                supported_names = sorted(
                    DashboardWidgetDisplayTypes.get_type_name(d) or str(d)
                    for d in config["supported_display_types"]
                )
                raise serializers.ValidationError(
                    f"Display type '{display_type}' is not supported for the "
                    f"'{widget_type_name}' dataset. Supported display types: "
                    f"{', '.join(supported_names)}."
                )

        return display_type_id

    def _allows_tracemetrics_table(
        self, widget_type_id: int | None, display_type_id: int | None
    ) -> bool:
        if (
            widget_type_id != DashboardWidgetTypes.TRACEMETRICS
            or display_type_id != DashboardWidgetDisplayTypes.TABLE
        ):
            return False

        return self.context.get("widget_id") is not None or self._has_tracemetrics_table_feature()

    def _has_tracemetrics_table_feature(self) -> bool:
        return features.has(
            "organizations:tracemetrics-dashboard-table",
            self.context["organization"],
            actor=self.context["request"].user,
        )

    def _validate_widget_type(self, data: dict[str, Any]) -> int:
        widget_type_name = data.get("widget_type")
        widget_type = (
            DashboardWidgetTypes.get_id_for_type_name(widget_type_name)
            if widget_type_name is not None
            else None
        )
        if widget_type == DashboardWidgetTypes.DISCOVER or widget_type is None:
            sentry_sdk.set_context(
                "dashboard",
                {
                    "org_slug": self.context["organization"].slug,
                },
            )
            sentry_sdk.set_attribute("dashboard.org_slug", self.context["organization"].slug)
            sentry_sdk.capture_message("Created or updated widget with discover dataset.")
            raise serializers.ValidationError(
                {
                    "widget_type": "Attribute value `discover` is deprecated. Please use `error-events` or `transaction-like`"
                }
            )
        return widget_type

    validate_id = validate_id

    def _validate_interval(self, data: dict[str, Any]) -> None:
        interval = data.get("interval")
        if parse_stats_period(cast("str", interval)) is None:
            raise serializers.ValidationError({"interval": "Invalid interval"})

    def to_internal_value(self, data: dict[str, Any]) -> dict[str, Any]:
        # Update the context for the queries serializer because the display type is
        # required for validation of the queries
        queries_serializer = self.fields["queries"]
        additional_context = {}

        # Always reset; with ``many=True`` DRF reuses one child serializer
        # instance across items, so stale values would otherwise leak between
        # widgets in the same request.
        self.context["widget_type"] = data.get("widget_type")
        self.context["widget_id"] = data.get("id")

        if data.get("display_type"):
            additional_context["display_type"] = data.get("display_type")
        if data.get("widget_type"):
            additional_context["widget_type"] = data.get("widget_type")
        if self.context.get("request") and self.context["request"].user:
            additional_context["user"] = self.context["request"].user

        queries_serializer.context.update(additional_context)
        return super().to_internal_value(data)

    def _validate_text_widget(self, data: dict[str, Any]) -> dict[str, Any]:
        if data.get("widget_type"):
            raise serializers.ValidationError(
                {"widget_type": "Text widgets don't have a widget type or dataset"}
            )

        description = data.get("description")
        if description is not None and len(description) > MAX_TEXT_WIDGET_DESCRIPTION_LENGTH:
            raise serializers.ValidationError(
                {
                    "description": f"Description must not exceed {MAX_TEXT_WIDGET_DESCRIPTION_LENGTH:,} characters"
                }
            )

        queries = data.get("queries")
        if queries and len(queries) > 0:
            raise serializers.ValidationError({"queries": "Text widgets don't have queries"})

        if not data.get("id"):
            if not data.get("title"):
                raise serializers.ValidationError({"title": "Title is required during creation."})

        dataset_source = data.get("dataset_source")
        if dataset_source is not None:
            try:
                data["dataset_source"] = DATASET_SOURCE_MAP[dataset_source]
            except KeyError:
                raise serializers.ValidationError({"dataset_source": "Invalid dataset source"})

        return data

    def _has_unified_tracemetrics_visualize_feature(self) -> bool:
        return features.has(
            "organizations:dashboards-trace-metrics-unified-visualize",
            self.context["organization"],
            actor=self.context["request"].user,
        )

    def _validate_tracemetrics_constraints(self, data: dict[str, Any]) -> dict[str, Any]:
        if not data.get("widget_type") == DashboardWidgetTypes.TRACEMETRICS:
            return data

        # The legacy builder shows a timeseries equation on its own, so it only
        # supports a single equation per query. The unified list mixes metrics
        # and equations, so the limit does not apply behind its feature.
        if (
            data.get("display_type")
            in {
                DashboardWidgetDisplayTypes.LINE_CHART,
                DashboardWidgetDisplayTypes.AREA_CHART,
                DashboardWidgetDisplayTypes.BAR_CHART,
            }
            and not self._has_unified_tracemetrics_visualize_feature()
        ):
            for query in data.get("queries") or []:
                aggregates = query.get("aggregates") or []
                if any(is_equation(aggregate) for aggregate in aggregates) and len(aggregates) > 1:
                    raise serializers.ValidationError(
                        {"queries": "Tracemetrics timeseries widgets support at most one equation."}
                    )
        elif data.get("display_type") == DashboardWidgetDisplayTypes.HEATMAP:
            for query in data.get("queries") or []:
                aggregates = query.get("aggregates") or []
                if any(is_equation(aggregate) for aggregate in aggregates):
                    raise serializers.ValidationError(
                        {"queries": "Heatmap widgets don't support equations."}
                    )
        elif (
            data.get("display_type") == DashboardWidgetDisplayTypes.TABLE
            and self._has_tracemetrics_table_feature()
            and all(
                not any(is_aggregate(field) for field in query.get("fields", []))
                for query in data.get("queries") or []
            )
        ):
            raise serializers.ValidationError(
                {
                    "queries": "Application Metrics table widgets require at least one aggregate. Add an aggregate or remove this widget."
                }
            )

        return data

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        self.query_warnings = {"queries": [], "columns": {}}

        if data.get("display_type") == DashboardWidgetDisplayTypes.TEXT:
            return self._validate_text_widget(data)

        query_errors = []
        has_query_error = False

        if "interval" in data:
            self._validate_interval(data)
        # Only validate and convert widget_type when the client sent it; otherwise keep
        # missing for partial updates (use existing) or default in create_widget.
        if "widget_type" in data:
            data["widget_type"] = self._validate_widget_type(data)

        if not data.get("id") and data.get("widget_type") == DashboardWidgetTypes.TRANSACTION_LIKE:
            raise serializers.ValidationError(
                {
                    "widget_type": "The transactions dataset is being deprecated. Please use the spans dataset with the `is_transaction:true` filter instead."
                }
            )

        description = data.get("description")
        description_length = len(description) if description else 0
        if description_length > MAX_WIDGET_DESCRIPTION_LENGTH:
            raise serializers.ValidationError(
                {
                    "description": f"Ensure description has no more than {MAX_WIDGET_DESCRIPTION_LENGTH} characters."
                }
            )

        if data.get("queries"):
            if data.get("widget_type") == DashboardWidgetTypes.TRACEMETRICS:
                self._validate_tracemetrics_constraints(data)

            if data.get("display_type") == DashboardWidgetDisplayTypes.HEATMAP:
                if len(data.get("queries") or []) > 1:
                    raise serializers.ValidationError(
                        {"queries": "Heatmap widgets cannot have multiple queries"}
                    )

            # Check each query to see if they have an issue or discover error depending on the type of the widget
            for query in data.get("queries") or []:
                if (
                    data.get("widget_type") == DashboardWidgetTypes.ISSUE
                    and "issue_query_error" in query
                ):
                    query_errors.append(query["issue_query_error"])
                    has_query_error = True
                elif (
                    "widget_type" not in data
                    or data.get("widget_type")
                    in [
                        DashboardWidgetTypes.DISCOVER,
                        DashboardWidgetTypes.TRANSACTION_LIKE,
                        DashboardWidgetTypes.ERROR_EVENTS,
                    ]
                ) and "discover_query_error" in query:
                    query_errors.append(query["discover_query_error"])
                    has_query_error = True

                # Heatmap widgets aggregates and columns validation
                elif data.get("display_type") == DashboardWidgetDisplayTypes.HEATMAP:
                    heatmap_query_errors: dict[str, str] = {}
                    if query.get("aggregates"):
                        if len(query.get("aggregates")) > 1:
                            if query.get("selected_aggregate") is None:
                                heatmap_query_errors["selected_aggregate"] = (
                                    "Heatmap widgets with multiple aggregates must have a selected aggregate"
                                )
                                has_query_error = True

                        heatmap_aggregates = query.get("aggregates")
                        for heatmap_aggregate in heatmap_aggregates:
                            try:
                                trace_metric = extract_trace_metric_from_aggregate(
                                    heatmap_aggregate
                                )
                                if not trace_metric:
                                    heatmap_query_errors["aggregates"] = (
                                        "Heatmap widgets are only supported by metric aggregates"
                                    )
                                    has_query_error = True

                                elif trace_metric.metric_type != "distribution":
                                    heatmap_query_errors["aggregates"] = (
                                        "Heatmap widgets are only supported by distribution type metrics"
                                    )
                                    has_query_error = True
                            except InvalidSearchQuery:
                                heatmap_query_errors["aggregates"] = (
                                    f"Invalid aggregate: {heatmap_aggregate}"
                                )
                                has_query_error = True

                    else:
                        heatmap_query_errors["aggregates"] = "Heatmap widgets require an aggregate"
                        has_query_error = True

                    if query.get("columns") and len(query.get("columns")) > 0:
                        heatmap_query_errors["columns"] = (
                            "Heatmap widgets don't support group-by columns"
                        )
                        has_query_error = True

                    if heatmap_query_errors:
                        query_errors.append(heatmap_query_errors)

                else:
                    query_errors.append({})

                self.query_warnings["queries"].append(None)
        if has_query_error:
            raise serializers.ValidationError({"queries": query_errors})
        if not data.get("id"):
            if not data.get("queries"):
                raise serializers.ValidationError(
                    {"queries": "One or more queries are required to create a widget"}
                )
            if not data.get("title"):
                if not data.get("widget_type") == DashboardWidgetTypes.METRICS:
                    raise serializers.ValidationError(
                        {"title": "Title is required during creation."}
                    )
            if data.get("display_type") is None:
                raise serializers.ValidationError(
                    {"displayType": "displayType is required during creation."}
                )

        # A new widget without a limit gets a default one.
        # DashboardDetailsSerializer does the same for existing widgets, whose
        # saved fields a request can leave out.
        if not data.get("id") and data.get("limit") is None:
            default_limit = get_default_widget_limit(
                data.get("display_type"), data.get("queries") or []
            )
            if default_limit is not None:
                data["limit"] = default_limit
        # Validate limit based on display type: categorical bar charts allow up to 25,
        # tables up to 20, all other chart types up to 10.
        widget_limit = data.get("limit")
        if widget_limit is not None and "display_type" in data:
            max_allowed = get_max_widget_limit(cast("int", data.get("display_type")))
            if widget_limit > max_allowed:
                raise serializers.ValidationError(
                    {"limit": f"The maximum limit for this display type is {max_allowed}."}
                )

        # Validate widget thresholds
        thresholds = data.get("thresholds")
        if data.get("display_type") == DashboardWidgetDisplayTypes.HEATMAP and thresholds:
            raise serializers.ValidationError(
                {"thresholds": "Heatmap widgets do not support thresholds."}
            )

        if thresholds:
            max_values = thresholds.get("max_values")
            allowed_max_keys = [key.value for key in ThresholdMaxKeys]
            if max_values:
                for i in range(len(max_values)):
                    max_key = f"max{i + 1}"

                    if max_key not in allowed_max_keys:
                        raise serializers.ValidationError(
                            {"thresholds": f"Invalid maximum key {max_key}"}
                        )

                    if max_values.get(max_key):
                        if max_values.get(max_key) < 0:
                            raise serializers.ValidationError(
                                {"thresholds": {max_key: "Maximum values can not be negative"}}
                            )
                        elif i > 0:
                            prev_max_key = f"max{i}"
                            if max_values.get(prev_max_key) and max_values.get(
                                prev_max_key
                            ) >= max_values.get(max_key):
                                raise serializers.ValidationError(
                                    {
                                        "thresholds": {
                                            max_key: "Maximum value must be greater than minimum."
                                        }
                                    }
                                )

                if len(max_values) < len(ThresholdMaxKeys):
                    for key in allowed_max_keys:
                        if max_values.get(key) is None:
                            raise serializers.ValidationError(
                                {
                                    "thresholds": {
                                        key: "Must set all threshold maximums or none at all."
                                    }
                                }
                            )
            preferred_polarity = thresholds.get("preferred_polarity")
            if preferred_polarity is not None and preferred_polarity not in ("+", "-", ""):
                raise serializers.ValidationError(
                    {"thresholds": {"preferred_polarity": "Must be '+', '-', or empty string."}}
                )
            time_window = thresholds.get("time_window")
            parsed_time_window = (
                parse_stats_period(time_window) if isinstance(time_window, str) else None
            )
            if time_window is not None and (
                parsed_time_window is None or parsed_time_window <= timedelta(0)
            ):
                raise serializers.ValidationError(
                    {
                        "thresholds": {
                            "time_window": "Time window must be a positive stats period, such as '5m', '1h', or '1d'."
                        }
                    }
                )
        widget_type = data.get("widget_type")
        if widget_type and widget_type in {
            DashboardWidgetTypes.ERROR_EVENTS,
            DashboardWidgetTypes.TRANSACTION_LIKE,
        }:
            data["discover_widget_split"] = widget_type

        dataset_source = data.get("dataset_source")
        if dataset_source is not None:
            try:
                data["dataset_source"] = DATASET_SOURCE_MAP[dataset_source]
            except KeyError:
                raise serializers.ValidationError({"dataset_source": "Invalid dataset source"})

        return data


class DashboardPermissionsSerializer(CamelSnakeSerializer[Dashboard]):
    is_editable_by_everyone = serializers.BooleanField(
        help_text="Whether the dashboard is editable by everyone.",
    )
    teams_with_edit_access = serializers.ListField(
        child=serializers.IntegerField(),
        help_text="List of team IDs that have edit access to a dashboard.",
        required=False,
        default=list,
    )

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        if "teams_with_edit_access" in data:
            team_ids = data["teams_with_edit_access"]
            existing_team_ids = set(
                Team.objects.filter(
                    id__in=team_ids, organization=self.context["organization"]
                ).values_list("id", flat=True)
            )
            invalid_team_ids = set(team_ids) - existing_team_ids
            if invalid_team_ids:
                invalid_team_ids_str = [str(id) for id in invalid_team_ids]
                raise serializers.ValidationError(
                    f"Cannot update dashboard edit permissions. Teams with IDs {oxfordize_list(invalid_team_ids_str)} do not exist."
                )
        return data


class DashboardDetailsSerializer(CamelSnakeSerializer[Dashboard]):
    # Is a string because output serializers also make it a string.
    id = serializers.CharField(required=False, help_text="A dashboard's unique id.")
    title = serializers.CharField(
        required=False, max_length=255, help_text="The user-defined dashboard title."
    )
    widgets = DashboardWidgetSerializer(
        many=True, required=False, help_text="A json list of widgets saved in this dashboard."
    )
    projects = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        help_text="The saved projects filter for this dashboard.",
    )
    environment = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        allow_null=True,
        help_text="The saved environment filter for this dashboard.",
    )
    period = serializers.CharField(
        required=False, allow_null=True, help_text="The saved time range period for this dashboard."
    )
    start = serializers.DateTimeField(
        required=False, allow_null=True, help_text="The saved start time for this dashboard."
    )
    end = serializers.DateTimeField(
        required=False, allow_null=True, help_text="The saved end time for this dashboard."
    )
    filters = serializers.DictField(
        required=False, help_text="The saved filters for this dashboard."
    )
    utc = serializers.BooleanField(
        required=False,
        help_text="Setting that lets you display saved time range for this dashboard in UTC.",
    )
    validate_id = validate_id
    permissions = DashboardPermissionsSerializer(
        required=False,
        allow_null=True,
        help_text="Permissions that restrict users from editing dashboards",
    )
    query_priority = serializers.ChoiceField(
        choices=QueryPriorities.as_text_choices(),
        required=False,
        allow_null=True,
        help_text="The query priority",
    )

    def validate_projects(self, projects: list[int]) -> set[int]:
        from sentry.api.validators import validate_project_ids

        allowed_project_ids = {project.id for project in self.context["projects"]}
        # Without a `project` query param, `projects` holds only the member's team
        # projects. Open membership also grants access to the rest of the org's projects.
        unchecked_project_ids = set(projects) - allowed_project_ids - ALL_ACCESS_PROJECTS
        if unchecked_project_ids:
            requested_projects = Project.objects.filter(
                organization_id=self.context["organization"].id,
                id__in=unchecked_project_ids,
                status=ObjectStatus.ACTIVE,
            )
            allowed_project_ids.update(
                project.id
                for project in filter_projects_by_permissions(
                    list(requested_projects), self.context["request"], include_all_accessible=True
                )
            )

        return validate_project_ids(projects, allowed_project_ids)

    def validate_query_transformation_updates(self, widgets: list[dict[str, Any]]) -> None:
        # We only want to count queries that have an id, those without one are duplicates
        for widget in widgets:
            if widget.get("id"):
                continue
            for query in widget.get("queries", []):
                query.pop("id", None)
        query_ids = [
            query["id"]
            for widget in widgets
            for query in widget.get("queries", [])
            if "id" in query
        ]
        if len(query_ids) != len(set(query_ids)):
            raise serializers.ValidationError({"widgets": "Query IDs must be unique."})
        existing_queries: dict[tuple[int | None, int | None], DashboardWidgetQuery] = {}
        if isinstance(self.instance, Dashboard) and query_ids:
            existing_queries = {
                (query.widget_id, query.id): query
                for query in DashboardWidgetQuery.objects.filter(
                    widget__dashboard=self.instance, id__in=query_ids
                )
            }
        widget_errors: list[dict[str, Any]] = [{} for _ in widgets]
        for widget_index, widget in enumerate(widgets):
            queries = widget.get("queries", [])
            query_errors: list[dict[str, Any] | list[Any]] = [{} for _ in queries]
            for query_index, data in enumerate(queries):
                if "aggregates" not in data and "transformations" not in data:
                    continue
                query = existing_queries.get((widget.get("id"), data.get("id")))
                try:
                    validate_transformation_indices(
                        data.get("transformations", query.transformations if query else None) or {},
                        len(data.get("aggregates", query.aggregates if query else None) or []),
                    )
                except serializers.ValidationError as error:
                    query_errors[query_index] = error.detail
            if any(query_errors):
                widget_errors[widget_index] = {"queries": query_errors}
        if any(widget_errors):
            raise serializers.ValidationError({"widgets": widget_errors})

    def validate_widget_layout_updates(self, widgets: list[dict[str, Any]]) -> None:
        if not isinstance(self.instance, Dashboard) or self.context.get(
            "allow_legacy_widget_heights", False
        ):
            return

        widget_ids = [widget["id"] for widget in widgets if "id" in widget]
        existing_widgets = DashboardWidget.objects.filter(
            dashboard=self.instance, id__in=widget_ids
        ).in_bulk()
        widget_errors: list[dict[str, Any]] = [{} for _ in widgets]

        for index, widget_data in enumerate(widgets):
            widget_id = widget_data.get("id")
            existing_widget = existing_widgets.get(widget_id) if widget_id is not None else None
            if widget_id is not None and existing_widget is None:
                continue

            old_display_type = existing_widget.display_type if existing_widget else None
            old_layout = (
                existing_widget.detail.get("layout")
                if existing_widget is not None and existing_widget.detail
                else None
            )
            new_display_type = widget_data.get("display_type", old_display_type)
            new_layout = widget_data.get("layout", old_layout)
            if new_display_type is None:
                continue

            old_error = (
                get_widget_layout_height_error(old_display_type, old_layout)
                if old_display_type is not None
                else None
            )
            new_error = get_widget_layout_height_error(new_display_type, new_layout)
            if new_error is not None and (existing_widget is None or old_error is None):
                widget_errors[index] = {"layout": {"h": new_error}}

        if any(widget_errors):
            raise serializers.ValidationError({"widgets": widget_errors})

    def validate_widget_limit_updates(self, widgets: list[dict[str, Any]]) -> None:
        """
        Checks the limit of each existing widget whose display type, queries, or
        limit the request changes, using the saved fields the request leaves out,
        as update_widget keeps them. When the request leaves the limit out, it
        gets the limit the widget builder would set for the change.
        """
        if not isinstance(self.instance, Dashboard):
            return

        widget_ids = [
            widget["id"]
            for widget in widgets
            if "id" in widget and any(key in widget for key in ("display_type", "queries", "limit"))
        ]
        if not widget_ids:
            return
        existing_widgets = DashboardWidget.objects.filter(
            dashboard=self.instance, id__in=widget_ids
        ).in_bulk()
        saved_queries: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for query in DashboardWidgetQuery.objects.filter(widget_id__in=existing_widgets).order_by(
            "order"
        ):
            saved_queries[query.widget_id].append(
                {"columns": query.columns, "aggregates": query.aggregates}
            )
        widget_errors: list[dict[str, Any]] = [{} for _ in widgets]

        for index, widget_data in enumerate(widgets):
            widget_id = widget_data.get("id")
            existing_widget = existing_widgets.get(widget_id) if widget_id is not None else None
            if existing_widget is None:
                continue

            display_type = widget_data.get("display_type", existing_widget.display_type)
            if display_type == DashboardWidgetDisplayTypes.TEXT:
                continue
            limit = widget_data.get("limit")
            if limit is not None:
                max_allowed = get_max_widget_limit(display_type)
                if limit > max_allowed:
                    widget_errors[index] = {
                        "limit": f"The maximum limit for this display type is {max_allowed}."
                    }
                continue

            widget_data["limit"] = get_updated_widget_limit(
                display_type,
                widget_data.get("queries", saved_queries[existing_widget.id]),
                None if "limit" in widget_data else existing_widget.limit,
                display_type != existing_widget.display_type,
            )

        if any(widget_errors):
            raise serializers.ValidationError({"widgets": widget_errors})

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        start = data.get("start")
        end = data.get("end")

        if start and end and start >= end:
            raise serializers.ValidationError("start must be before end")

        if len(data.get("widgets", [])) > Dashboard.MAX_WIDGETS:
            raise serializers.ValidationError(
                f"Number of widgets must be less than {Dashboard.MAX_WIDGETS}"
            )

        self.validate_widget_layout_updates(data.get("widgets", []))
        self.validate_widget_limit_updates(data.get("widgets", []))
        self.validate_query_transformation_updates(data.get("widgets", []))

        permissions = data.get("permissions")
        if permissions and self.instance:
            currentUser = self.context["request"].user
            # managers and owners
            has_write_access = self.context["request"].access.has_scope("org:write")
            if self.instance.created_by_id != currentUser.id and not has_write_access:
                raise serializers.ValidationError(
                    "Only the Dashboard Creator may modify Dashboard Edit Access"
                )

        return data

    def update_dashboard_filters(self, instance: Dashboard, validated_data: dict[str, Any]) -> None:
        page_filter_keys = ["environment", "period", "start", "end", "utc"]
        dashboard_filter_keys = ["release", "release_id"]

        dashboard_filter_keys.append("global_filter")

        filters = {}

        if "projects" in validated_data:
            if validated_data["projects"] == ALL_ACCESS_PROJECTS:
                filters["all_projects"] = True
                instance.projects.clear()
            else:
                if instance.filters and instance.filters.get("all_projects"):
                    filters["all_projects"] = False
                instance.projects.set(validated_data["projects"])

        for key in page_filter_keys:
            if key in validated_data:
                filters[key] = validated_data[key]

        for key in dashboard_filter_keys:
            if "filters" in validated_data and key in validated_data["filters"]:
                filters[key] = validated_data["filters"][key]

        if filters:
            instance.filters = filters
            instance.save()

    def update_permissions(self, instance: Dashboard, validated_data: dict[str, Any]) -> None:
        if "permissions" in validated_data and validated_data["permissions"] is not None:
            permissions_data = validated_data["permissions"]
            permissions = DashboardPermissions.objects.update_or_create(
                dashboard=instance,
                defaults={
                    "is_editable_by_everyone": permissions_data["is_editable_by_everyone"],
                },
            )[0]
            if "teams_with_edit_access" in permissions_data:
                teams_data = permissions_data["teams_with_edit_access"]
                if teams_data == [] or permissions_data["is_editable_by_everyone"] is True:
                    permissions.teams_with_edit_access.clear()
                else:
                    permissions.teams_with_edit_access.set(
                        Team.objects.filter(
                            id__in=teams_data, organization=self.context["organization"]
                        )
                    )

            instance.permissions = permissions

    def create(self, validated_data: dict[str, Any]) -> Dashboard:
        """
        Create a dashboard, and create any widgets and their queries

        Only call save() on this serializer from within a transaction or
        bad things will happen
        """
        self.instance = Dashboard.objects.create(
            organization=self.context["organization"],
            title=validated_data["title"],
            query_priority=validated_data.get("query_priority"),
            **get_creator_reference(self.context["request"]),
        )

        assert self.instance is not None

        if "widgets" in validated_data:
            self.update_widgets(self.instance, validated_data["widgets"])

        self.update_dashboard_filters(self.instance, validated_data)

        self.update_permissions(self.instance, validated_data)

        return self.instance

    def update(self, instance: Dashboard, validated_data: dict[str, Any]) -> Dashboard:
        """
        Update a dashboard, the connected widgets and queries

        - Widgets in the dashboard currently, but not in validated_data will be removed.
        - Widgets without ids will be created.
        - Widgets with matching IDs will be updated.

        Only call save() on this serializer from within a transaction or
        bad things will happen
        """
        instance.title = validated_data.get("title", instance.title)
        instance.query_priority = validated_data.get("query_priority", instance.query_priority)
        instance.save()

        if "widgets" in validated_data:
            self.update_widgets(instance, validated_data["widgets"])

        self.update_dashboard_filters(instance, validated_data)

        self.update_permissions(instance, validated_data)

        return instance

    def update_widgets(self, instance: Dashboard, widget_data: list[dict[str, Any]]) -> None:
        with traces.start_span(
            name="dashboard.update_widgets", attributes={"sentry.op": "function"}
        ):
            widget_ids = [widget["id"] for widget in widget_data if "id" in widget]

            existing_widgets = DashboardWidget.objects.filter(dashboard=instance, id__in=widget_ids)
            existing_map = {widget.id: widget for widget in existing_widgets}

            # Remove widgets that are not in the current request.
            self.remove_missing_widgets(instance.id, widget_ids)

            for i, data in enumerate(widget_data):
                widget_id = data.get("id")
                if widget_id and widget_id in existing_map:
                    # Update existing widget.
                    self.update_widget(existing_map[widget_id], data)
                elif not widget_id:
                    # Create a new widget.
                    self.create_widget(instance, data)
                else:
                    # Usually a client saving a stale copy of the dashboard after one of its
                    # widgets was deleted elsewhere, so log it instead of creating an error.
                    sdk_logger.info(
                        "dashboard.update_widgets.widget_not_in_dashboard",
                        attributes={
                            "dashboard.org_slug": instance.organization.slug,
                            "dashboard.dashboard_id": instance.id,
                            "dashboard.widget_id": widget_id,
                            "dashboard.existing_widget_ids": str(list(existing_map.keys())),
                            "dashboard.requested_widget_ids": str(widget_ids),
                        },
                    )
                    raise serializers.ValidationError(
                        "You cannot update widgets that are not part of this dashboard."
                    )

    def remove_missing_widgets(self, dashboard_id: int, keep_ids: list[int]) -> None:
        """
        Removes current widgets belonging to dashboard not in keep_ids.
        """
        DashboardWidget.objects.filter(dashboard_id=dashboard_id).exclude(id__in=keep_ids).delete()

    def create_widget(self, dashboard: Dashboard, widget_data: dict[str, Any]) -> None:
        is_text_widget = widget_data.get("display_type") == DashboardWidgetDisplayTypes.TEXT

        widget = DashboardWidget.objects.create(
            dashboard=dashboard,
            display_type=widget_data["display_type"],
            title=widget_data["title"],
            description=widget_data.get("description", None),
            thresholds=widget_data.get("thresholds", None),
            interval=widget_data.get("interval", "5m"),
            widget_type=(
                None
                if is_text_widget
                else widget_data.get("widget_type", DashboardWidgetTypes.ERROR_EVENTS)
            ),
            discover_widget_split=widget_data.get("discover_widget_split", None),
            limit=widget_data.get("limit", None),
            detail={
                "layout": widget_data.get("layout"),
                "axis_range": widget_data.get("axis_range"),
                "legend_type": widget_data.get("legend_type"),
            },
            dataset_source=widget_data.get("dataset_source", DatasetSourcesTypes.USER.value),
        )

        # text widgets don't have queries
        if is_text_widget:
            return

        new_queries = []
        query_data_list = widget_data.pop("queries")
        for i, query in enumerate(query_data_list):
            new_queries.append(
                DashboardWidgetQuery(
                    widget=widget,
                    fields=query["fields"],
                    aggregates=query.get("aggregates"),
                    transformations=query.get("transformations"),
                    columns=query.get("columns"),
                    field_aliases=query.get("field_aliases"),
                    conditions=query["conditions"],
                    name=query.get("name", ""),
                    orderby=query.get("orderby", ""),
                    order=i,
                    is_hidden=query.get("is_hidden", False),
                    selected_aggregate=query.get("selected_aggregate"),
                )
            )

        DashboardWidgetQuery.objects.bulk_create(new_queries)

        # Handle field links for each query
        for query_obj, query_data in zip(new_queries, query_data_list):
            if "linked_dashboards" in query_data and query_data["linked_dashboards"]:
                self._update_or_create_field_links(
                    query_obj, query_data.get("linked_dashboards", []), widget
                )

    def _update_or_create_field_links(
        self,
        query: DashboardWidgetQuery,
        linked_dashboards: list[LinkedDashboard],
        widget: DashboardWidget,
    ) -> None:
        """
        Update DashboardFieldLink entries for a query.
        linked_dashboards is expected to be an array of dicts with format {"field": str, "dashboard_id": int}
        This can be further optimized, currently we are doing one bulk update for every widget query, but we could do one bulk update for all widget queries at once.
        In practice a table typically has only one query, so this is not a big deal.
        """
        organization = self.context["organization"]
        linked_dashboards = linked_dashboards or []

        with traces.start_span(
            name="dashboard.update_or_create_field_links", attributes={"sentry.op": "function"}
        ) as span:
            # Get the set of fields that should exist
            new_fields = set()
            field_links_to_create = []

            widget_display_type = widget.display_type
            legend_type = widget.detail.get("legend_type") if widget.detail else None
            span.set_attribute(
                "linked_dashboards",
                repr(
                    [
                        {"field": ld.get("field"), "dashboard_id": ld.get("dashboard_id")}
                        for ld in linked_dashboards
                    ]
                ),
            )
            span.set_attribute("widget_display_type", widget_display_type)
            span.set_attribute("query_id", query.id)
            span.set_attribute("widget_id", widget.id)

            is_breakdown_chart = (
                widget_display_type
                in (
                    DashboardWidgetDisplayTypes.LINE_CHART,
                    DashboardWidgetDisplayTypes.BAR_CHART,
                )
                and legend_type == DashboardWidgetLegendType.BREAKDOWN
            )
            supports_field_links = (
                widget_display_type == DashboardWidgetDisplayTypes.TABLE or is_breakdown_chart
            )

            if not supports_field_links and len(linked_dashboards) > 0:
                raise serializers.ValidationError(
                    "Field links are only supported for table widgets and breakdown charts"
                )

            if not supports_field_links and len(linked_dashboards) < 1:
                return

            # Validate no duplicate fields in linked dashboards
            linked_fields = [ld.get("field") for ld in linked_dashboards]
            if len(linked_fields) != len(set(linked_fields)):
                raise serializers.ValidationError("Duplicate fields in linked dashboards")

            # check if the linked dashboard field appears in the columns (group bys) of the query
            if not all(
                field in (query.columns or [])
                for field in [
                    linked_dashboard.get("field") for linked_dashboard in linked_dashboards
                ]
            ):
                raise serializers.ValidationError(
                    "Linked dashboard field does not appear in the columns of the widget query"
                )

            # Validate all linked dashboard IDs belong to this organization
            linked_dashboard_ids = {
                int(ld["dashboard_id"])
                for ld in linked_dashboards
                if ld.get("field") and ld.get("dashboard_id")
            }
            if linked_dashboard_ids:
                valid_ids = set(
                    Dashboard.objects.filter(
                        id__in=linked_dashboard_ids,
                        organization_id=organization.id,
                    ).values_list("id", flat=True)
                )
                invalid_ids = linked_dashboard_ids - valid_ids
                if invalid_ids:
                    raise serializers.ValidationError("Linked dashboard does not exist")

            for link_data in linked_dashboards:
                field = link_data.get("field")
                dashboard_id = link_data.get("dashboard_id")
                if field and dashboard_id:
                    new_fields.add(field)
                    field_links_to_create.append(
                        DashboardFieldLink(
                            dashboard_widget_query=query,
                            field=field,
                            dashboard_id=int(dashboard_id),
                        )
                    )

            # Delete field links that are no longer in the request
            DashboardFieldLink.objects.filter(dashboard_widget_query=query).exclude(
                field__in=new_fields
            ).delete()

            with traces.start_span(
                name="dashboard.update_or_create_field_links.bulk_create",
                attributes={
                    "sentry.op": "db.bulk_create",
                    "new_fields": list(new_fields),
                    "query_id": query.id,
                    "widget_id": widget.id,
                    "widget_display_type": widget.display_type,
                    "linked_dashboards": repr(
                        [
                            {"field": ld.get("field"), "dashboard_id": ld.get("dashboard_id")}
                            for ld in linked_dashboards
                        ]
                    ),
                    "field_links_count": len(field_links_to_create),
                },
            ):
                # Use bulk_create with update_conflicts to effectively upsert (i.e bulk update or create)
                if field_links_to_create:
                    DashboardFieldLink.objects.bulk_create(
                        field_links_to_create,
                        update_conflicts=True,
                        unique_fields=["dashboard_widget_query", "field"],
                        update_fields=["dashboard_id"],
                    )

    def update_widget(self, widget: DashboardWidget, data: dict[str, Any]) -> None:
        prev_layout = widget.detail.get("layout") if widget.detail else None
        prev_axis_range = widget.detail.get("axis_range") if widget.detail else None
        prev_legend_type = widget.detail.get("legend_type") if widget.detail else None
        is_text_widget = data.get("display_type") == DashboardWidgetDisplayTypes.TEXT

        widget.title = data.get("title", widget.title)
        widget.description = data.get("description", widget.description)
        widget.thresholds = data.get("thresholds", widget.thresholds)
        widget.display_type = data.get("display_type", widget.display_type)
        widget.interval = data.get("interval", widget.interval)
        widget.widget_type = data.get("widget_type", widget.widget_type)
        widget.discover_widget_split = data.get(
            "discover_widget_split", widget.discover_widget_split
        )
        widget.limit = data.get("limit", widget.limit)
        new_dataset_source = data.get("dataset_source", widget.dataset_source)
        widget.dataset_source = new_dataset_source
        widget.detail = {
            "layout": data.get("layout", prev_layout),
            "axis_range": data.get("axis_range", prev_axis_range),
            "legend_type": data.get("legend_type", prev_legend_type),
        }

        # Text widgets don't have widget_type or dataset_source
        if is_text_widget:
            setattr(widget, "widget_type", None)
            setattr(widget, "discover_widget_split", None)
            widget.dataset_source = DatasetSourcesTypes.UNKNOWN.value
        elif widget.widget_type == DashboardWidgetTypes.SPANS:
            if new_dataset_source == DatasetSourcesTypes.USER.value:
                widget.changed_reason = None
        # we don't want to reset dataset source for spans widgets in case they are part of the migration
        elif widget.widget_type not in [
            DashboardWidgetTypes.DISCOVER,
            DashboardWidgetTypes.TRANSACTION_LIKE,
            DashboardWidgetTypes.ERROR_EVENTS,
        ]:
            # Reset the discover split fields if the widget type is no longer
            # a discover/errors/transactions widget
            setattr(widget, "discover_widget_split", None)
            widget.dataset_source = DatasetSourcesTypes.UNKNOWN.value

        if (
            getattr(widget, "widget_type") is None
            and widget.display_type != DashboardWidgetDisplayTypes.TEXT
        ):
            raise serializers.ValidationError(
                {"widget_type": "`widgetType` is required for widgets that are not text widgets"}
            )

        widget.save()

        if is_text_widget:
            # Text widgets don't have queries - delete all if the previous widget had queries
            DashboardWidgetQuery.objects.filter(widget=widget).delete()
        elif "queries" in data:
            self.update_widget_queries(widget, data["queries"])

    def update_widget_queries(self, widget: DashboardWidget, data: list[dict[str, Any]]) -> None:
        query_ids = [query["id"] for query in data if "id" in query]
        all_query_array: list[QueryArrayEntry] = []
        self.remove_missing_queries(widget.id, query_ids)

        existing = DashboardWidgetQuery.objects.filter(widget=widget, id__in=query_ids)
        existing_map = {query.id: query for query in existing}

        # Get new ordering start point to avoid constraint errors
        next_order = get_next_query_order(widget.id)

        new_queries = []
        update_queries = []
        for i, query_data in enumerate(data):
            query_id = query_data.get("id")
            if query_id and query_id in existing_map:
                update_query = self.update_widget_query(
                    existing_map[query_id], query_data, next_order + i
                )
                all_query_array.append({"query_obj": update_query, "query_data": query_data})
                update_queries.append(update_query)
            elif not query_id:
                new_query = DashboardWidgetQuery(
                    widget=widget,
                    fields=query_data["fields"],
                    aggregates=query_data.get("aggregates"),
                    transformations=query_data.get("transformations"),
                    columns=query_data.get("columns"),
                    field_aliases=query_data.get("field_aliases"),
                    conditions=query_data["conditions"],
                    name=query_data.get("name", ""),
                    is_hidden=query_data.get("is_hidden", False),
                    orderby=query_data.get("orderby", ""),
                    order=next_order + i,
                    selected_aggregate=query_data.get("selected_aggregate"),
                )
                new_queries.append(new_query)
                all_query_array.append({"query_obj": new_query, "query_data": query_data})
            else:
                raise serializers.ValidationError("You cannot use a query not owned by this widget")
        DashboardWidgetQuery.objects.bulk_create(new_queries)

        for query_entry in all_query_array:
            if "linked_dashboards" in query_entry["query_data"]:
                self._update_or_create_field_links(
                    query_entry["query_obj"],
                    query_entry["query_data"].get("linked_dashboards", []),
                    widget,
                )

    def update_widget_query(
        self, query: DashboardWidgetQuery, data: dict[str, Any], order: int
    ) -> DashboardWidgetQuery:
        query.name = data.get("name", query.name)
        query.fields = data.get("fields", query.fields)
        query.conditions = data.get("conditions", query.conditions)
        query.orderby = data.get("orderby", query.orderby)
        query.aggregates = data.get("aggregates", query.aggregates)
        query.transformations = data.get("transformations", query.transformations)
        query.columns = data.get("columns", query.columns)
        query.field_aliases = data.get("field_aliases", query.field_aliases)
        query.is_hidden = data.get("is_hidden", query.is_hidden)
        query.selected_aggregate = data.get("selected_aggregate", query.selected_aggregate)

        query.order = order
        query.save()
        return query

    def remove_missing_queries(self, widget_id: int, keep_ids: list[int]) -> None:
        DashboardWidgetQuery.objects.filter(widget_id=widget_id).exclude(id__in=keep_ids).delete()

    def validate_query_priority(self, query_priority: str) -> int:
        priority = QueryPriorities.get_id_for_type_name(query_priority)
        if priority is None:
            return QueryPriorities.NORMAL
        return priority


class DashboardCreateWidgetSerializer(DashboardWidgetSerializer):
    layout: BaseWidgetLayoutSerializer = DashboardCreateWidgetLayoutSerializer(
        required=False, allow_null=True
    )

    def validate(self, data: dict[str, Any]) -> dict[str, Any]:
        data = super().validate(data)
        layout = data.get("layout")
        display_type = data.get("display_type")
        if layout is None or display_type is None:
            return data

        height_error = get_widget_layout_height_error(display_type, layout)
        if height_error is not None:
            raise serializers.ValidationError({"layout": {"h": height_error}})

        layout["minH"] = get_min_widget_height(display_type)
        return data


class DashboardSerializer(DashboardDetailsSerializer):
    widgets = DashboardCreateWidgetSerializer(
        many=True, required=False, help_text="A json list of widgets saved in this dashboard."
    )
    title = serializers.CharField(
        required=True, max_length=255, help_text="The user defined title for this dashboard."
    )
    is_favorited = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Favorite the dashboard automatically for the request user",
    )


class DashboardStarredOrderSerializer(serializers.Serializer):
    dashboard_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=True,
        help_text="IDs of the requesting user's starred dashboards, in their new order.",
    )

    def validate_dashboard_ids(self, dashboard_ids: list[int]) -> list[int]:
        if len(dashboard_ids) != len(set(dashboard_ids)):
            raise serializers.ValidationError("Single dashboard cannot take up multiple positions")
        return dashboard_ids
