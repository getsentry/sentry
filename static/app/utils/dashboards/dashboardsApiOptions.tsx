import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import type {QueryValue} from 'sentry/utils/queryString';
import type {DashboardDetails, DashboardListItem} from 'sentry/views/dashboards/types';

const STARRED_DASHBOARDS_PER_PAGE = 20;

export function starredDashboardsApiOptions(organization: Organization) {
  return apiOptions.asInfinite<DashboardListItem[]>()(
    '/organizations/$organizationIdOrSlug/dashboards/starred/',
    {
      path: {organizationIdOrSlug: organization.slug},
      query: {per_page: STARRED_DASHBOARDS_PER_PAGE},
      staleTime: Infinity,
    }
  );
}

export function dashboardsApiOptions(
  organization: Organization,
  options?: {
    query?: {
      cursor?: QueryValue;
      filter?: string;
      per_page?: number;
      pin?: string;
      query?: QueryValue;
      sort?: string;
    };
  }
) {
  const {query} = options ?? {};
  return apiOptions.as<DashboardListItem[]>()(
    '/organizations/$organizationIdOrSlug/dashboards/',
    {
      path: {organizationIdOrSlug: organization.slug},
      staleTime: 0,
      ...(query ? {query} : {}),
    }
  );
}

export function dashboardDetailsApiOptions(
  organization: Organization,
  dashboardId: string
) {
  return apiOptions.as<DashboardDetails>()(
    '/organizations/$organizationIdOrSlug/dashboards/$dashboardId/',
    {path: {organizationIdOrSlug: organization.slug, dashboardId}, staleTime: 30_000}
  );
}
