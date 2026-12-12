import {render, screen} from 'sentry-test/reactTestingLibrary';

import {useAnalyticsArea} from 'sentry/components/analyticsArea';

import OrganizationCreateLayout from './layout';

function AreaProbe() {
  return <div>{useAnalyticsArea()}</div>;
}

describe('OrganizationCreateLayout', () => {
  it('sets the organization-create area for its child route', () => {
    render(<OrganizationCreateLayout />, {
      initialRouterConfig: {
        location: {pathname: '/organizations/new/'},
        route: '/organizations/new/',
        children: [{index: true, element: <AreaProbe />}],
      },
    });

    expect(screen.getByText('organization-create')).toBeInTheDocument();
  });
});
