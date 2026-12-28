import type {TagCollection} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import {TraceItemDataset} from 'sentry/types/traceItem';
import type {CustomMeasurementCollection} from 'sentry/utils/customMeasurements/customMeasurements';
import type {EventsTableData, TableData} from 'sentry/utils/discover/discoverQuery';
import {getFieldRenderer} from 'sentry/utils/discover/fieldRenderers';
import type {Aggregation, QueryFieldValue} from 'sentry/utils/discover/fields';
import {attributeTypeFromKind} from 'sentry/utils/fields';
import type {EventsTimeSeriesResponse} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {useOrganization} from 'sentry/utils/useOrganization';
import {WIDGET_BUILDER_ATTRIBUTE_STALE_TIME} from 'sentry/views/dashboards/constants';
import {DisplayType, type WidgetQuery} from 'sentry/views/dashboards/types';
import {
  useSessionsSeriesQuery,
  useSessionsTableQuery,
} from 'sentry/views/dashboards/widgetCard/hooks/useSessionsWidgetQuery';
import type {FieldValueOption} from 'sentry/views/discover/table/queryField';
import {FieldValueKind} from 'sentry/views/discover/table/types';
import {generateFieldOptions} from 'sentry/views/discover/utils';
import {useTraceItemSearchQueryBuilderProps} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {useTraceItemDatasetAttributes} from 'sentry/views/explore/hooks/useTraceItemAttributes';
import {SessionsSearchBar as SessionsQueryBuilder} from 'sentry/views/explore/sessions/sessionsSearchBar';

import {eventsResponseTransforms} from './utils/eventsResponseTransforms';
import {handleOrderByReset} from './utils/handleOrderByReset';
import {
  type DatasetConfig,
  type SearchBarData,
  type SearchBarDataProviderProps,
  type WidgetBuilderSearchBarProps,
} from './base';
import {getTableSortOptions, getTimeseriesSortOptions} from './events';

/**
 * The classifier a new `classifier_rate()` reads: the prebuilt agent not helpful
 * classifier's result attribute.
 */
export const DEFAULT_SESSIONS_CLASSIFIER = 'agent_not_helpful';

/**
 * Sessions widgets read the sessions v2 dataset, which only exists behind `sessions-v2`.
 */
export function isSessionsWidgetEnabled(organization: Organization) {
  return organization.features.includes('sessions-v2');
}

const DEFAULT_WIDGET_QUERY: WidgetQuery = {
  name: '',
  fields: ['healthy_rate()'],
  columns: [],
  fieldAliases: [],
  aggregates: ['healthy_rate()'],
  conditions: '',
  orderby: '-healthy_rate()',
};

// A field added in the builder counts sessions; the default query plots healthy_rate().
const DEFAULT_FIELD: QueryFieldValue = {
  function: ['count_unique', 'session.id', undefined, undefined],
  kind: FieldValueKind.FUNCTION,
};

const RATE: Aggregation = {isSortable: true, outputType: 'percentage', parameters: []};

/**
 * The functions of the sessions dataset (src/sentry/search/eap/sessions): shares
 * of sessions or users, 0 to 1, and session and user counts.
 */
export const SESSIONS_AGGREGATIONS: Record<string, Aggregation> = {
  healthy_rate: RATE,
  unhealthy_rate: RATE,
  crash_free_rate: RATE,
  healthy_user_rate: RATE,
  crash_free_user_rate: RATE,
  classifier_rate: {
    isSortable: true,
    outputType: 'percentage',
    parameters: [
      {
        kind: 'value',
        dataType: 'string',
        defaultValue: DEFAULT_SESSIONS_CLASSIFIER,
        required: true,
      },
    ],
  },
  count_unique: {
    isSortable: true,
    outputType: 'integer',
    parameters: [
      {
        kind: 'column',
        columnTypes: ['string'],
        defaultValue: 'session.id',
        required: true,
      },
    ],
  },
};

function SessionsSearchBar({
  widgetQuery,
  onSearch,
  portalTarget,
  onClose,
}: Pick<
  WidgetBuilderSearchBarProps,
  'widgetQuery' | 'onSearch' | 'portalTarget' | 'onClose'
>) {
  return (
    <SessionsQueryBuilder
      initialQuery={widgetQuery.conditions}
      onSearch={onSearch}
      searchSource="dashboards"
      portalTarget={portalTarget}
      onChange={query => onClose?.(query, {validSearch: true})}
    />
  );
}

function useSessionsSearchBarDataProvider(
  props: SearchBarDataProviderProps
): SearchBarData {
  const {filterKeySearch, pageFilters, widgetQuery} = props;
  const organization = useOrganization();
  // Every dashboard asks every dataset for its filter keys: only ask sessions with the flag.
  const enabled = isSessionsWidgetEnabled(organization);
  const attributeOptions = {
    enabled,
    search: filterKeySearch,
    staleTime: WIDGET_BUILDER_ATTRIBUTE_STALE_TIME,
  };
  const {
    attributes: stringAttributes,
    isLoading: stringAttributesLoading,
    secondaryAliases: stringSecondaryAliases,
  } = useTraceItemDatasetAttributes(
    TraceItemDataset.SESSIONS,
    attributeOptions,
    'string'
  );
  const {
    attributes: numberAttributes,
    isLoading: numberAttributesLoading,
    secondaryAliases: numberSecondaryAliases,
  } = useTraceItemDatasetAttributes(
    TraceItemDataset.SESSIONS,
    attributeOptions,
    'number'
  );
  const {
    attributes: booleanAttributes,
    isLoading: booleanAttributesLoading,
    secondaryAliases: booleanSecondaryAliases,
  } = useTraceItemDatasetAttributes(
    TraceItemDataset.SESSIONS,
    attributeOptions,
    'boolean'
  );

  const {filterKeys, filterKeySections, getTagValues} =
    useTraceItemSearchQueryBuilderProps({
      itemType: TraceItemDataset.SESSIONS,
      booleanAttributes,
      numberAttributes,
      stringAttributes,
      booleanSecondaryAliases,
      numberSecondaryAliases,
      stringSecondaryAliases,
      searchSource: 'dashboards',
      initialQuery: widgetQuery?.conditions ?? '',
      projects: pageFilters.projects,
    });
  return {
    getFilterKeySections: () => filterKeySections,
    getFilterKeys: () => filterKeys,
    getTagValues,
    isFetchingFilterKeys:
      stringAttributesLoading || numberAttributesLoading || booleanAttributesLoading,
  };
}

export const SessionsConfig: DatasetConfig<
  EventsTimeSeriesResponse,
  TableData | EventsTableData
> = {
  defaultField: DEFAULT_FIELD,
  defaultWidgetQuery: DEFAULT_WIDGET_QUERY,
  enableEquations: false,
  SearchBar: SessionsSearchBar,
  useSearchBarDataProvider: useSessionsSearchBarDataProvider,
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
  useSeriesQuery: useSessionsSeriesQuery,
  useTableQuery: useSessionsTableQuery,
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
    aggregations: SESSIONS_AGGREGATIONS,
  });

  const sessionTags = Object.values(tags ?? {}).reduce<Record<string, FieldValueOption>>(
    (acc, tag) => {
      acc[`${tag.kind}:${tag.key}`] = {
        label: tag.name,
        value: {
          kind: FieldValueKind.TAG,
          meta: {name: tag.key, dataType: attributeTypeFromKind(tag.kind)},
        },
      };
      return acc;
    },
    {}
  );

  return {...baseFieldOptions, ...sessionTags};
}

function filterAggregateParams(option: FieldValueOption, _fieldValue?: QueryFieldValue) {
  // count_unique, the one function that takes a column, counts sessions or users.
  if ('unknown' in option.value.meta && option.value.meta.unknown) {
    return true;
  }
  if ('dataType' in option.value.meta) {
    return option.value.meta.dataType === 'string';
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
  return Object.fromEntries(
    Object.entries(primaryFieldOptions).filter(
      ([, option]) => option.value.kind !== FieldValueKind.FUNCTION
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
