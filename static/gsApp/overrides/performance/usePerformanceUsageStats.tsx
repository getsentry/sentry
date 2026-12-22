import {useQuery} from '@tanstack/react-query';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {DATA_CATEGORY_INFO} from 'sentry/constants';
import type {PageFilters, PageFilterDatetime} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';

type PerformanceStatsGroup = {by: {reason: string}; totals: {'sum(quantity)': number}};

type PartialUsageStats = {groups?: PerformanceStatsGroup[]};

export function usePerformanceUsageStats({
  organization,
  dateRange,
  projectIds,
  traceItemDataset,
}: {
  dateRange: PageFilterDatetime;
  organization: Organization;
  projectIds: PageFilters['projects'];
  traceItemDataset: 'logs' | 'spans';
}) {
  const {start, end, period} = dateRange;

  const endpointOptions = {
    query: {
      start,
      end,
      statsPeriod: period,
      interval: '1h',
      groupBy: ['outcome', 'reason'],
      field: 'sum(quantity)',
      utc: true,
      category:
        traceItemDataset === 'logs'
          ? DATA_CATEGORY_INFO.log_byte.name
          : DATA_CATEGORY_INFO.transaction_indexed.name,
      project: projectIds ?? ALL_ACCESS_PROJECTS,
      referrer: 'trace-view-warnings',
    },
  };

  const {data} = useQuery(
    apiOptions.as<PartialUsageStats>()('/organizations/$organizationIdOrSlug/stats_v2/', {
      path: {organizationIdOrSlug: organization.slug},
      ...endpointOptions,
      staleTime: Infinity,
    })
  );

  return {
    // The reason starts with the category, and its spelling differs between billing
    // systems, for example `log_bytes_usage_exceeded` and `log_byte_usage_exceeded`.
    data: data?.groups?.find(group => group.by.reason?.endsWith('_usage_exceeded')),
  };
}
