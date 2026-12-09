import {apiOptions} from 'sentry/utils/api/apiOptions';
import {DashboardFilter, type DashboardDetails} from 'sentry/views/dashboards/types';

import type {PrebuiltDashboardId} from './prebuiltDashboardId';

export function dashboardsByPrebuiltIdOptions(
  orgSlug: string,
  prebuiltIds: PrebuiltDashboardId[]
) {
  return apiOptions.as<DashboardDetails[]>()(
    '/organizations/$organizationIdOrSlug/dashboards/',
    {
      path: {organizationIdOrSlug: orgSlug},
      query: {prebuiltId: prebuiltIds.sort(), filter: DashboardFilter.SHOW_HIDDEN},
      staleTime: Infinity,
    }
  );
}
