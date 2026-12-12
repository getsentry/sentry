import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import * as Sentry from '@sentry/react';

import {parseQueryKey} from 'sentry/utils/api/apiQueryKey';

import {
  LOGS_HIGH_FIDELITY_INITIAL_AUTO_FETCH_WINDOW_MS,
  LOGS_HIGH_FIDELITY_RESUMED_AUTO_FETCH_WINDOW_MS,
} from './constants';
import type {LogsInfiniteQueryKey} from './useLogsApiOptions';

interface AutoFetchWindowOptions {
  canAutoFetchNextPage: boolean;
  fetchNextPage: () => unknown;
  isError: boolean;
  isFetching: boolean;
  nextPageCursor: string | null | undefined;
  queryKey: LogsInfiniteQueryKey;
}

function getAutoFetchWindowDeadlineMs(
  resumeCount: number,
  windowStartMs: number | undefined
) {
  if (!windowStartMs) {
    return;
  }

  if (!resumeCount) {
    return windowStartMs + LOGS_HIGH_FIDELITY_INITIAL_AUTO_FETCH_WINDOW_MS;
  }

  return windowStartMs + LOGS_HIGH_FIDELITY_RESUMED_AUTO_FETCH_WINDOW_MS * resumeCount;
}

/**
 * Time-bounds the high-fidelity "needle in a haystack" auto-fetching.
 * Whenever the caller reports it wants to start (`canAutoFetchNextPage`),
 * this hook continuously calls `fetchNextPage` until the window closes.
 * `resumeAutoFetch` reopens progressively longer windows after the first.
 */
export function useAutoFetchWindow({
  queryKey,
  canAutoFetchNextPage,
  isError,
  isFetching,
  nextPageCursor,
  fetchNextPage,
}: AutoFetchWindowOptions) {
  const [windowStartMs, setWindowStartMs] = useState<number | undefined>();
  const [resumeCount, setResumeCount] = useState(0);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const timesFetched = useRef(0);
  const reportedDeadlineMs = useRef<number | undefined>(undefined);
  const deadlineMs = getAutoFetchWindowDeadlineMs(resumeCount, windowStartMs);

  const queryKeyHash = useMemo(() => {
    const {url, options} = parseQueryKey(queryKey);
    return JSON.stringify([url, options.query]);
  }, [queryKey]);

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setWindowStartMs(undefined);
    setResumeCount(0);
    timesFetched.current = 0;
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [queryKeyHash]);

  useEffect(() => {
    if (!canAutoFetchNextPage || isFetching || isError) {
      return;
    }

    const currentNowMs = Date.now();
    // oxlint-disable-next-line react/set-state-in-effect
    setNowMs(currentNowMs);

    if (!windowStartMs) {
      setWindowStartMs(currentNowMs);
      return;
    }

    if (deadlineMs && currentNowMs >= deadlineMs) {
      if (reportedDeadlineMs.current !== deadlineMs) {
        reportedDeadlineMs.current = deadlineMs;
        Sentry.metrics.distribution(
          'explore.logs.flex_time_pages_before_data',
          timesFetched.current,
          {attributes: {status: 'out_of_time'}}
        );
      }
      return;
    }

    Sentry.metrics.distribution(
      'explore.logs.flex_time_pages_before_data',
      timesFetched.current,
      {attributes: {status: 'fetching'}}
    );

    timesFetched.current += 1;
    fetchNextPage();
  }, [
    canAutoFetchNextPage,
    deadlineMs,
    fetchNextPage,
    isError,
    isFetching,
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
    nextPageCursor,
    resumeCount,
    windowStartMs,
  ]);

  const resumeAutoFetch = useCallback(() => {
    setResumeCount(resumeCount + 1);
    setWindowStartMs(Date.now());
  }, [resumeCount]);

  const shouldAutoFetchNextPage =
    canAutoFetchNextPage && !isError && (!deadlineMs || nowMs < deadlineMs);

  return {shouldAutoFetchNextPage, resumeAutoFetch};
}
