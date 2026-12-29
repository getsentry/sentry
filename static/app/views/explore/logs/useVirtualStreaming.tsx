import {useCallback, useEffect, useRef, useState} from 'react';
import {logger} from '@sentry/react';
import type {InfiniteData} from '@tanstack/react-query';
import isEqual from 'lodash/isEqual';

import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {useOrganization} from 'sentry/utils/useOrganization';
import {usePrevious} from 'sentry/utils/usePrevious';
import {
  useLogsAutoRefreshContinued,
  useLogsAutoRefreshEnabled,
  useLogsRefreshInterval,
  useSetLogsAutoRefresh,
} from 'sentry/views/explore/contexts/logs/logsAutoRefreshContext';

import {MAX_LOG_INGEST_DELAY, VIRTUAL_STREAMED_INTERVAL_MS} from './constants';
import type {EventsLogsResult, OurLogsResponseItem} from './types';
import {OurLogKnownFieldKey} from './types';
import {useLogsApiOptionsWithInfinite} from './useLogsApiOptions';
/**
 * Virtual Streaming
 *
 * Creates a streaming effect where logs appear to stream in real-time even though
 * we're fetching them in chunks via polling. Works by keeping a "virtual timestamp" that moves
 * forward over time, hiding rows that are "in the future" relative to this virtual time.
 *
 *    What we actually have (all the data):
 *    ┌─────────────────────────────────────────────────────────────┐
 *    │ [log1] [log2] [log3] [log4] [log5] [log6] [log7] [log8] ... │
 *    │   10s    15s    20s    25s    30s    35s    40s    45s      │
 *    └─────────────────────────────────────────────────────────────┘
 *
 *    What the user sees (virtual stream head at 22s):
 *                            ↓
 *    ┌─────────────────────────────────────────────────────────────┐
 *    │ [log1] [log2] [log3] [••••] [••••] [••••] [••••] [••••] ... │
 *    │   10s    15s    20s   HIDDEN HIDDEN HIDDEN HIDDEN           │
 *    └─────────────────────────────────────────────────────────────┘
 *                            ↑
 *                      stream head moves right →
 *
 *    A bit later (stream head at 32s):
 *                                     ↓
 *    ┌─────────────────────────────────────────────────────────────┐
 *    │ [log1] [log2] [log3] [log4] [log5] [••••] [••••] [••••] ... │
 *    │   10s    15s    20s    25s    30s  HIDDEN HIDDEN HIDDEN     │
 *    └─────────────────────────────────────────────────────────────┘
 *
 */
export function useVirtualStreaming({
  data,
  highFidelity,
}: {
  data: InfiniteData<ApiResponse<EventsLogsResult>> | undefined;
  highFidelity?: boolean;
}) {
  const organization = useOrganization();
  const setLogsAutoRefresh = useSetLogsAutoRefresh();
  const autoRefresh = useLogsAutoRefreshEnabled();
  const previousAutoRefresh = usePrevious(autoRefresh);
  const isAutoRefreshContinued = useLogsAutoRefreshContinued();
  const refreshInterval = useLogsRefreshInterval();
  const rafOn = useRef(false);
  const [virtualTimestamp, setVirtualTimestamp] = useState<number | undefined>(undefined);
  const {infiniteApiOptions} = useLogsApiOptionsWithInfinite({
    referrer: 'api.explore.logs-table',
    autoRefresh: false,
    highFidelity,
  });
  const logsQueryKey = infiniteApiOptions.queryKey;
  const warnRef = useRef(() => {});
  const hasWarnedRef = useRef(false);
  const queryKeyString = JSON.stringify(logsQueryKey);
  const previousQueryKeyString = usePrevious(queryKeyString);
  const boxedVirtualTimestamp = useRef(virtualTimestamp);
  // oxlint-disable-next-line react/refs
  boxedVirtualTimestamp.current = virtualTimestamp;

  const organizationRef = useRef(organization);
  const autoRefreshMinuteCountRef = useRef(0);

  useEffect(() => {
    if (previousQueryKeyString !== queryKeyString) {
      // We reset the virtual timestamp when the query key changes.
      // oxlint-disable-next-line react/set-state-in-effect
      setVirtualTimestamp(undefined);
    }
  }, [queryKeyString, previousQueryKeyString]);

  // If we've received data, initialize the virtual timestamp to be refreshEvery seconds before the max ingest delay timestamp
  const initializeVirtualTimestamp = useCallback(() => {
    if (!data?.pages?.length) {
      return;
    }

    const firstPageWithData = data.pages.find(page => (page.json?.data?.length ?? 0) > 0);
    const pageData = firstPageWithData?.json?.data;

    if (!pageData || pageData.length === 0) {
      return;
    }

    // Calculate the target timestamp: refreshEvery seconds before the max ingest delay
    const targetTimestamp = Date.now() - MAX_LOG_INGEST_DELAY - refreshInterval;

    // Find the first row with timestamp less than targetTimestamp
    let selectedRow = pageData[0];
    for (const row of pageData) {
      const rowTimestamp = Number(
        // oxlint-disable-next-line react/todo
        BigInt(row[OurLogKnownFieldKey.TIMESTAMP_PRECISE]) / 1_000_000n
      );
      if (rowTimestamp <= targetTimestamp) {
        selectedRow = row;
        break;
      }
    }

    const initialTimestamp = selectedRow
      ? // oxlint-disable-next-line react/todo
        Number(BigInt(selectedRow[OurLogKnownFieldKey.TIMESTAMP_PRECISE]) / 1_000_000n)
      : Number(
          // oxlint-disable-next-line react/todo
          BigInt(pageData[0]?.[OurLogKnownFieldKey.TIMESTAMP_PRECISE] ?? 0n) / 1_000_000n
        );

    setVirtualTimestamp(initialTimestamp);
  }, [data, refreshInterval]);

  // Reset the virtual timestamp when toggling auto-refresh
  useEffect(() => {
    if (!autoRefresh) {
      // oxlint-disable-next-line react/set-state-in-effect
      setVirtualTimestamp(undefined);
      return;
    }

    if (boxedVirtualTimestamp.current === undefined) {
      initializeVirtualTimestamp();
      logger.info('Auto-refresh enabled: initializing virtual timestamp', {
        organization: organization.slug,
        reinitializedVirtualTimestamp: false,
        autorefreshLog: true,
      });
      return;
    }

    if (isAutoRefreshContinued) {
      logger.info('Auto-refresh enabled: continuing with existing virtual timestamp', {
        organization: organization.slug,
        reinitializedVirtualTimestamp: false,
        virtualTimestamp: boxedVirtualTimestamp.current,
        autorefreshLog: true,
      });
      return;
    }
    if (!isEqual(autoRefresh, previousAutoRefresh)) {
      initializeVirtualTimestamp();
      logger.info('Auto-refresh enabled: reinitializing virtual timestamp', {
        organization: organization.slug,
        reinitializedVirtualTimestamp: true,
        previousVirtualTimestamp: boxedVirtualTimestamp.current,
        autorefreshLog: true,
      });
    }
  }, [
    autoRefresh,
    initializeVirtualTimestamp,
    boxedVirtualTimestamp,
    isAutoRefreshContinued,
    previousAutoRefresh,
    organization.slug,
  ]);

  useEffect(() => {
    let intervalId: NodeJS.Timeout | undefined;

    autoRefreshMinuteCountRef.current = 0;

    if (autoRefresh) {
      intervalId = setInterval(() => {
        autoRefreshMinuteCountRef.current += 1;
        logger.info('Auto-refresh interval tick', {
          organization: organization.slug,
          minutesSinceEnabled: autoRefreshMinuteCountRef.current,
          currentVirtualTimestamp: boxedVirtualTimestamp.current,
          autorefreshLog: true,
        });
      }, 60000);
    }

    return () => {
      if (intervalId) {
        clearInterval(intervalId);
      }
      autoRefreshMinuteCountRef.current = 0;
    };
  }, [autoRefresh, organization.slug, boxedVirtualTimestamp]);

  // Get the newest timestamp from the latest page to calculate how far behind we are
  const getMostRecentPageDataTimestamp = useCallback(() => {
    if (!data?.pages?.length) {
      return 0;
    }

    const latestPage = data.pages[data.pages.length - 1];
    const latestPageData = latestPage?.json?.data;
    const rawTimestamp = latestPageData?.[0]?.[OurLogKnownFieldKey.TIMESTAMP_PRECISE];

    if (!rawTimestamp) {
      return null;
    }

    // Since data is always sorted by timestamp descending, the first row (index 0) is the latest timestamp.
    // oxlint-disable-next-line react/todo
    return Number(BigInt(rawTimestamp) / 1_000_000n);
  }, [data]);

  // We only want to warn once per session, also warning shouldn't add to the dependencies of the RAF useEffect.
  // oxlint-disable-next-line react/refs
  warnRef.current = () => {
    if (hasWarnedRef.current) {
      return;
    }
    hasWarnedRef.current = true;

    logger.warn(
      'No most recent page data timestamp found, skipping virtual streaming update',
      {
        logId:
          data?.pages?.[data.pages.length - 1]?.json?.data?.[0]?.[OurLogKnownFieldKey.ID],
        traceId:
          data?.pages?.[data.pages.length - 1]?.json?.data?.[0]?.[
            OurLogKnownFieldKey.TRACE_ID
          ],
        organization: organization.slug,
      }
    );
  };

  // We setup a RAF loop to update the virtual timestamp smoothly to emulate real-time streaming.
  useEffect(() => {
    let rafId = 0;
    rafOn.current = autoRefresh;

    if (autoRefresh) {
      const callback = () => {
        if (!rafOn.current) {
          return;
        }

        const targetVirtualTime = Date.now() - MAX_LOG_INGEST_DELAY - refreshInterval;
        const mostRecentPageDataTimestamp = getMostRecentPageDataTimestamp();

        if (mostRecentPageDataTimestamp === null) {
          warnRef.current();
          logger.info(
            'No most recent page data timestamp found, setting auto-refresh to error',
            {organization: organizationRef.current.slug}
          );
          setLogsAutoRefresh('error');
          return;
        }

        setVirtualTimestamp(prev => {
          if (prev === undefined) {
            // We don't want the deps to include the virtual timestamp (to check if it's undefined), so we return the previous value if it's undefined.
            return prev;
          }

          return updateVirtualStreamingTimestamp({
            currentTimestamp: prev ?? 0,
            mostRecentPageDataTimestamp,
            targetVirtualTime,
          });
        });

        rafId = requestAnimationFrame(callback);
      };

      rafId = requestAnimationFrame(callback);
    }

    return () => {
      rafOn.current = false;
      if (rafId) {
        window.cancelAnimationFrame(rafId);
      }
    };
  }, [autoRefresh, getMostRecentPageDataTimestamp, refreshInterval, setLogsAutoRefresh]);

  return {virtualStreamedTimestamp: virtualTimestamp};
}

/**
 * Prepare rows once per page update. Only the visibility check needs to run
 * on every animation frame. Pages can overlap and arrive in either order.
 */
export function prepareLogRows(
  pages: Array<ApiResponse<EventsLogsResult>>,
  streaming: boolean
) {
  const rows: OurLogsResponseItem[] = [];
  const routingHintsByRow = new Map<OurLogsResponseItem, string | undefined>();
  const firstVisibleAt = new Map<string, number>();
  const visibility: Array<{from: number; until: number}> = [];

  for (const {json} of pages) {
    for (const row of json.data) {
      const id = row[OurLogKnownFieldKey.ID];
      const from = streaming ? getApproximateTimestamp(row) : -Infinity;
      // The first visible copy in page order wins. An older duplicate may
      // appear temporarily, until a preceding copy becomes visible.
      const until = firstVisibleAt.get(id) ?? Infinity;
      if (Number.isNaN(from) || from >= until) {
        continue;
      }

      firstVisibleAt.set(id, from);
      rows.push(row);
      routingHintsByRow.set(row, json.meta?.routingHint);
      if (streaming) {
        visibility.push({from, until});
      }
    }
  }

  return {
    routingHintsByRow,
    rowsAt(timestamp: number | undefined) {
      if (!streaming) {
        return rows;
      }
      if (!timestamp) {
        // Without a cutoff, only the first copy of each ID stays visible indefinitely.
        return rows.filter((_, i) => visibility[i]!.until === Infinity);
      }
      return rows.filter((_, i) => {
        const {from, until} = visibility[i]!;
        return from <= timestamp && timestamp < until;
      });
    },
  };
}

let timestampHasWarned = false;

function getApproximateTimestamp(row: {
  [OurLogKnownFieldKey.TIMESTAMP_PRECISE]: number | string;
  [OurLogKnownFieldKey.TIMESTAMP]: string;
  [OurLogKnownFieldKey.ID]: string;
  [OurLogKnownFieldKey.TRACE_ID]: string;
}): number {
  if (row[OurLogKnownFieldKey.TIMESTAMP_PRECISE]) {
    return Number(BigInt(row[OurLogKnownFieldKey.TIMESTAMP_PRECISE]) / 1_000_000n);
  }
  if (!timestampHasWarned) {
    timestampHasWarned = true;
    logger.warn('No timestamp precise found for log row, using timestamp instead', {
      logId: row[OurLogKnownFieldKey.ID],
      traceId: row[OurLogKnownFieldKey.TRACE_ID],
      timestamp: row[OurLogKnownFieldKey.TIMESTAMP],
      timestampPrecise: row[OurLogKnownFieldKey.TIMESTAMP_PRECISE],
    });
  }
  return Number(new Date(row[OurLogKnownFieldKey.TIMESTAMP]).getTime());
}

/**
 * Updates the virtual timestamp for streaming based on current state and target time.
 * This function is extracted to be testable and mockable.
 */
export function updateVirtualStreamingTimestamp({
  currentTimestamp,
  mostRecentPageDataTimestamp,
  targetVirtualTime,
}: {
  currentTimestamp: number;
  mostRecentPageDataTimestamp: number;
  targetVirtualTime: number;
}): number {
  if (currentTimestamp > targetVirtualTime) {
    // If we're ahead of the target virtual time (eg. virtual time was just initialized), don't change the current virtual time.
    return currentTimestamp;
  }

  // Calculate how far behind we are based on latest data
  const timeBehind = mostRecentPageDataTimestamp - currentTimestamp;

  // Catch up proportionally, but cap at 3 intervals per update
  const maxCatchUp = VIRTUAL_STREAMED_INTERVAL_MS * 3;
  const proportionalCatchUp = Math.min(
    timeBehind * 0.1, // Catch up at 10% of the gap per update
    maxCatchUp
  );

  let newTimestamp = currentTimestamp;

  // If we're significantly behind, use proportional catch-up
  if (timeBehind > VIRTUAL_STREAMED_INTERVAL_MS * 2) {
    newTimestamp = currentTimestamp + proportionalCatchUp;
  } else {
    // Normal progression
    newTimestamp = currentTimestamp + VIRTUAL_STREAMED_INTERVAL_MS;
  }

  // Don't exceed the target virtual time
  return Math.min(newTimestamp, targetVirtualTime);
}
