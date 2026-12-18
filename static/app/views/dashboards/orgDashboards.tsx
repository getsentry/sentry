import {useEffect, useMemo, useRef, useState} from 'react';
import {useLocation, useParams} from 'react-router';
import {skipToken, useQuery, useQueryClient} from '@tanstack/react-query';
import isEqual from 'lodash/isEqual';
import {useQueryStates} from 'nuqs';

import {Stack} from '@sentry/scraps/layout';

import {NotFound} from 'sentry/components/errors/notFound';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {dashboardsApiOptions} from 'sentry/utils/dashboards/dashboardsApiOptions';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {pageFilterParsers} from 'sentry/utils/url/pageFilterParsers';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';

import {mergeGlobalFilters} from './globalFilter/utils';
import {useGetPrebuiltDashboard} from './utils/usePopulateLinkedDashboards';
import {assignTempId} from './layoutUtils';
import type {DashboardDetails, DashboardListItem} from './types';
import {getCurrentPageFilters, hasSavedPageFilters, isGlobalFilter} from './utils';

type OrgDashboardsChildrenProps = {
  dashboard: DashboardDetails | null;
  dashboards: DashboardListItem[];
  error: boolean;
  onDashboardUpdate: (updatedDashboard: DashboardDetails) => void;
};

interface OrgDashboardsProps {
  children: (props: OrgDashboardsChildrenProps) => React.ReactNode;
  /**
   * Initial dashboard state to use for optimistic updates.
   * This is used when navigating from widget builder to show the new widget immediately
   * since there are scenarios where the component fully remounts and loses its modified state.
   */
  initialDashboard?: DashboardDetails;
}

export function OrgDashboards({children, initialDashboard}: OrgDashboardsProps) {
  const {search} = useLocation();
  const organization = useOrganization();
  const [, setPageFilterParams] = useQueryStates(pageFilterParsers, {history: 'replace'});
  const {dashboardId} = useParams<'dashboardId'>();
  const dashboardRedirectRef = useRef<string | null>(null);
  const queryClient = useQueryClient();

  // The currently selected dashboard. Use initialDashboard for optimistic updates
  // when navigating from widget builder (passed via location.state).
  const [selectedDashboardState, setSelectedDashboardState] = useState(
    initialDashboard ?? null
  );

  const {
    data: dashboards,
    isPending: isDashboardsPending,
    isError: isDashboardsError,
    error: dashboardsError,
  } = useQuery({...dashboardsApiOptions(organization), retry: false});

  const {
    data: fetchedSelectedDashboard,
    isLoading: isSelectedDashboardLoading,
    isError: isSelectedDashboardError,
    error: selectedDashboardError,
  } = useQuery({
    ...apiOptions.as<DashboardDetails>()(
      '/organizations/$organizationIdOrSlug/dashboards/$dashboardId/',
      {
        path: dashboardId
          ? {organizationIdOrSlug: organization.slug, dashboardId}
          : skipToken,
        staleTime: 0,
      }
    ),
    retry: false,
  });

  let selectedDashboard = selectedDashboardState ?? fetchedSelectedDashboard;

  // Saved filters are not validated by the API, so drop malformed global
  // filters (e.g. missing `tag`) the same way URL filters are dropped.
  const savedGlobalFilterList = selectedDashboard?.filters?.globalFilter;
  if (selectedDashboard && savedGlobalFilterList?.some(f => !isGlobalFilter(f))) {
    selectedDashboard = {
      ...selectedDashboard,
      filters: {
        ...selectedDashboard.filters,
        globalFilter: savedGlobalFilterList.filter(isGlobalFilter),
      },
    };
  }

  const {dashboard: prebuiltDashboard, isLoading: isPrebuiltDashboardLoading} =
    useGetPrebuiltDashboard(selectedDashboard?.prebuiltId);

  // If the dashboard is a prebuilt dashboard, merge the prebuilt dashboard data into the selected dashboard.
  // Preserve user-saved state (filters and page filters) from the DB record so changes persist.
  if (selectedDashboard?.prebuiltId) {
    const prebuiltGlobalFilters = prebuiltDashboard?.filters?.globalFilter ?? [];
    const savedGlobalFilters = selectedDashboard.filters?.globalFilter ?? [];
    const globalFilter = mergeGlobalFilters(prebuiltGlobalFilters, savedGlobalFilters);

    selectedDashboard = {
      ...selectedDashboard,
      ...prebuiltDashboard,
      id: selectedDashboard.id,
      filters: {...selectedDashboard.filters, globalFilter},
      projects: selectedDashboard.projects,
      environment: selectedDashboard.environment,
      period: selectedDashboard.period,
      start: selectedDashboard.start,
      end: selectedDashboard.end,
      utc: selectedDashboard.utc,
      queryPriority: selectedDashboard.queryPriority,
    };
  }

  // Clear optimistic dashboard state when the URL changes
  useEffect(() => {
    if (dashboardId && !isEqual(dashboardId, selectedDashboard?.id)) {
      // oxlint-disable-next-line react/set-state-in-effect, react-you-might-not-need-an-effect/no-derived-state
      setSelectedDashboardState(null);
    }
  }, [dashboardId, selectedDashboard?.id]);

  useEffect(() => {
    if (!selectedDashboard) {
      // Still loading.
      return;
    }

    if (
      !hasSavedPageFilters(selectedDashboard) ||
      // Apply redirect once for each dashboard id
      dashboardRedirectRef.current === selectedDashboard.id ||
      hasSavedPageFilters(getCurrentPageFilters(qs.parse(search)))
    ) {
      // Mark the redirect check complete even though we didn't redirect (so
      // that switching to another dashboard reruns the check.)
      dashboardRedirectRef.current = selectedDashboard.id;
      return;
    }

    dashboardRedirectRef.current = selectedDashboard.id;
    setPageFilterParams({
      project: selectedDashboard.projects?.map(String) ?? null,
      environment: selectedDashboard.environment ?? null,
      statsPeriod: selectedDashboard.period ?? null,
      start: selectedDashboard.start ?? null,
      end: selectedDashboard.end ?? null,
      utc: selectedDashboard.utc?.toString() ?? null,
    });
  }, [search, setPageFilterParams, selectedDashboard]);

  useEffect(() => {
    if (!dashboardId) {
      return;
    }
    // Clean up the query cache when the dashboard unmounts to prevent
    // a flicker from stale data on refetch
    return () => {
      queryClient.removeQueries(
        apiOptions.queryFilter(
          '/organizations/$organizationIdOrSlug/dashboards/$dashboardId/',
          {path: {organizationIdOrSlug: organization.slug, dashboardId}}
        )
      );
    };
  }, [dashboardId, organization.slug, queryClient]);

  const childrenProps = useMemo(
    () => ({
      error: Boolean(dashboardsError || selectedDashboardError),
      dashboard: selectedDashboard
        ? {...selectedDashboard, widgets: selectedDashboard.widgets.map(assignTempId)}
        : null,
      dashboards: Array.isArray(dashboards) ? dashboards : [],
      onDashboardUpdate: setSelectedDashboardState,
    }),
    [dashboardsError, selectedDashboardError, selectedDashboard, dashboards]
  );

  if (isDashboardsPending || isSelectedDashboardLoading || isPrebuiltDashboardLoading) {
    return (
      <Stack flex={1} padding="2xl 3xl">
        <LoadingIndicator />
      </Stack>
    );
  }

  if (isDashboardsError || isSelectedDashboardError) {
    const notFound =
      (dashboardsError instanceof RequestError && dashboardsError.status === 404) ||
      (selectedDashboardError instanceof RequestError &&
        selectedDashboardError.status === 404);

    if (notFound) {
      return <NotFound />;
    }

    return <LoadingError />;
  }

  return (
    <SentryDocumentTitle title={t('Dashboards')} orgSlug={organization.slug}>
      {children(childrenProps)}
    </SentryDocumentTitle>
  );
}
