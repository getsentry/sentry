import {useCallback, useEffect, useMemo, useSyncExternalStore} from 'react';
import type {QueryClient} from '@tanstack/react-query';
import {notifyManager, useInfiniteQuery, useQueryClient} from '@tanstack/react-query';

import {apiFetch, type ApiResponse} from 'sentry/utils/api/apiFetch';
import {parseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {defined} from 'sentry/utils/defined';
import {type EventsMetaType} from 'sentry/utils/discover/eventView';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {useLogsAutoRefreshEnabled} from 'sentry/views/explore/contexts/logs/logsAutoRefreshContext';
import {useExploreQuerySpeed} from 'sentry/views/explore/hooks/useExploreQuerySpeed';
import {SAMPLING_MODE} from 'sentry/views/explore/hooks/useProgressiveQuery';
import {useQueryParamsSortBys} from 'sentry/views/explore/queryParams/context';
import {getStaleTimeForEventView} from 'sentry/views/insights/common/queries/useSpansQuery';

import {
  LOCAL_LOG_ROWS_FOR_EXPANDED_INFINITE_PAGES,
  MAX_LOGS_INFINITE_QUERY_PAGES,
  MAX_LOGS_INFINITE_QUERY_PAGES_EXPANDED,
  QUERY_PAGE_LIMIT,
  QUERY_PAGE_LIMIT_WITH_AUTO_REFRESH,
} from './constants';
import {
  getInitialLogPageParam,
  getLogPageParam,
  getParamBasedQuery,
  getTotalBytesScanned,
  isAnchoredPageParam,
  withScanProgress,
  type LogPageParam,
} from './logsInfinitePageParams';
import {OurLogKnownFieldKey, type EventsLogsResult} from './types';
import {useAutoFetchWindow} from './useAutoFetchWindow';
import {useLogAnchor} from './useLogAnchor';
import {
  useLogsApiOptionsWithInfinite,
  type LogsInfiniteQueryKey,
} from './useLogsApiOptions';
import {prepareLogRows, useVirtualStreaming} from './useVirtualStreaming';
import {getTimeBasedSortBy} from './utils';

function maxPagesForLogsInfiniteQuery(
  client: QueryClient,
  queryKey: LogsInfiniteQueryKey
): number {
  const cached = client.getQueryData(queryKey);
  const rows =
    cached?.pages?.reduce((n, page) => n + (page.json?.data?.length ?? 0), 0) ?? 0;
  const limit =
    rows < LOCAL_LOG_ROWS_FOR_EXPANDED_INFINITE_PAGES
      ? MAX_LOGS_INFINITE_QUERY_PAGES_EXPANDED
      : MAX_LOGS_INFINITE_QUERY_PAGES;

  // An empty last page is removed from the cache once the next page loads, so make room for both until
  // then. Otherwise each empty page would push out one with logs.
  const pageCount = cached?.pages.length ?? 0;
  const lastPageIsEmpty = cached?.pages.at(-1)?.json?.data?.length === 0;
  return lastPageIsEmpty ? Math.max(limit, pageCount + 1) : limit;
}

/**
 * `maxPages` is evaluated before `useInfiniteQuery` returns `data`, so we base it on the
 * query cache (same snapshot React Query will use for this key).
 *
 * This subscribes to the cache because the limit changes as pages load. With a plain read during
 * render, the React Compiler would keep the first value for as long as the query key is the same.
 */
function useMaxPages(queryKey: LogsInfiniteQueryKey): number {
  const queryClient = useQueryClient();
  const subscribe = useCallback(
    (onChange: () => void) =>
      queryClient.getQueryCache().subscribe(notifyManager.batchCalls(onChange)),
    [queryClient]
  );
  return useSyncExternalStore(subscribe, () =>
    maxPagesForLogsInfiniteQuery(queryClient, queryKey)
  );
}

export function useInfiniteLogsQuery({
  disabled,
  highFidelity: requestedHighFidelity,
  staleTime: staleTimeOverride,
}: {disabled?: boolean; highFidelity?: boolean; staleTime?: number} = {}) {
  const _referrer = 'api.explore.logs-table';
  const autoRefresh = useLogsAutoRefreshEnabled();
  const {isReady: querySpeedReady} = useExploreQuerySpeed();

  const {infiniteApiOptions: anchoredApiOptions, pageApiOptions: anchoredPageApiOptions} =
    useLogsApiOptionsWithInfinite({
      referrer: _referrer,
      autoRefresh: false,
      highAccuracy: true,
    });
  const {anchor, anchorToLog, clearAnchor} = useLogAnchor({
    autoRefresh,
    queryKey: anchoredApiOptions.queryKey,
  });

  const highFidelity = anchor ? false : requestedHighFidelity;

  const {
    infiniteApiOptions: baseApiOptions,
    pageApiOptions: basePageApiOptions,
    other,
  } = useLogsApiOptionsWithInfinite({referrer: _referrer, autoRefresh, highFidelity});
  const infiniteApiOptions = anchor ? anchoredApiOptions : baseApiOptions;
  const pageApiOptions = anchor ? anchoredPageApiOptions : basePageApiOptions;
  const queryKeyWithInfinite = infiniteApiOptions.queryKey;
  const queryClient = useQueryClient();

  const sortBys = useQueryParamsSortBys();

  const getPreviousPageParam = useCallback(
    (
      data: ApiResponse<EventsLogsResult>,
      pages: Array<ApiResponse<EventsLogsResult>>,
      pageParam: LogPageParam,
      pageParams: LogPageParam[]
    ) => {
      const previousPageParam = getLogPageParam(
        'previous',
        sortBys.slice(),
        autoRefresh,
        highFidelity
      )(data, pages, pageParam);
      return withScanProgress(previousPageParam, pages, pageParams);
    },
    [sortBys, autoRefresh, highFidelity]
  );
  const getNextPageParam = useCallback(
    (
      data: ApiResponse<EventsLogsResult>,
      pages: Array<ApiResponse<EventsLogsResult>>,
      pageParam: LogPageParam,
      pageParams: LogPageParam[]
    ) => {
      const nextPageParam = getLogPageParam(
        'next',
        sortBys.slice(),
        autoRefresh,
        highFidelity
      )(data, pages, pageParam);
      return withScanProgress(nextPageParam, pages, pageParams);
    },
    [sortBys, autoRefresh, highFidelity]
  );

  const initialPageParam = useMemo(
    () => getInitialLogPageParam(autoRefresh, sortBys, anchor),
    [anchor, autoRefresh, sortBys]
  );

  const maxPages = useMaxPages(queryKeyWithInfinite);

  const queryResult = useInfiniteQuery({
    // Without this, react-query types `data.pageParams` as `unknown[]`.
    select: infiniteData => infiniteData,
    queryKey: queryKeyWithInfinite,
    queryFn: async ({pageParam, queryKey, client, signal, meta}) => {
      const {options: baseOptions} = parseQueryKey(queryKey);

      // Fetch each page with a non-infinite key — we drive pagination via
      // the query body, not via Link cursors, so we don't need apiFetchInfinite.
      const fetchContext = {client, signal, meta};

      async function fetchPage(param: LogPageParam) {
        let response = await apiFetch<EventsLogsResult>({
          ...fetchContext,
          queryKey: pageApiOptions(getParamBasedQuery(baseOptions.query, param)).queryKey,
        });

        if (
          !response.json?.data?.length && // no matches found
          response.json?.meta?.dataScanned === 'partial' && // partial scan performed
          !baseOptions.data?.highFidelity && // not high fidelity mode
          baseOptions.query?.sampling !== SAMPLING_MODE.LOW_PRIORITY
        ) {
          const retryQuery = {
            ...baseOptions.query,
            sampling: SAMPLING_MODE.HIGH_ACCURACY,
          };
          response = await apiFetch<EventsLogsResult>({
            ...fetchContext,
            queryKey: pageApiOptions(getParamBasedQuery(retryQuery, param)).queryKey,
          });
        }

        if (param?.querySortDirection && Array.isArray(response.json?.data)) {
          // We reverse the data if the query sort direction has been changed from the table sort direction.
          return {
            ...response,
            json: {...response.json, data: response.json.data.toReversed()},
          };
        }
        return response;
      }

      if (!isAnchoredPageParam(pageParam)) {
        return fetchPage(pageParam);
      }

      const [before, after] = await Promise.all([
        fetchPage({
          ...pageParam,
          querySortDirection: {
            field: OurLogKnownFieldKey.TIMESTAMP,
            kind: pageParam.sortByDirection === 'desc' ? 'asc' : 'desc',
          },
        }),
        fetchPage(pageParam),
      ]);

      return {
        ...after,
        json: {...after.json, data: [...before.json.data, ...after.json.data]},
      };
    },
    getPreviousPageParam,
    getNextPageParam,
    initialPageParam,
    enabled: !disabled && querySpeedReady,
    staleTime:
      staleTimeOverride ??
      (autoRefresh ? Infinity : getStaleTimeForEventView(other.eventView)),
    maxPages,
    refetchIntervalInBackground: true, // Don't refetch when tab is not visible
  });

  const {
    data,
    error,
    fetchNextPage,
    fetchPreviousPage,
    hasNextPage,
    hasPreviousPage,
    isError,
    isFetching,
    isFetchingNextPage,
    isFetchingPreviousPage,
    refetch,
  } = queryResult;

  useEffect(() => {
    if (!data) {
      return;
    }

    // Every fetch can add an empty page, so this runs each time `data` changes. Left in the cache, empty
    // pages count towards `maxPages` and push out the pages that do have logs. Auto refresh adds one to the
    // start each time there are no new logs.
    //
    // The first and last page always stay, because their link headers are still needed. The last one says if
    // there are more logs to load, and the first one is how auto refresh tells that too many are coming in.
    //
    // Skip the set when nothing is pruned: any set marks the query successful and clears a failed page's error.
    queryClient.setQueryData(queryKeyWithInfinite, oldData => {
      if (!oldData) {
        return;
      }

      const keepPages = oldData.pages.map(
        (page, index) =>
          index === 0 ||
          index === oldData.pages.length - 1 ||
          (page.json?.data?.length ?? 0) > 0
      );

      if (keepPages.every(Boolean)) {
        return;
      }

      return {
        pages: oldData.pages.filter((_, index) => keepPages[index]),
        pageParams: oldData.pageParams.filter((_, index) => keepPages[index]),
      };
    });
  }, [data, queryClient, queryKeyWithInfinite]);

  useEffect(() => {
    if (highFidelity) {
      return;
    }

    // Remove empty pages from the query data. In the case of auto refresh it's possible that the most recent page in time is empty.
    // Skip the set when nothing is pruned: any set marks the query successful and clears a failed page's error.
    queryClient.setQueryData(queryKeyWithInfinite, oldData => {
      if (!oldData) {
        return;
      }

      const pageIndexWithMostRecentTimestamp =
        getTimeBasedSortBy(sortBys)?.kind === 'asc' ? 0 : oldData.pages.length - 1;

      if (
        (oldData.pages?.[pageIndexWithMostRecentTimestamp]?.json?.data?.length ?? 0) > 0
      ) {
        return;
      }

      return {
        pages: oldData.pages.filter(
          (_, index) => index !== pageIndexWithMostRecentTimestamp
        ),
        pageParams: oldData.pageParams.filter(
          (_, index) => index !== pageIndexWithMostRecentTimestamp
        ),
      };
    });
  }, [highFidelity, queryClient, queryKeyWithInfinite, sortBys]);

  const {virtualStreamedTimestamp} = useVirtualStreaming({data, highFidelity});

  const bytesScanned = data ? getTotalBytesScanned(data.pages, data.pageParams) : 0;

  const streaming = Boolean(virtualStreamedTimestamp);
  const {rowsAt, routingHintsByRow} = useMemo(
    () => prepareLogRows(data?.pages ?? [], streaming),
    [data, streaming]
  );
  const _data = useMemo(
    () => rowsAt(virtualStreamedTimestamp),
    [rowsAt, virtualStreamedTimestamp]
  );

  const _meta = useMemo<EventsMetaType>(() => {
    return (
      data?.pages.reduce(
        (acc, page) => {
          return {
            ...page.json.meta,
            fields: {...acc.fields, ...page.json.meta?.fields},
            units: {...acc.units, ...page.json.meta?.units},
          };
        },
        {fields: {}, units: {}}
      ) ?? {fields: {}, units: {}}
    );
  }, [data]);

  const _fetchPreviousPage = useCallback(() => {
    if (autoRefresh || hasPreviousPage) {
      return !isFetchingPreviousPage && !isError && fetchPreviousPage();
    }
    return Promise.resolve();
  }, [hasPreviousPage, fetchPreviousPage, isFetchingPreviousPage, isError, autoRefresh]);

  const nextPageLink = parseLinkHeader(
    data?.pages?.[data.pages.length - 1]?.headers.Link ?? null
  )?.next;
  const nextPageHasData = nextPageLink?.results ?? false;
  const nextPageCursor = nextPageLink?.cursor;

  const canFetchNextPage = hasNextPage && nextPageHasData;

  const _fetchNextPage = useCallback(
    () =>
      canFetchNextPage ? !isFetching && !isError && fetchNextPage() : Promise.resolve(),
    [canFetchNextPage, fetchNextPage, isFetching, isError]
  );

  const dataScannedList = data?.pages?.map(page => page.json.meta?.dataScanned);
  const dataScanned = defined(dataScannedList)
    ? dataScannedList.includes('partial')
      ? ('partial' as const)
      : ('full' as const)
    : undefined;
  const lastPageLength = data?.pages?.[data.pages.length - 1]?.json?.data?.length ?? 0;
  const limit = autoRefresh ? QUERY_PAGE_LIMIT_WITH_AUTO_REFRESH : QUERY_PAGE_LIMIT;

  const canAutoFetchNextPage =
    !!highFidelity && canFetchNextPage && (lastPageLength === 0 || _data.length < limit);

  const {shouldAutoFetchNextPage, resumeAutoFetch} = useAutoFetchWindow({
    queryKey: queryKeyWithInfinite,
    canAutoFetchNextPage,
    isError,
    isFetching,
    nextPageCursor,
    fetchNextPage: _fetchNextPage,
  });

  return {
    error,
    isError,
    isFetching,
    isPending:
      // query is still pending
      queryResult.isPending ||
      // started auto fetching the next page
      (_data.length === 0 && (isFetchingNextPage || shouldAutoFetchNextPage)),
    data: _data,
    routingHintsByRow,
    meta: _meta,
    isRefetching: queryResult.isRefetching,
    isEmpty:
      !queryResult.isPending &&
      !queryResult.isRefetching &&
      !isFetchingNextPage &&
      !isError &&
      _data.length === 0 &&
      !shouldAutoFetchNextPage,
    fetchNextPage: _fetchNextPage,
    fetchPreviousPage: _fetchPreviousPage,
    refetch,
    hasNextPage,
    canFetchNextPage,
    queryKey: queryKeyWithInfinite,
    hasPreviousPage,
    isFetchingNextPage: _data.length > 0 && isFetchingNextPage,
    isFetchingPreviousPage,
    lastPageLength,
    canResumeAutoFetch: canAutoFetchNextPage,
    resumeAutoFetch,
    dataScanned,
    bytesScanned,
    anchor,
    anchorToLog,
    clearAnchor,
  };
}

export type UseInfiniteLogsQueryResult = ReturnType<typeof useInfiniteLogsQuery>;
