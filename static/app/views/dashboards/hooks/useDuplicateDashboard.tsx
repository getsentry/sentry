import {useCallback} from 'react';
import {useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {createDashboard, fetchDashboard} from 'sentry/actionCreators/dashboards';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {mergeGlobalFilters} from 'sentry/views/dashboards/globalFilter/utils';
import type {DashboardDetails, DashboardListItem} from 'sentry/views/dashboards/types';
import {cloneDashboard} from 'sentry/views/dashboards/utils';
import {enforceLayoutMinHeight} from 'sentry/views/dashboards/utils/enforceLayoutMinHeight';
import {
  getPrebuiltDashboardConfig,
  type PrebuiltDashboardId,
} from 'sentry/views/dashboards/utils/prebuiltConfigs';
import {resolveLinkedDashboardIds} from 'sentry/views/dashboards/utils/usePopulateLinkedDashboards';

interface UseDuplicateDashboardProps {
  onSuccess?: (copiedDashboard: DashboardDetails) => void;
}

export function useDuplicateDashboard({onSuccess}: UseDuplicateDashboardProps) {
  const api = useApi();
  const queryClient = useQueryClient();
  const organization = useOrganization();

  const duplicateDashboard = useCallback(
    async (
      dashboard: Pick<DashboardListItem, 'id' | 'prebuiltId'>,
      viewType: 'details' | 'table'
    ) => {
      try {
        let dashboardDetail: DashboardDetails;
        if (dashboard.prebuiltId) {
          // Widgets come from static config. If the dashboard has been saved
          // (has a real ID), also fetch the saved instance to copy its filters.
          const hasSavedInstance = dashboard.id && dashboard.id !== '-1';
          const [resolved, saved] = await Promise.all([
            resolveLinkedDashboardIds({
              queryClient,
              orgSlug: organization.slug,
              dashboard: toPrebuiltDashboardDetails(dashboard.prebuiltId, organization),
            }),
            hasSavedInstance
              ? fetchDashboard(api, organization.slug, dashboard.id)
              : Promise.resolve(undefined),
          ]);
          dashboardDetail = resolved;
          dashboardDetail.widgets = enforceLayoutMinHeight(dashboardDetail.widgets);
          if (saved) {
            copySavedFilters(dashboardDetail, saved);
          }
        } else {
          dashboardDetail = await fetchDashboard(api, organization.slug, dashboard.id);
          dashboardDetail.widgets = enforceLayoutMinHeight(dashboardDetail.widgets);
        }

        const newDashboard = cloneDashboard(dashboardDetail);
        newDashboard.title = `${newDashboard.title} copy`;
        newDashboard.widgets.map(widget => (widget.id = undefined));
        const copiedDashboard = await createDashboard(
          api,
          organization.slug,
          newDashboard
        );
        trackAnalytics('dashboards_manage.duplicate', {
          organization,
          dashboard_id: parseInt(dashboard.id, 10),
          view_type: viewType,
        });
        onSuccess?.(copiedDashboard);
        toast.success(t('Dashboard duplicated'));
      } catch (e) {
        toast.error(t('Error duplicating Dashboard'));
      }
    },
    [api, queryClient, organization, onSuccess]
  );

  return duplicateDashboard;
}

/**
 * Copies saved filter state from a persisted dashboard onto a target.
 * This includes both the DashboardFilters object (globalFilter, release) and
 * the page-level filters (projects, environment, date range) which are stored
 * as top-level fields.
 *
 * The target's globalFilter chips (from the prebuilt config) are merged with
 * the saved globalFilter values so that prebuilt-only filters aren't dropped.
 * This mirrors how `OrgDashboards` merges these filters for display.
 */
function copySavedFilters(target: DashboardDetails, source: DashboardDetails): void {
  const sourceFilters = source.filters ?? {};
  const mergedGlobalFilter = mergeGlobalFilters(
    target.filters?.globalFilter ?? [],
    sourceFilters.globalFilter ?? []
  );
  target.filters = {...sourceFilters, globalFilter: mergedGlobalFilter};
  target.projects = source.projects;
  target.environment = source.environment;
  target.period = source.period;
  target.start = source.start;
  target.end = source.end;
  target.utc = source.utc;
  target.queryPriority = source.queryPriority;
}

/**
 * Prebuilt dashboard configs don't have an `id` since they aren't persisted.
 * `cloneDashboard` and `createDashboard` require `DashboardDetails` (which includes `id`),
 * so we attach a placeholder. Neither function actually uses the `id` value, so
 * we should update those types.
 */
function toPrebuiltDashboardDetails(
  prebuiltId: PrebuiltDashboardId,
  organization: Organization
): DashboardDetails {
  return {id: '-1', ...getPrebuiltDashboardConfig(prebuiltId, organization)};
}
