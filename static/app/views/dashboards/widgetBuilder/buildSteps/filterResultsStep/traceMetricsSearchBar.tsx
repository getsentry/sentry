import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {defined} from 'sentry/utils/defined';
import {useOrganization} from 'sentry/utils/useOrganization';
import {WIDGET_BUILDER_ATTRIBUTE_STALE_TIME} from 'sentry/views/dashboards/constants';
import type {
  SearchBarData,
  SearchBarDataProviderProps,
  WidgetBuilderSearchBarProps,
} from 'sentry/views/dashboards/datasetConfig/base';
import {useWidgetBuilderContext} from 'sentry/views/dashboards/widgetBuilder/contexts/useWidgetBuilderContext';
import {
  extractTraceMetricFromColumn,
  getTraceMetricDisplayFields,
  resolveStoredTraceMetric,
} from 'sentry/views/dashboards/widgetBuilder/utils/buildTraceMetricAggregate';
import {hasMultipleMetricsSelected} from 'sentry/views/dashboards/widgetBuilder/utils/hasMultipleMetricsSelected';
import {
  TraceItemSearchQueryBuilder,
  useTraceItemSearchQueryBuilderProps,
} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {useTraceMetricItemAttributes} from 'sentry/views/explore/hooks/useTraceItemAttributes';
import {HiddenTraceMetricSearchFields} from 'sentry/views/explore/metrics/constants';
import {useHiddenTraceMetricFields} from 'sentry/views/explore/metrics/hooks/useHiddenTraceMetricFields';
import {createTraceMetricFilter} from 'sentry/views/explore/metrics/utils';

export function TraceMetricsSearchBar({
  widgetQuery,
  onSearch,
  portalTarget,
  onClose,
}: Pick<
  WidgetBuilderSearchBarProps,
  'widgetQuery' | 'onSearch' | 'portalTarget' | 'onClose'
>) {
  const organization = useOrganization();
  const supportsArrays = organization.features.includes('trace-item-array-query-support');
  const {
    selection: {projects},
  } = usePageFilters();
  const {attributeQuery, hasMultipleMetrics, hiddenFields, traceMetrics} =
    useTraceMetricsSearchScope();

  // In the case of multiple metrics, wipe the query so it fetches all attributes
  const {attributes: stringAttributes, secondaryAliases: stringSecondaryAliases} =
    useTraceMetricItemAttributes(
      {
        query: attributeQuery,
        enabled: defined(traceMetrics[0]), // Only enable if there is at least one metric
      },
      'string',
      HiddenTraceMetricSearchFields
    );
  const {attributes: numberAttributes, secondaryAliases: numberSecondaryAliases} =
    useTraceMetricItemAttributes(
      {query: attributeQuery, enabled: defined(traceMetrics[0])},
      'number',
      hiddenFields
    );
  const {attributes: booleanAttributes, secondaryAliases: booleanSecondaryAliases} =
    useTraceMetricItemAttributes(
      {query: attributeQuery, enabled: defined(traceMetrics[0])},
      'boolean',
      HiddenTraceMetricSearchFields
    );
  const {attributes: arrayAttributes, secondaryAliases: arraySecondaryAliases} =
    useTraceMetricItemAttributes(
      {query: attributeQuery, enabled: defined(traceMetrics[0]) && supportsArrays},
      'array',
      HiddenTraceMetricSearchFields
    );

  return (
    <TraceItemSearchQueryBuilder
      initialQuery={widgetQuery.conditions}
      onSearch={onSearch}
      itemType={TraceItemDataset.TRACEMETRICS}
      arrayAttributes={supportsArrays ? arrayAttributes : {}}
      booleanAttributes={booleanAttributes}
      numberAttributes={numberAttributes}
      stringAttributes={stringAttributes}
      arraySecondaryAliases={supportsArrays ? arraySecondaryAliases : {}}
      booleanSecondaryAliases={booleanSecondaryAliases}
      numberSecondaryAliases={numberSecondaryAliases}
      stringSecondaryAliases={stringSecondaryAliases}
      searchSource="dashboards"
      projects={projects}
      portalTarget={portalTarget}
      onChange={(query, state) => {
        onClose?.(query, {validSearch: state.queryIsValid});
      }}
      namespace={hasMultipleMetrics ? undefined : traceMetrics?.[0]?.name}
      disableRecentSearches={hasMultipleMetrics}
      hiddenAttributeKeys={hiddenFields}
      attributeQuery={attributeQuery}
    />
  );
}

export function useTraceMetricsSearchScope() {
  const {state: widgetBuilderState} = useWidgetBuilderContext();

  const displayFields = getTraceMetricDisplayFields(
    widgetBuilderState.displayType,
    widgetBuilderState.yAxis,
    widgetBuilderState.fields
  );
  const traceMetrics =
    displayFields
      ?.map(extractTraceMetricFromColumn)
      .filter(defined)
      .map(resolveStoredTraceMetric) ?? [];
  const hasMultipleMetrics = hasMultipleMetricsSelected(traceMetrics);
  const traceMetricFilter = createTraceMetricFilter(traceMetrics[0]);
  const attributeQuery = hasMultipleMetrics ? undefined : traceMetricFilter;
  const hiddenFields = useHiddenTraceMetricFields(
    traceMetrics,
    HiddenTraceMetricSearchFields
  );

  return {attributeQuery, hasMultipleMetrics, hiddenFields, traceMetrics};
}

export function useGlobalFilterTraceMetricsSearchBarDataProvider(
  props: Pick<SearchBarDataProviderProps, 'filterKeySearch' | 'pageFilters'>
): SearchBarData {
  const {filterKeySearch, pageFilters} = props;
  const attributeOptions = {
    search: filterKeySearch,
    staleTime: WIDGET_BUILDER_ATTRIBUTE_STALE_TIME,
  };

  const {
    attributes: stringAttributes,
    isLoading: stringAttributesLoading,
    secondaryAliases: stringSecondaryAliases,
  } = useTraceMetricItemAttributes(
    attributeOptions,
    'string',
    HiddenTraceMetricSearchFields
  );
  const {
    attributes: numberAttributes,
    isLoading: numberAttributesLoading,
    secondaryAliases: numberSecondaryAliases,
  } = useTraceMetricItemAttributes(
    attributeOptions,
    'number',
    HiddenTraceMetricSearchFields
  );
  const {
    attributes: booleanAttributes,
    isLoading: booleanAttributesLoading,
    secondaryAliases: booleanSecondaryAliases,
  } = useTraceMetricItemAttributes(
    attributeOptions,
    'boolean',
    HiddenTraceMetricSearchFields
  );
  const isFetchingFilterKeys =
    stringAttributesLoading || numberAttributesLoading || booleanAttributesLoading;

  const {filterKeys, filterKeySections, getTagValues} =
    useTraceItemSearchQueryBuilderProps({
      itemType: TraceItemDataset.TRACEMETRICS,
      booleanAttributes,
      numberAttributes,
      stringAttributes,
      booleanSecondaryAliases,
      numberSecondaryAliases,
      stringSecondaryAliases,
      searchSource: 'dashboards',
      initialQuery: '',
      projects: pageFilters.projects,
      hiddenAttributeKeys: HiddenTraceMetricSearchFields,
    });

  return {
    getFilterKeySections: () => filterKeySections,
    getFilterKeys: () => filterKeys,
    getTagValues,
    isFetchingFilterKeys,
  };
}
