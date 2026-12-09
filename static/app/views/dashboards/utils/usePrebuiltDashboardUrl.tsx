import {useQuery} from '@tanstack/react-query';

import {pageFiltersToQueryParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {DashboardFilters, GlobalFilter} from 'sentry/views/dashboards/types';

import {dashboardsByPrebuiltIdOptions} from './dashboardsByPrebuiltIdOptions';
import type {PrebuiltDashboardId} from './prebuiltDashboardId';

interface PrebuiltDashboardUrlOptions {
  /**
   * Dashboard-specific filters (release, global filters) to apply
   * when navigating to a prebuilt dashboard URL.
   * Only applied to dashboard URLs, not module URL fallbacks.
   */
  filters?: DashboardFilters;
}

function applyDashboardFilters(
  queryParams: Record<string, unknown>,
  filters?: DashboardFilters
) {
  if (filters?.release?.length) {
    queryParams.release = filters.release;
  }
  if (filters?.globalFilter?.length) {
    queryParams.globalFilter = filters.globalFilter.map(filter =>
      JSON.stringify({...filter, isTemporary: true} satisfies GlobalFilter)
    );
  }
}

export function usePrebuiltDashboardUrl(
  prebuiltId: PrebuiltDashboardId,
  options: PrebuiltDashboardUrlOptions = {}
): string | undefined {
  const {filters} = options;
  const organization = useOrganization({allowNull: true});
  const {selection} = usePageFilters();
  // Only the dashboard's real id is needed for the link, so this skips the
  // prebuilt configs and asks the API for the one dashboard.
  const {data} = useQuery({
    ...dashboardsByPrebuiltIdOptions(organization?.slug ?? '', [prebuiltId]),
    enabled: Boolean(organization),
    retry: false,
  });
  const dashboardId = data?.find(d => d.prebuiltId === prebuiltId)?.id;

  const queryParams = pageFiltersToQueryParams(selection);

  if (!organization) {
    return undefined;
  }

  if (!dashboardId) {
    return undefined;
  }

  const {slug} = organization;

  applyDashboardFilters(queryParams, filters);
  const query = Object.keys(queryParams).length ? `?${qs.stringify(queryParams)}` : '';
  return normalizeUrl(`/organizations/${slug}/dashboard/${dashboardId}/${query}`);
}
