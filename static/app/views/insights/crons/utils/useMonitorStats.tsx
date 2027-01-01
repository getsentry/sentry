import {useQuery} from '@tanstack/react-query';
import {useQueryStates} from 'nuqs';

import type {TimeWindowConfig} from 'sentry/components/checkInTimeline/types';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {pageFilterParsers} from 'sentry/utils/url/pageFilterParsers';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {MonitorBucket} from 'sentry/views/insights/crons/types';

interface Options {
  /**
   * The list of monitor IDs to fetch stats for
   */
  monitors: string[];
  /**
   * The window configuration object
   */
  timeWindowConfig: TimeWindowConfig;
  /**
   * The environments to fetch stats for. Defaults to the page's environment
   * filter. An empty list fetches every environment.
   */
  environment?: string[];
}

type Result = Record<string, MonitorBucket[]>;

/**
 * Fetches Monitor stats
 */
export function useMonitorStats({monitors, timeWindowConfig, environment}: Options) {
  const {start, end, rollupConfig} = timeWindowConfig;

  const selectionQuery = {
    since: Math.floor(start.getTime() / 1000),
    until: Math.floor(end.getTime() / 1000),
    resolution: `${rollupConfig.interval}s`,
  };

  const organization = useOrganization();
  const [{project, environment: pageEnvironment}] = useQueryStates(pageFilterParsers);

  return useQuery({
    ...apiOptions.as<Result>()('/organizations/$organizationIdOrSlug/monitors-stats/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        monitor: monitors,
        project,
        environment: environment ?? pageEnvironment,
        ...selectionQuery,
      },
      staleTime: 0,
    }),
    enabled: rollupConfig.totalBuckets > 0,
    retry: false,
  });
}
