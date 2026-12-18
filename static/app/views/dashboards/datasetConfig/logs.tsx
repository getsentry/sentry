import type {TagCollection} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {CustomMeasurementCollection} from 'sentry/utils/customMeasurements/customMeasurements';
import type {EventsTableData, TableData} from 'sentry/utils/discover/discoverQuery';
import {getFieldRenderer} from 'sentry/utils/discover/fieldRenderers';
import type {Aggregation, QueryFieldValue} from 'sentry/utils/discover/fields';
import {
  AggregationKey,
  attributeTypeFromKind,
  NO_ARGUMENT_LOG_AGGREGATES,
} from 'sentry/utils/fields';
import type {EventsTimeSeriesResponse} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {DisplayType, type WidgetQuery} from 'sentry/views/dashboards/types';
import {
  useLogsSeriesQuery,
  useLogsTableQuery,
} from 'sentry/views/dashboards/widgetCard/hooks/useLogsWidgetQuery';
import type {FieldValueOption} from 'sentry/views/discover/table/queryField';
import {FieldValueKind} from 'sentry/views/discover/table/types';
import {generateFieldOptions} from 'sentry/views/discover/utils';
import {LOG_AGGREGATES} from 'sentry/views/explore/logs/constants';

import {eventsResponseTransforms} from './utils/eventsResponseTransforms';
import {handleOrderByReset} from './utils/handleOrderByReset';
import type {DatasetConfig} from './base';
import {getTableSortOptions, getTimeseriesSortOptions} from './events';

const DEFAULT_WIDGET_QUERY: WidgetQuery = {
  name: '',
  fields: ['count(message)'],
  columns: [],
  fieldAliases: [],
  aggregates: ['count(message)'],
  conditions: '',
  orderby: '-count(message)',
};

const DEFAULT_FIELD: QueryFieldValue = {
  function: ['count', 'message', undefined, undefined],
  kind: FieldValueKind.FUNCTION,
};

const EAP_AGGREGATIONS = LOG_AGGREGATES.map(
  (x: {value: AggregationKey}) => x.value
).reduce(
  (acc, aggregate) => {
    if (aggregate === AggregationKey.COUNT) {
      acc[AggregationKey.COUNT] = {
        isSortable: true,
        outputType: null,
        parameters: [
          {
            kind: 'column',
            columnTypes: ['string'],
            defaultValue: 'message',
            required: true,
          },
        ],
      };
    } else if (aggregate === AggregationKey.COUNT_UNIQUE) {
      acc[AggregationKey.COUNT_UNIQUE] = {
        isSortable: true,
        outputType: null,
        parameters: [
          {
            kind: 'column',
            columnTypes: ['number', 'string'],
            defaultValue: 'message.template',
            required: true,
          },
        ],
      };
    } else if (NO_ARGUMENT_LOG_AGGREGATES.includes(aggregate)) {
      acc[aggregate] = {isSortable: true, outputType: null, parameters: []};
    } else {
      acc[aggregate] = {
        isSortable: true,
        outputType: null,
        parameters: [
          {
            kind: 'column',
            columnTypes: ['number', 'string'], // Need to keep the string type for unknown values before tags are resolved
            defaultValue: 'severity_number',
            required: true,
          },
        ],
      };
    }
    return acc;
  },
  {} as Record<AggregationKey, Aggregation>
);

export const LogsConfig: DatasetConfig<
  EventsTimeSeriesResponse,
  TableData | EventsTableData
> = {
  defaultCategoryField: 'severity',
  defaultField: DEFAULT_FIELD,
  defaultWidgetQuery: DEFAULT_WIDGET_QUERY,
  enableEquations: false,
  filterYAxisAggregateParams: () => filterAggregateParams,
  filterYAxisOptions,
  filterSeriesSortOptions,
  getTableFieldOptions: getPrimaryFieldOptions,
  getTableSortOptions,
  getTimeseriesSortOptions: (organization, widgetQuery, tags) =>
    getTimeseriesSortOptions(organization, widgetQuery, tags, getPrimaryFieldOptions),
  getGroupByFieldOptions,
  handleOrderByReset,
  supportedDisplayTypes: [
    DisplayType.AREA,
    DisplayType.BAR,
    DisplayType.BIG_NUMBER,
    DisplayType.CATEGORICAL_BAR,
    DisplayType.LINE,
    DisplayType.TABLE,
    DisplayType.TOP_N,
  ],
  useSeriesQuery: useLogsSeriesQuery,
  useTableQuery: useLogsTableQuery,
  ...eventsResponseTransforms,
  filterAggregateParams,
  getCustomFieldRenderer: (field, meta, widget, _organization, dashboardFilters) => {
    return getFieldRenderer(field, meta, false, widget, dashboardFilters);
  },
};

function getPrimaryFieldOptions(
  organization: Organization,
  tags?: TagCollection,
  _customMeasurements?: CustomMeasurementCollection
): Record<string, FieldValueOption> {
  const baseFieldOptions = generateFieldOptions({
    organization,
    tagKeys: [],
    fieldKeys: [],
    aggregations: EAP_AGGREGATIONS,
  });

  const logTags = Object.values(tags ?? {}).reduce<Record<string, FieldValueOption>>(
    (acc, tag) => {
      acc[`${tag.kind}:${tag.key}`] = {
        label: tag.name,
        value: {
          kind: FieldValueKind.TAG,

          // We have numeric and string tags which have the same
          // display name, but one is used for aggregates and the other
          // is used for grouping.
          meta: {name: tag.key, dataType: attributeTypeFromKind(tag.kind)},
        },
      };
      return acc;
    },
    {}
  );

  return {...baseFieldOptions, ...logTags};
}

function filterAggregateParams(option: FieldValueOption, fieldValue?: QueryFieldValue) {
  // Allow for unknown values to be used for aggregate functions
  // This supports showing the tag value even if it's not in the current
  // set of tags.
  if ('unknown' in option.value.meta && option.value.meta.unknown) {
    return true;
  }

  if (
    fieldValue?.kind === 'function' &&
    fieldValue?.function[0] === AggregationKey.COUNT
  ) {
    return option.value.meta.name === 'message';
  }

  const expectedDataTypes =
    fieldValue?.kind === 'function' &&
    fieldValue?.function[0] === AggregationKey.COUNT_UNIQUE
      ? new Set(['number', 'string', 'boolean'])
      : new Set(['number']);

  if ('dataType' in option.value.meta) {
    return expectedDataTypes.has(option.value.meta.dataType);
  }
  return true;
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

// Filters the primary options in the sort by selector
function filterSeriesSortOptions(columns: Set<string>) {
  return (option: FieldValueOption) => {
    if (option.value.kind === FieldValueKind.FUNCTION) {
      return true;
    }

    return columns.has(option.value.meta.name);
  };
}
