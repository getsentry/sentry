import {createContext, useCallback, useContext, useRef, useState} from 'react';
import {useQueryClient} from '@tanstack/react-query';
import {parseAsInteger} from 'nuqs';

import {navigateIfQueryChanged} from 'sentry/utils/navigateIfQueryChanged';
import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';
import {
  applyQueryParamsUpdates,
  loadQueryParamsFromLocation,
} from 'sentry/utils/url/queryParamsFromLocation';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useLogsApiOptionsWithInfinite} from 'sentry/views/explore/logs/useLogsApiOptions';

import {LOGS_ANCHOR_TIMESTAMP_KEY} from './logsPageParams';

export const LOGS_AUTO_REFRESH_KEY = 'live';
export const LOGS_REFRESH_INTERVAL_KEY = 'refreshEvery';
const LOGS_REFRESH_INTERVAL_DEFAULT = 5000;
const MAX_AUTO_REFRESH_PAUSED_TIME_MS = 60 * 1000; // 10 seconds

const LOGS_AUTO_REFRESH_PARSERS = {
  [LOGS_AUTO_REFRESH_KEY]: parseAsScalar,
  [LOGS_REFRESH_INTERVAL_KEY]: parseAsInteger.withDefault(LOGS_REFRESH_INTERVAL_DEFAULT),
  [LOGS_ANCHOR_TIMESTAMP_KEY]: parseAsScalar,
};

export const ABSOLUTE_MAX_AUTO_REFRESH_TIME_MS = 10 * 60 * 1000; // 10 minutes
export const CONSECUTIVE_PAGES_WITH_MORE_DATA = 5;

// These don't include the pre-flight conditions (wrong sort, absolute time, aggregates view, or initial rate limit) which are handled inside the toggle.
export type AutoRefreshState =
  | 'enabled'
  | 'timeout' // Hit 10 minute limit
  | 'rate_limit' // Too much data during refresh
  | 'error' // Fetch error
  | 'paused' // Paused for MAX_AUTO_REFRESH_PAUSED_TIME_MS otherwise treated as idle
  | 'idle'; // Default (inactive ) state. Should never appear in query params.

interface LogsAutoRefreshContextValue {
  autoRefresh: AutoRefreshState;
  isTableFrozen: boolean | undefined;
  pausedAt: number | undefined;
  refreshInterval: number;
  setPausedAt: (timestamp: number | undefined) => void;
}

const LogsAutoRefreshContext = createContext<LogsAutoRefreshContextValue | undefined>(
  undefined
);

export function useLogsAutoRefresh(): LogsAutoRefreshContextValue {
  const context = useContext(LogsAutoRefreshContext);
  if (context === undefined) {
    throw new Error(
      'useContext for "LogsAutoRefreshContext" must be inside a Provider with a value'
    );
  }
  return context;
}

interface LogsAutoRefreshProviderProps {
  children: React.ReactNode;
  isTableFrozen?: boolean;
}

export function LogsAutoRefreshProvider({
  children,
  isTableFrozen,
}: LogsAutoRefreshProviderProps) {
  const location = useLocation();
  const [pausedAt, setPausedAt] = useState<number | undefined>(undefined);
  const hasInitialized = useRef(false);

  const allowedStates: AutoRefreshState[] = ['enabled', 'timeout', 'rate_limit', 'error'];
  // oxlint-disable-next-line react/refs
  if (hasInitialized.current) {
    // Paused is not allowed via linking since it requires internal state (pausedAt) to work.
    allowedStates.push('paused');
  }

  const queryParams = loadQueryParamsFromLocation(LOGS_AUTO_REFRESH_PARSERS, location);
  const rawState = queryParams[LOGS_AUTO_REFRESH_KEY];
  const autoRefresh =
    rawState && allowedStates.includes(rawState as AutoRefreshState)
      ? (rawState as AutoRefreshState)
      : 'idle';

  if (autoRefresh !== 'idle') {
    // oxlint-disable-next-line react/refs
    hasInitialized.current = true;
  }

  return (
    <LogsAutoRefreshContext
      value={{
        autoRefresh,
        refreshInterval: queryParams[LOGS_REFRESH_INTERVAL_KEY],
        isTableFrozen,
        pausedAt,
        setPausedAt,
      }}
    >
      {children}
    </LogsAutoRefreshContext>
  );
}

/**
 * This only checks if the autoRefresh state is 'enabled'. It does NOT check
 * pre-flight conditions (wrong sort, absolute time, aggregates view, or initial rate limit).
 * Those conditions are handled separately in the UI to prevent enabling autorefresh.
 */
export function useLogsAutoRefreshEnabled() {
  const {autoRefresh, isTableFrozen} = useLogsAutoRefresh();
  return isTableFrozen ? false : autoRefresh === 'enabled';
}

export function useLogsAutoRefreshContinued() {
  const {autoRefresh, pausedAt} = useLogsAutoRefresh();
  return autoRefresh === 'enabled' && pausedAtAllowedToContinue(pausedAt);
}

function withinPauseWindow(autoRefresh: AutoRefreshState, pausedAt: number | undefined) {
  return (
    (autoRefresh === 'paused' || autoRefresh === 'enabled') &&
    pausedAtAllowedToContinue(pausedAt)
  );
}

function pausedAtAllowedToContinue(pausedAt: number | undefined) {
  return pausedAt && Date.now() - pausedAt < MAX_AUTO_REFRESH_PAUSED_TIME_MS;
}

export function useSetLogsAutoRefresh() {
  const location = useLocation();
  const navigate = useNavigate();
  const {infiniteApiOptions: liveApiOptions} = useLogsApiOptionsWithInfinite({
    referrer: 'api.explore.logs-table',
    autoRefresh: true,
    highFidelity: false,
  });
  const {infiniteApiOptions: highFidelityApiOptions} = useLogsApiOptionsWithInfinite({
    referrer: 'api.explore.logs-table',
    autoRefresh: false,
    highFidelity: true,
  });
  const liveQueryKey = liveApiOptions.queryKey;
  const highFidelityQueryKey = highFidelityApiOptions.queryKey;
  const queryClient = useQueryClient();
  const {
    autoRefresh: currentAutoRefresh,
    setPausedAt,
    pausedAt: currentPausedAt,
  } = useLogsAutoRefresh();

  return useCallback(
    (autoRefresh: AutoRefreshState) => {
      if (autoRefresh === 'enabled' && !withinPauseWindow(autoRefresh, currentPausedAt)) {
        queryClient.removeQueries({queryKey: liveQueryKey});
      }

      if (currentAutoRefresh === 'enabled' && autoRefresh !== 'enabled') {
        queryClient.removeQueries({queryKey: highFidelityQueryKey});
      }

      const newPausedAt = autoRefresh === 'paused' ? Date.now() : undefined;
      if (autoRefresh === 'paused') {
        setPausedAt(newPausedAt);
        queryClient.removeQueries({queryKey: liveQueryKey});
      } else if (autoRefresh !== 'enabled') {
        // Any error state, or disabled state, should reset the pause state.
        setPausedAt(undefined);
      }

      const target = applyQueryParamsUpdates(LOGS_AUTO_REFRESH_PARSERS, location, {
        [LOGS_AUTO_REFRESH_KEY]: autoRefresh === 'idle' ? null : autoRefresh,
        [LOGS_ANCHOR_TIMESTAMP_KEY]: autoRefresh === 'enabled' ? null : undefined,
      });
      navigateIfQueryChanged(navigate, location, target);
    },
    [
      navigate,
      location,
      queryClient,
      liveQueryKey,
      highFidelityQueryKey,
      setPausedAt,
      currentPausedAt,
      currentAutoRefresh,
    ]
  );
}

export function useLogsRefreshInterval() {
  const {refreshInterval} = useLogsAutoRefresh();
  return refreshInterval;
}
