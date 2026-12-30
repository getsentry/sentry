import {useEffect} from 'react';
import {useLocation, useNavigate, useParams} from 'react-router';

import {updateDashboardVisit} from 'sentry/actionCreators/dashboards';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {NotFoundPage} from 'sentry/views/notFoundPage';

import {DashboardDetailWithInjectedProps as DashboardDetail} from './detail';
import {OrgDashboards} from './orgDashboards';
import {DashboardState, type DashboardDetails} from './types';

export default function ViewEditDashboard() {
  const api = useApi();
  const organization = useOrganization();
  const {dashboardId} = useParams<'dashboardId'>();
  const location = useLocation();
  const navigate = useNavigate();

  const orgSlug = organization.slug;

  useEffect(() => {
    if (dashboardId) {
      updateDashboardVisit(api, orgSlug, dashboardId);
    }
  }, [api, orgSlug, dashboardId]);

  // Get optimistic dashboard from location.state if available (e.g., after adding a widget)
  const optimisticDashboard = (location.state as {dashboard?: DashboardDetails} | null)
    ?.dashboard;

  useEffect(() => {
    if (optimisticDashboard) {
      navigate(
        {pathname: location.pathname, search: location.search, hash: location.hash},
        {replace: true, state: null, preventScrollReset: true}
      );
    }
  }, [optimisticDashboard, navigate, location.pathname, location.search, location.hash]);

  return (
    <OrgDashboards initialDashboard={optimisticDashboard}>
      {({dashboard, error, onDashboardUpdate}) => {
        return error ? (
          <NotFoundPage
            title={t('Unknown Dashboard')}
            parent={t('Dashboards')}
            returnTo={{
              label: t('Go to dashboards'),
              to: `/organizations/${organization.slug}/dashboards/`,
            }}
          />
        ) : dashboard ? (
          <ErrorBoundary>
            <DashboardDetail
              key={dashboard.id}
              initialState={DashboardState.VIEW}
              dashboard={dashboard}
              onDashboardUpdate={onDashboardUpdate}
            />
          </ErrorBoundary>
        ) : (
          <LoadingIndicator />
        );
      }}
    </OrgDashboards>
  );
}
