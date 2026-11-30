import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {Scope} from 'sentry/types/core';

import DashboardsContainer from './dashboardsContainer';

describe('DashboardsContainer', () => {
  const initialRouterConfig = {
    location: {pathname: '/organizations/org-slug/dashboards/'},
    route: '/organizations/:orgId/dashboards/',
    children: [{index: true, element: <div>Dashboards list</div>}],
  };

  it.each(['org:read', 'dashboard:read'])('renders dashboards with %s', scope => {
    render(<DashboardsContainer />, {
      // `Scope` does not list granular scopes such as `dashboard:read` yet.
      organization: OrganizationFixture({access: [scope as Scope]}),
      initialRouterConfig,
    });

    expect(screen.getByText('Dashboards list')).toBeInTheDocument();
  });

  it('shows a permission message to billing-only users', () => {
    render(<DashboardsContainer />, {
      organization: OrganizationFixture({access: ['org:billing']}),
      initialRouterConfig,
    });

    expect(screen.getByText("You don't have access to this feature")).toBeInTheDocument();
    expect(screen.queryByText('Dashboards list')).not.toBeInTheDocument();
  });
});
