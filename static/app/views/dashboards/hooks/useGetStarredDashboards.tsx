import {useInfiniteQuery, type InfiniteData} from '@tanstack/react-query';
import uniqBy from 'lodash/uniqBy';

import type {Organization} from 'sentry/types/organization';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {starredDashboardsApiOptions} from 'sentry/utils/dashboards/dashboardsApiOptions';
import {useHasProjectAccess} from 'sentry/utils/useHasProjectAccess';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {DashboardListItem} from 'sentry/views/dashboards/types';

type StarredDashboardPages = Pick<
  InfiniteData<ApiResponse<DashboardListItem[]>>,
  'pages'
>;

export function getStarredDashboardsQueryKey(organization: Organization) {
  return starredDashboardsApiOptions(organization).queryKey;
}

/**
 * Lists the starred dashboards of every loaded page. Pages are offset-based, so a
 * dashboard can repeat when the order changes between two page loads.
 */
export function selectStarredDashboards({pages}: StarredDashboardPages) {
  return uniqBy(
    pages.flatMap(page => page.json),
    'id'
  );
}

/**
 * Replaces the loaded starred dashboards in the cache. The first page holds all of
 * them until the next refetch splits them into pages again.
 */
export function replaceStarredDashboards<T extends StarredDashboardPages>(
  data: T,
  dashboards: DashboardListItem[]
): T {
  return {
    ...data,
    pages: data.pages.map((page, index) => ({
      ...page,
      json: index === 0 ? dashboards : [],
    })),
  };
}

export function useGetStarredDashboards() {
  const organization = useOrganization();
  const {hasProjectAccess, projectsLoaded} = useHasProjectAccess();

  return useInfiniteQuery({
    ...starredDashboardsApiOptions(organization),
    select: selectStarredDashboards,
    enabled: hasProjectAccess || !projectsLoaded,
  });
}
