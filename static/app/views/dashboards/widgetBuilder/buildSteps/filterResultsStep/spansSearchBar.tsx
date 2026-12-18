import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {useSpanSearchQueryBuilderProps} from 'sentry/components/performance/spanSearchQueryBuilder';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {ALLOWED_EXPLORE_VISUALIZE_AGGREGATES} from 'sentry/utils/fields';
import {useOrganization} from 'sentry/utils/useOrganization';
import {WIDGET_BUILDER_ATTRIBUTE_STALE_TIME} from 'sentry/views/dashboards/constants';
import type {
  SearchBarData,
  SearchBarDataProviderProps,
  WidgetBuilderSearchBarProps,
} from 'sentry/views/dashboards/datasetConfig/base';
import {
  TraceItemSearchQueryBuilder,
  useTraceItemSearchQueryBuilderProps,
} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {useSpanItemAttributes} from 'sentry/views/explore/hooks/useTraceItemAttributes';

/**
 * A search bar for exploring tags and values for spans in Dashboards.
 * This assumes that the dataset used is the EAP spans dataset.
 */
export function SpansSearchBar({
  widgetQuery,
  onSearch,
  portalTarget,
  onClose,
}: Pick<
  WidgetBuilderSearchBarProps,
  'widgetQuery' | 'onSearch' | 'portalTarget' | 'onClose'
>) {
  const {
    selection: {projects},
  } = usePageFilters();

  const {spanSearchQueryBuilderProps} = useSpanSearchQueryBuilderProps({
    initialQuery: widgetQuery.conditions,
    supportedAggregates: ALLOWED_EXPLORE_VISUALIZE_AGGREGATES,
    searchSource: 'dashboards',
    projects,
    portalTarget,
    onSearch,
    onChange: (query, state) => {
      onClose?.(query, {validSearch: state.queryIsValid});
    },
  });

  return <TraceItemSearchQueryBuilder {...spanSearchQueryBuilderProps} />;
}

export function useSpansSearchBarDataProvider(
  props: SearchBarDataProviderProps
): SearchBarData {
  const {filterKeySearch, pageFilters, widgetQuery} = props;
  const organization = useOrganization();
  const attributeOptions = {
    enabled: organization.features.includes('visibility-explore-view'),
    search: filterKeySearch,
    staleTime: WIDGET_BUILDER_ATTRIBUTE_STALE_TIME,
  };

  const {
    attributes: stringAttributes,
    isLoading: stringAttributesLoading,
    secondaryAliases: stringSecondaryAliases,
  } = useSpanItemAttributes(attributeOptions, 'string');
  const {
    attributes: numberAttributes,
    isLoading: numberAttributesLoading,
    secondaryAliases: numberSecondaryAliases,
  } = useSpanItemAttributes(attributeOptions, 'number');
  const {
    attributes: booleanAttributes,
    isLoading: booleanAttributesLoading,
    secondaryAliases: booleanSecondaryAliases,
  } = useSpanItemAttributes(attributeOptions, 'boolean');
  const isFetchingFilterKeys =
    stringAttributesLoading || numberAttributesLoading || booleanAttributesLoading;

  const {filterKeys, filterKeySections, getTagValues} =
    useTraceItemSearchQueryBuilderProps({
      itemType: TraceItemDataset.SPANS,
      booleanAttributes,
      numberAttributes,
      stringAttributes,
      booleanSecondaryAliases,
      numberSecondaryAliases,
      stringSecondaryAliases,
      searchSource: 'dashboards',
      initialQuery: widgetQuery?.conditions ?? '',
      projects: pageFilters.projects,
      supportedAggregates: ALLOWED_EXPLORE_VISUALIZE_AGGREGATES,
    });
  return {
    getFilterKeys: () => filterKeys,
    getFilterKeySections: () => filterKeySections,
    getTagValues,
    isFetchingFilterKeys,
  };
}
