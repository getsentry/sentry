import {render} from 'sentry-test/reactTestingLibrary';

import {RouteNotFound} from './routeNotFound';

describe('RouteNotFound', () => {
  it('adds a missing trailing slash', () => {
    const {router} = render(<RouteNotFound />, {
      initialRouterConfig: {location: {pathname: '/foo/bar'}},
    });
    expect(router.location.pathname).toBe('/foo/bar/');
  });

  it('collapses duplicate leading slashes instead of navigating externally', () => {
    const {router} = render(<RouteNotFound />, {
      initialRouterConfig: {location: {pathname: '//projects/new'}},
    });
    expect(router.location.pathname).toBe('/projects/new/');
  });

  it('collapses duplicate leading slashes when the trailing slash is present', () => {
    const {router} = render(<RouteNotFound />, {
      initialRouterConfig: {location: {pathname: '//projects/new/'}},
    });
    expect(router.location.pathname).toBe('/projects/new/');
  });
});
