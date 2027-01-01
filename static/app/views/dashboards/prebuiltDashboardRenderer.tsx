import {useLayoutEffect, useState} from 'react';
import {useLocation, useNavigate} from 'react-router';
import {IconClose} from '@sentry/icons/close';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';

import {LoadingContainer} from 'sentry/components/loading/loadingContainer';
import {extractSelectionParameters} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {SEER_AGENTS_PROJECT_ID} from 'sentry/constants';
import {tct} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';
import {useOrganization} from 'sentry/utils/useOrganization';

import {mergeGlobalFilters} from './globalFilter/utils';
import {getPrebuiltDashboardConfig} from './utils/prebuiltConfigs';
import {PrebuiltDashboardId} from './utils/prebuiltDashboardId';
import {useGetPrebuiltDashboard} from './utils/usePopulateLinkedDashboards';
import {DashboardDetailWithInjectedProps as DashboardDetail} from './detail';
import {
  DashboardState,
  type DashboardDetails,
  type DashboardFilters,
  type GlobalFilter,
} from './types';

type PrebuiltDashboardRendererProps = {
  prebuiltId: PrebuiltDashboardId;
  additionalGlobalFilters?: GlobalFilter[];
  storageNamespace?: string;
};

function useDismissable(bannerKey: string) {
  const key = `${bannerKey}-banner-dismissed`;
  const [value, setValue] = useState(localStorage.getItem(key));

  const dismiss = () => {
    setValue('true');
    localStorage.setItem(key, 'true');
  };

  return [value === 'true', dismiss] as const;
}

export function PrebuiltDashboardRenderer({
  prebuiltId,
  additionalGlobalFilters,
  storageNamespace,
}: PrebuiltDashboardRendererProps) {
  const organization = useOrganization();
  const {search} = useLocation();
  const navigate = useNavigate();
  const prebuiltDashboard = getPrebuiltDashboardConfig(prebuiltId, organization);
  const {dashboard: populatedPrebuiltDashboard, isLoading} =
    useGetPrebuiltDashboard(prebuiltId);

  const dashboardId = populatedPrebuiltDashboard?.id;
  const dashboardUrl = dashboardId
    ? qs.stringifyUrl({
        url: normalizeUrl(
          `/organizations/${organization.slug}/dashboard/${dashboardId}/`
        ),
        query: {...extractSelectionParameters(qs.parse(search))},
      })
    : '';

  const insightsToDashboardsEnabled = organization.features.includes(
    'insights-to-dashboards-ui-rollout'
  );

  useLayoutEffect(() => {
    if (!dashboardId || !insightsToDashboardsEnabled) {
      return;
    }
    trackAnalytics('dashboards_views.insights_redirect', {
      organization,
      dashboard_id: dashboardId,
      prebuilt_id: prebuiltId,
    });
    navigate(dashboardUrl, {replace: true});
  }, [
    dashboardId,
    insightsToDashboardsEnabled,
    organization,
    prebuiltId,
    navigate,
    dashboardUrl,
  ]);

  const {title, filters} = prebuiltDashboard;
  const widgets = populatedPrebuiltDashboard?.widgets ?? prebuiltDashboard.widgets;

  const mergedFilters: DashboardFilters = {...filters};

  if (additionalGlobalFilters) {
    mergedFilters.globalFilter = mergeGlobalFilters(
      filters?.globalFilter ?? [],
      additionalGlobalFilters
    );
  }

  const dashboard: DashboardDetails = {
    id: `prebuilt-dashboard-${prebuiltId}`,
    prebuiltId,
    title,
    widgets,
    dateCreated: '',
    filters: mergedFilters,
    projects: undefined,
  };

  const pageFilters = usePageFilters();
  const isSentryEmployee = useIsSentryEmployee();
  const [dismissed, dismiss] = useDismissable('agents-overview-seer-data-banner');
  const isAiAgentsOverview = prebuiltId === PrebuiltDashboardId.AI_AGENTS_OVERVIEW;
  const showSeerDataBanner =
    isSentryEmployee &&
    !dismissed &&
    pageFilters.selection.projects.includes(SEER_AGENTS_PROJECT_ID) &&
    isAiAgentsOverview;
  const showDashboardMigrationAlert = Boolean(dashboardId);
  const hasPageAlerts = showDashboardMigrationAlert || showSeerDataBanner;

  const pageAlerts = hasPageAlerts ? (
    <Stack gap="lg">
      {showDashboardMigrationAlert ? (
        <Alert variant="info" showIcon>
          {tct(
            'Insights pages are moving to Dashboards. Same functionality you love with more customization (and a less cheesy name). [link:View this page on Dashboards]',
            {link: <Link to={dashboardUrl} />}
          )}
        </Alert>
      ) : null}

      {showSeerDataBanner ? (
        <Alert
          variant="warning"
          trailingItems={
            <Button
              aria-label="Dismiss"
              icon={<IconClose />}
              size="xs"
              onClick={dismiss}
            />
          }
        >
          SENTRY EMPLOYEES: Transaction size limits make seer instrumentation incomplete.
          Data shown here does not reflect actual state.
        </Alert>
      ) : null}
    </Stack>
  ) : null;

  return (
    <LoadingContainer isLoading={isLoading} showChildrenWhileLoading={false}>
      <DashboardDetail
        dashboard={dashboard}
        initialState={DashboardState.EMBEDDED}
        pageAlerts={pageAlerts}
        storageNamespace={storageNamespace}
      />
    </LoadingContainer>
  );
}
