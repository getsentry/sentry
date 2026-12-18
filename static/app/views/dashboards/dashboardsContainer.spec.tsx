import * as Sentry from '@sentry/react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {Scope} from 'sentry/constants/scopes';

import DashboardsContainer from './dashboardsContainer';

describe('DashboardsContainer', () => {
  const initialRouterConfig = {
    location: {pathname: '/organizations/org-slug/dashboards/'},
    route: '/organizations/:orgId/dashboards/',
    children: [{index: true, element: <div>Dashboards list</div>}],
  };

  it('renders dashboards with dashboard:read', () => {
    render(<DashboardsContainer />, {
      // `Scope` does not list granular scopes such as `dashboard:read` yet.
      organization: OrganizationFixture({access: ['dashboard:read' as Scope]}),
      initialRouterConfig,
    });

    expect(screen.getByText('Dashboards list')).toBeInTheDocument();
    expect(Sentry.logger.info).not.toHaveBeenCalled();
  });

  it('shows a permission message to billing-only users', () => {
    render(<DashboardsContainer />, {
      organization: OrganizationFixture({access: ['org:billing'], orgRole: 'billing'}),
      initialRouterConfig,
    });

    expect(screen.getByText("You don't have access to this feature")).toBeInTheDocument();
    expect(screen.queryByText('Dashboards list')).not.toBeInTheDocument();
    expect(Sentry.logger.info).toHaveBeenCalledWith('Dashboards access denied', {
      org_role: 'billing',
      access: 'org:billing',
    });
  });
});
