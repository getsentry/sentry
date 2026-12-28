import {useQuery} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Shapes of the Users endpoints under `/organizations/{org}/sessions-v2/users/`.
 */

export interface UserMarker {
  id: string;
  name: string;
  sessions: number;
}

export interface UserListRow {
  activity: number[];
  browser: string | null;
  country: string | null;
  crashed: number;
  device: string | null;
  email: string | null;
  environment: string | null;
  errored: number;
  errors: number;
  firstSeen: string | null;
  isNew: boolean;
  issues: number;
  lastSeen: string | null;
  lifecycle: string | null;
  markers: UserMarker[];
  mcpClient: string | null;
  os: string | null;
  release: string | null;
  releases: number;
  sdk: string | null;
  sessions: number;
  unhealthy: number;
  userId: string;
  username: string | null;
}

export interface UserSeriesPoint {
  affected: number;
  crashed: number;
  timestamp: number;
  users: number;
}

export interface ReleaseAdoption {
  crashFreeUsers: number | null;
  healthyUsers: number | null;
  release: string;
  share: number;
  users: number;
}

export interface UserStats {
  activeNow: number;
  activeSeries: Array<{timestamp: number; users: number}>;
  affectedUsers: number;
  crashedUsers: number;
  interval: number;
  /**
   * More users matched than the stats read (1,000,000): they cover the first of them.
   */
  narrowed: boolean;
  newUsers: number;
  releases: ReleaseAdoption[];
  returningUsers: number;
  series: UserSeriesPoint[];
  users: number;
}

export interface UserAttributeValue {
  key: string;
  label: string;
  others: number;
  value: string;
}

export interface UserIssue {
  events: number;
  groupId: number;
  lastSeen: string | null;
  title: string | null;
}

export interface UserDetail {
  activity: UserSeriesPoint[];
  crashed: number;
  errored: number;
  errors: number;
  firstSeen: string | null;
  interval: number;
  isNew: boolean;
  issues: UserIssue[];
  lastSeen: string | null;
  markers: UserMarker[];
  sessions: number;
  unhealthy: number;
  userId: string;
  who: UserAttributeValue[];
}

export type TimelineEntryKind = 'session' | 'error' | 'feedback' | 'flag';

export interface UserTimelineEntry {
  detail: string | null;
  groupId: number | null;
  kind: TimelineEntryKind;
  level: string | null;
  replayId: string | null;
  sessionId: string | null;
  status: string | null;
  timestamp: string;
  title: string;
}

export const USER_SORTS = [
  'affected',
  'lastSeen',
  'firstSeen',
  'sessions',
  'errors',
  'unhealthy',
  'crashed',
] as const;
export type UserSort = (typeof USER_SORTS)[number];

export const USER_SORT_LABELS: Record<UserSort, string> = {
  affected: t('Most affected'),
  lastSeen: t('Last seen'),
  firstSeen: t('First seen'),
  sessions: t('Most sessions'),
  errors: t('Most errors'),
  unhealthy: t('Most unhealthy sessions'),
  crashed: t('Most crashes'),
};

/**
 * How often the "active now" count refreshes.
 */
const ACTIVE_REFRESH_MS = 30_000;

function dateTimeQuery(selection: PageFilters) {
  return {
    project: selection.projects,
    environment: selection.environments,
    ...normalizeDateTimeParams(selection.datetime),
  };
}

export function useUsers({
  query,
  sort,
  cursor,
}: {
  cursor: string | undefined;
  query: string;
  sort: UserSort;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<UserListRow[]>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/users/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          ...dateTimeQuery(selection),
          query: query || undefined,
          sort,
          cursor,
          per_page: 25,
        },
        staleTime: 30_000,
      }
    ),
    select: selectJsonWithHeaders,
    enabled: isReady,
  });
}

export function useUserStats({query}: {query: string}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<UserStats>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/users-stats/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {...dateTimeQuery(selection), query: query || undefined},
        staleTime: ACTIVE_REFRESH_MS,
      }
    ),
    enabled: isReady,
    refetchInterval: ACTIVE_REFRESH_MS,
  });
}

export function useUserDetail(userId: string) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<UserDetail>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/users/$userId/',
      {
        path: {organizationIdOrSlug: organization.slug, userId},
        query: dateTimeQuery(selection),
        staleTime: 30_000,
      }
    ),
    enabled: isReady,
    retry: false,
  });
}

export function useUserTimeline(userId: string) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<{entries: UserTimelineEntry[]}>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/users/$userId/timeline/',
      {
        path: {organizationIdOrSlug: organization.slug, userId},
        query: dateTimeQuery(selection),
        staleTime: 30_000,
      }
    ),
    enabled: isReady,
    select: data => data.json.entries,
  });
}
