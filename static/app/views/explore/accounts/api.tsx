import {useQuery} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeMonitorCreateSettingsPathname} from 'sentry/views/detectors/pathnames';

/**
 * The session attribute that names a session's account, unless the page names
 * another (`?key=organization.slug`).
 */
export const DEFAULT_ACCOUNT_KEY = 'account.id';

export const ACCOUNT_KEY_OPTIONS = [
  'account.id',
  'organization.slug',
  'organization.id',
  'plan',
];

export type AccountStatus = 'degraded' | 'struggling' | 'healthy' | 'new';

export interface AccountMarker {
  id: string;
  name: string;
  sessions: number;
}

export interface AccountRow {
  account: string;
  affectedUsers: number;
  allHealthyRate: number | null;
  baselineHealthyRate: number | null;
  baselineSessions: number;
  change: number | null;
  crashFreeRate: number | null;
  crashed: number;
  errored: number;
  errors: number;
  excessUnhealthy: number;
  healthyRate: number | null;
  issues: number;
  lastSeen: string | null;
  markers: AccountMarker[];
  name: string | null;
  plan: string | null;
  sessions: number;
  status: AccountStatus;
  trend: Array<number | null>;
  unhealthy: number;
  users: number;
  vsAll: number | null;
  zAll: number | null;
  zBaseline: number | null;
}

export interface AccountTotals {
  accounts: number;
  degraded: number;
  healthyRate: number | null;
  sessions: number;
  struggling: number;
  users: number;
}

export interface AccountSeriesPoint {
  allHealthyRate: number | null;
  healthyRate: number | null;
  sessions: number;
  timestamp: number;
}

export interface AccountDetail {
  account: AccountRow;
  interval: number;
  issues: Array<{events: number; groupId: number; title: string | null}>;
  series: AccountSeriesPoint[];
  totals: AccountTotals;
}

export const ACCOUNT_SORTS = [
  'trouble',
  'change',
  'healthy',
  'sessions',
  'unhealthy',
  'users',
  'lastSeen',
] as const;
export type AccountSort = (typeof ACCOUNT_SORTS)[number];

export const ACCOUNT_SORT_LABELS: Record<AccountSort, string> = {
  trouble: t('Most trouble'),
  change: t('Biggest drop'),
  healthy: t('Least healthy'),
  sessions: t('Most sessions'),
  unhealthy: t('Most unhealthy sessions'),
  users: t('Most users affected'),
  lastSeen: t('Last seen'),
};

function dateTimeQuery(selection: PageFilters) {
  return {
    project: selection.projects,
    environment: selection.environments,
    ...normalizeDateTimeParams(selection.datetime),
  };
}

export function useAccounts({
  accountKey,
  query,
  sort,
  cursor,
}: {
  accountKey: string;
  cursor: string | undefined;
  query: string;
  sort: AccountSort;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<AccountRow[]>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/accounts/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          ...dateTimeQuery(selection),
          key: accountKey,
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

export function useAccountTotals({
  accountKey,
  query,
}: {
  accountKey: string;
  query: string;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<AccountTotals>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/accounts-stats/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {...dateTimeQuery(selection), key: accountKey, query: query || undefined},
        staleTime: 30_000,
      }
    ),
    enabled: isReady,
  });
}

export function useAccountDetail({
  accountKey,
  account,
}: {
  account: string;
  accountKey: string;
}) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<AccountDetail>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/accounts/$account/',
      {
        path: {organizationIdOrSlug: organization.slug, account},
        query: {...dateTimeQuery(selection), key: accountKey},
        staleTime: 30_000,
      }
    ),
    enabled: isReady,
    retry: false,
  });
}

export function getAccountsPathname(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/explore/accounts/`);
}

export function getAccountPathname(organizationSlug: string, account: string) {
  return normalizeUrl(
    `/organizations/${organizationSlug}/explore/accounts/${encodeURIComponent(account)}/`
  );
}

/**
 * The search a page filtered to one account uses: `<key>:<account>`.
 */
export function accountFilter(accountKey: string, account: string) {
  const search = new MutableSearch('');
  search.setFilterValues(accountKey, [account]);
  return search.formatString();
}

/**
 * The new-monitor form for a session health monitor that watches every
 * account's healthy sessions against its own last week, one issue per account.
 */
export function makeAccountAlertTarget(
  organizationSlug: string,
  accountKey: string,
  projectId?: number
) {
  const draft = {
    name: t('Account degraded: healthy sessions by %s', accountKey),
    metric: 'healthy_rate',
    mode: 'anomaly',
    groupBy: accountKey,
    query: `has:${accountKey}`,
    timeWindow: String(24 * 3600),
    minSessions: '20',
    highThreshold: '3',
  };
  return {
    pathname: makeMonitorCreateSettingsPathname(organizationSlug),
    query: {
      detectorType: 'session_health',
      draft: JSON.stringify(draft),
      ...(projectId ? {project: String(projectId)} : {}),
    },
  };
}
