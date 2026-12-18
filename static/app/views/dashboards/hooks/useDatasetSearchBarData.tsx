import {useState} from 'react';
import {useDebouncedValue} from '@tanstack/react-pacer';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {DEFAULT_DEBOUNCE_DURATION} from 'sentry/constants';
import type {SearchBarData} from 'sentry/views/dashboards/datasetConfig/base';
import {WidgetType} from 'sentry/views/dashboards/types';
import {useEventsSearchBarDataProvider} from 'sentry/views/dashboards/widgetBuilder/buildSteps/filterResultsStep/eventsSearchBar';
import {useLogsSearchBarDataProvider} from 'sentry/views/dashboards/widgetBuilder/buildSteps/filterResultsStep/logsSearchBar';
import {useReleasesSearchBarDataProvider} from 'sentry/views/dashboards/widgetBuilder/buildSteps/filterResultsStep/releaseSearchBar';
import {useSpansSearchBarDataProvider} from 'sentry/views/dashboards/widgetBuilder/buildSteps/filterResultsStep/spansSearchBar';
import {useGlobalFilterTraceMetricsSearchBarDataProvider} from 'sentry/views/dashboards/widgetBuilder/buildSteps/filterResultsStep/traceMetricsSearchBar';
import {useIssueListSearchBarDataProvider} from 'sentry/views/issueList/searchBar';

type FilterKeySearch = {query: string; widgetType: WidgetType};

export function useDatasetSearchBarData(): {
  getSearchBarData: (widgetType: WidgetType) => SearchBarData;
  onFilterKeySearch: (widgetType: WidgetType, query: string) => void;
} {
  const {selection} = usePageFilters();
  const [filterKeySearch, setFilterKeySearch] = useState<FilterKeySearch | null>(null);
  const [debouncedFilterKeySearch] = useDebouncedValue(filterKeySearch, {
    wait: DEFAULT_DEBOUNCE_DURATION,
  });

  const getFilterKeySearch = (widgetType: WidgetType) =>
    debouncedFilterKeySearch?.widgetType === widgetType
      ? debouncedFilterKeySearch.query
      : undefined;

  const errorsData = useEventsSearchBarDataProvider({pageFilters: selection});

  const logsData = useLogsSearchBarDataProvider({
    filterKeySearch: getFilterKeySearch(WidgetType.LOGS),
    pageFilters: selection,
  });

  const spansData = useSpansSearchBarDataProvider({
    filterKeySearch: getFilterKeySearch(WidgetType.SPANS),
    pageFilters: selection,
  });

  const issuesData = useIssueListSearchBarDataProvider({pageFilters: selection});

  const releasesData = useReleasesSearchBarDataProvider({pageFilters: selection});

  const traceMetricsData = useGlobalFilterTraceMetricsSearchBarDataProvider({
    filterKeySearch: getFilterKeySearch(WidgetType.TRACEMETRICS),
    pageFilters: selection,
  });

  const getSearchBarData = (widgetType: WidgetType): SearchBarData => {
    switch (widgetType) {
      case WidgetType.ERRORS:
        return errorsData;
      case WidgetType.LOGS:
        return logsData;
      case WidgetType.SPANS:
        return spansData;
      case WidgetType.ISSUE:
        return issuesData;
      case WidgetType.RELEASE:
        return releasesData;
      case WidgetType.TRACEMETRICS:
        return traceMetricsData;
      default:
        return {
          getFilterKeySections: () => [],
          getFilterKeys: () => ({}),
          getTagValues: () => Promise.resolve([]),
        };
    }
  };

  return {
    getSearchBarData,
    onFilterKeySearch: (widgetType, query) => {
      setFilterKeySearch({query, widgetType});
    },
  };
}
