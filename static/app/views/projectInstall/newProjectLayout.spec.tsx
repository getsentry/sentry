import {render, screen} from 'sentry-test/reactTestingLibrary';

import {useAnalyticsArea} from 'sentry/components/analyticsArea';

import NewProjectLayout from './newProjectLayout';

function AreaProbe() {
  return <div>{useAnalyticsArea()}</div>;
}

describe('NewProjectLayout', () => {
  it('sets the new-project area for its child route', () => {
    render(<NewProjectLayout />, {
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/projects/new/'},
        route: '/organizations/:orgId/projects/new/',
        children: [{index: true, element: <AreaProbe />}],
      },
    });

    expect(screen.getByText('new-project')).toBeInTheDocument();
  });
});
