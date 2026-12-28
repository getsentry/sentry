import {DiscoverDatasets} from 'sentry/utils/discover/types';
import type {WidgetQueryParams} from 'sentry/views/dashboards/datasetConfig/base';

import {useTraceItemSeriesQuery, useTraceItemTableQuery} from './useLogsWidgetQuery';

type SessionsWidgetQueryParams = WidgetQueryParams & {
  skipDashboardFilterParens?: boolean;
};

/**
 * Session rates over time from the sessions dataset (`dataset=sessions`). The
 * backend reads a grouped series once per session, by its last state.
 */
export function useSessionsSeriesQuery(params: SessionsWidgetQueryParams) {
  return useTraceItemSeriesQuery(params, DiscoverDatasets.SESSIONS);
}

export function useSessionsTableQuery(params: SessionsWidgetQueryParams) {
  return useTraceItemTableQuery(params, DiscoverDatasets.SESSIONS);
}
