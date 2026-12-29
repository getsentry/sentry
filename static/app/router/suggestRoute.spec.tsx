import {matchRoutes} from 'react-router';

import * as constants from 'sentry/constants';

import {buildRoutes} from './routes';
import {suggestRoute} from './suggestRoute';

jest.mock('sentry/constants', () => {
  const originalModule = jest.requireActual('sentry/constants');
  return {
    __esModule: true,
    ...originalModule,
    get USING_CUSTOMER_DOMAIN() {
      return false;
    },
  };
});

const known = {orgSlug: 'acme', projectSlugs: new Set(['web'])};

describe('suggestRoute', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it.each([
    ['fixes a typo', '/settings/account/securty/', '/settings/account/security/'],
    [
      'fixes several typos',
      '/setings/acme/projcts/web/keys/',
      '/settings/acme/projects/web/keys/',
    ],
    [
      'goes up to the nearest parent',
      '/organizations/acme/monitors/nope/deeper/',
      '/organizations/acme/monitors/',
    ],
    [
      'keeps a project that exists',
      '/settings/acme/projects/web/nope-page/',
      '/settings/acme/projects/web/',
    ],
    [
      'skips a project that does not exist',
      '/settings/acme/projects/gone/nope-page/',
      '/settings/acme/projects/',
    ],
    ['skips another organization', '/organizations/other/monitors/nope/deeper/', null],
    [
      'skips IDs it cannot check',
      '/organizations/acme/issues/1/nope/x/y/',
      '/organizations/acme/issues/',
    ],
    ['ignores unrelated paths', '/completely/unrelated/path/', null],
    ['stays on this site', '//example.com/settings/account/', null],
  ])('%s', (_name, pathname, expected) => {
    expect(suggestRoute(buildRoutes(), pathname, known)?.path ?? null).toBe(expected);
  });

  it.each([
    ['/settings/acme/auth-tokns/', 'auth tokens'],
    ['/settings/acme/projects/web/nope-page/', 'project'],
  ])('labels the suggestion for %s', (pathname, label) => {
    expect(suggestRoute(buildRoutes(), pathname, known)?.label).toBe(label);
  });

  it('does not mistake a page for a project with the same slug', () => {
    expect(
      suggestRoute(buildRoutes(), '/settings/account/securty/', {
        orgSlug: 'acme',
        projectSlugs: new Set(['security']),
      })
    ).toEqual({label: 'security', path: '/settings/account/security/'});
  });

  it('suggests paths without the organization on customer domains', () => {
    jest.spyOn(constants, 'USING_CUSTOMER_DOMAIN', 'get').mockReturnValue(true);
    const routes = buildRoutes();

    expect(suggestRoute(routes, '/monitors/nope/deeper/', known)?.path).toBe(
      '/monitors/'
    );
    expect(suggestRoute(routes, '/organizations/acme/monitrs/', known)?.path).toBe(
      '/monitors/'
    );
    expect(suggestRoute(routes, '/settings/acme/projects/web/nope/', known)?.path).toBe(
      '/settings/projects/web/'
    );
    expect(suggestRoute(routes, '/settings/projcts/web/keys/', known)?.path).toBe(
      '/settings/projects/web/keys/'
    );
  });

  it('keeps a settings page named like the organization on customer domains', () => {
    jest.spyOn(constants, 'USING_CUSTOMER_DOMAIN', 'get').mockReturnValue(true);

    expect(
      suggestRoute(buildRoutes(), '/settings/members/nope/deeper/', {
        orgSlug: 'members',
        projectSlugs: new Set(),
      })
    ).toEqual({label: 'members', path: '/settings/members/'});
  });
});

it('keeps unknown account settings pages in account settings', () => {
  const matches = matchRoutes(buildRoutes(), '/settings/account/nope/');
  expect(matches?.at(-1)?.route.path).toBe('*');
  expect(matches?.at(-1)?.params.orgId).toBeUndefined();
});
