import {Fragment} from 'react';
import {useLocation} from 'react-router';
import {parseAsStringEnum, useQueryState} from 'nuqs';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {t} from 'sentry/locale';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useGetStarredDashboards} from 'sentry/views/dashboards/hooks/useGetStarredDashboards';
import {getIsOnlyPrebuilt} from 'sentry/views/dashboards/manage/utils/getIsOnlyPrebuilt';
import {
  CUSTOM_DASHBOARD_LABEL,
  DashboardFilter,
  PREBUILT_DASHBOARD_LABEL,
} from 'sentry/views/dashboards/types';
import {isPrimaryNavigationLinkActive} from 'sentry/views/navigation/primary/components';
import {SecondaryNavigation} from 'sentry/views/navigation/secondary/components';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

import {DashboardsNavigationItems} from './dashboardsNavigationItems';

function DashboardsSecondaryNavigationImpl() {
  const organization = useOrganization();
  const baseUrl = `/organizations/${organization.slug}/dashboards`;

  const location = useLocation();
  const starredDashboardsQuery = useGetStarredDashboards();
  const starredDashboards = starredDashboardsQuery.data ?? [];
  const hasPrebuiltDashboards = organization.features.includes(
    'dashboards-prebuilt-insights-dashboards'
  );
  const [urlFilter] = useQueryState(
    'filter',
    parseAsStringEnum(Object.values(DashboardFilter))
  );
  const isOnlyPrebuilt = getIsOnlyPrebuilt(hasPrebuiltDashboards, urlFilter ?? undefined);
  const isOnlyCustom =
    hasPrebuiltDashboards && urlFilter === DashboardFilter.EXCLUDE_PREBUILT;
  const isOnDashboardsList = isPrimaryNavigationLinkActive(
    `${baseUrl}/`,
    location.pathname,
    {end: true}
  );

  useLLMContext({
    contextHint: 'The Dashboards secondary nav panel and the starred dashboard list.',
    hasPrebuiltDashboards,
    starredDashboards: starredDashboards.map(dashboard => ({
      id: dashboard.id,
      title: dashboard.title,
      projects: dashboard.projects ?? [],
    })),
  });

  const header = (
    <SecondaryNavigation.Header>
      <SecondaryNavigation.HeaderTitle>{t('Dashboards')}</SecondaryNavigation.HeaderTitle>
    </SecondaryNavigation.Header>
  );
  const tabs = [
    {
      id: 'dashboards-all',
      label: t('Dashboards'),
      content: (
        <SecondaryNavigation.Section id="dashboards-all">
          <SecondaryNavigation.List>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${baseUrl}/`}
                end
                isActive={isOnDashboardsList && !isOnlyPrebuilt && !isOnlyCustom}
                analyticsItemName="dashboards_all_combined"
              >
                {t('All Dashboards')}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
            {hasPrebuiltDashboards ? (
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={{
                    pathname: `${baseUrl}/`,
                    search: qs.stringifySearch({filter: DashboardFilter.ONLY_PREBUILT}),
                  }}
                  isActive={isOnDashboardsList && isOnlyPrebuilt}
                  analyticsItemName="dashboards_sentry_built"
                >
                  {PREBUILT_DASHBOARD_LABEL}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            ) : null}
            {hasPrebuiltDashboards ? (
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={{
                    pathname: `${baseUrl}/`,
                    search: qs.stringifySearch({
                      filter: DashboardFilter.EXCLUDE_PREBUILT,
                    }),
                  }}
                  isActive={isOnDashboardsList && isOnlyCustom}
                  analyticsItemName="dashboards_custom"
                >
                  {CUSTOM_DASHBOARD_LABEL}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            ) : null}
          </SecondaryNavigation.List>
        </SecondaryNavigation.Section>
      ),
    },
    starredDashboards.length > 0 && {
      id: 'dashboards-starred',
      label: t('Starred Dashboards'),
      content: (
        <SecondaryNavigation.Section
          id="dashboards-starred"
          title={t('Starred Dashboards')}
        >
          <ErrorBoundary mini>
            <DashboardsNavigationItems
              dashboards={starredDashboards}
              queryResult={starredDashboardsQuery}
            />
          </ErrorBoundary>
        </SecondaryNavigation.Section>
      ),
    },
  ];

  return (
    <Fragment>
      {header}
      <SecondaryNavigation.Body tabs={tabs} />
    </Fragment>
  );
}

export const DashboardsSecondaryNavigation = registerLLMContext(
  'navigation',
  DashboardsSecondaryNavigationImpl
);
