import {useQuery} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {SESSIONS_REFERRER} from './api';

export const USAGE_REFERRER = `${SESSIONS_REFERRER}.usage`;

export interface UsagePoint {
  activeUsers: number;
  /**
   * Too little history before this day to tell new users from returning ones.
   */
  incomplete: boolean;
  monthlyActiveUsers: number | null;
  newUsers: number;
  returningUsers: number;
  sessions: number;
  timestamp: number;
  weeklyActiveUsers: number | null;
}

export interface RetentionCohort {
  incomplete: boolean;
  /**
   * Of the cohort, the share active in each following week.
   */
  retained: number[];
  users: number;
  week: number;
}

export interface UsageTotals {
  cameBackNextWeek: number | null;
  cameBackNextWeekBase: number;
  dailyActiveUsers: number;
  monthlyActiveUsers: number;
  newUsers: number;
  newUsersIncomplete: boolean;
  returningUsers: number;
  sessions: number;
  stickiness: number | null;
  users: number;
  weeklyActiveUsers: number;
}

export interface UsageStats {
  firstSeenSince: number;
  narrowed: boolean;
  retention: RetentionCohort[];
  series: UsagePoint[];
  totals: UsageTotals;
}

/**
 * Active users per day, new and returning, the rolling week and month, and
 * weekly retention, for the sessions `query` keeps.
 */
export function useSessionUsage(query: string) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<UsageStats>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/usage/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          project: selection.projects,
          environment: selection.environments,
          ...normalizeDateTimeParams(selection.datetime),
          query: query || undefined,
        },
        staleTime: 60_000,
      }
    ),
    enabled: isReady,
  });
}

/**
 * Counter metrics: their total, and the sessions and users that sent them,
 * one row per value of `groupBy` (or per metric name without one).
 */
export function useCounterMetrics({
  metricName,
  groupBy,
  enabled = true,
}: {
  groupBy: string | null;
  metricName: string | null;
  enabled?: boolean;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const key = groupBy ?? 'metric.name';
  const query = metricName
    ? `metric.type:counter metric.name:${metricName}`
    : 'metric.type:counter';
  return useQuery({
    ...apiOptions.as<{data: Array<Record<string, string | number | null>>}>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          project: selection.projects,
          environment: selection.environments,
          ...normalizeDateTimeParams(selection.datetime),
          dataset: DiscoverDatasets.TRACEMETRICS,
          field: [key, 'sum(value)', 'count_unique(session.id)', 'count_unique(user.id)'],
          query,
          sort: '-sum(value)',
          per_page: 20,
          referrer: `${USAGE_REFERRER}.counters`,
        },
        staleTime: 60_000,
      }
    ),
    enabled: isReady && enabled,
  });
}

type AttributeKey = {key: string; attributeSource?: {source_type?: string}};

/**
 * Attributes the app put on a metric itself (`element`, `widget`), not the
 * ones every metric gets (release, SDK, session and user ids).
 */
const SHARED_METRIC_ATTRIBUTES = new Set([
  'session.id',
  'user.id',
  'user.email',
  'user.name',
  'server.address',
  'sentry.span_id',
  'process.runtime.name',
  'process.runtime.version',
]);

export function useMetricAttributeKeys(metricName: string | null) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const result = useQuery({
    ...apiOptions.as<AttributeKey[]>()(
      '/organizations/$organizationIdOrSlug/trace-items/attributes/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          project: selection.projects,
          environment: selection.environments,
          ...normalizeDateTimeParams(selection.datetime),
          itemType: 'tracemetrics',
          attributeType: 'string',
          query: `metric.name:${metricName}`,
        },
        staleTime: 60_000,
      }
    ),
    enabled: isReady && !!metricName,
  });
  const keys = (result.data ?? [])
    .filter(
      attribute =>
        attribute.attributeSource?.source_type === 'user' &&
        !SHARED_METRIC_ATTRIBUTES.has(attribute.key) &&
        !attribute.key.startsWith('sentry.')
    )
    .map(attribute => attribute.key);
  return {keys, isPending: result.isPending && !!metricName};
}
