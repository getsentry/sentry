import {defined} from 'sentry/utils/defined';
import {useLocation} from 'sentry/utils/useLocation';
import {
  DashboardFilterKeys,
  type DashboardFilters,
  type GlobalFilter,
} from 'sentry/views/dashboards/types';
import {getDashboardFiltersFromURL} from 'sentry/views/dashboards/utils';
import type {PrebuiltDashboardId} from 'sentry/views/dashboards/utils/prebuiltConfigs';

import {
  bucketsKeepThresholds,
  getBucketsFromGlobalFilters,
  isNavigationTypeGlobalFilter,
  isSwitcherQuery,
  isWebVitalsPrebuiltDashboard,
  type NavigationTypeBucket,
} from './settings';

type NavigationTypeExperiment = {
  buckets: NavigationTypeBucket[];
  isEnabled: boolean;
  supportsThresholds: boolean;
};

/** `isEnabled` is false outside the web vitals dashboards. */
export function useNavigationTypeExperiment(
  prebuiltId?: PrebuiltDashboardId
): NavigationTypeExperiment {
  const location = useLocation();

  const isEnabled = defined(prebuiltId) && isWebVitalsPrebuiltDashboard(prebuiltId);

  const globalFilters =
    getDashboardFiltersFromURL(location.query)?.[DashboardFilterKeys.GLOBAL_FILTER] ?? [];
  const buckets = getBucketsFromGlobalFilters(globalFilters);

  return {isEnabled, buckets, supportsThresholds: bucketsKeepThresholds(buckets)};
}

// Only the switcher's own filter counts, so a hand-added chip filters data
// without touching thresholds.
export function navigationTypeSuppressesThresholds(
  dashboardFilters: DashboardFilters | undefined
): boolean {
  const switcherFilter = getSwitcherFilter(
    dashboardFilters?.[DashboardFilterKeys.GLOBAL_FILTER]
  );
  if (!switcherFilter) {
    return false;
  }

  return !bucketsKeepThresholds(getBucketsFromGlobalFilters([switcherFilter]));
}

// Nothing else writes a temporary navigation type filter, and only a narrowed
// selection is temporary, so this also answers "is a narrowed selection active".
export function getSwitcherFilter(
  globalFilters: GlobalFilter[] | undefined
): GlobalFilter | undefined {
  return globalFilters?.find(
    filter => isNavigationTypeGlobalFilter(filter) && filter.isTemporary
  );
}

// A dashboard duplicated from web vitals carries the filter in its default
// state, which is how the copy gets the switcher too.
export function showsNavigationTypeSwitcher(
  globalFilters: GlobalFilter[],
  isWebVitalsDashboard: boolean
): boolean {
  if (isWebVitalsDashboard) {
    return true;
  }

  const filter = globalFilters.find(isNavigationTypeGlobalFilter);
  return Boolean(filter && isSwitcherQuery(filter.value));
}

// The switcher replaces the chip. Without it the chip always shows, or it would
// be an active filter nobody can see.
export function hidesNavigationTypeChip(
  filter: GlobalFilter,
  isSwitcherShown: boolean
): boolean {
  return isSwitcherShown && isNavigationTypeGlobalFilter(filter);
}
