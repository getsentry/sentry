import type {TagCollection} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {CustomMeasurementCollection} from 'sentry/utils/customMeasurements/customMeasurements';
import type {EventsTableData} from 'sentry/utils/discover/discoverQuery';
import {getFieldRenderer} from 'sentry/utils/discover/fieldRenderers';
import {
  getEquationAliasIndex,
  isEquationAlias,
  stripEquationPrefix,
  type QueryFieldValue,
} from 'sentry/utils/discover/fields';
import type {EventsTimeSeriesResponse} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {DisplayType, type WidgetQuery} from 'sentry/views/dashboards/types';
import {
  useTraceMetricsHeatmapQuery,
  useTraceMetricsSeriesQuery,
  useTraceMetricsTableQuery,
} from 'sentry/views/dashboards/widgetCard/hooks/useTraceMetricsWidgetQuery';
import type {FieldValueOption} from 'sentry/views/discover/table/queryField';
import {FieldValueKind} from 'sentry/views/discover/table/types';
import {TraceMetricKnownFieldKey} from 'sentry/views/explore/metrics/types';

import {combineBaseFieldsWithTags} from './utils/combineBaseFieldsWithEapTags';
import {traceMetricsResponseTransforms} from './utils/traceMetricsResponseTransforms';
import type {DatasetConfig} from './base';
import {
  getTableSortOptions,
  getTimeseriesSortOptions,
  renderTraceAsLinkable,
} from './events';
import {formatTraceMetricsFunction} from './formatTraceMetricsFunction';
export {formatTraceMetricsFunction} from './formatTraceMetricsFunction';

// This is a placeholder that currently signals that no metric is selected
// When the metrics are loaded up, the first metric is selected and this will be filled out
const EMPTY_METRIC_SELECTION = 'sum(value)';

const DEFAULT_WIDGET_QUERY: WidgetQuery = {
  name: '',
  fields: [],
  columns: [],
  fieldAliases: [],
  aggregates: [EMPTY_METRIC_SELECTION],
  conditions: '',
  orderby: '',
};

const DEFAULT_FIELD: QueryFieldValue = {
  function: ['sum', 'value', undefined, undefined],
  kind: FieldValueKind.FUNCTION,
};

export const TraceMetricsConfig: DatasetConfig<
  EventsTimeSeriesResponse,
  EventsTableData
> = {
  defaultCategoryField: 'project',
  defaultField: DEFAULT_FIELD,
  defaultWidgetQuery: DEFAULT_WIDGET_QUERY,
  enableEquations: false, // TODO: Enable this when equations in dashboards is GA'd
  filterSeriesSortOptions,
  getTableFieldOptions: getPrimaryFieldOptions,
  getTimeseriesSortOptions: (organization, widgetQuery, tags) =>
    getTimeseriesSortOptions(organization, widgetQuery, tags, getPrimaryFieldOptions),
  // We've forced the sort options to use the table sort options UI because
  // we only want to allow sorting by selected aggregates.
  getTableSortOptions: (organization, widgetQuery) =>
    getTableSortOptions(organization, widgetQuery).map(({value, label}) => {
      if (isEquationAlias(value)) {
        return {label: `ƒ${getEquationAliasIndex(value) + 1}`, value};
      }

      return {label, value};
    }),
  getGroupByFieldOptions,
  supportedDisplayTypes: [
    DisplayType.AREA,
    DisplayType.BAR,
    DisplayType.BIG_NUMBER,
    DisplayType.CATEGORICAL_BAR,
    DisplayType.HEATMAP,
    DisplayType.LINE,
    DisplayType.TABLE,
  ],
  useSeriesQuery: useTraceMetricsSeriesQuery,
  useTableQuery: useTraceMetricsTableQuery,
  useHeatmapQuery: useTraceMetricsHeatmapQuery,
  ...traceMetricsResponseTransforms,
  getCustomFieldRenderer: (field, meta, widget, _organization, dashboardFilters) => {
    if (field === TraceMetricKnownFieldKey.TRACE) {
      return renderTraceAsLinkable(widget);
    }
    return getFieldRenderer(field, meta, false, widget, dashboardFilters);
  },
  getFieldHeaderMap: widgetQuery => {
    return (
      widgetQuery?.aggregates.reduce<Record<string, string>>((acc, aggregate) => {
        acc[aggregate] = stripEquationPrefix(formatTraceMetricsFunction(aggregate));
        return acc;
      }, {}) ?? {}
    );
  },
};

function getPrimaryFieldOptions(
  organization: Organization,
  tags?: TagCollection,
  _customMeasurements?: CustomMeasurementCollection
): Record<string, FieldValueOption> {
  return combineBaseFieldsWithTags(organization, tags, {});
}

function filterYAxisOptions() {
  return function (option: FieldValueOption) {
    return option.value.kind === FieldValueKind.FUNCTION;
  };
}

function getGroupByFieldOptions(organization: Organization, tags?: TagCollection) {
  const primaryFieldOptions = getPrimaryFieldOptions(organization, tags);
  const yAxisFilter = filterYAxisOptions();
  const filterGroupByOptions = (option: FieldValueOption) => !yAxisFilter(option);

  return Object.fromEntries(
    Object.entries(primaryFieldOptions).filter(([, option]) =>
      filterGroupByOptions(option)
    )
  );
}

function filterSeriesSortOptions(columns: Set<string>) {
  return (option: FieldValueOption) => {
    if (option.value.kind === FieldValueKind.FUNCTION) {
      return true;
    }

    return columns.has(option.value.meta.name);
  };
}
