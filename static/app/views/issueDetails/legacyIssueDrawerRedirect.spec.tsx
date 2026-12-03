import {render} from 'sentry-test/reactTestingLibrary';

import {
  LegacyActivityDrawerRedirect,
  LegacyDistributionsDrawerRedirect,
} from './legacyIssueDrawerRedirect';

describe('LegacyIssueDrawerRedirect', () => {
  it('moves the drawer from the path to the query', () => {
    const {router} = render(<LegacyActivityDrawerRedirect />, {
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/issues/1/activity/',
          query: {project: '2', filter: 'comments'},
        },
        route: '/organizations/:orgId/issues/:groupId/activity/',
      },
    });

    expect(router.location.pathname).toBe('/organizations/org-slug/issues/1/');
    expect(router.location.query).toEqual({
      project: '2',
      filter: 'comments',
      drawer: 'activity',
    });
    expect(router.historyAction).toBe('REPLACE');
  });

  it('keeps the event and moves the tag key to the query', () => {
    const {router} = render(<LegacyDistributionsDrawerRedirect />, {
      initialRouterConfig: {
        location: {
          pathname: '/organizations/org-slug/issues/1/events/abc/distributions/user/',
        },
        route:
          '/organizations/:orgId/issues/:groupId/events/:eventId/distributions/:tagKey/',
      },
    });

    expect(router.location.pathname).toBe('/organizations/org-slug/issues/1/events/abc/');
    expect(router.location.query).toEqual({drawer: 'distributions', tagKey: 'user'});
  });
});
