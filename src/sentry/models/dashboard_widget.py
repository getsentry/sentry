from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Literal

from django.contrib.postgres.fields.array import ArrayField
from django.db import models
from django.db.models.functions import Now
from django.utils import timezone
from django.utils.translation import gettext_lazy

from sentry.backup.scopes import RelocationScope
from sentry.db.models import (
    BoundedPositiveIntegerField,
    FlexibleForeignKey,
    Model,
    cell_silo_model,
    sane_repr,
)
from sentry.db.models.base import DefaultFieldsModel
from sentry.db.models.fields import JSONField

ON_DEMAND_ENABLED_KEY = "enabled"


class TypesClass:
    TYPES: list[tuple[int, str]]

    @classmethod
    def as_choices(cls) -> list[tuple[int, str]]:
        return [(k, str(v)) for k, v in cls.TYPES]

    @classmethod
    def as_text_choices(cls) -> list[tuple[str, str]]:
        return [(str(v), str(v)) for _, v in cls.TYPES]

    @classmethod
    def get_type_name(cls, num: int) -> str | None:
        for id, name in cls.TYPES:
            if id == num:
                return name
        return None

    @classmethod
    def get_id_for_type_name(cls, type_name: str) -> int | None:
        for id, name in cls.TYPES:
            if type_name == name:
                return id
        return None


class DashboardWidgetTypes(TypesClass):
    DISCOVER = 0
    """
    Old way of accessing error events and transaction events simultaneously @deprecated. Use ERROR_EVENTS or TRANSACTION_LIKE instead.
    """
    ISSUE = 1
    RELEASE_HEALTH = 2
    METRICS = 3
    ERROR_EVENTS = 100
    """
     Error side of the split from Discover.
    """
    TRANSACTION_LIKE = 101
    """
    This targets transaction-like data from the split from discover. Itt may either use 'Transactions' events or 'PerformanceMetrics' depending on on-demand, MEP metrics, etc.
    """
    SPANS = 102
    """
    These represent the logs trace item type on the EAP dataset.
    """
    LOGS = 103
    """
    These represent the tracemetrics item type on the EAP dataset.
    """
    TRACEMETRICS = 104
    """
    Mobile app size metrics from preprod item type on the EAP dataset.
    """
    PREPROD_APP_SIZE = 105

    TYPES = [
        (DISCOVER, "discover"),
        (ISSUE, "issue"),
        (
            RELEASE_HEALTH,
            "metrics",
        ),
        (ERROR_EVENTS, "error-events"),
        (TRANSACTION_LIKE, "transaction-like"),
        (SPANS, "spans"),
        (LOGS, "logs"),
        (TRACEMETRICS, "tracemetrics"),
        (PREPROD_APP_SIZE, "preprod-app-size"),
    ]
    TYPE_NAMES = [t[1] for t in TYPES]


class DashboardWidgetLegendType(str, Enum):
    DEFAULT = "default"
    BREAKDOWN = "breakdown"

    @classmethod
    def as_text_choices(cls) -> list[tuple[str, str]]:
        return [(member.value, member.value) for member in cls]


class DatasetSourcesTypes(Enum):
    """
    Ambiguous queries that haven't been or couldn't be categorized into a
    specific dataset.
    """

    UNKNOWN = 0
    """
     Dataset inferred by either running the query or using heuristics.
    """
    INFERRED = 1
    """
     Canonical dataset, user explicitly selected it.
    """
    USER = 2
    """
     Was an ambiguous dataset forced to split (i.e. we picked a default)
    """
    FORCED = 3
    """
     Dataset inferred by split script, version 1
    """
    SPLIT_VERSION_1 = 4
    """
     Dataset inferred by split script, version 2
    """
    SPLIT_VERSION_2 = 5
    """
     Dataset modified by transaction -> span migration
    """
    SPAN_MIGRATION_VERSION_1 = 6
    """
     Dataset modified by using the widget snapshot to restore the original transaction query
    """
    RESTORED_SPAN_MIGRATION_VERSION_1 = 7
    """
     Dataset modified by the transaction -> span migration version 2
    """
    SPAN_MIGRATION_VERSION_2 = 8
    """
    Dataset modified by the transaction -> span migration version 3
    """
    SPAN_MIGRATION_VERSION_3 = 9
    """
    Dataset modified by the transaction -> span migration version 4 (fixing boolean bug)
    """
    SPAN_MIGRATION_VERSION_4 = 10
    """
    Dataset modified by the transaction -> span migration version 5 (fixing boolean bug again)
    """
    SPAN_MIGRATION_VERSION_5 = 11

    @classmethod
    def as_choices(cls) -> tuple[tuple[int, str], ...]:
        return tuple((source.value, source.name.lower()) for source in cls)

    @classmethod
    def as_text_choices(cls) -> tuple[tuple[str, int], ...]:
        return tuple((source.name.lower(), source.value) for source in cls)


# TODO: Can eventually be replaced solely with TRANSACTION_MULTI once no more dashboards use Discover.
TransactionWidgetType = [DashboardWidgetTypes.DISCOVER, DashboardWidgetTypes.TRANSACTION_LIKE]
# TODO: Can be replaced once conditions are replaced at all callsite to split transaction and error behaviour, and once dashboard no longer have saved Discover dataset.
DiscoverFullFallbackWidgetType = [
    DashboardWidgetTypes.DISCOVER,
    DashboardWidgetTypes.ERROR_EVENTS,
    DashboardWidgetTypes.TRANSACTION_LIKE,
]


class DashboardWidgetDisplayTypes(TypesClass):
    LINE_CHART = 0
    AREA_CHART = 1
    BAR_CHART = 3
    TABLE = 4
    BIG_NUMBER = 6
    DETAILS = 8
    CATEGORICAL_BAR_CHART = 9
    WHEEL = 10
    RAGE_AND_DEAD_CLICKS = 11
    SERVER_TREE = 12
    TEXT = 13
    AGENTS_TRACES_TABLE = 14
    HEATMAP = 15
    TYPES = [
        (LINE_CHART, "line"),
        (AREA_CHART, "area"),
        (BAR_CHART, "bar"),
        (TABLE, "table"),
        (BIG_NUMBER, "big_number"),
        (DETAILS, "details"),
        (CATEGORICAL_BAR_CHART, "categorical_bar"),
        (WHEEL, "wheel"),
        (RAGE_AND_DEAD_CLICKS, "rage_and_dead_clicks"),
        (SERVER_TREE, "server_tree"),
        (TEXT, "text"),
        (AGENTS_TRACES_TABLE, "agents_traces_table"),
        (HEATMAP, "heatmap"),
    ]
    TYPE_NAMES = [t[1] for t in TYPES]


@dataclass(frozen=True)
class DisplayTypeConfig:
    """
    What the backend knows about one widget display type. Check a display
    type's config instead of listing display types where the rule applies.
    """

    data_request: Literal["timeseries", "table"] | None = None
    """
    The request the frontend makes for the widget's data, like usesTimeSeriesData
    in static/app/views/dashboards/utils.tsx: events-timeseries for "timeseries",
    events for "table". None for display types that fetch their own data.
    """
    min_height: int = 2
    """The fewest grid rows the widget can take up."""
    max_limit: int = 10
    """The most groups or rows the widget shows."""
    needs_limit: bool = True
    """
    Whether the widget needs a limit when it has group-by columns, because it
    shows one series per group. Too many groups can stop it from loading.
    """
    field_links: Literal["always", "breakdown_legend"] | None = None
    """When the widget can link a field to another dashboard."""
    internal: bool = False
    """
    Only built-in widgets use the display type. The API accepts it, but the
    widget builder doesn't offer it, so the public API schema leaves it out.
    """


DISPLAY_TYPE_CONFIG: dict[int, DisplayTypeConfig] = {
    DashboardWidgetDisplayTypes.LINE_CHART: DisplayTypeConfig(
        data_request="timeseries", field_links="breakdown_legend"
    ),
    DashboardWidgetDisplayTypes.AREA_CHART: DisplayTypeConfig(data_request="timeseries"),
    DashboardWidgetDisplayTypes.BAR_CHART: DisplayTypeConfig(
        data_request="timeseries", field_links="breakdown_legend"
    ),
    DashboardWidgetDisplayTypes.TABLE: DisplayTypeConfig(
        data_request="table", max_limit=20, needs_limit=False, field_links="always"
    ),
    DashboardWidgetDisplayTypes.BIG_NUMBER: DisplayTypeConfig(
        data_request="table", min_height=1, needs_limit=False
    ),
    DashboardWidgetDisplayTypes.DETAILS: DisplayTypeConfig(min_height=1, needs_limit=False),
    DashboardWidgetDisplayTypes.CATEGORICAL_BAR_CHART: DisplayTypeConfig(
        data_request="table", max_limit=25
    ),
    DashboardWidgetDisplayTypes.WHEEL: DisplayTypeConfig(needs_limit=False, internal=True),
    DashboardWidgetDisplayTypes.RAGE_AND_DEAD_CLICKS: DisplayTypeConfig(internal=True),
    DashboardWidgetDisplayTypes.SERVER_TREE: DisplayTypeConfig(internal=True),
    DashboardWidgetDisplayTypes.TEXT: DisplayTypeConfig(min_height=1, needs_limit=False),
    DashboardWidgetDisplayTypes.AGENTS_TRACES_TABLE: DisplayTypeConfig(internal=True),
    DashboardWidgetDisplayTypes.HEATMAP: DisplayTypeConfig(),
}

_DEFAULT_DISPLAY_TYPE_CONFIG = DisplayTypeConfig()


def get_display_type_config(display_type: int | None) -> DisplayTypeConfig:
    """The config of a display type, or the defaults when it is unknown or missing."""
    if display_type is None:
        return _DEFAULT_DISPLAY_TYPE_CONFIG
    return DISPLAY_TYPE_CONFIG.get(display_type, _DEFAULT_DISPLAY_TYPE_CONFIG)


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


@dataclass(frozen=True)
class DatasetConfig:
    """
    What the backend knows about one widget dataset (widget type). Check a
    dataset's config instead of listing datasets where the rule applies.
    """

    supported_display_types: frozenset[int] | None = None
    """The display types a widget can use with the dataset, or None for any."""
    discover: bool = False
    """The dataset is queried as Discover, so Discover query errors apply."""
    discover_split: bool = False
    """The dataset is one side of the Discover split, saved as discover_widget_split."""


# Mirrors the frontend dataset configs (static/app/views/dashboards/datasetConfig/*.tsx).
DATASET_CONFIG: dict[int, DatasetConfig] = {
    DashboardWidgetTypes.DISCOVER: DatasetConfig(_DEFAULT_CHART_AND_TABLE_TYPES, discover=True),
    # ERROR_EVENTS allows any display type: it's the ``create_widget`` default
    # when a request omits widget_type, so any system display type a prebuilt
    # config doesn't tag will land here.
    DashboardWidgetTypes.ERROR_EVENTS: DatasetConfig(discover=True, discover_split=True),
    DashboardWidgetTypes.TRANSACTION_LIKE: DatasetConfig(
        _DEFAULT_CHART_AND_TABLE_TYPES, discover=True, discover_split=True
    ),
    DashboardWidgetTypes.RELEASE_HEALTH: DatasetConfig(_DEFAULT_CHART_AND_TABLE_TYPES),
    DashboardWidgetTypes.METRICS: DatasetConfig(_DEFAULT_CHART_AND_TABLE_TYPES),
    DashboardWidgetTypes.LOGS: DatasetConfig(_DEFAULT_CHART_AND_TABLE_TYPES),
    DashboardWidgetTypes.ISSUE: DatasetConfig(
        frozenset(
            {
                DashboardWidgetDisplayTypes.TABLE,
                DashboardWidgetDisplayTypes.LINE_CHART,
                DashboardWidgetDisplayTypes.AREA_CHART,
                DashboardWidgetDisplayTypes.BAR_CHART,
            }
        )
    ),
    DashboardWidgetTypes.SPANS: DatasetConfig(
        _DEFAULT_CHART_AND_TABLE_TYPES
        | frozenset(
            {
                DashboardWidgetDisplayTypes.DETAILS,
                DashboardWidgetDisplayTypes.SERVER_TREE,
                # WHEEL is used by built-in performance-score widgets.
                DashboardWidgetDisplayTypes.WHEEL,
            }
        )
    ),
    DashboardWidgetTypes.TRACEMETRICS: DatasetConfig(
        frozenset(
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
    ),
    DashboardWidgetTypes.PREPROD_APP_SIZE: DatasetConfig(
        frozenset({DashboardWidgetDisplayTypes.LINE_CHART, DashboardWidgetDisplayTypes.BAR_CHART})
    ),
}

_DEFAULT_DATASET_CONFIG = DatasetConfig()


def get_dataset_config(widget_type: int | None) -> DatasetConfig:
    """The config of a dataset, or the defaults when it is unknown or missing."""
    if widget_type is None:
        return _DEFAULT_DATASET_CONFIG
    return DATASET_CONFIG.get(widget_type, _DEFAULT_DATASET_CONFIG)


@cell_silo_model
class DashboardWidgetQuery(Model):
    """
    A query in a dashboard widget.
    """

    __relocation_scope__ = RelocationScope.Organization

    widget = FlexibleForeignKey("sentry.DashboardWidget")
    name = models.CharField(max_length=255)
    fields = ArrayField(models.TextField(), default=list)
    conditions = models.TextField()
    # aggregates and columns will eventually replace fields.
    # Using django's built-in array field here since the one
    # from sentry/db/model/fields.py adds a default value to the
    # database migration.
    aggregates = ArrayField(models.TextField(), null=True)
    transformations: models.Field[dict[str, list[str]] | None, dict[str, list[str]] | None] = (
        JSONField(null=True)
    )
    columns = ArrayField(models.TextField(), null=True)
    # Currently only used for tabular widgets.
    # If an alias is defined it will be shown in place of the field description in the table header
    field_aliases = ArrayField(models.TextField(), null=True)
    # Orderby condition for the query
    orderby = models.TextField(default="")
    # Order of the widget query in the widget.
    order = BoundedPositiveIntegerField()
    date_added = models.DateTimeField(default=timezone.now)
    date_modified = models.DateTimeField(default=timezone.now, db_default=Now())
    # Whether this query is hidden from the UI, used by metric widgets
    is_hidden = models.BooleanField(default=False, db_default=False)
    # Used by Big Number to select aggregate displayed
    selected_aggregate = models.IntegerField(null=True)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_dashboardwidgetquery"
        unique_together = (("widget", "order"),)

    __repr__ = sane_repr("widget", "type", "name")


@cell_silo_model
class DashboardFieldLink(DefaultFieldsModel):
    __relocation_scope__ = RelocationScope.Organization

    dashboard_widget_query = FlexibleForeignKey(
        "sentry.DashboardWidgetQuery", on_delete=models.CASCADE
    )
    field = models.TextField()
    # The dashboard that the field is linked to
    dashboard = FlexibleForeignKey("sentry.Dashboard", on_delete=models.CASCADE)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_dashboardfieldlink"
        unique_together = (("dashboard_widget_query", "field"),)


@cell_silo_model
class DashboardWidgetQueryOnDemand(Model):
    """
    Tracks on_demand state and values for dashboard widget queries.
    Only a subset of dashboard widget queries have conditions or columns that would
    require on-demand extraction, and others are simply not applicable (eg. different dataset).
    """

    __relocation_scope__ = RelocationScope.Organization

    dashboard_widget_query = FlexibleForeignKey("sentry.DashboardWidgetQuery")

    spec_hashes = ArrayField(models.TextField(), default=list)

    class OnDemandExtractionState(models.TextChoices):
        DISABLED_NOT_APPLICABLE = "disabled:not-applicable", gettext_lazy("disabled:not-applicable")
        """ This widget does not have on-demand metrics needing extraction. """
        DISABLED_PREROLLOUT = "disabled:pre-rollout", gettext_lazy("disabled:pre-rollout")
        """ This represents a pre-filled on-demand value to do load estimates before enabling extraction. """
        DISABLED_MANUAL = "disabled:manual", gettext_lazy("disabled:manual")
        """ The widget was manually disabled by a user """
        DISABLED_SPEC_LIMIT = "disabled:spec-limit", gettext_lazy("disabled:spec-limit")
        """ This widget query was disabled during rollout due to the organization reaching it's spec limit. """
        DISABLED_HIGH_CARDINALITY = (
            "disabled:high-cardinality",
            gettext_lazy("disabled:high-cardinality"),
        )
        """ This widget query was disabled by the cardinality cron due to one of the columns having high cardinality """
        ENABLED_ENROLLED = "enabled:enrolled", gettext_lazy("enabled:enrolled")
        """ This widget query was enabled automatically during rollout for automatic support for users migrating from AM1. """
        ENABLED_CREATION = "enabled:creation", gettext_lazy("enabled:creation")
        """ This widget query was opted into on-demand during creation. """
        ENABLED_MANUAL = "enabled:manual", gettext_lazy("enabled:manual")
        """ This widget query was enabled manually post creation or otherwise. """

    spec_version = models.IntegerField(null=True)
    extraction_state = models.CharField(max_length=30, choices=OnDemandExtractionState.choices)
    date_modified = models.DateTimeField(default=timezone.now)
    date_added = models.DateTimeField(default=timezone.now, db_default=Now())

    def can_extraction_be_auto_overridden(self) -> bool:
        """Determines whether tasks can override extraction state"""
        if self.extraction_state == self.OnDemandExtractionState.DISABLED_MANUAL:
            # Manually disabling a widget will cause it to stay off until manually re-enabled.
            return False

        if self.extraction_state == self.OnDemandExtractionState.DISABLED_HIGH_CARDINALITY:
            # High cardinality should remain off until manually re-enabled.
            return False

        if self.extraction_state == self.OnDemandExtractionState.DISABLED_SPEC_LIMIT:
            # Spec limits also can only be re-enabled manually.
            return False

        return True

    def extraction_enabled(self) -> bool:
        """Whether on-demand is enabled or disabled for this widget.
        If this is enabled, Relay should be extracting metrics from events matching the associated widget_query upon ingest.
        """
        return self.extraction_state.startswith(ON_DEMAND_ENABLED_KEY)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_dashboardwidgetqueryondemand"

    __repr__ = sane_repr("extraction_state", "spec_hashes")


@cell_silo_model
class DashboardWidget(Model):
    """
    A dashboard widget.
    """

    __relocation_scope__ = RelocationScope.Organization

    dashboard = FlexibleForeignKey("sentry.Dashboard")
    order = BoundedPositiveIntegerField(null=True)
    title = models.CharField(max_length=255)
    description = models.TextField(null=True, blank=True)
    thresholds = JSONField(null=True)
    interval = models.CharField(max_length=10, null=True)
    display_type = BoundedPositiveIntegerField(choices=DashboardWidgetDisplayTypes.as_choices())
    date_added = models.DateTimeField(default=timezone.now)
    widget_type = BoundedPositiveIntegerField(choices=DashboardWidgetTypes.as_choices(), null=True)
    limit = models.IntegerField(null=True)
    detail: models.Field[dict[str, Any], dict[str, Any]] = JSONField(null=True)
    discover_widget_split = BoundedPositiveIntegerField(
        choices=DashboardWidgetTypes.as_choices(), null=True
    )

    # The method of which the discover split datasets was decided
    dataset_source = BoundedPositiveIntegerField(
        choices=DatasetSourcesTypes.as_choices(),
        default=DatasetSourcesTypes.UNKNOWN.value,
        db_default=DatasetSourcesTypes.UNKNOWN.value,
    )

    # These fields are used for the dashboards transactions -> spans widget migration.
    # This field is used to store a snapshot of the widget before the migration.
    widget_snapshot = models.JSONField(null=True)
    # This field is used to store the reason for dropping fields or substantial changes to the widget query.
    changed_reason = models.JSONField(null=True)

    class Meta:
        app_label = "sentry"
        db_table = "sentry_dashboardwidget"

    __repr__ = sane_repr("dashboard", "title")
