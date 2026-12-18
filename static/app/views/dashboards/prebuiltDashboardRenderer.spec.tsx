import type {ReactNode} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {PrebuiltDashboardId} from './utils/prebuiltDashboardId';
import {PrebuiltDashboardRenderer} from './prebuiltDashboardRenderer';

jest.mock('sentry/views/dashboards/detail', () => ({
  DashboardDetailWithInjectedProps: ({pageAlerts}: {pageAlerts?: ReactNode}) => (
    <div data-test-id="dashboard-detail">{pageAlerts}</div>
  ),
}));

jest.mock('sentry/views/dashboards/utils/usePopulateLinkedDashboards', () => ({
  useGetPrebuiltDashboard: () => ({dashboard: {id: '42', widgets: []}, isLoading: false}),
}));

describe('PrebuiltDashboardRenderer', () => {
  const initialRouterConfig = {
    route: '/insights/backend/',
    location: {
      pathname: '/insights/backend/',
      query: {
        project: ['1', '2'],
        environment: 'production',
        statsPeriod: '7d',
        sort: 'title',
      },
    },
  };

  it('redirects to the corresponding dashboard with page filter query params when flag is enabled', async () => {
    const organization = OrganizationFixture({
      features: ['insights-to-dashboards-ui-rollout'],
    });

    const {router} = render(
      <PrebuiltDashboardRenderer prebuiltId={PrebuiltDashboardId.BACKEND_OVERVIEW} />,
      {organization, initialRouterConfig}
    );

    await waitFor(() => {
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/dashboard/42/`
      );
    });
    expect(router.location.query).toEqual({
      project: ['1', '2'],
      environment: 'production',
      statsPeriod: '7d',
    });
  });

  it('links to the dashboard with only page filters when the redirect is disabled', async () => {
    const organization = OrganizationFixture({features: []});

    const {router} = render(
      <PrebuiltDashboardRenderer prebuiltId={PrebuiltDashboardId.BACKEND_OVERVIEW} />,
      {organization, initialRouterConfig}
    );

    expect(
      await screen.findByRole('link', {name: 'View this page on Dashboards'})
    ).toHaveAttribute(
      'href',
      '/organizations/org-slug/dashboard/42/?environment=production&project=1&project=2&statsPeriod=7d'
    );
    expect(router.location.pathname).toBe('/insights/backend/');
  });
});
