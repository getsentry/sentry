import type {PageFilters} from 'sentry/types/core';
import type {EventsTableData, TableData} from 'sentry/utils/discover/discoverQuery';
import type {EventsTimeSeriesResponse} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {SessionsConfig} from 'sentry/views/dashboards/datasetConfig/sessions';
import type {DashboardFilters, Widget} from 'sentry/views/dashboards/types';

import type {
  GenericWidgetQueriesResult,
  OnDataFetchedProps,
} from './genericWidgetQueries';
import {useGenericWidgetQueries} from './genericWidgetQueries';

type SessionsWidgetQueriesProps = {
  children: (props: GenericWidgetQueriesResult) => React.JSX.Element;
  widget: Widget;
  cursor?: string;
  dashboardFilters?: DashboardFilters;
  limit?: number;
  onDataFetchStart?: () => void;
  onDataFetched?: (results: OnDataFetchedProps) => void;
  selection?: PageFilters;
  widgetInterval?: string;
};

/**
 * Sessions rows aren't sampled, so unlike logs and spans there is no sampling mode.
 */
export function SessionsWidgetQueries({
  children,
  widget,
  cursor,
  limit,
  dashboardFilters,
  onDataFetched,
  onDataFetchStart,
  selection,
  widgetInterval,
}: SessionsWidgetQueriesProps) {
  const props = useGenericWidgetQueries<
    EventsTimeSeriesResponse,
    TableData | EventsTableData
  >({
    config: SessionsConfig,
    widget,
    cursor,
    limit,
    dashboardFilters,
    onDataFetched,
    onDataFetchStart,
    selection,
    widgetInterval,
  });

  return children(props);
}
