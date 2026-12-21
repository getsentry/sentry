import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {TraceItemDataset} from 'sentry/types/traceItem';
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
import {useLogItemAttributes} from 'sentry/views/explore/hooks/useTraceItemAttributes';
import {isLogsEnabled} from 'sentry/views/explore/logs/isLogsEnabled';

export function LogsSearchBar({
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
  const {attributes: stringAttributes, secondaryAliases: stringSecondaryAliases} =
    useLogItemAttributes({enabled: isLogsEnabled(organization)}, 'string');
  const {attributes: numberAttributes, secondaryAliases: numberSecondaryAliases} =
    useLogItemAttributes({enabled: isLogsEnabled(organization)}, 'number');
  const {attributes: booleanAttributes, secondaryAliases: booleanSecondaryAliases} =
    useLogItemAttributes({enabled: isLogsEnabled(organization)}, 'boolean');
  const {attributes: arrayAttributes, secondaryAliases: arraySecondaryAliases} =
    useLogItemAttributes(
      {enabled: isLogsEnabled(organization) && supportsArrays},
      'array'
    );
  return (
    <TraceItemSearchQueryBuilder
      initialQuery={widgetQuery.conditions}
      onSearch={onSearch}
      itemType={TraceItemDataset.LOGS}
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
    />
  );
}

export function useLogsSearchBarDataProvider(
  props: SearchBarDataProviderProps
): SearchBarData {
  const {filterKeySearch, pageFilters, widgetQuery} = props;
  const organization = useOrganization();
  const supportsArrays = organization.features.includes('trace-item-array-query-support');
  const logsEnabled = isLogsEnabled(organization);
  const attributeOptions = {
    enabled: logsEnabled,
    search: filterKeySearch,
    staleTime: WIDGET_BUILDER_ATTRIBUTE_STALE_TIME,
  };

  const {
    attributes: stringAttributes,
    isLoading: stringAttributesLoading,
    secondaryAliases: stringSecondaryAliases,
  } = useLogItemAttributes(attributeOptions, 'string');
  const {
    attributes: numberAttributes,
    isLoading: numberAttributesLoading,
    secondaryAliases: numberSecondaryAliases,
  } = useLogItemAttributes(attributeOptions, 'number');
  const {
    attributes: booleanAttributes,
    isLoading: booleanAttributesLoading,
    secondaryAliases: booleanSecondaryAliases,
  } = useLogItemAttributes(attributeOptions, 'boolean');
  const {
    attributes: arrayAttributes,
    isLoading: arrayAttributesLoading,
    secondaryAliases: arraySecondaryAliases,
  } = useLogItemAttributes(
    {...attributeOptions, enabled: logsEnabled && supportsArrays},
    'array'
  );
  const isFetchingFilterKeys =
    stringAttributesLoading ||
    numberAttributesLoading ||
    booleanAttributesLoading ||
    arrayAttributesLoading;

  const {filterKeys, filterKeySections, getTagValues} =
    useTraceItemSearchQueryBuilderProps({
      itemType: TraceItemDataset.LOGS,
      arrayAttributes: supportsArrays ? arrayAttributes : {},
      booleanAttributes,
      numberAttributes,
      stringAttributes,
      arraySecondaryAliases: supportsArrays ? arraySecondaryAliases : {},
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
    isFetchingFilterKeys,
  };
}
