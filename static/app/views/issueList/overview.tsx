import type {ReactNode} from 'react';
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {IconRefresh} from '@sentry/icons/refresh';
import * as Sentry from '@sentry/react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import type {Location} from 'history';
import Cookies from 'js-cookie';
import isEqual from 'lodash/isEqual';
import pickBy from 'lodash/pickBy';
import {useStore} from 'zustand';

import type {FeatureBadgeProps} from '@sentry/scraps/badge';
import {Grid, Stack} from '@sentry/scraps/layout';
import type {CursorHandler} from '@sentry/scraps/pagination';
import {toast} from '@sentry/scraps/toast';

import * as Layout from 'sentry/components/layouts/thirds';
import {DATE_TIME_KEYS} from 'sentry/components/pageFilters/constants';
import {extractSelectionParameters} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {QueryCount} from 'sentry/components/queryCount';
import {useAiQueryContext} from 'sentry/components/searchQueryBuilder/askSeerCombobox/aiQueryContext';
import {trackAiQueryOutcome} from 'sentry/components/searchQueryBuilder/askSeerCombobox/utils';
import {DEFAULT_STATS_PERIOD} from 'sentry/constants';
import {t, tct} from 'sentry/locale';
import {GroupStore} from 'sentry/stores/groupStore';
import {IssueListCacheStore} from 'sentry/stores/IssueListCacheStore';
import type {PageFilterDatetime} from 'sentry/types/core';
import type {BaseGroup, Group, PriorityLevel} from 'sentry/types/group';
import {GroupStatus} from 'sentry/types/group';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {CursorPoller} from 'sentry/utils/cursorPoller';
import {getUtcDateString} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {getCurrentSentryReactRootSpan} from 'sentry/utils/getCurrentSentryReactRootSpan';
import {useProjectMembersQueryOptions} from 'sentry/utils/members/projectMembers';
import {indexMembersByProject} from 'sentry/utils/members/shared';
import {parseApiError} from 'sentry/utils/parseApiError';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {makeIssuesINPObserver} from 'sentry/utils/performanceForSentry';
import {decodeScalar} from 'sentry/utils/queryString';
import type {RequestError} from 'sentry/utils/requestError/requestError';
import {useDisableRouteAnalytics} from 'sentry/utils/routeAnalytics/useDisableRouteAnalytics';
import {useRouteAnalyticsEventNames} from 'sentry/utils/routeAnalytics/useRouteAnalyticsEventNames';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useApi} from 'sentry/utils/useApi';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {usePrevious} from 'sentry/utils/usePrevious';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';
import {useSeerSelectionContext} from 'sentry/views/seerExplorer/contexts/seerSelection';
import {
  toLLMContextProjectFields,
  useSelectedProjectsForLLMContext,
} from 'sentry/views/seerExplorer/utils/selectedProjectsForLLMContext';

import {BULK_LIMIT} from './actions/constants';
import {useSelectedGroupSearchView} from './issueViews/useSelectedGroupSeachView';
import {parseIssuePrioritySearch} from './utils/parseIssuePrioritySearch';
import {IssueListFilters} from './filters';
import {IssueListCommandPaletteActions} from './issueListCommandPaletteActions';
import {IssueListTable} from './issueListTable';
import {IssuesDataConsentBanner} from './issuesDataConsentBanner';
import {IssueSelectionProvider, useIssueSelectionSummary} from './issueSelectionContext';
import {IssueViewsHeader} from './issueViewsHeader';
import type {IssueUpdateData} from './types';
import {
  DEFAULT_ISSUE_STREAM_SORT,
  DEFAULT_QUERY,
  getStoredIssueSort,
  setStoredIssueSort,
  IssueSortOptions,
  Query,
} from './utils';

const MAX_ITEMS = 25;
// the allowed period choices for graph in each issue row
const DYNAMIC_COUNTS_STATS_PERIODS = new Set(['14d', '24h', 'auto']);
// when no explicit period is chosen, follow the global time range selector
const DEFAULT_GRAPH_STATS_PERIOD = 'auto';
const MAX_ISSUES_COUNT = 100;

function IssueSeerSelectionContext({
  groups,
  total,
}: {
  groups: readonly BaseGroup[];
  total: number;
}) {
  const {selectedIdsSet, allInQuerySelected} = useIssueSelectionSummary();
  useSeerSelectionContext({
    itemType: 'issue',
    rows: groups,
    selectedIds: selectedIdsSet,
    allSelected: allInQuerySelected,
    toSummary: issueToSeerSummary,
    total,
  });
  return null;
}

function issueToSeerSummary(group: BaseGroup) {
  return {
    shortId: group.shortId,
    title: group.title,
    issueType: group.issueType,
    project: group.project.slug,
  };
}

interface Props {
  headerActions?: ReactNode;
  initialQuery?: string;
  shouldFetchOnMount?: boolean;
  title?: string;
  titleBadge?: FeatureBadgeProps['type'];
  titleDescription?: ReactNode;
}

interface EndpointParams extends Partial<PageFilterDatetime> {
  environment: string[];
  project: number[];
  cursor?: string;
  groupStatsPeriod?: string | null;
  page?: number | string;
  query?: string;
  sort?: string;
  statsPeriod?: string | null;
}

type StatEndpointParams = Omit<EndpointParams, 'cursor' | 'page'> & {
  groups: string[];
  expand?: string | string[];
};

function useIssuesINPObserver() {
  const _performanceObserver = useRef<PerformanceObserver | undefined>(undefined);

  useEffect(() => {
    _performanceObserver.current = makeIssuesINPObserver();

    return () => {
      if (_performanceObserver.current) {
        _performanceObserver.current.disconnect();
      }
    };
  }, []);
}

const parsePageQueryParam = (location: Location, defaultPage = 0) => {
  const pageInt = parseInt(decodeScalar(location.query.page, ''), 10);

  if (isNaN(pageInt)) {
    return defaultPage;
  }

  return pageInt;
};

function IssueListOverviewInner(props: Props) {
  const {
    initialQuery = DEFAULT_QUERY,
    shouldFetchOnMount = true,
    title = t('Issues'),
    titleBadge,
    titleDescription,
    headerActions,
  } = props;
  const location = useLocation();
  const organization = useOrganization();
  const navigate = useNavigate();
  const {selection} = usePageFilters();
  const api = useApi();
  const queryClient = useQueryClient();
  const urlParams = useParams<{viewId?: string}>();
  const {data: groupSearchView} = useSelectedGroupSearchView();
  const realtimeActiveCookie = Cookies.get('realtimeActive');
  const [realtimeActive, setRealtimeActive] = useState(
    realtimeActiveCookie === undefined || urlParams.viewId
      ? false
      : realtimeActiveCookie === 'true'
  );
  const [groupIds, setGroupIds] = useState<string[]>([]);
  const [pageLinks, setPageLinks] = useState('');
  const [queryCount, setQueryCount] = useState(0);
  const [queryMaxCount, setQueryMaxCount] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [issuesLoading, setIssuesLoading] = useState(true);
  const [issuesSuccessfullyLoaded, setIssuesSuccessfullyLoaded] = useState(false);
  const [statsLoading, setStatsLoading] = useState(false);
  const organizationUsersProjectIds = useMemo(
    () => selection.projects.map(String),
    [selection.projects]
  );
  const {data: memberList} = useQuery({
    ...useProjectMembersQueryOptions(organizationUsersProjectIds),
    select: resp => indexMembersByProject(resp.json),
  });
  const undoRef = useRef(false);
  const pollerRef = useRef<CursorPoller | undefined>(undefined);
  const actionTakenRef = useRef(false);
  const {getRunIdForAnalytics} = useAiQueryContext();

  const groups = useStore(GroupStore);
  useEffect(() => {
    const storeGroupIds = groups.map(group => group.id).slice(0, MAX_ISSUES_COUNT);
    if (!isEqual(groupIds, storeGroupIds)) {
      // oxlint-disable-next-line react/set-state-in-effect
      setGroupIds(storeGroupIds);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, [groups]);

  useIssuesINPObserver();

  const onRealtimePoll = useCallback(
    (data: any, {queryCount: newQueryCount}: {queryCount: number}) => {
      // Note: We do not update state with cursors from polling,
      // `CursorPoller` updates itself with new cursors
      GroupStore.addToFront(data);
      setQueryCount(newQueryCount);
    },
    []
  );

  useEffect(() => {
    // Either cleanup or reuse the poller to prevent a resource leak.
    if (pollerRef.current) {
      pollerRef.current.setEndpoint(parseLinkHeader(pageLinks)?.previous?.href!);
      return;
    }

    pollerRef.current = new CursorPoller({
      linkPreviousHref: parseLinkHeader(pageLinks)?.previous?.href!,
      success: onRealtimePoll,
    });
  }, [onRealtimePoll, pageLinks]);

  const query = defined(location.query.query)
    ? (decodeScalar(location.query.query) ?? '')
    : initialQuery;
  const hasIssueInbox = organization.features.includes('issue-inbox');
  // The stored sort is the user's preferred sort for the unsaved feed.
  // Saved views persist their own sort, so they neither read nor write it.
  const defaultSort = urlParams.viewId
    ? (groupSearchView?.querySort ?? DEFAULT_ISSUE_STREAM_SORT)
    : (getStoredIssueSort(organization.slug) ?? IssueSortOptions.RECOMMENDED);
  const sort = decodeScalar(location.query.sort, defaultSort) as IssueSortOptions;

  const getGroupStatsPeriod = useCallback((): string => {
    const currentPeriod = decodeScalar(
      location.query?.groupStatsPeriod,
      DEFAULT_GRAPH_STATS_PERIOD
    );

    return DYNAMIC_COUNTS_STATS_PERIODS.has(currentPeriod)
      ? currentPeriod
      : DEFAULT_GRAPH_STATS_PERIOD;
  }, [location]);

  const getEndpointParams = useCallback((): EndpointParams => {
    const params: EndpointParams = {
      project: selection.projects,
      environment: selection.environments,
      query,
      ...selection.datetime,
    };

    if (selection.datetime.period) {
      delete params.period;
      params.statsPeriod = selection.datetime.period;
    }
    if (params.end) {
      params.end = getUtcDateString(params.end);
    }
    if (params.start) {
      params.start = getUtcDateString(params.start);
    }

    if (sort !== IssueSortOptions.DATE) {
      params.sort = sort;
    }

    const groupStatsPeriod = getGroupStatsPeriod();
    // The backend treats a missing groupStatsPeriod as '24h', so 'auto'
    // (follow the global time range) has to be sent explicitly.
    if (groupStatsPeriod !== '24h') {
      params.groupStatsPeriod = groupStatsPeriod;
    }

    // only include defined values.
    return pickBy(params, v => defined(v)) as EndpointParams;
  }, [selection, query, sort, getGroupStatsPeriod]);

  const requestParams = useMemo(() => {
    const params: any = {...getEndpointParams(), limit: MAX_ITEMS, shortIdLookup: 1};

    const cursor = decodeScalar(location.query.cursor);
    if (cursor) {
      params.cursor = cursor;
    }

    // If no stats period values are set, use default
    if (!params.statsPeriod && !params.start) {
      params.statsPeriod = DEFAULT_STATS_PERIOD;
    }

    params.expand = ['owners', ...(hasIssueInbox ? ['derivedData'] : [])];
    params.collapse = ['stats', 'unhandled'];

    return params;
  }, [getEndpointParams, location.query, hasIssueInbox]);

  const loadFromCache = useCallback((): boolean => {
    const cache = IssueListCacheStore.getFromCache(requestParams);

    if (!cache) {
      return false;
    }

    setIssuesLoading(false);
    setIssuesSuccessfullyLoaded(true);
    setQueryCount(cache.queryCount);
    setQueryMaxCount(cache.queryMaxCount);
    setPageLinks(cache.pageLinks);

    GroupStore.add(cache.groups);

    return true;
  }, [requestParams]);

  const resumePolling = useCallback(() => {
    if (!pageLinks) {
      return;
    }

    // Only resume polling if we're on the first page of results
    const links = parseLinkHeader(pageLinks);
    const previousHref = links?.previous?.href;
    if (links && !links.previous?.results && realtimeActive && previousHref) {
      pollerRef.current?.setEndpoint(previousHref);
      pollerRef.current?.enable();
    }
  }, [pageLinks, realtimeActive]);

  const fetchStats = useCallback(
    async (newGroupIds: string[]) => {
      // If we have no groups to fetch, just skip stats
      if (!newGroupIds.length) {
        setStatsLoading(false);
        return;
      }

      setStatsLoading(true);

      const statsRequestParams: StatEndpointParams = {
        ...getEndpointParams(),
        groups: newGroupIds,
      };
      // If no stats period values are set, use default
      if (!statsRequestParams.statsPeriod && !statsRequestParams.start) {
        statsRequestParams.statsPeriod = DEFAULT_STATS_PERIOD;
      }

      try {
        const data = await api.requestPromise(
          getApiUrl('/organizations/$organizationIdOrSlug/issues-stats/', {
            path: {organizationIdOrSlug: organization.slug},
          }),
          {method: 'GET', data: qs.stringify(statsRequestParams)}
        );

        if (data) {
          GroupStore.onPopulateStats(newGroupIds, data);
        }
      } catch (e) {
        setError(parseApiError(e as RequestError));
        // oxlint-disable-next-line react/todo
      } finally {
        setStatsLoading(false);
        // End navigation transaction to prevent additional page requests from impacting page metrics.
        // Other transactions include stacktrace preview request
        const currentSpan = Sentry.getActiveSpan();
        const rootSpan = currentSpan ? Sentry.getRootSpan(currentSpan) : undefined;
        if (
          rootSpan &&
          Sentry.spanToJSON(rootSpan).attributes['sentry.op'] === 'navigation'
        ) {
          rootSpan.end();
        }
      }
    },
    [getEndpointParams, api, organization.slug]
  );

  // Blank views are created with ?new=true, in order to show the empty state.
  // We want to clear this query param when data is fetched.
  const resetNewViewQueryParam = useCallback(() => {
    if (location.query.new) {
      navigate(
        {pathname: location.pathname, query: {...location.query, new: undefined}},
        {replace: true, preventScrollReset: true}
      );
    }
  }, [location.pathname, navigate, location.query]);

  const fetchData = useCallback(async () => {
    resetNewViewQueryParam();

    if (realtimeActive || (!actionTakenRef.current && !undoRef.current)) {
      GroupStore.loadInitialData([]);

      setIssuesLoading(true);
      setQueryCount(0);
      setError(null);
    }

    const span = getCurrentSentryReactRootSpan();
    span?.setAttribute('query.sort', sort);

    setError(null);

    api.clear();
    pollerRef.current?.disable();

    try {
      const [data, _, resp] = await api.requestPromise(
        getApiUrl('/organizations/$organizationIdOrSlug/issues/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        {method: 'GET', data: qs.stringify(requestParams), includeAllArgs: true}
      );

      if (!resp) {
        return;
      }

      // If this is a direct hit, we redirect to the intended result directly.
      if (resp.getResponseHeader('X-Sentry-Direct-Hit') === '1') {
        let redirect: string;
        if (data[0]?.matchingEventId) {
          const {id, matchingEventId} = data[0];
          redirect = `/organizations/${organization.slug}/issues/${id}/events/${matchingEventId}/`;
        } else {
          const {id} = data[0];
          redirect = `/organizations/${organization.slug}/issues/${id}/`;
        }

        navigate(
          {
            pathname: normalizeUrl(redirect),
            search: `?${qs.stringify({
              referrer: 'issue-list',
              // The issue list's date range may come from pinned filters, let
              // issue details fall back to its own default instead
              ...Object.fromEntries(
                Object.entries(extractSelectionParameters(location.query)).filter(
                  ([key]) => !DATE_TIME_KEYS.includes(key)
                )
              ),
            })}`,
          },
          {replace: true}
        );
        return;
      }

      if (undoRef.current) {
        GroupStore.loadInitialData(data);
      }
      GroupStore.add(data);

      if (data.length === 0) {
        trackAnalytics('issue_search.empty', {
          organization,
          search_type: 'issues',
          search_source: 'main_search',
          query,
        });
      }

      const hits = resp.getResponseHeader('X-Hits');
      const newQueryCount = hits !== undefined && hits ? parseInt(hits, 10) || 0 : 0;
      const maxHits = resp.getResponseHeader('X-Max-Hits');
      const newQueryMaxCount =
        maxHits !== undefined && maxHits ? parseInt(maxHits, 10) || 0 : 0;
      const newPageLinks = resp.getResponseHeader('Link');

      setError(null);
      setIssuesLoading(false);
      setIssuesSuccessfullyLoaded(true);
      setQueryCount(newQueryCount);
      setQueryMaxCount(newQueryMaxCount);
      setPageLinks(newPageLinks === null ? '' : newPageLinks);

      // AI query analytics
      const aiQueryRunId = getRunIdForAnalytics();
      if (aiQueryRunId !== null) {
        trackAiQueryOutcome({
          dataset: 'issues',
          mode: 'samples',
          resultCount: data.length, // Can also use newQueryCount for total hits
          organization,
          runId: aiQueryRunId,
        });
      }

      // Need to wait for stats request to finish before saving to cache
      await fetchStats(data.map((group: BaseGroup) => group.id));
      IssueListCacheStore.save(requestParams, {
        groups: GroupStore.getState() as Group[],
        queryCount: newQueryCount,
        queryMaxCount: newQueryMaxCount,
        pageLinks: newPageLinks ?? '',
      });
    } catch (err) {
      trackAnalytics('issue_search.failed', {
        organization,
        search_type: 'issues',
        search_source: 'main_search',
        error: parseApiError(err as RequestError),
      });

      setError(parseApiError(err as RequestError));
      setIssuesLoading(false);
      setIssuesSuccessfullyLoaded(false);

      // AI query analytics
      const aiQueryRunId = getRunIdForAnalytics();
      if (aiQueryRunId !== null) {
        trackAiQueryOutcome({
          dataset: 'issues',
          mode: 'samples',
          resultCount: 0,
          organization,
          runId: aiQueryRunId,
          error: parseApiError(err as RequestError),
        });
      }
      // oxlint-disable-next-line react/todo
    } finally {
      resumePolling();

      if (!realtimeActive) {
        actionTakenRef.current = false;
        undoRef.current = false;
      }
    }
  }, [
    resetNewViewQueryParam,
    realtimeActive,
    sort,
    api,
    organization,
    requestParams,
    fetchStats,
    navigate,
    location.query,
    query,
    resumePolling,
    getRunIdForAnalytics,
  ]);

  useDisableRouteAnalytics(issuesLoading);
  useRouteAnalyticsEventNames('issues.viewed', 'Issues: Viewed');
  useRouteAnalyticsParams({
    page: parsePageQueryParam(location),
    query,
    num_issues: groups.length,
    group_ids: groups.map(group => group.id),
    total_issues_count: queryCount,
    sort,
    realtime_active: realtimeActive,
    is_view: urlParams.viewId ? true : false,
  });

  // Update polling status
  useEffect(() => {
    if (realtimeActive) {
      resumePolling();
    } else {
      pollerRef.current?.disable();
    }
  }, [realtimeActive, resumePolling]);

  // Fetch data on mount if necessary
  useEffect(() => {
    if (!shouldFetchOnMount) {
      // oxlint-disable-next-line react/set-state-in-effect
      setIssuesLoading(false);
      return;
    }

    const loadedFromCache = loadFromCache();
    if (!loadedFromCache) {
      // It's possible the projects query parameter is not yet ready and this
      // request will be repeated in componentDidUpdate
      fetchData();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, []);

  const previousSelection = usePrevious(selection);
  const previousIssuesLoading = usePrevious(issuesLoading);

  const previousRequestParams = usePrevious(requestParams);

  // Keep data up to date
  useEffect(() => {
    // If any important url parameter changed or saved search changed
    // reload data.
    if (!isEqual(previousRequestParams, requestParams)) {
      // oxlint-disable-next-line react/set-state-in-effect
      fetchData();
    }
  }, [
    fetchData,
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
    selection,
    previousSelection,
    organization.features,
    issuesLoading,
    loadFromCache,
    previousIssuesLoading,
    previousRequestParams,
    requestParams,
  ]);

  // Cleanup
  useEffect(() => {
    return () => {
      pollerRef.current?.disable();
      GroupStore.reset();
    };
  }, []);

  const allResultsVisible = useCallback(() => {
    if (!pageLinks) {
      return false;
    }

    const links = parseLinkHeader(pageLinks);
    return links && !links.previous?.results && !links.next?.results;
  }, [pageLinks]);

  const getPageCounts = useCallback(() => {
    const links = parseLinkHeader(pageLinks);
    const queryPageInt = parsePageQueryParam(location);
    // Cursor must be present for the page number to be used
    const page = location.query.cursor ? queryPageInt : 0;

    let numPreviousIssues = Math.min(page * MAX_ITEMS, queryCount);

    // Because the query param `page` is not tied to the request, we need to
    // validate that it's correct at the first and last page
    if (!links?.next?.results || allResultsVisible()) {
      // On last available page
      numPreviousIssues = Math.max(queryCount - groupIds.length, 0);
    } else if (!links?.previous?.results) {
      // On first available page
      numPreviousIssues = 0;
    }

    return {numPreviousIssues, numIssuesOnPage: groupIds.length};
  }, [pageLinks, location, queryCount, allResultsVisible, groupIds.length]);

  const onRealtimeChange = useCallback(
    (realtime: boolean) => {
      Cookies.set('realtimeActive', realtime.toString());
      setRealtimeActive(realtime);
      trackAnalytics('issues_stream.realtime_clicked', {organization, enabled: realtime});
    },
    [organization]
  );

  const transitionTo = (newParams: Partial<EndpointParams> = {}) => {
    const {page: _page, cursor: _cursor, ...locationQuery} = location.query;
    const queryData = {
      ...locationQuery,
      referrer: 'issue-list',
      ...getEndpointParams(),
      ...newParams,
    };
    navigate({pathname: location.pathname, query: queryData});
  };

  const onSearch = (newQuery: string) => {
    if (newQuery === query) {
      // if query is the same, just re-fetch data
      fetchData();
    } else {
      transitionTo({query: newQuery});
    }
  };

  const onSortChange = (newSort: string) => {
    trackAnalytics('issues_stream.sort_changed', {organization, sort: newSort});
    if (!urlParams.viewId) {
      setStoredIssueSort(organization.slug, newSort as IssueSortOptions);
    }
    transitionTo({sort: newSort});
  };

  const onCursorChange: CursorHandler = (nextCursor, delta) => {
    const queryPageInt = parsePageQueryParam(location, NaN);
    let nextPage: number | undefined = isNaN(queryPageInt) ? delta : queryPageInt + delta;

    let cursor = nextCursor;

    // unset cursor and page when we navigate back to the first page
    // also reset cursor if somehow the previous button is enabled on
    // first page and user attempts to go backwards
    if (nextPage <= 0) {
      cursor = undefined;
      nextPage = undefined;
    }

    transitionTo({cursor, page: nextPage});
  };

  const onSelectStatsPeriod = (period: string) => {
    if (period !== getGroupStatsPeriod()) {
      const cursor = decodeScalar(location.query.cursor);
      const queryPageInt = parsePageQueryParam(location);
      const page = cursor ? queryPageInt : 0;
      transitionTo({cursor, page, groupStatsPeriod: period});
    }
  };

  const invalidateIssueCounts = () => {
    queryClient.invalidateQueries(
      apiOptions.queryFilter('/organizations/$organizationIdOrSlug/issues-count/', {
        path: {organizationIdOrSlug: organization.slug},
      })
    );
  };

  const undoAction = async ({
    data,
    groupItems,
  }: {
    data: IssueUpdateData;
    groupItems: BaseGroup[];
  }) => {
    const projectIds = selection?.projects?.map(p => p.toString());
    const endpoint = `/organizations/${organization.slug}/issues/`;

    api.clear();

    try {
      const response = await api.requestPromise(endpoint, {
        method: 'PUT',
        data,
        query: {project: projectIds, id: groupItems.map(group => group.id)},
      });

      invalidateIssueCounts();

      if (response) {
        // If on the Ignore tab, adding back to the GroupStore will make the issue show up
        // on this page for a second and then be removed (will show up on All Unresolved). This is to
        // stop this from happening and avoid confusion.
        if (!query.includes('is:ignored')) {
          GroupStore.add(groupItems);
        }
        actionTakenRef.current = true;
      }
    } catch (err) {
      setError(parseApiError(err as RequestError));
      setIssuesLoading(false);
      // oxlint-disable-next-line react/todo
    } finally {
      fetchData();
    }
  };

  const onIssueAction = ({
    itemIds,
    actionType,
    shouldRemove,
    skipRefetch,
    undo,
  }: {
    actionType: 'Resolved' | 'Ignored' | 'Archived' | 'Reprioritized';
    itemIds: string[];
    shouldRemove: boolean;
    skipRefetch?: boolean;
    undo?: () => void;
  }) => {
    if (itemIds.length > 1) {
      toast.success(`${actionType} ${itemIds.length} ${t('Issues')}`, {
        duration: 4000,
        ...(undo && {
          action: {label: t('Undo'), icon: <IconRefresh size="xs" />, onClick: undo},
        }),
      });
    } else {
      const shortId = itemIds.map(item => GroupStore.get(item)?.shortId).toString();
      toast.success(`${actionType} ${shortId}`, {
        duration: 4000,
        ...(undo && {
          action: {label: t('Undo'), icon: <IconRefresh size="xs" />, onClick: undo},
        }),
      });
    }

    if (!shouldRemove) {
      return;
    }

    const links = parseLinkHeader(pageLinks);

    GroupStore.remove(itemIds);

    const newQueryCount = queryCount - itemIds.length;
    actionTakenRef.current = true;
    setQueryCount(newQueryCount);

    if (skipRefetch) {
      return;
    }

    if (GroupStore.getAllItemIds().length === 0) {
      // If we run out of issues on the last page, navigate back a page to
      // avoid showing an empty state - if not on the last page, just show a spinner
      const shouldGoBackAPage = links?.previous?.results && !links?.next?.results;
      transitionTo({cursor: shouldGoBackAPage ? links.previous!.cursor : undefined});
      fetchData();
    } else {
      fetchData();
    }
  };

  const onActionTaken = (itemIds: string[], data: IssueUpdateData) => {
    invalidateIssueCounts();
    const groupItems = itemIds.map(id => GroupStore.get(id)).filter(defined);

    if ('status' in data) {
      if (data.status === 'resolved') {
        onIssueAction({
          itemIds,
          actionType: 'Resolved',
          shouldRemove: query.includes('is:unresolved') || query.includes('is:ignored'),
          skipRefetch: realtimeActive,
          undo: realtimeActive
            ? undefined
            : () =>
                undoAction({
                  data: {status: GroupStatus.UNRESOLVED, statusDetails: {}},
                  groupItems,
                }),
        });
        return;
      }

      if (data.status === 'ignored') {
        onIssueAction({
          itemIds,
          actionType: 'Archived',
          shouldRemove: query.includes('is:unresolved'),
          skipRefetch: realtimeActive,
          undo: realtimeActive
            ? undefined
            : () =>
                undoAction({
                  data: {status: GroupStatus.UNRESOLVED, statusDetails: {}},
                  groupItems,
                }),
        });
        return;
      }
    }

    if ('priority' in data && typeof data.priority === 'string') {
      const priorityValues = parseIssuePrioritySearch(query);
      const priority = data.priority.toLowerCase() as PriorityLevel;

      onIssueAction({
        itemIds,
        actionType: 'Reprioritized',
        shouldRemove: !priorityValues.has(priority),
        skipRefetch: realtimeActive,
      });
      return;
    }
  };

  const onDelete = () => {
    actionTakenRef.current = true;
    fetchData();
  };

  const paginationAnalyticsEvent = (direction: string) => {
    trackAnalytics('issues_stream.paginate', {organization, direction});
  };

  const modifiedQueryCount = Math.max(queryCount, 0);

  const displayReprocessingActions = query === Query.REPROCESSING;

  const {numPreviousIssues, numIssuesOnPage} = getPageCounts();

  // Derive from query (URL state) not initialQuery (prop) so the hint
  // stays accurate if the user edits the search bar.
  const isTaxonomyView = query.includes('issue.category:');
  const selectedProjects = useSelectedProjectsForLLMContext();
  // Visible rows may span a subset of the page-filter selection; keep those
  // separate from the hard selected project filter the agent should scope to.
  const displayedProjectSlugs = [...new Set(groups.map(g => g.project.slug))];
  // Right after a filter change, `groups` may still hold the previous filters' issues.
  const currentIssuesLoading =
    issuesLoading || !isEqual(requestParams, previousRequestParams);

  useLLMContext({
    contextHint:
      (isTaxonomyView
        ? 'Sentry issue feed — filtered taxonomy view. The query below contains the active category filter. '
        : 'Sentry issue list page. ') +
      'Shows a filterable, sortable list of grouped issues. ' +
      'viewName is the name of the saved issue view being displayed (if any). ' +
      'query is the current search filter (Sentry search syntax). ' +
      'displayedIssues is a pipe-delimited CSV with header row (shortId|title|issueType|level|priority|events|users|firstSeen) of the visible issues on the current page. ' +
      'issueCount is the total matching issues — there may be more than what is displayed. ' +
      (currentIssuesLoading
        ? 'The list is still loading, so its issues are unknown. '
        : '') +
      'projectSelectionInstruction describes the page-filter project scope (explicit pins vs My/All Projects). ' +
      'When projectIds/projectSlugs are empty, that is expected for My/All Projects — follow projectSelectionInstruction. ' +
      'displayedProjectSlugs are only the projects represented by currently visible rows. ' +
      'You can get issue details for aggregate stats, get event details for a specific error event, ' +
      'and search live telemetry for related spans/errors/logs/metrics.',
    viewName: groupSearchView?.name,
    query,
    sort,
    issueCount: currentIssuesLoading ? null : queryCount,
    ...toLLMContextProjectFields(selectedProjects),
    displayedProjectSlugs: currentIssuesLoading ? null : displayedProjectSlugs,
    environments: selection.environments,
    dateRange: selection.datetime,
    displayedIssues: currentIssuesLoading
      ? null
      : [
          'shortId|title|issueType|level|priority|events|users|firstSeen',
          ...groups
            .slice(0, MAX_ITEMS)
            .map(
              g =>
                `${g.shortId}|${g.title.replace(/[|\n]/g, ' ')}|${g.issueType}|${g.level}|${g.priority}|${'count' in g ? g.count : ''}|${'userCount' in g ? g.userCount : ''}|${g.firstSeen}`
            ),
        ].join('\n'),
  });

  return (
    <Sentry.Profiler name="IssueListOverview" updateProps={{...props}}>
      <IssueSelectionProvider visibleGroupIds={groupIds}>
        <IssueSeerSelectionContext
          groups={groups}
          // Bulk actions on all matching issues stop at the first BULK_LIMIT.
          total={Math.min(modifiedQueryCount, BULK_LIMIT)}
        />
        <Stack flex={1}>
          <IssueListCommandPaletteActions
            groupIds={groupIds}
            query={query}
            queryCount={modifiedQueryCount}
            selection={selection}
            sort={sort}
            onSortChange={onSortChange}
            onQueryChange={onSearch}
            onActionTaken={onActionTaken}
          />
          <IssueViewsHeader
            title={title}
            description={titleDescription}
            badge={titleBadge}
            realtimeActive={realtimeActive}
            onRealtimeChange={onRealtimeChange}
            headerActions={headerActions}
          />
          <Layout.Body>
            <Layout.Main width="full">
              <Grid>
                <IssuesDataConsentBanner source="issues" />
                <IssueListFilters
                  query={query}
                  sort={sort}
                  onSortChange={onSortChange}
                  onSearch={onSearch}
                />
                <IssueListTable
                  selection={selection}
                  sort={sort}
                  query={query}
                  queryCount={modifiedQueryCount}
                  onSelectStatsPeriod={onSelectStatsPeriod}
                  onActionTaken={onActionTaken}
                  onDelete={onDelete}
                  statsPeriod={getGroupStatsPeriod()}
                  groupIds={groupIds}
                  allResultsVisible={allResultsVisible()}
                  displayReprocessingActions={displayReprocessingActions}
                  memberList={memberList}
                  issuesLoading={issuesLoading}
                  statsLoading={statsLoading}
                  error={error}
                  refetchGroups={fetchData}
                  paginationCaption={
                    !issuesLoading && modifiedQueryCount > 0
                      ? tct('[start]-[end] of [total]', {
                          start: numPreviousIssues + 1,
                          end: numPreviousIssues + numIssuesOnPage,
                          total: (
                            <QueryCount
                              hideParens
                              hideIfEmpty={false}
                              count={modifiedQueryCount}
                              max={queryMaxCount || 100}
                            />
                          ),
                        })
                      : null
                  }
                  pageLinks={pageLinks}
                  onCursor={onCursorChange}
                  paginationAnalyticsEvent={paginationAnalyticsEvent}
                  issuesSuccessfullyLoaded={issuesSuccessfullyLoaded}
                  pageSize={MAX_ITEMS}
                />
              </Grid>
            </Layout.Main>
          </Layout.Body>
        </Stack>
      </IssueSelectionProvider>
    </Sentry.Profiler>
  );
}

export const IssueListOverview = registerLLMContext('issue-list', IssueListOverviewInner);
