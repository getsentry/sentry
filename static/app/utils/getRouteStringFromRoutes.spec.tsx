import {getRouteStringFromRoutes} from './getRouteStringFromRoutes';

describe('getRouteStringFromRoutes', () => {
  const matches = [
    {handle: {path: '/'}, id: '1', pathname: '/', params: {}, data: {}, loaderData: {}},
    {
      handle: {path: '/organizations/:orgId/'},
      id: '2',
      pathname: '/organizations/org-slug/',
      params: {orgId: 'org-slug'},
      data: {},
      loaderData: {},
    },
    {
      handle: undefined,
      id: '3',
      pathname: '/organizations/org-slug/',
      params: {orgId: 'org-slug'},
      data: {},
      loaderData: {},
    },
    {
      handle: {path: 'api-keys/', name: 'API Key'},
      id: '4',
      pathname: '/organizations/org-slug/api-keys/',
      params: {orgId: 'org-slug'},
      data: {},
      loaderData: {},
    },
  ];

  it('uses unresolved patterns from the absolute child onward across pathless layouts', () => {
    expect(getRouteStringFromRoutes({matches})).toBe('/organizations/:orgId/api-keys/');
  });

  it('uses the generated organization prefix for navigation and the shared path by default', () => {
    const projectMatches = [
      {
        ...matches[1]!,
        handle: {path: '/projects/', registeredPath: '/organizations/:orgId/projects'},
      },
      {...matches[3]!, handle: {path: ':projectId/'}},
    ];

    expect(getRouteStringFromRoutes({matches: projectMatches})).toBe(
      '/projects/:projectId/'
    );
    expect(
      getRouteStringFromRoutes({matches: projectMatches, useRegisteredPath: true})
    ).toBe('/organizations/:orgId/projects/:projectId/');
  });
});
