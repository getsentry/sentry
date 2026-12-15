import {render, waitFor} from 'sentry-test/reactTestingLibrary';

import {RouteNotFound} from './routeNotFound';

describe('RouteNotFound', () => {
  it('adds a missing trailing slash', async () => {
    const {router} = render(<RouteNotFound />, {
      initialRouterConfig: {location: {pathname: '/settings/projects'}, route: '/*'},
    });

    await waitFor(() => {
      expect(router.location.pathname).toBe('/settings/projects/');
    });
  });

  it('collapses duplicate leading slashes', async () => {
    const {router} = render(<RouteNotFound />, {
      initialRouterConfig: {
        location: {pathname: '//settings/projects/my-project/security'},
        route: '/*',
      },
    });

    await waitFor(() => {
      expect(router.location.pathname).toBe('/settings/projects/my-project/security/');
    });
  });
});
